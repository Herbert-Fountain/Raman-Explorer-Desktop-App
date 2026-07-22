# Presentation figure catalog — Raman virtual-staining platform

**130 figure briefs** (113 from the codebase/docs survey, 17 commissioned to fill gaps an independent review found). After the recommended revision: **79 figures**.


## What is here

| File | Contents |
|---|---|
| `VISUAL_SYSTEM.md` | The binding design system — palette with reserved semantic colours, typography, grid, glyph family. Read this first; every brief assumes it. |
| `REVISION_PLAN.md` | Recommended merges, cuts, demotions and complexity fixes from a three-critic review. |
| `briefs/NN_<Section>.md` | The figure briefs, grouped by section. |

## How to use a brief

Each brief has the same nine headings. The two that matter most when handing work off:

- **Prompt for a graphics AI** — a self-contained paragraph you can paste directly into an image or diagram generator.

- **Data / assets needed** — which repo file to open, script to run, or capture command to invoke. `none, fully schematic` means you can draw it without touching data.


**Citing `RESEARCH_NOTEBOOK.md`: use the dated entry heading, never a line number.** The notebook is newest-first, so every entry prepended since a brief was written pushes its targets down — the original F03/F36 pointers had drifted by ~693 lines within two weeks. Source-file line numbers are fine (source is append-in-place); notebook line numbers are not.

Anything the survey could not verify in the repo is written literally as `[PLACEHOLDER — presenter to supply]`. Those are real gaps, not filler — no scientific numbers were invented.


## The core deck

An ordered 20-figure talk that stands alone. Ten of these show real data.


| # | ID | Title | Section |
|---|---|---|---|
| 1 | **F01** | The claim and its fence: many stains from one label-free spectrum | Motivation |
| 2 | **G02** | One stain measured: the evidence behind the many-stain claim | Motivation |
| 3 | **F02** | One stain per coverslip: the physical multiplexing wall | Motivation |
| 4 | **G01** | What the dataset actually is: one prep, one coverslip, one stain — and every cell that fell out on the way | Experiment |
| 5 | **G10** | One field of the coverslip: the cells, the stain, and the points the laser visits | Experiment |
| 6 | **F22** | From a drawn gate to stage coordinates: one planner, eight counted stages | Pipeline |
| 7 | **G07** | The raw instrument file, drawn: WITec ASCII text → two readers → typed arrays | Software |
| 8 | **G04** | Spectral quality: what the detector actually delivered, and what nothing checks | Methods |
| 9 | **G11** | Where live and dead cells actually differ: mean spectra and the surviving wavenumbers | Methods |
| 10 | **F43** | The null is built, not assumed — and it has a floor | Statistics |
| 11 | **G03** | Validating the ground truth: the controls the viability label has never been given | Methods |
| 12 | **F13** | Experiment 2 — The bottleneck was the label: per-point footprint FL beats the whole-cell mean | Experiment |
| 13 | **F64** | Three ways to split the data — only one estimates generalization | ML |
| 14 | **G09** | The live/dead result as an actual plot: predictions, controls, and the estimate that does not exist | Experiment |
| 15 | **G05** | Raman versus a brightfield model versus cell area, priced per cell | ML |
| 16 | **F92** | The curved-to-flat focus regression: what a 3-parameter plane cost, in micrometres | Problems |
| 17 | **F96** | One NaN pixel manufactured a significant band - and switched the FWER correction off | Problems |
| 18 | **G13** | The application, as it actually renders: segmentation, gate, results | Software |
| 19 | **G12** | A virtual stain must arrive with an interval and the right to refuse | Motivation |
| 20 | **F110** | What would falsify this platform - and the gate that already fired | Open Questions |

## Full roster


### Motivation — 9 kept of 10

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F01 | KEEP | The claim and its fence: many stains from one label-free spectrum | Live/dead is the first instance of a many-stain machine — today the claim stops at one batch and 532 nm. |
| F02 | KEEP | One stain per coverslip: the physical multiplexing wall | Every stain in this panel is blue and the prep is terminal, so 24 coverslips still yield exactly one per-cell readout — a second label on the same cel |
| F03 | KEEP | What one single-cell Raman spectrum actually is | A spectrum is 1024 detector channels cropped once to [370, 3100] cm⁻¹ — 668 wavenumbers, none decimated — carrying 41 cited protein / lipid / nucleic- |
| F04 | KEEP | Raman never sees the stain — the guarantee and the weak link | 532 nm neither excites nor collects the stain — which is exactly what makes the label independent, and exactly what makes the prediction indirect. |
| F05 | KEEP | Eleven hours buys one field: why acquisition is targeted, not raster | The same 6,724 spectra are either one 300 × 300 µm raster field or roughly 1,344 targeted cells at 5 points each — so points-per-cell versus cell coun |
| F06 | KEEP | The platform: one spectrum, a registry of stain models, a qualified multiplex | Measure Raman once on unstained cells and fan that one spectrum across a registry of per-stain models — but every predicted score ships with calibrati |
| F07 | KEEP | Where this sits: label-free-to-readout prior art and the empty square | Predicting stains from images and predicting omics from Raman are both done — a Raman-primary, multi-stain, missing-modality token model is the square |
| F08 | MERGE→G02 | Claim versus evidence: real, modest, and not yet a generalization claim | One stain, one batch, 2,044 cells: Raman predicts the Live/Dead readout at ρ ≈ 0.42 — real signal, modest, and not yet a generalization claim. |
| G02 | KEEP | One stain measured: the evidence behind the many-stain claim | One stain has been carried end to end; five named stains and the entire cross-stain transfer column are still empty — the platform is a designed proto |
| G12 | KEEP | A virtual stain must arrive with an interval and the right to refuse | The product is not a pretty picture — it is a per-cell interval plus the right to refuse; this render is the display contract, not a result. |

### Experiment — 8 kept of 13

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F09 | KEEP | What one sample physically is: plate → well → glued coverslip → cell → 1.3 µm laser spot | The sample is a 10 × 10 mm coverslip glued to a slide and the measurement is a 1.30 µm spot — nearly four decades apart — so one cell gets a handful o |
| F10 | KEEP | The pHDF/H₂O₂ senescence plate: dose by row, harvest day by half, stain by column | Each arm on this plate retires exactly one confound — and because the stains are live-cell, stain-then-fix is the only order that keeps the label. |
| F11 | MERGE→F05 | Why we stopped area-scanning: one 11-hour map versus targeted multi-point acquisition | Eleven hours of raster bought one spectrum per cell across a single 300 × 300 µm field; targeted `c{id}_p{k}` acquisition buys several spectra per cel |
| F12 | MERGE→G09 | Experiment 1 — The live/dead virtual-staining baseline everything else is measured against | A label-free Raman spectrum predicts a cell's Live/Dead readout better than cell size and better than chance — but only modestly, on one batch. |
| F13 | KEEP | Experiment 2 — The bottleneck was the label: per-point footprint FL beats the whole-cell mean | The label, not the model, was the bottleneck — fluorescence measured over each point's own laser-spot footprint beats the broadcast whole-cell mean (w |
| F14 | MERGE→F99 | Experiment 3 — Validating the fluorescence flat-field correction, and finding a sample tilt | Two independent illumination models agree on the per-cell correction (Spearman 0.96) and it halves background non-uniformity — but the gradient it rem |
| F15 | KEEP | Experiment 4 — How many Raman points per cell are enough? One dense grid, every budget | Because greedy selection is nested by construction, one dense grid per cell simulates every sparse budget by hiding measured points — 15 points per ce |
| F16 | KEEP | Experiment 5 — Cross-session re-acquisition: a within-sample storage QC, deliberately not a biology claim | Returning to the same glued coverslip on later dates asks whether this sample's Raman distribution drifts with storage — judged against each visit's o |
| F17 | MERGE→F67 | Experiment 6 — The stain-artifact screen: proving the model did not just learn the dye | Every stain is screened stained-versus-unstained at every wavenumber with both a detection test and an equivalence test, so "no artifact" is a demonst |
| F18 | MERGE→F101 | Experiment 7 — The band-score axes that failed their own pre-registered positive control | The pre-registered gate killed a fully built feature — and the audit found a mis-specified control, not broken code: nucleic-acid-associated bands als |
| G01 | KEEP | What the dataset actually is: one prep, one coverslip, one stain — and every cell that fell out on the way | Every number in this deck rests on one prep, one coverslip and one stain: 6,422 segmented cells narrow to 2,044 cells and 5,239 point spectra, and the |
| G09 | KEEP | The live/dead result as an actual plot: predictions, controls, and the estimate that does not exist | Raman beats both controls on real cells — and the only estimate we have is the optimistic one. |
| G10 | KEEP | One field of the coverslip: the cells, the stain, and the points the laser visits | Every green dot is one spectrum, and its name carries the cell it came from — that string is the entire join between Raman and stain. |

### Pipeline — 5 kept of 9

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F19 | REFERENCE-SLIDE | The platform end to end: question → virtual stain (S1–S18, three actor lanes, six phases) | One label-free Raman measurement, joined cell-by-cell to a fluorescence ground truth, becomes a model that predicts that stain without staining — and  |
| F20 | KEEP | The six-phase progress strip: BENCH → REGISTER → PLAN → ACQUIRE → RE-JOIN → MODEL | Every slide in this talk sits inside exactly one of six phases — and the strip tells you which. |
| F21 | KEEP | Three nested loops with three different clocks: band, visit, batch | Three nested cycles, not a pipeline — band, visit, batch — and every rule in the data model exists to stop a fast loop's label riding along with a slo |
| F22 | KEEP | From a drawn gate to stage coordinates: one planner, eight counted stages | A drag on the area × fluorescence dot plot becomes stage micrometres through one pure planner in a fixed order — every stage that can drop a cell repo |
| F23 | MERGE→F35 | Focal Z-banding: landmark Z → focus surface → one point list per band → merge | The instrument cannot hold a Z per point, so the app plans the fewest fixed-Z scans that keep every cell within ±tolerance of focus by construction. |
| F24 | KEEP | Four coordinate frames and one string: how a laser spot keeps its cell identity | A cell outline in brightfield pixels reaches the WITec stage through one single-definition transform chain — and across the instrument air gap, the on |
| F25 | MERGE→F36 | What we do to a spectrum — and the two per-cell layers it produces | Five deterministic stages turn a raw single-cell spectrum into a unit-norm residual — and because baseline subtraction and L2 normalisation are non-li |
| F26 | KEEP | Where the handoffs break: the pipeline's fracture points | At every seam the failure is silent, not loud: two seams now refuse outright, one only warns, and the last has no guard built yet. |
| F27 | MERGE→G02 | Adding stain N+1: the platform is a protocol with four reject gates | Adding a stain is a fixed recipe with four points where the platform is allowed to refuse — and today the batch gate refuses this project's own worked |

### Methods — 10 kept of 17

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F28 | MERGE→F24 | The pixel→stage fit, and where it is allowed to be trusted | A 4-DOF complex-least-squares fit to hand-placed landmarks maps brightfield pixels to stage micrometres, is used only inside those landmarks' convex h |
| F29 | MERGE→F90 | Tiled Cellpose: core, halo, and the centroid-in-core rule | Every block owns a non-overlapping core plus a halo, and a cell is kept only by the block whose core contains its centroid — so a cell straddling a se |
| F30 | KEEP | Nuclei from label-free brightfield: one inference, two thresholds | One inference, thresholded twice — globally at 0.5, then relaxed to 0.3 only inside cells that came up empty — so every cell carries an honest status: |
| F31 | MERGE→F04 | The stain and the Raman window do not overlap | The label is excited and emitted outside the collected Raman window, so the fluorescence ground truth is physically independent, not circular. |
| F32 | MERGE→G03 | One number: how a per-cell fluorescence readout is computed | A cell's fluorescence is the plain arithmetic mean of the fluorescence plane over pixels whose centres fall inside its outline — computed on the brigh |
| F33 | KEEP | Two different 'backgrounds', two different arithmetics | Fluorescence background is a multiplicative field **divided** out of one per-cell number; Raman background is a measured blank spectrum **subtracted** |
| F34 | KEEP | Where the laser actually lands inside a cell | Point placement is shape-adaptive geometry, not random sampling: p0 is always the distance-transform peak, compact cells get radial spokes and spindly |
| F35 | KEEP | Keeping every cell in focus: the surface, the bands, and the ±tolerance guarantee | Every acquired cell is within ±2.0 µm of its band's set-Z because the set-Z is the bin centre, not the band mean — and the focus surface underneath wa |
| F36 | KEEP | What the preprocessing actually does, quantified | One contiguous crop takes 1024 non-uniformly spaced detector channels down to 668 tested wavenumbers — nothing is decimated or rebinned — and the desp |
| F37 | MERGE→F100 | One band, two biomolecules — the overlap problem, measured | Restricting each biomolecule score to bands that belong to exactly one class turned two nearly identical variables (r = +0.93) into decoupled ones (r  |
| F38 | KEEP | What is one row? point → cell → group | A cell row is an aggregation, not a primitive — the points it was averaged from, and where inside the cell each one sat, are still on file. |
| F39 | KEEP | One door: the ingest choke-point and its audit trail | Every spectrum that reaches any plot, statistic or model passes one pure function with four gates — and every exclusion writes an append-only audit ro |
| F40 | MERGE→F48 | Is the finding composition, or is it the preprocessing? | The same cells, labels, permutations and seed are run on raw and preprocessed spectra over an identical wavenumber window — but robustness is the inte |
| F41 | MERGE→F67 | Proving the model is not reading the stain | Every stain is screened by two independent tests with four possible verdicts — including "underpowered", never silently "clean" — and if bands must be |
| G03 | KEEP | Validating the ground truth: the controls the viability label has never been given | The viability label has no measured floor, no measured ceiling and no second opinion — so a model scored against it cannot be told apart from a bad la |
| G04 | KEEP | Spectral quality: what the detector actually delivered, and what nothing checks | Saturation is not the risk — the pilot map peaks at 9,325 CCD counts and no pixel comes near an ADC ceiling — the risk is that no check rejects a low- |
| G11 | KEEP | Where live and dead cells actually differ: mean spectra and the surviving wavenumbers | Where live and dead cells differ is narrow: only [PLACEHOLDER — presenter to supply] of 668 tested wavenumbers survive max-statistic FWER at α = 0.05  |

### Statistics — 8 kept of 15

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F42 | KEEP | One question, one test: the decision map | The shape of the question, plus whether you ask "different?" or "the same?", selects the test — before any data is seen. |
| F43 | KEEP | The null is built, not assumed — and it has a floor | Reshuffling the real A/B labels manufactures the null distribution, so the p-value assumes nothing about how Raman intensities are distributed — the p |
| F44 | KEEP | 668 simultaneous tests, two corrections, and why Benjamini-Hochberg is refused | L2 normalisation forces Σx² = 1 across wavenumbers, so both multiplicity corrections are read off the same permutation null — and plain Benjamini-Hoch |
| F45 | KEEP | One cell, one vote: the within-cell paired design | Points inside a cell are not independent, so each cell is collapsed to one difference vector and sign-flipped — trading raw sample size for a valid nu |
| F46 | KEEP | "Not significant" is not "the same": four verdicts from a CI and a margin | A confidence interval read against a justified margin gives four distinct verdicts, and only the equivalence arm can ever support "the same" — the und |
| F47 | MERGE→F46 | The stain-artifact gate: is the model learning the stain? | Two tests, four verdicts: "not significant" alone can mean clean or merely underpowered, so this gate is built so it can never report the second as th |
| F48 | KEEP | Co-primary raw and preprocessed arms, plus the variant intersection | Every comparison is reported twice from one id-joined cell set, and the band list we claim is the intersection that survives every preprocessing varia |
| F49 | MERGE→F78 | One seeded engine behind every claim — and a self-describing saved result | Four questions run through one seeded permutation loop into one finalizer, and the saved result carries the preprocessing, parameters and commit neede |
| F50 | REFERENCE-SLIDE | Reading a finished result: the plot grammar and the matched effect size | A result is three x-linked panels of dots read against zero and the correction threshold — and because the equivalence plot inverts what "coloured" me |
| F51 | MERGE→F65 | Null calibration: proving the test does not lie when there is nothing there | Run on no-effect data the pipeline returns uniform p-values and an empirical error rate sitting on the nominal α for the uncorrected, FWER and FDR pat |
| F52 | KEEP | Is it biology, or is it just cell size? | A Raman difference is only accepted as biology after it survives a size-matched permutation null, a per-feature size-leakage audit, and a morphology-o |
| F53 | MERGE→F64 | Scoring well is not generalizing: cell-grouped vs batch-grouped validation | Keeping a cell's points together prevents leakage; only leaving out a whole biological prep estimates generalization — so with one prep we report the  |
| F54 | MERGE→F80 | The validation ladder: from hand-checked value to mutation proof | A statistic is trusted because it matches an independently written oracle and an exact enumeration of the permutation null, and because deliberately p |
| F55 | MERGE→F15 | How many points per cell? The pre-registered accuracy-vs-N knee | The knee is the sampling budget — and it only means anything read together with the plateau level and against a paired random-placement baseline on th |
| G06 | KEEP | Is it chemistry, or is it the focus, the clock, the stage? | Focus depth, clock time, points-per-cell and stage region all change together at the same six block boundaries — so ρ = 0.42 counts as chemistry only  |

### ML — 7 kept of 14

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F56 | MERGE→F06 | One stain or a platform: live/dead is one head on a shared trunk | One label-free Raman spectrum fans out to many stain heads on one shared trunk — live/dead is the worked example, not the thesis — and the platform cl |
| F57 | MERGE→F58 | What the model actually predicts: X → y, with units | One cell's 668-column preprocessed Raman spectrum in, one fluorescence scalar for that same cell out — and because that scalar is a mean over the whol |
| F58 | KEEP | One row of the training matrix, drawn literally | A training row is [identity key / grouping key / 668 spectrum columns / optional modality blocks] → one label, and the grouping key is used to split t |
| F59 | KEEP | The model zoo is a ladder, and there is a rule for climbing it | Every model sits on one shared harness, ordered simplest-first — and a rung may only be climbed if it beats the rung below on leave-one-batch-out. |
| F60 | APPENDIX | The token-fusion model: one Raman point = one token | A cell is an unordered, variable-size bag of tokens — one per Raman point — so points-per-cell never has to be fixed, and each token's position is cel |
| F61 | KEEP | Every extra input must earn its place — and the target's own stain never can | Raman is the load-bearing modality — every other input is admitted only if it improves leave-one-batch-out, and the target stain's own fluorescence is |
| F62 | MERGE→F61 | Chemical priors are added alongside the spectrum, never used to restrict it | Known band chemistry is appended alongside the full 668-channel spectrum and mapped back for interpretation — it is never used to project or filter th |
| F63 | MERGE→F59 | Model selection is a fitting step too — why the inner loop exists | Picking the winner with the same out-of-fold numbers you then quote is a fitting step in disguise — selection has to happen inside the training data,  |
| F64 | KEEP | Three ways to split the data — only one estimates generalization | Grouping a cell's points together controls leakage; only leaving a whole batch out estimates generalization — and with one batch, that estimate does n |
| F65 | KEEP | Two controls, opposite jobs: shuffled labels and a synthetic positive | A shuffled-label negative control proves a positive result isn't luck; a synthetic-signal positive control proves a negative result isn't just weak po |
| F66 | MERGE→G09 | The honest baseline card: Raman → live/dead, caveats printed on the figure | Raman predicts the live/dead readout at a real but modest level — and this is a within-batch, model-selected estimate, not a generalization claim. |
| F67 | KEEP | Proving the stain didn't write on the spectrum — and cropping without cheating | Unstained controls let every stain be screened twice — permutation to detect an artifact, equivalence to positively certify its absence — and any resu |
| F68 | MERGE→G12 | A virtual stain never ships as a bare number | A predicted stain ships only with its calibration, its per-cell conformal interval, an applicability-domain check that can abstain, and a trust badge  |
| G05 | KEEP | Raman versus a brightfield model versus cell area, priced per cell | Beating cell area is not beating brightfield — the 12.8 s/cell Raman premium stays unpriced until a 0 s image model runs on the same cells and the sam |

### Software — 9 kept of 17

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F69 | CUT | The Master Map: one canvas, six package layers, six numbered zoom regions | A label-free Raman spectrum becomes a predicted stain readout through six named, individually testable package layers — and every other software figur |
| F70 | CUT | Two-Master Index: the workflow strip over the architecture stack, with connectors | Every figure carries a two-part address — which workflow stage it belongs to, drawn above which package produced it, joined by a connector tick — so a |
| F71 | KEEP | End-to-end data path: from a .tiff to a significant wavenumber, module by module | Every transformation from brightfield .tiff to significant wavenumber is owned by one named, Qt-free module — the pipeline is a list of files you can  |
| F72 | MERGE→F89 | The measured dependency graph: imports point down, and the four upward edges that don't run | Every inter-package import that actually executes at import time — all 63 of them — points down the layer order; the five upward edges are function-sc |
| F73 | MERGE→F71 | Where the numbers stop and the pixels start: the Qt-free boundary and the one Task that crosses it | Every scientific number is computed by Qt-free code a test can call with no app running, and one `run_task` primitive is the only thing that carries i |
| F74 | KEEP | Project → Experiment → Sample → Cell → Point, and the plate that makes it real | Cells are keyed on (experiment_id, well_id, cell_id), and the legitimate unit of replication moves with the claim — the well for population claims, th |
| F75 | KEEP | validate(): what the app refuses to analyse | A misaligned dataset refuses to build with a typed error instead of quietly producing wrong significant wavenumbers. |
| F76 | MERGE→F22 | One planner, one plan: the eight-step funnel from segmented cells to laser targets | Every export now runs the same eight ordered stages inside one pure planner, and the number in the preview is the same object that is written and reco |
| F77 | MERGE→G08 | The session file: one well, one self-contained bundle, written so a crash cannot destroy it | One well is one schema-v3 zip of named members; unchanged arrays copy forward by content hash, and the new file is CRC-verified before it atomically r |
| F78 | KEEP | Every artifact carries what it takes to regenerate itself | The fingerprint is complete by construction, not by discipline: a new input cannot be silently forgotten. |
| F79 | MERGE→F80 | The verification pyramid: what actually checks this app | Trust here is layered: ~2,100 cheap pure tests carry the volume, a thin band of static scans catches what running code cannot, and a small deliberatel |
| F80 | KEEP | Proving the tests: plant a signal, then delete the fix | A test that passes with and without the bug proves nothing: plant the answer, demand it be found only there, then delete the fix and require red. |
| F81 | MERGE→F64 | One door for data: the governed split, and the four things it refuses | Every fitting step draws its train/test partition from one governed choke-point, so leakage is structurally impossible rather than merely avoided. |
| G07 | KEEP | The raw instrument file, drawn: WITec ASCII text → two readers → typed arrays | Every spectrum in this thesis enters as comma-separated ASCII text — two named readers pin that text to a declared contract, and a file that breaks th |
| G08 | KEEP | Format evolution: one integer, a migration chain that is still a comment, and the zarr cutover | Forward-compatibility today is one integer and a warning that still lets the load continue — the migration chain the code promises is a comment, its s |
| G13 | KEEP | The application, as it actually renders: segmentation, gate, results | The architecture figures describe a program that runs: here it is, segmenting, gating and reporting on a real session. |
| G15 | KEEP | The archival unit behind one published number | The number is stamped but not depositable: the raw instrument exports live only on the acquisition PC, and the commit its own stamp names is not in th |

### Engineering — 4 kept of 10

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F82 | KEEP | Five static guards that turn silent runtime failures into CI failures | Every failure in the middle column leaves a 2,092-test suite green; five small static guards are what make it red. |
| F83 | BACKUP | The CI matrix — and the one thing CI deliberately cannot run | Every push runs the fast suite on three OS × Python jobs, and the single test file CI cannot run is excluded for four physical reasons that are writte |
| F84 | REFERENCE-SLIDE | Booting the whole desktop app with no screen: the GUI golden harness | The real napari/PySide6 application is booted invisibly on a real session, driven through every mode and fourteen named scenarios, and diffed against  |
| F85 | BACKUP | Do the numbers reproduce on another machine? Measured, not assumed | Nine of eleven science-bearing fingerprints reproduce byte-for-byte across operating systems, and both exceptions have named causes — BLAS reduction o |
| F86 | KEEP | Adversarial multi-agent review: bugs a green suite and a green golden both missed | An all-green 1,749-test suite plus an unchanged GUI-golden fingerprint still shipped a feature that exported an empty CSV contradicting its own on-scr |
| F87 | MERGE→F39 | One choke point: excluding a cell removes it from every downstream number | Exclusion is applied exactly once, at `analysis_ingest.build_art_from_merged`, so no viewer, statistic or model can re-admit a cell the operator remov |
| F88 | MERGE→F78 | Is this plot current? The content-derived staleness fingerprint | Every input that can change the figure is now inside one content-derived hash — exclusions, preprocessing, FL values, geometry and calibration were al |
| F89 | BACKUP | Structural health as a ratchet: 7,279 → 796 lines, and four honest back-edges | The ceiling is a CI test, not a promise — it cut the longest function 9.1× over 63 recorded steps, and the layering it protects is measured, not aspir |
| G14 | KEEP | Operator in the loop: which manual decisions leave an audit trail | Cell exclusion is fully audited with who and when; every other manual decision survives only as its final state, and the three delete/clear paths leav |
| G16 | KEEP | When an 11 h run dies: the interrupted-round sidecar | A crash costs the draft, never the round — and never burns a cell that holds no spectra. |

### Problems — 13 kept of 13

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F90 | KEEP | One cell, counted twice: the tiling seam that duplicated spindly cells | Above 2 × the halo, a clipped cell's centroid lands in the neighbour's core, so one physical cell enters the table twice with two partial areas that s |
| F91 | KEEP | The pasted minus sign that vanished - and why the 0.9 um error was the dangerous one | The catastrophic paste error announces itself; the 0.9 µm one does not — so the parser was changed to refuse ambiguous input rather than pick an inter |
| F92 | KEEP | The curved-to-flat focus regression: what a 3-parameter plane cost, in micrometres | Swapping the thin-plate spline for a flat plane nearly doubled held-out focus error (0.92 → 1.54 µm) and missed by up to 3.7 µm at the field edges — p |
| F93 | KEEP | A band index is not a physical band: excluding one cell renumbered every focal band | A band index is not a band: a z₀ shift renumbered them, stranding 784 measured cells. |
| F94 | KEEP | A cosmetic try-block that could change the background subtraction of every spectrum | The flag deciding whether the mean blank is subtracted from every cell's spectrum sat below ~35 cosmetic widget calls in one `try`, so a bad combo ind |
| F95 | KEEP | One cell, three different 'the' spectra: an aggregation order nobody has chosen | Three shipped code paths turn one cell's sub-point spectra into three different per-cell vectors, and no saved artifact records which one produced a g |
| F96 | KEEP | One NaN pixel manufactured a significant band - and switched the FWER correction off | One non-finite value makes the observed difference NaN, so the null counter never increments (NaN ≥ x is False) and that wavenumber reports p = 1/(N+1 |
| F97 | KEEP | Reproducible by luck vs by construction: the unseeded PCA behind an exported cluster label | An unseeded randomized-SVD PCA fed a seeded k-means, so the exported per-cell cluster label was stable only by luck; seeding both sites made it reprod |
| F98 | KEEP | Two cache keys that lied: 512 bytes of a 33.8 MB matrix, and a recycled memory address | Both keys could stay byte-identical while the underlying data changed — so the app served a real figure computed from data that was not on screen, sil |
| F99 | KEEP | The label is the bottleneck: the fluorescence readout is partly sample tilt | The flat-field correction is real and validated — but what it removes is largely sample tilt, and the stain distribution it cleans up is still one pop |
| F100 | KEEP | Compositional closure: L2 normalization makes biomolecule scores move against each other | L2 puts the class scores under a sum constraint — shared bands make protein and lipid nearly one variable (r = +0.93), class-specific bands decouple t |
| F101 | KEEP | A pre-registered gate that fired: the chemical feature that did not ship | A biological control written down before the data came back backwards (rank-biserial −0.892 on 259 paired cells), so the finished feature was shelved  |
| F102 | KEEP | The benchmark that measured half the work: 'Open well' costs 36 s, not 12.6 s | The benchmark swapped a well with itself, so the rebuild never ran — a real well→well "Open well" costs 36.3 s, not the documented 12.6 s, and a perfe |

### Planning — 3 kept of 7

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F103 | KEEP | Built, specified, or paused: a status board for the whole platform | Everything not built is a written, reviewed specification with a defined build order — not an ambition. |
| F104 | MERGE→F103 | The program as a dependency graph: what is gated on what | One declared critical path — 0 → 1 → 3 → 4 → 5 — with the UI as a parallel branch and the deep-learning phase gated on batches, not on engineering tim |
| F105 | MERGE→F21 | Is a batch a measurement visit or a biological prep? | Measurement visits and biological preps are orthogonal grouping axes; conflating them would manufacture fake independent replicates, so `batch_id` is  |
| F106 | KEEP | The outer loop: every result names the next acquisition | A result is not an end state — it comes back as a budget, a redesigned measurement, or a refusal to certify. |
| F107 | MERGE→F106 | How much more data? The learning curve you are allowed to draw on one batch | A within-batch learning curve never sees between-batch variance, so at n_batches = 1 the asymptote is not identifiable and any extrapolated "cells nee |
| F108 | MERGE→F103 | Nothing is abandoned silently: the paused, deferred and shelved register | Six stopped items, six written reasons — five provably cannot produce a wrong number today, one is flagged openly, and one was stopped by its own pre- |
| G17 | KEEP | The scale envelope of a 24-well plate | Only one well is ever in RAM — and opening it costs a measured 36.3 s, not the planned 12.6 s. |

### Open Questions — 3 kept of 5

| ID | Status | Title | Takeaway |
|---|---|---|---|
| F109 | MERGE→F110 | The four open questions, each with the pre-registered rule that closes it | All four unknowns already have a decision rule fixed in advance — two are closed by theirs, one is waiting on an A/B that has not been run, and one ca |
| F110 | KEEP | What would falsify this platform - and the gate that already fired | Every platform claim has a pre-registered observation that would kill it — and one of those gates has already fired and shelved a fully built feature. |
| F111 | KEEP | Single-cell purity: the 1.3 um laser footprint against the cell boundary | The diffraction-limited spot is 1.30 µm across, so "one spectrum, one cell" is protected today by a geometric edge margin — never measured. |
| F112 | KEEP | Two pixel sizes that disagree by 2x, and nothing reconciles them | Two pixel sizes, 2.08× apart, feed different consumers — and no code path compares them. |
| F113 | MERGE→F103 | Shape clustering is paused because the circularity guardrail is not wired yet | The shape tab is view-only on purpose — the confound panel and the provenance assertion are not follow-ups to the grouping-variable wiring, they are p |