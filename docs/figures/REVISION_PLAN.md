# Revision plan

Produced by reconciling three independent critics (thesis committee member, software architect, design critic).


> 130 briefs (113 F + 17 G) become 81 figures: 34 merges absorb 37 duplicate tellings, 2 cuts, 7 demotions. The headline result told three times becomes one plot; the stain-artifact gate told four times becomes one; six overlapping architecture maps become two. Every removal is a duplicate or a false claim - F73's Qt-free invariant, F77's implied live zarr, F78's completeness overclaim, F79's test-count-as-coverage - never a thinning of content. The Problems section survives intact at thirteen and gains two absorbed methods figures (F29 into F90, F37 into F100), which strengthens it. Where critics conflicted I kept the telling carrying a measurement over the telling carrying a schematic. The decisive change is the core deck: ten of twenty figures now show real data - real counts, a real micrograph with real exported laser points, the raw instrument file, real spectra, the actual result with its controls, a real app screenshot. Nine of seventeen commissioned G figures are load-bearing on stage. Two section moves, not merges: F111 (purity) and F112 (2.08x pixel discrepancy) move from Open Questions into Problems as stated limitations on the headline.


## Merges

| Keep | Absorbs | Why |
|---|---|---|
| **G09** | F12, F66 | Headline rho/AUC told three times. G09 is the only version that is an actual plot with both controls on the same axes plus an honesty ledger; F66's caveat strip becomes that ledger, F12's experiment-card framing moves to G01. Must add a sensitivity row showing whether the number uses raw or flat-field-corrected FL, so F99's label instability finally reaches the headline. |
| **G02** | F08, F27 | F08 is a scope statement about one stain; G02 is the auditable version of the same statement. F27's four reject gates become G02's 'what fills an empty column', which fixes G02's missing so-what and stops F27 reading as a claimed capability. |
| **F67** | F17, F41 | Stain-artifact gate appeared four times. F67 is the only telling with a distinct claim (mask derived inside CV folds, frozen crop order). F17 is an experiment card for a screen never run; F41 is F47+F67 repeated in Methods. |
| **F46** | F47 | F47's 2x2 (significant x equivalent-within-margin) is literally F46's CI-against-margin object. Teach the verdict grammar once, then reuse it in F67 and F48. |
| **F04** | F31 | Same physical fact in two sections. F04 keeps it because it also carries the honest weak link (the prediction is indirect). Critic 1 is right both are assertions not measurements - G11 is now where it becomes checkable. |
| **F35** | F23 | Focal banding twice. F35 is the quantified version (bin-centre set-Z, +/-2.0 um guarantee, surface chosen by reproducing real bands) and the direct setup for F92. F23's flow becomes F35's left rail. |
| **F99** | F14 | Same measurement, opposite spin: Spearman 0.96 two-model agreement, and the gradient removed is largely sample tilt. One canvas, kept in the protected Problems section. |
| **F64** | F53, F81 | F53 and F64 have near-identical takeaways; F81's governed split is the same gate from the loading side. Keep the ML copy because that is where G09's missing generalization estimate lands. |
| **F22** | F76 | One planner drawn twice. F22 keeps the counted-drop rail that feeds G01's attrition numbers; F76's real contribution - preview, CSV and manifest are one plan object - becomes a footer claim. |
| **F39** | F87 | Same function, same claim. F39 owns the four gates and the audit row; F87's id-invalidation branch becomes a callout. |
| **F78** | F49, F88 | Provenance stamped three ways. Critic 2 is right that 'complete by construction' overclaims: the merged figure must draw the absent software-environment stamp and lockfile as an explicit hole. G15 survives separately as the real archived instance. |
| **F103** | F104, F108, F113 | Status board, dependency gating, paused register and the one paused subsystem are four views of one table. Rebuild as a matrix so it stops being bullets in a box. |
| **F110** | F109 | Both are pre-registered decision rules. F110 wins because one gate has actually fired (F101), making it evidence not intent; F109's four questions become its left column. |
| **F89** | F72 | F72's measured import edges are already printed on F89. Keep F89's layering claim only; the weighted import graph does not survive as its own slide. |
| **F71** | F73 | F73's headline invariant is false as stated - eleven analysis panels import PySide6 and no CI check enforces it. The true residue (one Task crosses the boundary) belongs on the data path. F71 must also gain both instrument boundaries and the per-band merge. |
| **F80** | F54, F79 | Three figures asking 'how do we know it is right'. F80 is the only one carrying evidence (plant a signal, delete the fix). A test count is not coverage: replace F79's number with a named blind-spot band - drivers, parsers, Qt panel logic. |
| **G08** | F77 | F77 implies zarr is live when session_zarr.py is Phase 1 with no production callers. G08 is the honest version and already carries the schema_version / migration-chain gap. |
| **F101** | F18 | One fired pre-registered gate, one figure. F18 is the same rank-biserial -0.892 result told as an experiment card. |
| **F05** | F11 | Both price the 11-hour raster against targeted acquisition. One cost figure, and it is the x-axis G05 depends on. |
| **F21** | F105 | F105's visit-vs-prep orthogonality is the rule F21's three clocks exist to enforce; alone it is an abstraction with no picture. |
| **F36** | F25 | F25 is F36 without the numbers. Keep the quantified one (1024 to 668 channels; 1,489 of 4.49 M points despiked). |
| **F58** | F57 | The literally drawn training row already states X, y and units; F57 is its caption. |
| **F06** | F56 | Shared trunk with swappable heads is the architecture of the fan-out F06 already draws. |
| **F59** | F63 | The inner selection loop is a rule for climbing the ladder, not a separate concept. |
| **F65** | F51 | Null calibration is the shuffled-label negative control measured; it belongs inside the two-controls figure. |
| **F15** | F55 | One dense grid, one accuracy-vs-N knee. F55 is the analysis half of F15's design. |
| **F24** | F28 | Four frames plus the fit joining two of them. F28's residual (a few micrometres, inside the hull) becomes the trust annotation on that arrow. |
| **F90** | F29 | Core/halo/centroid-in-core and the seam that double-counted spindly cells are the rule and its failure. Merging strengthens a protected Problems slide. |
| **F100** | F37 | Both report r = +0.93 shared-band and r = -0.25 class-specific on the same 2,044 cells. One figure, filed where the closure argument lives. |
| **F48** | F40 | 'Is it composition or preprocessing?' is exactly the question the co-primary raw/preprocessed arms exist to answer. |
| **G12** | F68 | F68 states the shipping contract; G12 renders it with abstentions visible. Carry F68's four required components as G12's ledger, clearly labelled a target-state mock. |
| **G03** | F32 | The definition of the per-cell FL scalar and the fact that nothing validates it must be one object; separated, F32 reads as settled method. |
| **F61** | F62 | Both are admission rules for the input side. One gate diagram: modalities must earn leave-one-batch-out, chemical priors are appended never restricting, the target's own stain is barred. |
| **F106** | F107 | 'Every result names the next acquisition' and 'what a one-batch learning curve may claim' are the same outer loop; F107 alone is a caveat with no action. |

## Cuts

| ID | Why |
|---|---|
| F69 | The Master Map (six package layers, six zoom regions) is a navigation device that exists only because the deck is 113 slides. At ~80 it is unnecessary, and critic 3 is right that it fails in 20 seconds. The fixed F71 is the one software overview that survives. |
| F70 | Two-Master Index is furniture - an addressing scheme for figures, not a claim about the science or the system. Nothing in it survives F69's removal. |

## Demotions (keep the material, don't spend a slide)

| ID | Becomes | Why |
|---|---|---|
| F19 | reference-slide | The S1-S18 x 3 lanes x 6 phases rail is the most complete process object in the deck and the only one showing operator/app/instrument lanes - but it cannot be read live. Hand it out; F20 carries the six-phase spine on stage. |
| F50 | reference-slide | Plot grammar for reading a finished stats result is orientation material. Keep it for questions; do not spend a slide teaching a legend. |
| F60 | appendix | Token-fusion architecture is unbuilt and deep. F59's ladder already establishes that a rung must be earned before it is climbed. |
| F83 | backup | CI matrix is engineering process with no scientific claim attached. 'The one thing CI cannot run' is one sentence on F84's reference slide. |
| F85 | backup | Cross-machine reproducibility is a narrow result; F78 and G15 carry the reproducibility argument and F97 carries the interesting failure. |
| F84 | reference-slide | The offscreen GUI golden harness is now the method behind G13's real screenshots rather than a claim in its own right. Critic 1's process-heaviness charge is real and this is the cheapest place to pay it down. |
| F89 (line-count ratchet panel only) | backup | Critic 3 is right that F89 carries two unrelated metrics. Keep the measured layering claim on the surviving figure; 7,279 to 796 lines is engineering trivia to a thesis committee. |

## Too complex to read in 20 seconds

### F19

**Problem:** ~27 simultaneous elements (S1-S18 x three actor lanes x six phase bands), and it is the deck's first structural figure - so the audience is lost early.

**Fix:** Split by role. On stage: F20's six labelled phase boxes with the two instrument air gaps drawn as the only two red seams. Off stage: the full S1-S18 lane rail as a printed reference-slide, cited by number when a question needs it.

### F71

**Problem:** Ten hops labelled with module names in one row - and per critic 2 it omits both instrument boundaries and the per-band merge, so the hardest-to-read figure is also incomplete.

**Fix:** Redraw as three swim-bands with a hop count each, not ten equal boxes: INSTRUMENT IN (FL imager tiff; WITec ASCII export) -> APP (segment, plan, ingest) -> NUMBER (significant wavenumber). Put the per-band merge on the seam it actually sits on. Module filenames drop to small type, readable only on the printed copy.

### F42

**Problem:** A full question-by-test routing matrix is a lookup table projected at 20 feet.

**Fix:** On stage show four rows only - the four questions this thesis actually asks (two-group difference, within-cell paired, continuous correlation, equivalence) - each with one named test. The complete routing matrix becomes a reference-slide.

### F89

**Problem:** Two unrelated metrics on one canvas: a function-length ratchet over 63 steps beside a package-layering audit.

**Fix:** Keep only the layering panel (20 package edges, 15 downward, 5 lazy function-scope inversions), absorbing F72's measured 63 import edges. Ratchet chart to backup. One figure, one claim.

### F82

**Problem:** Reads as a list of five guards; the interesting fact - each guard exists because a specific failure shipped - is invisible.

**Fix:** Rebuild as five paired rows: left = the incident with its Problems figure id (F90, F93, F96, F97, F98); right = the static guard that now fails CI on it. The figure becomes the bridge from Problems to Engineering instead of a bullet block.

### F103

**Problem:** After absorbing F104, F108 and F113 this is four registers stacked - the bullets-in-a-box failure at four times the size.

**Fix:** One matrix: rows = named subsystems, four columns only (state built/specified/paused, evidence link, what it is gated on, why it stopped). Colour encodes state, no prose in cells. Anything needing a sentence goes to a notes reference-slide.

### G01

**Problem:** New figure, but a nine-stage attrition rail plus a designed-vs-executed masthead plus a model-matrix ledger is three objects, and will inherit the failure it was commissioned to fix.

**Fix:** Stage version = the survivor rail only, five labelled drops ending at 2,044 cells / 5,239 point spectra, with the absent spectral-QC gate drawn as an open hole. The masthead reduces to one strap line; the model-matrix ledger moves to G09's honesty panel where the numbers it qualifies appear.
