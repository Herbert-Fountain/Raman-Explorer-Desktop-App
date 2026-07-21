# Research Notebook — Raman Cell Explorer

A dated lab-notebook log of significant changes to the Raman Cell Explorer
application: **what** changed, **why**, the **methodological decisions** behind it
(especially anything that affects the scientific data), and how it was
**verified**. Intended as a durable record to draw on when writing up methods.

**Conventions**
- One entry per working day or per major change. **Newest entries first.**
- Each entry records: motivation, what was implemented, key decisions (call out
  anything that touches the quantitative data), and verification.
- Code lives in `src/`; pure analysis logic is unit-tested in `src/test_*.py`.

---

## 2026-07-21 — Two expert reviews applied: four wrong claims corrected, and the result plots stop silently rescaling themselves

**Motivation.** The studentized permutation test, its methods write-up, its module docstring and the
new in-app explainer were put in front of two outside reviewers — a non-parametric statistician and a
UI/UX specialist — with the rendered panels. Both verdicts were the useful kind: *the statistic and
the permutation machinery are correct and I could not break them; the prose around them ships claims
that are wrong, and the plot stack has an interaction defect that is a correctness hazard rather than
a polish item.* This entry records applying both reviews, and the three places I judged the reviewers
wrong and did something else.

### A. Four written claims that were wrong, and are now right

**A1 — the in-app explainer shipped the exact sentence this repository had already refuted.** The
Westfall & Young citation read "*the max-statistic (maxT) procedure, defined on studentized
statistics so one high-variance channel cannot set the threshold for all the others*". The methods
document's own §11 correction box had already checked the primary source and recorded that this
overstates it: W&Y define maxT on **arbitrary** test statistics (minP is their scale-invariant
alternative), and maxT does not stop being a valid *weak* FWER procedure unstudentized. What p. 50
gives is the **balance** requirement — statistics that are not identically distributed do not
contribute equally to the adjustment. So the repository was internally contradictory, and the wrong
copy was the one the operator reads and would reproduce in a paper. The citation note now states the
balance requirement, and `test_the_maxT_citation_states_the_BALANCE_requirement_not_a_definition`
pins the two artifacts together.

**A2 — a simulated false-positive rate was labelled as a measurement on Herb's own cells.** The
explainer said the old test "*fired on 10.8% of runs at a setting of 5%* — **measured on this
dataset**". It was not: 0.108 comes from an H0-true simulation *at the real group sizes and the real
SD ratio*, in which the labels are random by construction. **A false-positive rate cannot be measured
on the real live/dead data at all**, because there is no ground truth there about which wavenumbers
really differ. The text now says "Simulated at this experiment's group sizes and spread ratio, with
no real difference present anywhere", quotes the 5.1% reference alongside the 4.4%, and adds a
short paragraph saying in as many words that the number is not a count of anything on the cells.

**A3 — "control floor" was not a floor, and its own supporting argument pointed the other way.** §6
of the methods document justified a "floor" of 0.051/0.053 with three mechanisms, two of which
(p-value discreteness; the max-null threshold being a sampled order statistic) are **conservative** —
they push a measurement *below* nominal and therefore could never have produced numbers *above* 0.05.
Only Monte-Carlo error can, and at R=2000 its SE is 0.0049, which puts 0.051 and 0.053 at 0.2 and 0.6
SE from 0.050: indistinguishable from exact, not a floor. The reviewer's own independent
re-measurement of the same code (200 vs 40 cells, 6 wavenumbers, 500 permutations, R=800) returned
0.0450 ± 0.0077, agreeing that there is no structural excess. The section is rewritten as a
**calibration reference**, the conservative mechanisms are re-signed and quantified (at N=5000 the
largest achievable level below 0.05 is 0.049990, a 0.02% shortfall), and a boxed correction records
that *a future measurement materially above 0.05 on this harness is a defect to investigate, not a
procedural cost to absorb*. The word "floor" is gone from §1, the §7a table header, and the
`permutation_test` docstring.

**A4 — "exactly level α in finite samples" was quoted further than it reaches.** True of `p_raw`,
under the **complete** null. It is *not* the guarantee behind the coloured dots, for two separate
reasons: (i) per-wavenumber control while real effects sit elsewhere is **strong** control, which for
maxT rests on **subset pivotality** (W&Y pp. 42–43) — an assumption about the problem, not a theorem;
and (ii) `_finalize` rejects on `abs(t) > np.quantile(null_max, 1-alpha)`, a linearly interpolated
empirical quantile with the observed maximum excluded, which is an **approximate** randomization
threshold. §4 now carries both qualifications, the `permutation_test` docstring gained a "WHAT IS
EXACT, AND WHAT IS NOT" paragraph, and the explainer says it in bench language. Neither caveat
weakens the case for studentizing — both applied identically to the old statistic.

While there, §7a's strong-FWER framing was corrected: it called ~92% "the operative regime" while the
simulation it introduces injects effects at **234 of 668 wavenumbers (35%)**. The ~92% was 616/668
*significant on real data* — an estimate of discoveries, not of true non-nulls, and a Class B number
besides. The two are no longer conflated.

### B. The plot stack: a wheel gesture was silently rescaling the wavenumber axis

**This is the one finding with a route to a wrong scientific reading.** Reproduced before touching
anything: three real wheel notches over the top panel left the scrollbar at **0** and instead rescaled
the shared x-axis from [0, 1] to **[−0.71, 1.79]** on **all five** panels (`setXLink` propagates it),
plus the y-axis of the panel under the pointer. On real spectra that crops the 370–3100 cm⁻¹ window to
a *plausible-looking* sub-range with nothing on screen saying so — an operator who scrolls toward the
raw arm, sees no movement, scrolls harder, then looks at the plots can conclude "nothing significant
above 2000 cm⁻¹" off an axis that merely stops there. pyqtgraph's only recovery is a hover-revealed
~10 px "A" button that nothing announces.

**The reviewer's proposed fix does not work here, and testing found that out.** They suggested
`setMouseEnabled(False)` plus making the ViewBox `ev.ignore()` so the wheel falls through to the
scroller. Measured: `setMouseEnabled(False)` is necessary but insufficient (pyqtgraph's
`ViewBox.wheelEvent` calls `ev.accept()` even with scaling disabled), and — the part that matters —
an ignored wheel event **does not propagate** up to the QScrollArea in this Qt/PySide build. Sending
a wheel to the inner stack widget leaves the scrollbar at 0 with the event unaccepted. So the wheel is
now **forwarded explicitly** rather than dropped and hoped for, and the override sits on the
PlotWidget (a pyqtgraph `GraphicsView`) rather than the ViewBox so it also covers the axes and the
plot margins. Drag-pan is disabled too, which the review did not mention but is the same hazard by the
other gesture. Losing interactive zoom on these five panels is the intended trade: they are a stacked
*figure*, and exploration belongs in the Explore tab.

**Panel-boundary scrolling**, for the second half of the same review point: a vertically clipped panel
renders a *plausible* shorter rotated label — "Δ" is the remnant of "Δ preprocessed = B − A", and
preprocessed-vs-raw is the distinction this stack exists to carry. Here the reviewer's literal
prescription (`setSingleStep(min_h)`) would not have snapped anything: Qt multiplies singleStep by
`wheelScrollLines` (3), and the stack's pitch is `min_h + 6` px of spacing, not `min_h`. The wheel
handler instead moves by exactly one **pitch** and quantises to a multiple of it (`snap_to_panel`),
with the bottom of the range a deliberate exception so the last panel's final pixels stay reachable.
Rendered check: one notch → the top panel is flush with the viewport top; the residual partial panel
is now always at the *bottom* edge, where it shows only ticks and no label text at all — the
ambiguous case (a panel cut at the top, whose centred label starts reading "Δ") is eliminated.

### C. Colour: the direction encoding was hue-only, and the reviewer's replacement only half-fixed it

Verified their measurement independently with a Viénot–Brettel–Mollon (1999) simulation and reproduced
every figure: under **deuteranopia** (~6% of men) tab10 green (44,160,44) and red (214,39,40) collapse
to (138,138,50) and (127,127,19) — an sRGB distance of **34.7**, two indistinguishable khaki dots on
the one channel that says which way a band moved. Blue survives, so *significant vs not* was safe;
*increase vs decrease* was not.

**Where I did not follow the recommendation.** They proposed canonical Okabe-Ito bluish green
(0,158,115), and separately flagged that the old green measures **2.87:1** against the panel
background — below the 3:1 WCAG floor for graphical objects. Measured: (0,158,115) is **2.89:1**. It
fixes the hue half and leaves the contrast half exactly where it was. `COLOR_UP` is therefore a
**darkened** bluish green, **(0,140,100)**, which measures **3.59:1** and still separates from
vermillion by 107.5 (deuteranope) / 96.1 (protanope) — 3.1× the old pair, against their 3.4×. Ten
units of dichromat separation bought a contrast failure fixed. `COLOR_DOWN` = Okabe-Ito vermillion
(213,94,0) at 3.27:1 and `COLOR_NS` = Okabe-Ito blue (0,114,178) at 4.38:1 are as recommended.

A side effect worth recording: the darkened value also keeps `COLOR_UP` **distinct from**
`COLOR_EQUIV`, so `test_equiv_legend_and_colors_distinct_from_difference_palette` — which pins "no
colour carries two meanings in this app" — passes unchanged. The reviewer's exact constant would have
made the two identical and forced that contract to be weakened.

The legend also gained **▲ / ▼ / ●** glyphs, so the thing that *teaches* the encoding no longer rests
on hue alone and survives a greyscale print. On the plots themselves direction was already redundantly
encoded (up dots above the dashed zero line, down below; non-significant at size 4 / 80 alpha against
6 / full), which is why the legend was the part that failed hardest.

**Known and deliberately not changed:** `COLOR_EQUIV` (0,158,115) is itself 2.89:1 and fails the same
floor. Darkening it to (0,140,100) would make it identical to `COLOR_UP` and break the distinctness
contract above; it is on a different plot with different semantics and was not part of this review.
Flagged here rather than fixed silently. Likewise the Explore tab's Group A/B red-green outlines and
the Two-Band Scatter dot colours (`help_panel.py`) are hue-only in the same way — a separate surface,
a separate pass.

### D. Axis labels

Two smaller review points, both applied. The five X-linked panels share **one** wavenumber axis, so
five copies of "Raman Shift (cm⁻¹)" were five captions for one axis; measured, the caption costs
20.8 px of the ~41 px bottom-axis chrome per panel, in the stack that needed a scroll area for want of
height. The caption is now printed once, on the bottom panel, with tick **numbers** kept on every
panel (those are read across panels; the caption is read once). The Ask tab needed more than the
reviewer's "mirror the block": it *hides* panels per template — Correlate drops both `t` panels,
Equivalence those plus the raw arm — so a caption pinned at construction would vanish with its panel
and leave the stack with no x-axis label at all. `label_bottom_axis_of_stack` targets the bottom
**visible** panel and `_on_template` re-runs it after every visibility change. (Gotcha found by the
test: an *unparented* widget reports `isHidden() == True`, so the helper has to be called after the
plots are in a layout; it falls back to the last plot rather than captioning none.)

And the `t` axes now say what a `t` is: **"t preprocessed = Δ / SE"**, not "t preprocessed". The panel
directly above carries both its units and its sign convention (`Δ preprocessed = B − A`); an unlabelled
"t" next to it reads as a comparable quantity when one is in counts and the other is unitless.

### Methodological decisions

- **No number changed.** Everything in A is prose; everything in B–D is display. `delta`, `t_stat`,
  `p_raw`, `fwer_sig`, `fdr_sig` and the saved session payload are untouched, and the determinism
  characterizations in both panel test files still pin the Run→Save path byte-for-byte against a
  direct `group_stats.permutation_test` call.
- **The corrections are all in the conservative direction.** Each one narrows a claim (simulated not
  measured; reference not floor; exact for `p_raw` under the complete null, approximate for the FWER
  decision; 35% not 92%). None of them changes what the pipeline computes or weakens the case for
  studentizing — A3 and A4 apply identically to the old mean-difference statistic.

### Verification

- **Each production change mutation-verified SEPARATELY** — one revert at a time, exact RED recorded:
  - maxT citation → `AssertionError: maxT is defined on arbitrary statistics — this is the claim the
    docs already refuted`
  - "measured on this dataset" restored → `AssertionError: the false-positive rate is SIMULATED; it is
    not a measurement on the real cells`
  - threshold-scope paragraph removed → `AssertionError: the strong-control caveat must say it is an
    assumption, not a theorem`
  - tab10 colours restored → `AssertionError: significant increase vs decrease collapse under
    deuteranope (tab10 scored 34.7)` / `assert np.float64(35.33395437639281) > 90.0`
  - canonical (0,158,115) restored → `AssertionError: significant increase swatch (0, 158, 115) is
    2.89:1 against the panel` / `assert 2.8884383516627197 >= 3.0`
  - legend glyphs → `AssertionError: the legend must carry directional glyphs, not just dots`
  - wheel override not installed → `AssertionError: a wheel notch over a plot must SCROLL the stack,
    not be swallowed by the plot` / `assert 0 > 0`
  - `setMouseEnabled(True)` → `AssertionError: mouse pan/zoom must be off on a stacked figure panel` /
    `assert [True, True] == [False, False]`
  - `snap_to_panel` made a no-op → `assert (1479 % 438) == 0`
  - caption on every panel → `AssertionError: only the bottom panel captions the shared x-axis; got
    ['Raman Shift (cm⁻¹)', ... x5]`
  - `t` label shortened → `assert 't preprocessed = Δ / SE' in [... 't preprocessed' ...]`
  - Ask caption not re-placed → `AssertionError: correlate: the caption must sit on the bottom VISIBLE
    panel, not a hidden one`
- **The control was run before believing the before/after.** The x-ranges of the linked panels shift
  by ~0.007 during layout settling *with no wheel event at all* — so the axis assertion is on the
  span RATIO (<1% change) rather than on equality, which the wheel bug moved by 2.4×.
- **Colour numbers re-derived, not taken on trust.** The Viénot simulation is implemented in
  `test_diff_display.py` and reproduces the reviewer's 34.7 / 140.0 / 165.5 / 117.5 and 2.87:1 exactly;
  that is what exposed the 2.89:1 gap in their proposed replacement.
- **Rendered natively and looked at** (`python -m raman.app.gui_capture`, real session bundle, native
  platform): the legend reads "▲ significant increase ▼ significant decrease ● not significant" in
  teal / vermillion / blue; "t preprocessed = Δ / SE" renders unclipped; the top panels carry tick
  numbers with no x-axis caption and the bottom panel carries it. A second native render drove real
  `QWheelEvent`s through the built panel: scroll 0 → 239 → 669 (max) with the x-range held at
  [−114, 3220] throughout, and each stop flush with a panel top.
- `python -m pytest src/raman/analysis src/test_codebase_metrics.py src/test_no_bare_prints.py -q`
  → **732 passed** (11 min). One earlier run of the same selection reported
  `test_ask_compare_off_thread_completes_and_matches` failed; it was executing concurrently with a
  second full pytest session on the same machine, and that test waits on a wall-clock 8 s budget for
  a real worker thread. Re-run alone it passes 3/3, and 13/13 on the pre-change tree — a contention
  flake, not a regression. Recorded rather than quietly re-run.

**Not done, deliberately.** The committed GUI goldens were **not** re-blessed. They were last written
at commit `40a7883` and already predate the Shape Clusters, Field Reconstruction and Band Assignments
tabs — all four tree goldens differ before any change of mine — so blessing them inside this commit
would silently absorb unrelated drift under a stats/UI review. They need their own bless run against
a current main.

---

## 2026-07-21 — The spectral crop now REFUSES an unordered wavenumber axis (an invariant, not an assumption)

**Motivation.** Building figure F03 earlier today surfaced a gap between what the project *states*
and what the code *guarantees*. Three places now assert publicly that the spectral axis is reduced
by exactly one contiguous crop and nothing else — this notebook (entry 2026-07-18, wavenumber
coverage), the figure briefs, and figure F03 itself, which prints *"one contiguous crop · no
decimation, binning or resampling"* on a slide. That claim was true of the data but not enforced by
the code.

`RamanPreprocessor.fit()` selects the crop with a **value-range boolean mask**, not a slice:

```
mask = (wn >= lo) & (wn <= hi)
self.kept_indices_ = np.where(mask)[0]
```

and never checked that `wn` is ordered. On a scrambled axis that same expression returns a
scattered subset. Demonstrated before the fix:

```
RamanPreprocessor(crop_range=(370, 3100)).fit(X, wn=[100, 500, 4000, 600, 3000, 200])
-> kept_indices_ == [1, 3, 4]        # index 2 dropped from the MIDDLE of the kept span
```

That is exactly the "decimation" the pipeline promises never happens, arrived at silently. No real
WITec acquisition produces such an axis, so nothing was ever wrong in practice — but the property
was an assumption about the input rather than something the code would refuse to violate.

**What was implemented.** A single guard in `fit()`, placed after the shape checks and before any
state is assigned, so a rejected fit leaves the object untouched. It rejects any axis that is not
monotonically non-decreasing, naming the first offending index and both values:

```
wavenumbers must be monotonically non-decreasing: index 3 (600) is below index 2 (4000).
The spectral crop is a value-range mask, so an unordered axis would silently keep a scattered,
non-contiguous set of channels instead of one window.
```

**Methodological decisions.**

*Why monotonicity rather than a contiguity assertion on `kept_indices_`.* Both were on the table.
Monotonicity is the stronger and more diagnostic of the two, and it is **provably sufficient** for
the published claim: for non-decreasing `wn`, `{i : wn[i] >= lo}` is a suffix and
`{i : wn[i] <= hi}` is a prefix, so their intersection is necessarily an interval — contiguity
follows, it does not need its own runtime check. It also catches two failures a contiguity check
would *miss*: a **descending** axis (which crops perfectly contiguously while breaking every
downstream step that assumes ascending — Savitzky–Golay, baseline fitting, the plotted x-axis), and
a **NaN**, which compares False against both bounds and punches a hole in the kept run. Because the
contiguity property is derived rather than assumed, adding a second redundant assertion would have
been code without a failing test behind it, so it was not added; the proof is recorded in the
comment at the guard instead.

*Non-decreasing, not strictly increasing.* Duplicated wavenumbers are still monotone and still crop
to an interval, so rejecting them would over-constrain without serving the claim. Verified against
the shipped WITec fixture: the real axis is strictly increasing anyway, 1024 points from −330.539 to
3806.308 cm⁻¹ with non-uniform steps of 3.146–5.209 cm⁻¹ (non-uniform because the CCD is linear in
wavelength, not wavenumber).

*Error type.* Plain `ValueError`, matching the three sibling input checks already in `fit()`. This
is preprocessor input validation, not a dataset-alignment invariant, so it does not belong to the
`DataModelError` family enforced at the `analysis_ingest` choke-point — and `DataModelError`
subclasses `ValueError` in any case, so callers catching the broader type are unaffected. Keeping
it local also avoids a new `imaging → session` import.

**Verification.** Test-first, and the guard was mutation-checked rather than assumed: the four new
tests in `src/raman/imaging/test_preprocess.py` were written before the fix and **watched fail**
against the unguarded code with `DID NOT RAISE ValueError` — a scrambled axis, a descending axis, a
NaN-bearing axis, and the requirement that the message names the offending index. A fifth test is
the **control**, run before the fix and passing then as now: valid axes must still be accepted and
must still crop contiguously — an ordinary uniform axis, a 400-point axis with realistic
non-uniform 3.1–5.3 cm⁻¹ steps, and a non-decreasing axis containing a duplicate. Without that
control a guard that simply rejected everything would have looked equally "green".

End-to-end, the real WITec fixture pushed through the shipped `configs/config.yaml` preprocessor
still yields `(37, 1024) → (37, 668)`, `kept_indices_` contiguous, axis 373.967–3096.804 cm⁻¹, all
outputs finite — the same 668 channels and the same window figure F03 prints, so the guard changes
no scientific output. Fast suite green.

---

## 2026-07-21 — Figure F03 rendered from real data, and the deck's visual system becomes code

**Motivation.** The figure catalog committed on 2026-07-21 (`docs/figures/`, 130 briefs) is
art direction, not artwork: nothing in it had been drawn. F03 — *"What one single-cell Raman
spectrum actually is"* — is the natural first build, because it is the figure that settles, on one
axis, the question that keeps arriving about the per-wavenumber statistics: *does the test
subsample the spectrum?* It also has to replace the outside reader's mental image of a Raman
spectrum ("an anonymous feature vector the model happens to eat") with a chemical inventory. Both
of those are claims about **this** repo's numbers, so the figure is only worth anything if every
number on it is re-derived from the repo rather than typed from memory.

**What was implemented.** Two new modules under `tools/figures/`.

`visual_system.py` encodes `docs/figures/VISUAL_SYSTEM.md` — the palette (with its reserved
semantic hues), the four-step type scale, the canvas grid, and the export spec — as importable
constants. The document calls itself binding across 113 figures; a prose document cannot bind
anything, so this makes the reserved-colour rule (§2.6) greppable and gives every later figure one
place to inherit from. It also owns `rect_from_top()`, which converts a brief's
inches-from-the-top-left into matplotlib's fractions-from-the-bottom, so a renderer can transcribe
its brief's coordinates verbatim instead of doing the flip inline — which is where transcription
errors hide.

`f03_spectrum_anatomy.py` renders F03 itself: three strata sharing one x-scale — the session mean
± std spectrum, a four-lane rug of the 40 curated band assignments, and a number-line carrying the
whole 1024-channel detector span with the single crop drawn as a filled segment and bracketed up
to the plot above. It exports SVG + PDF + PNG in light and dark variants.

**Methodological decisions — the ones that touch the data.**

*The spectrum is real, and it is the app's own number.* The curve is the preprocessed (L2) arm of
`Save_Session_21_Date_7_7_26.zip`, extracted headlessly by driving the application's actual ingest
path — `build_recipe.recipe_from_explore_state` → `analysis_ingest.build_art_from_merged` →
`round_filter.apply_round_view` → the Results float64 widen → `band_assignments_panel._spectrum()`,
whose preprocessed arm is literally `X.mean(0)`, `X.std(0)` over the `(n_cells, n_wavenumbers)`
matrix. Every input that could change the result was traced rather than assumed:
`subtract_background=false` restored from the manifest through `DisplayState` exactly as
`targeting_session._restore_display_settings` does; `excluded_ids` rebuilt from
`mosaic_cells.csv` with `session_io._row_to_cell`'s truthy set; `committed=False` because the zip
carries no `acquisition_sessions.json`; `round_view=None` because that key is not persisted, making
`apply_round_view` an asserted identity. The 395 MB brightfield and 1.19 GB fluorescence TIFFs were
never extracted — neither enters the spectrum build.

*n = 2035, and it is deliberately not the number in the saved file.* The mean is over **2035**
cells: 2051 measured ids, minus 6 with no matching segmentation label, minus 1 user-excluded
measured cell, minus 9 lost to the point-level cosmic-ray exclusion; a further 49 cells had their
mean re-formed from surviving points. The Results snapshot stored *inside* this session says 2044,
because the session predates the point-level spike policy (`wh-point-exclusion-v1`, commits
`e72c952` / `0216e84`, earlier today). **The figure prints HEAD's number, not the file's.** That is
the right choice — the slide describes the pipeline as it now stands — but it means anyone
comparing the slide against an old cached art will see 2044 and should not conclude the figure is
wrong.

*Measured window.* The realised axis is **373.967–3096.804 cm⁻¹**, 668 of 1024 channels; the
figure's "374–3097" is that, rounded. This is **not** the same axis as the area-scan map
`huh7_singlecell_5_26_26` (373.231–3097.402, also 668 channels) — two different acquisitions with
different detector axes that happen to keep the same count. The briefs previously invited that
conflation and now say so explicitly.

*Correction to the 2026-07-19 entry.* That entry describes the band asset as having "11
multi-contributor overlap rows". Re-running the asset's own classifier
(`band_assignments.biomolecule_classes`) gives **9** rows naming two *distinct* biomolecule classes
(850, 940, 1080, 1127, 1240, 1265, 1340, 1450, 2935 cm⁻¹) and **10** rows using multi-contributor
phrasing — the tenth, 785 cm⁻¹ *"nucleic acid (cytosine, thymine, uracil); also DNA/RNA backbone"*,
names a second contributor inside one class. No counting rule yields 11. The figure prints 9.

*Two deliberate deviations from the app's own display, both documented on the canvas' terms.*
(i) Biomolecule class is drawn with the deck's neutral value ladder, not the app's Okabe-Ito hues
(`band_assignments.py:41-48`), because those hues collide with the deck's reserved FL1 blue, FL2
magenta and SIG purple; this is permitted only because class is carried redundantly by lane
position and a spelled-out lane name. (ii) Confidence tier is re-encoded as block *height* (core
fills the lane, extended half of it) rather than the app's fill opacity (0.30 / 0.15), because two
alphas of the same pale grey are indistinguishable at projection distance.

*Content cut under §7.* The brief asked for a preprocessing-order annotation
(`crop → despike → baseline → denoise → normalize`). At 13 pt the bottom block wants nine lines and
only four fit, and the system forbids shrinking type to make text fit (§4). The order line is the
one item the takeaway does not depend on — crop-first changes which statistic the despiker
computes, not how many channels survive — so it moved to the speaker notes. The takeaway sentence
was likewise tightened from 168 to 138 characters so it fits two lines at the mandated 20 pt;
every element of the claim survives.

*A guard, not a comment.* `_verify_anchors()` re-checks all six printed band callouts and the
"no curated assignment 1745–2850 cm⁻¹" gap claim against the asset at render time and **aborts**
on mismatch. The asset is content-fingerprinted precisely so silent edits are catchable; this is
the figure-side half of that guard, and without it editing `band_assignments.json` would quietly
turn a slide into a false chemistry claim.

*Typography, honestly reported.* Inter is not installed on this machine, so the system's declared
fallback chain resolves to Arial. Arial has no U+207B SUPERSCRIPT MINUS and no subscript digits,
which the units rule (§4) mandates — matplotlib only performs per-glyph fallback when `font.family`
is handed the whole chain rather than the `"sans-serif"` indirection, so `cm⁻¹` and `CH₂` render
via DejaVu Sans. Installing Inter would upgrade every figure with no code change.

**Citation drift — a repo-wide fix.** The F03 brief sourced the measured window to
`RESEARCH_NOTEBOOK.md:1433, 1455`. Those lines are now an unrelated tiled-segmentation entry. The
pointers were *correct when written* (at `cde1fbc` the facts really were at :1764/:1786) and
drifted ~693 lines in two weeks — because this notebook is **newest-first**, so every entry
prepended pushes every earlier target down. Line-number citations into it are structurally doomed.
Fixed the pointers in `01_Motivation.md` and `04_Methods.md` to cite dated entry headings instead,
and recorded the rule in `docs/figures/00_START_HERE.md`. (Source-file line numbers are fine —
source is edited in place.) Also corrected three plain errors: `preprocess.py:95` → `:129` for the
default crop, `preprocess.py:86` → `:118-120` for the order string with execution at `:252-311`,
and a "corroborated at :6179" that pointed at a manual-cell-draw entry — replaced with the shipped
WITec fixture `data/targeting/fixtures/band_09_result.csv` (1024 rows, −330.539…3806.308 cm⁻¹),
which is instrument evidence rather than prose.

**Verification.** A deterministic script re-derived every claim the brief makes about the asset
straight from `band_assignments.json` via the app's own loader (fingerprint-verified on load):
40 rows; class counts 20/10/7/3; tiers 18 core / 22 extended; centres 480–3010 and block edges
470–3020; the 9 multi-class rows; all six anchor bands' `[lo, hi]`, class, tier and `n_sources`;
the 1745→2850 gap; `schema_version 1`; the full SHA-256; and `crop_range` at
`configs/config.yaml:60`. Twenty of twenty-one passed — the single failure was a value *this
session invented* for band 2935's range (`[2920, 2960]`); the asset says `[2920, 2945]` and the
brief had never claimed otherwise.

The extraction was then cross-checked against artifacts the real application itself wrote into the
session: the cropped wavenumber axis is bit-identical (max abs diff 0.0, n=668) to the array stored
in the manifest's `ask_results` block, and for the 1986 cells untouched by today's spike policy the
rebuilt `band_a`, `band_b` and `area` are exactly equal (`np.array_equal` True) to `results.npz`.
The 2044−2035 difference is exactly the 9 spike-lost ids.

Two multi-agent adversarial workflows ran over the work: one re-verifying every code-path and
document claim in the brief (18 agents, each VERIFIED claim then handed to a refuter), which is
what surfaced the citation drift above; and one four-lens review of the rendered figure, its
renderer, the design-system compliance and the data provenance. The fast suite is green.

**What the adversarial review changed — four defects that were printed on the canvas.** The
four-lens review (43 agents, each finding handed to a refuter) raised 39 findings; most were
correctly dismissed as either licensed by the brief or over-strict readings of the design system.
Four survived refutation and were real, and two of those were **self-refuting on the slide**:

1. *The lane counts contradicted the lane contents.* The labels were computed from
   `primary_class` — 20 / 10 / 7 / 3, summing neatly to 40 — while the rug draws one block per
   class a band names, i.e. **49 blocks**. So "Lipid (10)" labelled a lane holding 14 marks, and
   worse, it excluded 1450 and 2935 cm⁻¹ — the two bands the caption directly beneath names as
   *protein AND lipid*. A figure whose thesis is "overlap is never collapsed" was collapsing it in
   the only four numbers a viewer can check by counting. Now counted as drawn (22 / 14 / 9 / 4)
   with the caption reconciling the arithmetic: "9 of 40 bands name two classes, so they appear in
   two lanes (49 blocks, 40 bands)".
2. *The gap annotation denied the existence of a band the same slide labels.* It read "no curated
   assignment 1745–2850 cm⁻¹" — but 1745 (lipid ester C=O) and 2850 (lipid CH₂) are both curated
   bands, and 2850 is one of the six callouts. Those were the two flanking band **centres**, not
   the empty span. The annotation is now DERIVED by merging all 40 `[lo, hi]` ranges and taking
   the largest hole: **1750–2840 cm⁻¹**.
3. *The mark that demonstrates overlap was invisible.* The cross-lane tie was drawn in `RULE`
   (#C7CDD6 on the panel = 1.49:1). It is a data mark, not neutral structure, and is now `INK-2`.
4. *The panel backing pushed the spectrum below the contrast floor.* `RAMAN-532` #17A81A on
   `PANEL` #F5F7FA is 2.94:1, under §8's 3:1 minimum for graphical strokes — the optional backing
   was costing contrast on the figure's single most important mark. Dropped; on `PAPER` it is
   3.16:1. Dropping it also cleared the §5 breach where the backing and arm chip sat inside the
   TITLE band and the rotated y-axis title overlapped the title text.

Also corrected: the arm chip now reads "Population mean of 2,035 single-cell spectra … shading =
±1 SD across cells" rather than a bare "mean ± std", because averaging 2,035 rows suppresses noise
by √N ≈ 45 and the title's phrase *one single-cell Raman spectrum* must not be read as a claim that
one cell looks that clean; the second caveat now says "Rug-block width", since "shaded" read
naturally as the green envelope, which is the opposite kind of quantity (empirical spread, not
epistemic); and the lane names carry their noun ("Lipid (14 bands)") per the §4 units rule.

**A layout guard, because the eye is not a check.** Shortening a caveat to buy back a line *looked*
like it worked and did not — the block still ran 0.07 in into the takeaway strip. The renderer now
measures the footnote block and the takeaway and **raises** if either overruns, so this class of
defect cannot ship silently. It was mutation-tested: adding a fifth footnote line makes it fire.

**Deviations knowingly retained**, so they are decisions rather than oversights: the footnote block
still crosses the reserved bottom-right locator-inset rectangle (§5 says that space stays empty —
but F03 is a Motivation figure with no inset, and the constraint set is genuinely over-determined
at 13 pt); the four rug neutrals sit under the 25 L* separation rule, which §3 permits because lane
position and a spelled-out lane name carry class redundantly; and the callouts stay at ANNOTATION
size and the provenance hash/DOIs stay on the canvas because the brief specifies both explicitly.

**One open scientific question for the talk, not a figure defect.** The ±1 SD band mixes
cell-to-cell biology with per-cell measurement noise, and that noise is not uniform: of the kept
cells, 731 rest on a single point spectrum, 65 on two, 744 on three, 292 on four and 212 on five
(only 6 focal-Z bands were collected). The band is therefore wider than true biological spread, by
a varying amount. Worth deciding before the talk whether to weight rows by point count, restrict to
multi-point cells, or simply say so.

**Known limitation worth recording.** `preprocess.py`'s crop is a *value-range boolean mask*
(`mask = (wn >= lo) & (wn <= hi)`), not a contiguous slice, and `fit()` never checks that the
wavenumber axis is monotonic. On real WITec data the axis is monotonic and the crop is genuinely
contiguous, so the figure's "one contiguous crop" is true of this data — but it is a property of
the input, not a guarantee of the code. A non-monotonic axis would silently yield a scattered
column subset. Not acted on here; flagged for the preprocessing work.
## 2026-07-21 — The stacked result plots are scrollable, with a minimum height per panel (UI only)

**No scientific content.** Nothing about the statistics, the plotted data, or any axis label text
changed — this entry is here only so the layout decision is on the record. No number moves.

**Motivation — the axis labels were being silently truncated.** Studentizing the permutation test
added a `t` panel to each of the two arms, taking the Ask and Group Stats result stacks from three
plots to five. All five shared the panel's height, so every plot got shorter, and pyqtgraph centres a
rotated left-axis label on its axis and lets the view clip whatever overflows (`AxisItem.resizeEvent`)
— with no ellipsis and no warning. On the real app window `Group mean ± std` rendered as
`Group mean ± s` and `Δ preprocessed = B − A` rendered as `Δ preprocessed = B`. The second one is the
dangerous case: the truncated part is the **sign convention**, so a reader could not tell which
direction a positive Δ means. Shortening the labels was rejected for the same reason (and `± std`
says what the shaded band is), so the layout had to give instead.

**What was implemented.** The five X-linked plots now live in a `QScrollArea`
(`widget_resizable`, horizontal scrollbar off, vertical as needed) with a **minimum** height per
plot — not a fixed one, so a tall window still expands them rather than leaving dead space. When the
stack is taller than the panel the operator scrolls instead of every panel shrinking. One helper
(`group_stats_panel.scrollable_plot_stack` / `plot_stack_min_height`) builds both stacks, so the Ask
tab and the Group Stats tab cannot drift apart.

**How the minimum height was chosen.** It is *computed at build time*, not hardcoded: the longest
rotated left-axis label in the stack is measured (`AxisItem.label.boundingRect().width()`, the exact
quantity pyqtgraph clips against) and the bottom axis + frame allowance is added. Measured live in
the running app, the longest label (`Δ preprocessed = B − A`) is **169.8 px** and the chrome is
**44.4 px**, giving a minimum of **233 px** per panel and a left-axis span of 188.6 px — about 19 px
of headroom on the longest label. Computing it rather than fixing it matters because the font
metrics are environment-dependent: the same labels measure 252 px under 1.5× font scaling and 405 px
offscreen, so any constant chosen on one machine would clip on another. One uniform height is used
for all five panels rather than a per-panel one: they are X-linked and read as a single stacked
figure, so unequal panel heights would distort the visual comparison between them.

**Verification.** Unit tests pin the structure (the stack is inside a scroll area, `widgetResizable`
is set, the scrollbar policies, one uniform non-zero minimum height that covers the longest label, a
short window scrolls instead of squashing, a tall window expands past the minimum), each
mutation-verified by reverting one change at a time. Clipping itself is invisible to the unit suite,
so it was verified by **rendering the real app** with `raman.app.gui_capture` on
`Save_Session_21_Date_7_7_26.zip` and looking at the PNGs before and after: before, `Group mean ± s`
and `Δ preprocessed = B`; after, all five labels render in full in both tabs (the last two confirmed
by grabbing the stack scrolled to the bottom). A live in-app probe also confirmed
`label_width ≤ axis_span` for all five plots in both tabs.

**Known limits, deliberately left alone.** (1) A pyqtgraph plot consumes the mouse wheel for zoom, so
the scrollbar is the scroll affordance over the plots — the same trade-off the Clustering tab already
makes. (2) The Ask tab relabels its Δ axes with the user's group names on Run, and the nucleus-vs-
cytoplasm template uses a longer label still; those can exceed the construction-time minimum. That is
pre-existing behaviour and is not made worse here (those templates hide the two `t` panels, so their
plots were already taller than this minimum).

---

## 2026-07-21 — The unequal-group-sizes argument now lives in the repo, with sources

**Motivation.** Earlier today the two-group permutation test was switched to a studentized (Welch)
statistic because our live/dead comparison is heavily imbalanced *and* heteroscedastic (entry below).
The change is recorded, but the *reasoning* was scattered across a notebook entry, a module docstring
and an adversarial review that lives outside the repository — and the reasoning is the part that has
to survive into a methods section and be defended by someone who is not a statistician. Worse, the
most load-bearing sentence in it is easy to get subtly wrong: the problem is **not** unequal group
sizes, and it is **not** unequal variance; it is the two together, and each of them *alone* is
survivable. A reader who mis-remembers that condition reaches for the wrong fix (subsampling 1,900
live cells down to 136, or variance-stabilising the spectra) and pays for it in data.

**Where this belongs, and why both places.** A notebook entry and a `docs/` reference do different
jobs and neither substitutes for the other. The notebook is *dated and narrative* — it says what
changed on a given day and is read in chronological order; a permanent methodological argument buried
under a date is unfindable in six months and will be silently contradicted by a later entry. A
`docs/` methods reference is *durable and citable* — it has one authoritative version, it can be
linked from code and from a manuscript, and it is edited in place when the method changes rather than
appended to. So: the argument itself goes in `docs/`, and the notebook carries a short dated pointer
to it. New file — this is the first entry in a new `docs/methods/` directory intended for exactly
this kind of standing methodological reference (spectral preprocessing and fluorescence quantification
should follow it there).

**What was written.**
[`docs/methods/unequal-group-sizes-and-studentized-permutation.md`](docs/methods/unequal-group-sizes-and-studentized-permutation.md)
— a self-contained explanation aimed at the bench, covering: why unequal sizes are a problem at all
(the permutation null hands every shuffled group the *pooled* variance, so the yardstick is the wrong
length — and this is an **asymptotic** failure, so more cells at the same ratio make the wrong answer
*more* certain, not less); why unequal sizes alone and unequal variance alone are both survivable and
only the two together are fatal, derived in three lines so the reader can see the two conditions enter
as a **product**; the studentized formula with every term named in words; why the permutation null
must recompute both variances on every relabelling; what the control floor is; and the measured
before/after numbers. The module docstrings in `src/raman/analysis/group_stats.py` were extended to
carry the same argument in compressed form and to link the reference, so a reader of the *code* learns
it too.

**Methodological decision — the algebra was re-derived rather than cited.** The write-up derives the
condition from scratch (true sampling variance `σ_A²/n_A + σ_B²/n_B` vs the permutation null's
`σ̄²/(N p(1−p))`; their difference factors as `(σ_A² − σ_B²)(1/(1−p) − 1/p)`, hence zero iff the
variances match **or** `p = 1/2`) rather than asserting it on the authority of the citation. Two
reasons. First, it is the only form of the argument a non-statistician can check. Second, it is a real
verification: instantiated at our numbers (n = 1908 vs 136, SD ratio 1.2278) the derivation returns a
permutation-null SD **0.8375×** the true SD and a true level of **0.1007** at a nominal 0.05 — matching
to four figures the `0.837` / `0.1007` that were already recorded, independently, in the calibration
test's docstring. The theory, the closed form and the simulation all land on the same number.

**Methodological decision — the numbers are split into two provenance classes, explicitly.** This is
the part that changes what may be claimed. The **calibration** figures (FWER 0.108 → 0.044 raw, 0.061
→ 0.049 preprocessed, against control floors of 0.051 / 0.053; the H0-true simulations; the strong-FWER
0.0000 vs 0.0467) are **design properties**: they come from resampling in which the labels are
assigned at random by construction, so the only real inputs are the group *sizes* and the variance
structure. Which cell is Dead is irrelevant to them by definition. The **real-data counts** (0 → 616
of 668 significant; thresholds 30.67 counts vs |t| 2.72; the per-permutation maximum spreading from
~92 of 668 wavenumbers to ~473–490) are **not** in that class: they depend on which cells are Dead,
and the session bundle **does not persist the named Dead/Live map** — only the fluorescence gate. That
split was *reconstructed* by re-applying the stored gate. The reference states which numbers are which
and says plainly that the counts are indicative and must be re-measured from one pinned split before
publication.

**A discrepancy found while doing this, and left visible rather than smoothed over.** Two runs in our
own record report the large group at **1908** cells (the calibration simulation, pinned in
`test_group_stats.py` and in today's earlier entry) and at **1914** (the reconstructed split behind the
significance counts), both against the same 136. Six cells — far too few to move any conclusion, since
every statement here is scale-free in a ~14:1 imbalance — but it is direct evidence that the split is
being *re-derived* rather than *read*, and that different derivations do not land in the same place.
Relatedly, the raw-arm counts are sensitive to whether today's point-level cosmic-ray exclusion was
applied, which is what separates the "0 of 668" figure from the "599 of 668" one two entries below. I
could not reconcile them from a worktree that tracks code only, so both are recorded as-is with the
ambiguity named. **Recommended follow-up: persist the named group map in the session bundle alongside
the gate**, so a reported count is reproducible from the artefact rather than from a rule.

**Methodological decision — one cited claim was found overstated and is corrected in place.** The
internal note that the Westfall & Young max-statistic procedure is "*defined* on studentized statistics"
does not survive checking. Westfall & Young define maxT on arbitrary test statistics; minP is their
scale-invariant alternative, and maxT remains a valid weak-FWER procedure on unstudentized ones. The
accurate statement — and the one now used — is that **maxT is balanced only when the per-hypothesis
statistics are identically distributed** (Westfall & Young 1993, p. 50; stated explicitly in Ge,
Dudoit & Speed 2003 §3.1 point 5, which is where the phrase "unbalanced adjustments" comes from,
citing Beran 1988). That is a genuine second reason to studentize — it is why our ~668 channels can
compete fairly for the maximum instead of the CH-stretch and phosphate bands owning it — but it is a
*consequence* of the change, not its justification. The justification is Janssen and Chung & Romano.

**Verification.**
- **All three primary references were checked against primary sources, not recalled.** Chung & Romano
  (2013), *Ann. Statist.* **41**(2) 484–507, DOI 10.1214/13-AOS1090 — the paper text itself was read:
  Example 2.1 states the `p = 1/2` **or** `σ²(P) = σ²(Q)` condition as an if-and-only-if, and Example
  2.1 (Continued) gives the studentized statistic with ddof-1 variances and attributes it to Janssen.
  Janssen (1997), *Statist. Probab. Lett.* **36**(1) 9–21, DOI 10.1016/S0167-7152(97)00043-6 — confirmed
  via the publisher record, and confirmed as reference [9] in Chung & Romano's own bibliography; it
  proposes, in its own words, a permutation version of the Welch test. Westfall & Young (1993), Wiley,
  ISBN 0-471-55761-7 — confirmed, with the subset-pivotality (p. 42) and balance (p. 50) page
  references corroborated through Ge, Dudoit & Speed (2003), *TEST* **12**(1) 1–77. Every citation
  carries a one-line statement of exactly what it establishes, so a reader can tell which claim rests
  on which source.
- The re-derivation was checked numerically against the two constants already in the repository
  (0.8375 vs the recorded 0.837; 0.1007 vs the recorded 0.1007).
- `python -m pytest src/raman/analysis -q` → **653 passed** (11 min), and
  `src/test_codebase_metrics.py` + `src/test_no_bare_prints.py` → **37 passed**. The metric gates
  matter here because docstring growth counts toward the function-length ceiling; `permutation_test`
  is nowhere near the 796-line limit, which `main()` holds.
- **No logic was changed, and this is proven rather than asserted.** Both versions of
  `group_stats.py` were parsed, every module/class/function docstring stripped from the tree, and the
  two ASTs compared: **identical**. So the diff cannot have touched a single executable statement —
  a stronger check than reading the diff, which is what would be needed to be sure a 48-line change
  inside a triple-quoted string had not closed it early.

---

## 2026-07-21 — Group comparison: the permutation test is now STUDENTIZED (a methods change)

**This entry describes a change to a published statistic. Any figure or number produced by the
"Group Stats" tab or the Ask tab's "Compare two groups" template before today was computed with the
statistic described under *What was wrong* and should be regenerated.**

**Motivation — the test was anti-conservative at our own group sizes.** The per-wavenumber comparison
of two groups of cells used a plain difference of means, `delta(w) = mean_B(w) − mean_A(w)`, as its
test statistic, with the null built by shuffling the A/B labels and recomputing `delta`. That is the
textbook permutation test, and it is exact only when the two groups are fully exchangeable under the
null — i.e. same distribution, not merely the same mean. When the null is the weaker "equal means"
hypothesis, the permutation test on an *unstudentized* mean difference is asymptotically valid **only
if** the group sizes are balanced (`n_A/N = 1/2`) **or** the two variances are equal; if both fail it
does not control the type-I error rate. This is Janssen's result on the permutation Behrens–Fisher
problem (Janssen 1997, *Statistics & Probability Letters* 36:9–21) and the general principle in Chung
& Romano's "Exact and asymptotically robust permutation tests" (2013, *Annals of Statistics*
41:484–507, Example 2.1 continued): to keep a permutation test valid beyond the strict exchangeability
null, the statistic must be **asymptotically pivotal** — i.e. studentized.

Our real live/dead comparison sits squarely in the failure regime: **n_A = 1908 vs n_B = 136** (a
14:1 imbalance) with a between-group **SD ratio of 1.2278**. The direction of the failure is the bad
one — the smaller group carries the larger variance, so the permutation null is *too narrow* and the
test **over-rejects**. Measured true family-wise error at a nominal α = 0.05: **0.108 on the raw arm
and 0.061 on the preprocessed arm** (adversarial review, on the real dataset).

**Verified independently before writing any code**, by H0-true simulation at exactly those group sizes
and that SD ratio (every wavenumber null; only the sizes and the variance ratio are real):

| statistic | 1 wavenumber (2000 reps × 500 perms) | 8 independent wavenumbers (600 reps × 500 perms) |
|---|---|---|
| plain difference of means | **0.1050** | **0.1617** |
| studentized (Welch) | **0.0575** | **0.0483** |

The single-wavenumber column is the regime real Raman data sits in, because the ~668 tested
wavenumbers are strongly correlated, so the effective number of independent tests is small and the
family-wise rate collapses towards the per-test rate — which is why the real-data figure (0.108) lands
next to the simulated 0.105 rather than the multiplicity-inflated 0.162. The 0.105 also matches the
closed form: the permutation null's SD is a factor `sqrt(s_p²(1/n_A+1/n_B) / (s_A²/n_A + s_B²/n_B))`
= 0.837 of the true SD, so a nominal 1.96 threshold sits at a true 1.64 and
`2(1 − Φ(1.96 × 0.837)) = 0.1007`.

**What was wrong, precisely.** `group_stats.permutation_test` computed `obs = mean_B − mean_A`, built
the max-statistic FWER null from `max_w |perm delta|`, and derived `p_raw`, `fwer_sig` and `fdr_sig`
from `|delta|`. Nothing about the *corrections* was wrong — the max-statistic FWER and the
permutation-FDR remain the right dependence-agnostic choices under L2 normalisation. The defect was in
the **statistic being permuted**.

**What was implemented.** Inference moved to the studentized (Welch) statistic

    t(w) = (mean_B(w) − mean_A(w)) / sqrt( var_B(w)/n_B + var_A(w)/n_A )      (both var ddof = 1)

`ddof = 1` is what the cited theory assumes and matches the unbiased variance already used by this
module's Cohen's d, so a single convention runs through the file. **Every permutation recomputes the
FULL statistic — both means and both variances** — never reusing the observed denominator; a null that
freezes the observed variances is still liberal (measured: FWER 0.12 in the CI-sized simulation, see
*Verification*). `p_raw`, the max-statistic FWER threshold and the permutation-FDR are all rebuilt from
`|t|`. The paired nuclear-vs-cytoplasm test, both equivalence (TOST) templates and the Spearman
correlation are **deliberately untouched**: sign-flipping is a different exchangeability structure, and
the TOST margin is pre-registered in raw units, where a unitless statistic would silently redefine it.

**Methodological decision — `delta` keeps its meaning and becomes the reported effect.** `delta` is
still exactly `mean_B − mean_A` in native units, still carries its Cohen's d and its optional bootstrap
CI, and is still what the Δ plot draws. It is simply no longer what the p-values come from. The two
roles are now separated in the API and on screen: `delta` (with its CI) answers *how big*, `t_stat`
(with its threshold) answers *how sure*. To make the old confusion structurally impossible rather than
merely documented, the result field `fwer_threshold` was **renamed to `fwer_threshold_t`**, and the old
name survives only as a property that **raises** on a studentized result. Every historical call site
paired that threshold with `delta`; on the new statistic that pairing is a category error (a unitless
threshold drawn on a native-unit axis), and all of them failed loudly and were fixed rather than
silently drawing the wrong line. The Group Stats tab and the Ask tab's Compare template now stack a
separate **studentized-t axis** under each Δ axis — preprocessed and raw — and the ±threshold guides
were moved onto it. The Δ axes no longer draw a threshold at all.

**Methodological decision — two guards, and why one alone is not enough.**

1. *A numerical floor on the squared standard error*, `se² ← max(se², (1e-6)² · median(var(spectra)) ·
   (1/n_A + 1/n_B))` — 1e-6 of a typical standard error for these group sizes, computed **once** from
   the label-blind pooled variance (so it is a constant of the data, not of the labelling, and the
   permutation null stays exact) and applied identically to the observed and to every permuted
   statistic. This is *not* variance shrinkage: with 135 and 1907 degrees of freedom there is nothing
   to borrow, so SAM/limma-style moderation was explicitly rejected. It is purely a guard against
   dividing by an `se²` that has **underflowed to exactly 0.0** while both group variances are still
   nonzero — which yields NaN or ±inf, and a single NaN in `max|t|` blanks the entire FWER mask.
   `n_floored` reports how many wavenumbers it touched.
2. *A separate degenerate-column detector.* A wavenumber whose within-group variance is exactly 0 in
   **either** group is untestable and is excluded from the statistic, from the max-statistic null, and
   from both significance masks, and is reported to the caller in `degenerate_wn`. This is **not**
   redundant with the floor, and the point is worth stating precisely because it is counter-intuitive:
   the floor bounds the *denominator*, not the *statistic*. A band that is constant within each group
   but differs between them still studentizes to a floored `|t| ≈ 1e6`. Measured here on a
   deliberately-constructed column, with the detector removed and the floor in place: `|t| = 1.04e6`,
   `p_raw = 0.002`, flagged significant under **both** FWER and FDR — a guaranteed false positive that
   no finite floor prevents.

Both guards are **provably inert on realistic input**: a test on real-shaped spectra asserts
`n_floored == 0` and zero degenerate wavenumbers, so on actual data neither guard does anything.

**Why the significant-wavenumber counts go UP, and why that is not a loosened threshold.** On the real
dataset the change takes the significant counts from **599 → 617 (raw)** and **77 → 235
(preprocessed)**, with **no wavenumber lost** (review measurements on the real session; those numbers
were not re-measurable here, as the repository tracks code only). A test being *fixed for
over-rejection* that then reports *more* findings deserves scepticism, so the mechanism was checked
directly rather than assumed. The two effects are separate and act in opposite places:

- The old test was **anti-conservative overall** (0.108) — that is the calibration failure, and it is
  what the studentization repairs.
- The old test was simultaneously **structurally blind in the quiet fingerprint region**. The
  max-|delta| null is a maximum over wavenumbers of an *unnormalised* quantity, so it is dominated by
  whichever channels have the largest absolute scale. On the real spectra the per-permutation maximum
  lands on only ~92–100 of the 668 wavenumbers, concentrated on the CH-stretch band near 2936 cm⁻¹ and
  the phosphate band near 1093 cm⁻¹. The single threshold this produces is the *loud bands'* bar, and
  it is then imposed on every quiet fingerprint wavenumber, which can essentially never clear it. The
  review quantified the cost under strong FWER with real effects injected: the old |delta| statistic
  scored **0.0000** among 434 true nulls where |t| held **0.0467** — the old test was spending its
  entire error budget nowhere.

The mechanism was reproduced here synthetically (two "loud" channels among 40, same imbalance):
the per-permutation `max|delta|` landed on one of the two loud channels in **99.6%** of 3000
permutations and ever touched only **11 of 40** wavenumbers; `max|t|` spread across **all 40** and hit
the loud pair **5.07%** of the time — i.e. exactly the uniform 2/40 share. Studentizing puts every
wavenumber on a common scale, so the max-statistic null is no longer hijacked, and the quiet bands
compete on their own evidence. The extra significant wavenumbers are therefore **power that was
structurally unavailable**, recovered at a threshold that is now correctly calibrated — not a
threshold that was relaxed. Both statements are measured, and they are not in tension: the old test
was too permissive in aggregate *and* too strict where the signal is quiet.

**Cost.** The permutation loop now computes both group variances per relabelling, so it is **2.39×
slower** on real-shaped data (2044 × 668: 0.19 s → 0.44 s per 50 permutations; ~19 s → ~44 s at the
app's default N = 5000, per arm). This runs on a worker thread (`qt_worker.run_task`), so it is a
longer wait, not a UI freeze. Accepted: a correct statistic is worth 25 s.

**Verification.**
- New tests in `src/raman/analysis/test_group_stats.py`: `test_t_stat_is_the_welch_statistic_and_delta_
  keeps_native_units` (pins the formula against an independent implementation, with deliberately
  DISTINCT per-band scales so a delta/t mix-up cannot pass on equal values);
  `test_inference_derives_from_the_t_null_not_the_delta_null` (pins `fwer_threshold_t`, `fwer_sig` and
  `p_raw` against an independently recomputed max-|t| null at the same seed);
  `test_fwer_threshold_old_name_is_refused_on_a_studentized_result`;
  `test_studentized_fwer_is_near_nominal_where_the_mean_difference_is_liberal` (the calibration
  simulation, CI-sized: 6 wavenumbers × 150 replicates × 300 permutations, seed-fixed — measured
  **0.040 studentized vs 0.113 for the mean difference**; the full-size runs are recorded in the test's
  docstring); `test_se2_floor_keeps_the_statistic_finite_and_bounded`;
  `test_degenerate_column_is_untestable_not_significant`;
  `test_studentized_guards_are_inert_on_real_shaped_data`.
- **Each production change was mutation-verified separately**, one revert at a time: reverting the
  statistic to the mean difference → 5 tests red, headline `studentized FWER 0.1133 should be near
  nominal 0.05`; freezing the observed variances in the null → red at `assert 2.1264 == 2.5216` and
  `studentized FWER 0.12`; removing the se² floor → `ValueError: studentized statistic is not finite`;
  doubling the floor coefficient (κ=2) → `assert 0.5 == 1.0 ± 1e-09`; removing the degenerate detector
  → `assert [] == [2, 3]`, plus the direct measurement of the resulting `|t| = 1.04e6` false positive
  quoted above. The κ=2 mutation initially passed — the assertion had been written as a difference at
  magnitudes near 1e-156, below `pytest.approx`'s default absolute tolerance, and was silently vacuous.
  It was rewritten as a ratio. Mutation testing caught a test bug that a green suite had certified.
- `python -m pytest src/raman/analysis src/test_codebase_metrics.py -q` → **631 passed**. The
  structural-metrics guard passes with no ratchet. Both panels are driven end-to-end (build → Run →
  Save) by their own tests, so the new plot axes are proven to construct.

**Known follow-ups (not fixed here).** (a) The degenerate detector triggers on variance *exactly* zero;
a *near*-degenerate column (variance ~1e-30 of typical, with a real mean difference) is caught by
neither guard and would still studentize to a large `|t|`. No such column exists in real spectra — the
exactly-zero case is the realistic one (a masked or zero-filled channel) — but the gap is real and
should be closed with a relative-dispersion criterion if the input model ever changes. (b) The saved
JSON records now carry `fwer_threshold_t` (not `fwer_threshold`), plus `t_stat`, `stat_kind`,
`degenerate_wn` and `n_floored`; the GUI save-session fingerprint golden will drift on both the key
name and the values and needs re-blessing. (c) `stat_kind` is set only by the two-group test; the
paired sign-flip test and the JT trend test leave it `""` because relabelling them would mean editing
functions this change deliberately did not touch.
## 2026-07-21 — METHODS: point-level cosmic-ray exclusion for the co-primary RAW arm

**Motivation.** The methodology reports the RAW and the PREPROCESSED spectra as **co-primary**. The
preprocessed arm is despiked (Whitaker-Hayes, threshold 7.0, repair window ±4 points); the raw arm was
not, and `coprimary.raw_coprimary_matrix` fed those undespiked per-cell means straight into a
difference-of-means permutation test. Cosmic rays are not rare at these integration times: **2.7 % of
per-cell mean spectra and 1.1 % of per-point spectra carry a spike whose amplitude is a median 68–91 %
of the entire spectral range of the spectrum it sits in**. A permutation null is computed by reshuffling
the labels over exactly those spectra, so a single 99.8 %-of-range outlier inflates the null for *every*
wavenumber at once. The consequence was not a subtle bias but a total loss of power: the RAW arm
returned **0 of 668 significant wavenumbers**; with the spike-affected points excluded it returns
**599 of 668**. The raw arm was reporting a null result manufactured by a handful of cosmic rays.

**The decision, and why not the obvious alternative.** The spike-affected spectra are **excluded**, not
despiked. Despiking the raw arm would repair it into something that is no longer raw, which destroys the
entire point of having a raw arm: it exists so that a reader can see what the preprocessing did *not*
do. Exclusion removes data; it does not invent any.

**Methodological decisions.** Four, each of which changes what data reach the statistics:

1. **The unit of exclusion is the POINT, not the cell.** Each cell is measured at several sub-points and
   its spectrum is their mean; a cosmic ray lands on one exposure. The affected point is dropped and the
   cell's mean is re-formed from its surviving points. A cell is lost only when *every* one of its points
   is flagged. This is not merely the cheaper rule — the whole-cell rule is **statistically biased**. Its
   exclusion probability is `1 − (1 − p)^k` in the number of points `k` per cell, and `k` is not constant:
   it correlates with FL intensity (Spearman ρ = +0.115) and with cell area, so a whole-cell rule would
   preferentially delete cells by a variable that is itself the outcome under study. Measured on the well:
   the whole-cell rule deletes 56 cells; point-level deletes 9 and **rescues the other 47**.
2. **The identical point-exclusion list is applied to BOTH co-primary arms.** The arms are therefore
   computed on the same cells *and* the same points, so an arm-vs-arm disagreement is attributable to
   preprocessing and cannot be confounded with a different sample. This required a real code change and
   not just an intention: `raw_coprimary_matrix` re-joined `br.spectra` directly, which would have left
   the raw arm on the un-excluded merged means at the *same n* as the preprocessed arm — a silent
   divergence with no symptom. Both arms now call one implementation,
   `analysis_ingest.spike_excluded_means`.
3. **One detector, two policies.** Detection is the existing Whitaker-Hayes rule (modified z-score of the
   differentiated spectrum, |z| > 7.0), evaluated on the **cropped analysis window** — the 370–3100 cm⁻¹
   axis the preprocessed arm tests, ~668 wavenumbers — and after the measured blank is subtracted, i.e.
   on exactly the data the preprocessed arm's despiker sees. What differs between the arms is only the
   *policy* applied to a flag: the preprocessed arm repairs the point, the raw arm excludes it. The
   detector was factored out of the despiker (`preprocess.spike_flags`) rather than reimplemented, so the
   two policies cannot drift onto different rules. Note that the repair half-width (±4) is a repair
   parameter only and plays no part in detection.
4. **There is deliberately NO minimum-surviving-points rule.** A `k ≥ 2` floor is superficially attractive
   and would delete 731 cells (35.8 %) — but it deletes them by focal band, a covariate correlated with FL
   and area, reintroducing exactly the outcome-dependent selection that decision 1 exists to avoid. A cell
   with one surviving point is kept.

**Exact counts on the well.** 60 of 5330 points excluded (**1.13 %**); 9 cells lost entirely (**0.44 %**),
**all of them single-point cells**, so no cell with a genuine choice of surviving points was discarded;
49 cells re-averaged from their survivors. On the smaller `band_09` fixture kept in the repo the same rule
finds 1 spiked point of 37, in 1 cell of 10 (cell 780, sub-point 2).

**Is the exclusion itself informative?** Two checks. (a) *Missingness by group.* The exclusion rate is
1.13 % in FL-negative cells vs 1.04 % in FL-positive cells (Fisher exact p = 1.0000), and rates against
area, x, y, focal band and points-per-cell are all null individually and jointly (likelihood-ratio
χ² = 2.33, 5 df, p = 0.80). This must be stated as a **bound, not a proof**: with 60 exclusions the design
excludes a rate ratio above roughly **2.5–3×** and no more than that — the evidence is "no evidence of a
group-dependent exclusion rate", not "the exclusion is provably ignorable". (b) *Threshold sensitivity.*
The FWER-significant count is flat across the detector threshold — |z| > 5/6/7/8/10 gives 599/595/601/602/602
significant wavenumbers — so the result does not sit on a tuned cutoff and the rule is genuinely
pre-registrable rather than chosen after seeing which threshold produced significance.

**Known residual, accepted and reported.** Averaging shrinks the MAD, so a mean re-formed from fewer
points can trip the detector even when none of its surviving points did; one re-averaged cell on the well
does. It is **kept, counted and reported** (`n_spike_reaveraged_still_flagged`) rather than excluded by a
second pass. A second pass would be an unregistered iterative rule, applied to a derived quantity rather
than a measurement, whose probability of firing rises as the surviving-point count falls — i.e. its cell
loss would again scale with points-per-cell, the very outcome-correlated selection the point-level rule
was chosen to avoid. Reporting it costs nothing and preserves the pre-registrability in the paragraph above.

**A measurement that corrected the brief.** The plan recorded that re-averaging reproduces the stored
per-cell means bit-exactly on clean cells ("max diff 0.0"). Measured on the real `band_09` export, the max
difference is **4.5 × 10⁻¹³**, not 0 — because `merge_band_results` sums each cell's points in dict
**insertion** order (`list(subs.values())`), and for 7 of those 10 cells the sub-points did not arrive in
sorted order. The difference is pure floating-point summation order and is scientifically irrelevant, but
"bit-exact" was not true as stated. Two design choices make it true: a cell with nothing flagged is
**never recomputed at all** (its merged mean is passed through untouched, so the no-op is structural, not
numerical), and when a cell *is* re-averaged the survivors are summed in the same insertion order the
merge used, so the exclusion is the only difference between a re-formed mean and an untouched one.

**What was implemented.** `preprocess.spike_flags` exposes the Whitaker-Hayes flag rule without the repair
(the despiker now calls the same extracted per-row rule), plus `DESPIKE_THRESHOLD_DEFAULT` so the one
default has one home. `analysis_ingest.spike_excluded_means` is the single exclusion implementation, and
`build_art_from_merged` applies it **before the per-cell mean is formed** — the placement is the whole
point, since a mean formed first has the spike baked into both arms irrecoverably. Cells that lose every
point are dropped from every output array, and an excluded point is removed from `point_spectra` and
`point_spectra_raw` as well, so a per-point consumer can never be handed the spike the cell mean rejected
(the same total-exclusion rule an excluded *cell* already gets at this choke-point).
`coprimary.raw_coprimary_matrix` now re-sources the affected rows through that same function.

**Audit trail.** The counts go in the paper, so the build exposes `n_spike_points_excluded`,
`n_spike_cells_lost`, `n_spike_cells_reaveraged`, `n_spike_reaveraged_still_flagged`, the per-cell
`spike_surviving_points`, and `spike_excluded_points` (which sub-point of which cell — lost cells
included, since those are the rows a reader most needs). This deliberately does **not** reuse the
operator's `exclusions_log.csv`: that log is an append-only record of *human* decisions (who excluded
which cell, when, whether it had been measured), whereas this is a deterministic function of the data and
the policy, recomputed on every build. Writing it there would append rows on every rebuild, demand a user
and timestamp for a non-event, and has no sub-point column. Derived-and-exposed keeps the record
structurally incapable of drifting from what the build actually used.

**Staleness.** `BuildRecipe` gained a `spike_policy` term (`"wh-point-exclusion-v1"`), so every band-mode
signature changes and any art cached before this policy existed is correctly seen as stale rather than
silently mixed with post-policy results. The threshold needed no field of its own — it is already a
preprocessor parameter and so already inside `preprocess_config`. The policy follows the preprocessor's
`despike_enabled` flag: turning the detector off turns off repair *and* exclusion together, because
turning off only one would put the two arms on different cells.

**Verification.** TDD throughout; every production change was mutation-verified separately (revert one
edit, confirm the specific test goes red, restore). Two mutations initially *survived* and exposed real
gaps that were then closed: the threshold-equivalence probe was not threshold-discriminating (fixed with
graded spike amplitudes at 5.0/7.0/10.0), and no test passed a background to the detector (fixed with a
shared-instrument-artifact probe, added for both arms, where subtracting the blank is the difference
between flagging every point and flagging none). The strongest no-op evidence is on the real WITec
`band_09` export: the art built from the full point set is **bit-identical** to the art built from a point
set in which the cosmic-affected point was never acquired, for `spectra_raw` and `spectra`, across all 10
cells. R2 is proved directly — on the same real export, the raw arm's exclusion list and per-cell means
equal the ingest's exactly, with a control showing the two arms diverge at the spiked cell when the
exclusion is switched off.

---

## 2026-07-21 — Fluorescence max-projection: ~1.9 s → ~0.26 s, output proven bit-identical

**Motivation.** Opening a session costs ~13 s and is now the dominant half of a ~20 s well swap.
Profiling put ~1.65–1.72 s of that inside the single-stain fluorescence max-projection
(`fl_channels.collapse_single_stain`), which runs on the session-open path — `session_io._read_session_impl`
calls the injected `read_fl_arrays`, i.e. `targeting_display._read_fl_arrays`, which collapses the FL tiff
before rotation and dimension validation. This is a pure display/readout preprocessing step with no
scientific content of its own, so paying ~1.7 s for it on every well swap was pure waste.

**What was implemented.** The projection was `arr.max(axis=0, keepdims=True)`. It is now a chained
pairwise `np.maximum` reduction that seeds on `np.maximum(arr[0], arr[1])` and accumulates any further
planes in place via `out=`, so exactly one `(H, W)` buffer is allocated regardless of plane count. A
`n < 2` branch delegates to the original expression, which preserves both the fresh-array return for a
single-plane stack and the `ValueError` that an empty stack has always raised. The original's trailing
`.astype(arr.dtype, copy=False)` is retained on the result, for the byte-order reason below.

**Why it was slow — the diagnosis, which was not what the profile suggested.** The cost is a *memory-layout*
effect, not a reduction-algorithm one. This was confirmed against real data rather than assumed: reading the
tiff header of the `fluorescence.tif` member of `Save_Session_23_Date_7_20_26.zip` (1131 MB) shows
**shape `(13294, 14375, 3)`, dtype `uint16`, axes `YXS`, `samplesperpixel=3`, `planarconfig=1`, little-endian**
— i.e. a channels-**last**, sample-interleaved RGB export of one stain, 191.1 M pixels. `as_channel_stack`
normalizes that with `np.moveaxis(arr, 2, 0)` — which returns a **view**, not a copy. In that view the plane axis is the *fastest-varying* one (`strides[0] == itemsize`), so reducing over
axis 0 degrades into an N-element inner loop over a strided gather and numpy's vectorized path is lost.
Measured on a realistic 1 GB stack (`(3, 13400, 13400)` uint16, warm, min of 3): **1842.7 ms → 247.4 ms, a
7.4× speedup**. The same stack laid out C-contiguously channels-first costs only 159.5 ms by the old code —
i.e. the old formulation was never inherently slow, it was slow *on the layout this app actually feeds it*
(the new form is still modestly faster there too, 112.1 ms). This distinction matters for anyone re-profiling
later: the win disappears if the input layout changes.

**Methodological decision — byte order.** Checking the awkward inputs turned up one genuine, narrow
divergence that a values-only comparison hides: for a **big-endian** input (`'>u2'`/`'>f4'`, which a
big-endian tiff can read back as) the old `arr.max(...).astype(arr.dtype)` preserved the non-native dtype,
whereas `np.maximum` returns a native-order result. `np.array_equal` compares by *value* and reports True
across byte orders, so only the dtype assertion catches it. The projection therefore keeps the original
trailing `.astype(arr.dtype, copy=False)`, which is a genuine no-op returning the *same object* for the
native dtypes every real FL tiff has (verified: `x.astype(x.dtype, copy=False) is x`), so it costs nothing
on the hot path while making the dtype contract exactly identical for all inputs.

**Methodological decision — the quantitative output is unchanged, and this was proven, not argued.** A max
projection is a per-pixel **selection**, not an arithmetic accumulation: there is no summation order to
perturb, so reassociating it cannot move a single least-significant bit. That is the reason equivalence is
claimable at all, but it was verified empirically rather than assumed. On the full 1 GB realistic stack the
old and new formulations were compared with `np.array_equal` over all 179,560,000 pixels: **True**, with dtype
(`uint16`) and shape `(1, 13400, 13400)` preserved. Per-cell fluorescence readouts are computed downstream
from this array, so bit-identity here is what guarantees the FL intensities, gate thresholds and every
derived live/dead label are numerically untouched. The array is also still freshly allocated and
C-contiguous, so the `rotate_stack` / `validate_fl_dims` steps that take views of it are unaffected.

**Verification.** Test-first: five guards were added to `src/raman/imaging/test_fl_channels.py` *before* the
production edit, with the pre-change formulation retained in the test file as the equivalence oracle
(`_axis0_reference`). The four equivalence guards passed against the unchanged code (they pin current
behaviour); the speed guard failed as intended (10.4 ms vs 10.5 ms — the code *was* the reference), and
passes after. The equivalence battery covers the awkward inputs: 1 / 2 / 3 / 4 planes, `uint8` / `uint16` /
`float32`, both memory layouts (C-contiguous and the non-contiguous moveaxis view), non-native byte order,
dtype extremes, and all-planes-equal, checking values, dtype, shape and contiguity. Real FL tiffs are
integer-typed, so NaN is impossible in practice, but the function accepts `float32`, so NaN handling is
pinned separately: both `np.max` and `np.maximum` propagate NaN, and since `np.array_equal` counts NaN as
unequal that guard compares the NaN **masks** as well as using `equal_nan=True` (masks alone would not catch
a both-sides-all-NaN degenerate pass, and `equal_nan` alone would not catch a NaN-swallowing change).

Every production change was mutation-verified **separately**, one revert at a time, against the final code:
reverting to `arr.max(axis=0)` reddens only the speed guard (`10.8 ms vs the axis-0 reduction's 10.6 ms`);
`np.maximum`→`np.minimum` reddens the value battery (`AssertionError: contig n=2 uint8`); truncating the
chain to `range(2, n - 1)` reddens it at `contig n=3 uint8`; returning a view from the single-plane branch
reddens the aliasing guard (`assert not True`, `np.shares_memory`); `n < 2`→`n == 1` reddens the empty-stack
guard (`IndexError: index 0 is out of bounds for axis 0 with size 0` instead of `ValueError`); dropping the
byte-order `astype` reddens the battery with `assert dtype('uint16') == dtype('>u2')`; and
`np.maximum`→`np.fmax` reddens *only* the NaN guard while the value battery stays **green**, proving the NaN
guard is not redundant with the value battery. Suite: `src/raman/imaging`, `src/raman/analysis`,
`src/test_codebase_metrics.py` — 963 passed (from 958; the 5 new guards). No metrics ratchet was needed: the change adds no
`_state[`/`art[` subscripts, and the longest-function ceiling is `napari_explorer.main()`, far above this
16-line function.

## 2026-07-21 — A presentation figure catalog, and the evidence gaps an adversarial review of it exposed

**Motivation.** The project has reached the point where it must be explained to other people —
lab meetings, a committee, eventually a paper — and the explaining is currently done from memory
each time. The goal was a durable catalog of the figures this work needs, specified in enough
detail that any of them could be handed to a designer (or a graphics model) and built without
re-deriving the science. A secondary and, as it turned out, more valuable goal: figuring out what
we *cannot* currently draw is a direct measurement of what we have not yet shown.

**What was produced.** `docs/figures/` now holds 130 art-direction briefs (~348,000 words) built
by a read-only survey of the application source, the ~100 design and plan documents under
`docs/superpowers/`, and this notebook. Each brief carries a takeaway sentence, the required
content with real labels and units traced to the file they came from, a layout, an annotation
script, an explicit *deliberately omitted* list, and a self-contained prompt for a graphics model.
Alongside them sit `VISUAL_SYSTEM.md`, a binding design system, and `REVISION_PLAN.md`, which
reduces the catalog to 79 figures. `measured_import_graph.txt` records the package dependency
scan the architecture figures are drawn from.

**Methodological decisions.**

*No invented quantities.* Every number in a brief is traceable to a repository file. Values that
could not be verified are written literally as `[PLACEHOLDER — presenter to supply]` rather than
filled with a plausible figure. This matters because these briefs are intended to seed methods
text, and a fabricated axis range that survives into a paper is worse than a blank one.

*Reserved semantic colour.* The design system assigns fixed meanings to colours across all
figures — `#17A81A` for 532 nm excitation and anything predicted *from* Raman, `#2E74D9` for the
Fixable Blue emission channel, `#6A3D9A` for statistical significance, distinct hues for the
human, software and instrument actors. Predictions are always dashed and open; measurements
always solid and filled, so the predicted/measured distinction survives greyscale printing and
deuteranopia. This is a data-integrity choice as much as an aesthetic one.

*Target-state figures are labelled as such.* The virtual-stain output figure (G12) depicts the ML
tab, which is designed but not built. It is marked a target-state mock in the brief itself, not
merely in a caption, so it cannot be mistaken for a result.

**The finding that outlives the catalog.** Three independent adversarial reviews — a thesis
committee lens, a software architecture lens, and a design lens — converged on the same verdict:
of the original 113 figures, **not one showed a measured spectrum, a micrograph, a scatter plot,
or a screenshot**. The catalog described a *system* well and a *result* not at all. Seventeen
further figures were commissioned to close that, but four of them cannot be produced today
because the underlying work does not exist. Stated plainly, the five questions with no answer in
this repository are:

1. **Dataset inventory.** No single place states preps, cells, points and stains together. The
   real dataset is one session: 2,044 cells / 5,239 point spectra.
2. **Is the fluorescence label valid?** There is no autofluorescence control, no known-dead
   positive control, and no orthogonal viability comparator. Every ML number predicts this
   scalar and nothing demonstrates the scalar measures viability.
3. **Are the spectra good?** No spectral QC gate (already flagged high severity in the
   2026-07-13 external review, still unbuilt) and no wavenumber calibration standard.
4. **Where is stain #2?** The claim is *many* stains from one spectrum; one has been measured.
5. **Why Raman rather than a free brightfield image?** Image-based virtual staining is
   established prior art and Raman costs ~11 h per field. Clearing a cell-area control is not
   the same as beating the alternative that already exists.

Two items already recorded here were re-classified as **active threats to reported numbers**
rather than curiosities: flat-field correction changes roughly two-thirds of the top-*k* "dead"
set, which should bound every ρ/AUC we quote and currently bounds none of them; and the
unreconciled 2.08× pixel-size discrepancy (4.34× on area) contaminates cell area, which serves
simultaneously as the gating variable, the size-confound check, and the morphology control.

**Verification.** The catalog is a documentation artifact and changes no application code, so
there is nothing to unit-test. The import-graph figures were checked against an AST scan of
`src/raman/` rather than against recollection: 130 non-test modules, 45,003 non-test lines, 20
package-to-package edge groups of which four invert the intended layering
(`targeting→app` 26, `analysis→app` 7, `core→imaging` 1, `session→analysis` 1). Acquisition
parameters quoted in the briefs were read from `configs/config.yaml`. Claims that did not survive
checking were removed by the revision plan rather than softened — among them the assertion that
every module computing a scientific number is Qt-free, which is a docstring convention with no CI
guard behind it while eleven `analysis/*_panel.py` modules import PySide6.

---

## 2026-07-20 — One segmentation pass per well: locking the manual cell editor once a well has been measured

**Motivation.** The operator fixed a rule for how a well is worked: **a well gets exactly one
cell-segmentation pass.** Once segmentation has run and Raman has been acquired against those cells,
the cell set is frozen for the life of the well. The reason is that every acquired spectrum is keyed
to a label id, so a second segmentation renumbers the cells and orphans the measurement — and, worse,
lays a second segmentation over the first, so two sessions of the same well no longer agree about
which physical cell is cell 7. Bulk re-segmentation was already locked on this rule
(`_refresh_segment_lock` disables the button, and `_on_segment_mosaic` refuses outright even if it is
reached some other way).

The manual cell editor was the hole in that rule. "Edit cells" + Draw New / Redraw Selected / Delete
Selected stayed live on a committed well, and each of them ends in `_resync_after_cell_edit`, which
rebuilds the **entire** labels raster from the cell outlines via `fl_channels.outlines_to_labels`.
That rebuild skips any cell without an `outline`, so on a measured well it could drop a measured cell
out of the mask altogether — which then trips the frozen-labels invariant in `analysis_ingest`
(a committed well whose measured ids do not all appear in the mask raises `DataModelError`) and makes
the whole well unanalysable. Short of that, a hand-redrawn outline silently re-cuts the pixel
footprint that every per-cell FL readout, area and centroid is computed over, *after* the Raman that
those numbers get paired with was already acquired.

**What was implemented.** A second lock, `_refresh_cell_edit_lock`, built as a deliberate twin of
`_refresh_segment_lock`: same condition (`acquisition_sessions` non-empty — a well with committed
rounds), same shape (disable the controls, explain why in a tooltip), same no-op-if-not-built-yet
guard. It disables the edit checkbox and all three cell buttons, and — because disabling a checkbox
does not *disarm* the mode it represents — it also takes `cell_edit_mode` down and cancels any
half-drawn outline. That last part matters more than it looks: the canvas click dispatcher routes a
click to the cell editor on the `cell_edit_mode` flag alone, and that flag lives on an `AppState` that
is reused across every session open, so a well left in edit mode would otherwise arrive at a committed
well still armed, with every button greyed out and the canvas still editing cells.

Defense in depth, exactly as `_on_segment_mosaic` already does it: `_toggle_cell_edit`,
`_start_cell_draw` and `_on_delete_cell` each refuse independently through a shared
`_cell_edit_locked()` predicate that logs the reason in red. A disabled widget stops a mouse click and
nothing else; every one of these handlers is reachable programmatically.

The lock is refreshed at all four points where the committed state can change — session load
(`_restore_acquisition_sessions`), Append Acquisition, New Acquisition Round, and the draft-round fold
— i.e. wherever `_refresh_segment_lock` is already called. A lock evaluated only at construction is a
bug, and two locks that can disagree about the same well are a worse one, so the pairing is pinned by
a static test over the whole package rather than by a hand-maintained list of call sites.

**Methodological decisions.**

*The lock is scoped to POST-acquisition, and only post-acquisition.* Before the first round is
committed the editor stays **fully** available. This is the operator's explicit choice and it follows
from the one-pass rule rather than contradicting it: if a well only ever gets one segmentation, then
fixing a bad outline before acquiring is the only chance to get that well right. Locking earlier
would trade a real, recoverable problem (a mis-segmented cell) for an unrecoverable one (a well that
can never be corrected). A legacy/uncommitted well therefore re-*enables* the controls on load, so a
previously-open committed well cannot leave them greyed out.

*Nucleus editing is deliberately NOT locked.* This was called out explicitly by the operator and is
the requirement most likely to be broken by accident, so it has its own tests. The asymmetry is real
and not a convenience: a nucleus is an annotation drawn *inside* an already-fixed cell. Drawing,
redrawing or deleting one changes `nucleus_mask` / `nucleus_cell_status` — a within-cell label — and
never renumbers a cell, reshapes a cell outline, or changes which pixels belong to which cell. It
therefore cannot orphan a spectrum. The one place the two touch is `_resync_after_nuc_edit`, which
calls `_ensure_blank_labels`; that helper *does* rasterize outlines, but its guard is `labels is None`,
so it only ever fills an empty key and can never rebuild over — and therefore never drop a measured
cell out of — a raster that already exists. That guard is now pinned by test, because relaxing it into
a "repair" path would re-open the hazard through the one editor we chose to keep.

*No raster-patching code was written.* The reachability question was settled by enumeration rather
than by defensively patching cells into a copy of the raster: `_resync_after_cell_edit` has exactly
two callers, `_commit_cell_draw` and `_on_delete_cell`, both inside the now-locked cell-edit paths,
and `_commit_cell_draw` is only reachable through a draw that `_start_cell_draw` refuses to start and
a canvas route that the disarmed `cell_edit_mode` closes. Writing the patch would have added an
untested second rasterization path to guard against a case that can no longer occur. The caller set is
pinned by test so that a third caller — a future button, an import path, a nucleus path — fails loudly
instead of quietly re-opening it.

**A fourth cross-session carryover, on the bare brightfield path.** Related, and fixed in the same
change. The three carryovers closed earlier (segmentation mask + cells, mean blank, nucleus mask +
per-cell status) were all on the *session* load path. `_apply_bf_loaded` — the main-thread half of
**every** brightfield load — cleared no `nucleus_*` key at all. On a session open that is invisible,
because `_restore_labels` and `_restore_gates_and_overlays` run behind it and overwrite all three; but
"Load Bright Field image" on its own reaches the same method with nothing running after it, so loading
well B's plain BF over well A left A's nucleus mask, A's hand-drawn nuclei and A's `{cell_id: status}`
map resident, with A's magenta and cyan outlines still drawn on B's image. The consequences are the
ones recorded in the entry below: the Nuclear-vs-Cytoplasm paired test labelling B's points against
A's nuclei, and "Exclude cells with no nucleus" dropping B's cells by A's ids. All three keys are now
cleared to `None` (their established empty value) in the same idiom as the six invalidations this
method already does, and the canvas is taken down through the *same* `_clear_nucleus_overlay` helper
the session path uses, so the two paths cannot diverge in what "no nuclei" looks like.

Two judgement calls inside that fix. First, the exclude-no-nucleus button is disarmed alongside the
map, mirroring what the session path does — a cleared map knows of no no-nucleus cell, so leaving the
button armed against the previous well's ids is exactly the failure mode being closed. Second,
`labels` and `mosaic_cells` are **not** cleared on this path, and that is deliberate: they also carry
over, but a carried-over cell set is loud (the outlines stay drawn and the "N cells segmented" label
stays populated), and the method's existing per-cell FL-invalidation loop shows the surviving cell
list is expected behaviour for reloading a corrected brightfield of the *same* well. Clearing them
would be a behaviour change beyond this fix. The asymmetry is safe in the direction chosen: dropping
stale nucleus annotation while keeping the cells leaves the state internally consistent (cells with no
nucleus data), whereas the reverse would not.

**Verification.** Test-first throughout, then each production statement was mutation-verified
*separately* — reverted on its own, with the specific test confirmed to go red for the right reason
(20 mutations, 20 reds: the four `setEnabled` / tooltip / disarm / not-built-yet behaviours of the
lock, the shared refusal predicate, the three handler refusals, each of the four call-site hooks
unhooked one at a time, the five bare-BF nucleus clears, and both reachability pins — a third
`_resync_after_cell_edit` caller added to the nucleus path, and `_ensure_blank_labels` relaxed into a
repair path). All state assertions run against the real `AppState` rather than a dict stand-in, since
the routed keys behave differently, and the lock is additionally exercised against real `QCheckBox` /
`QPushButton` widgets — every session bundle on disk is an un-committed well, so the offscreen GUI
capture can only ever exercise the *enabled* branch. That capture was run after the
widget-construction change (`gui_capture --scenario coverage`, plus the full static tour) and all five
modes render. `MAX_SUBSCRIPTS` was ratcheted 424→427 on purpose for the three `nucleus_*` clears,
documented in place.

---

## 2026-07-20 — The nucleus mask was the third cross-session carryover, and it reaches a published test

**Motivation.** Two carryovers on the session load path were closed earlier today (the segmentation
mask + cell list, and the mean blank spectrum; entry below). The same defect had a third instance,
and it is the one that lands closest to a result we would put in a paper. `_restore_labels` assigned
`nucleus_mask` only when the incoming bundle carried one, and `_restore_gates_and_overlays` did the
same for `nucleus_cell_status`. Since one `AppState` is reused for the whole run and no other step on
the load path resets either key — `_apply_bf_loaded` clears `measured_ids`, `scan_path`, `stitch`,
the polygon gates and `round_view`, but not these — **opening well B after well A left well A's
nuclei resident.**

That is not a display bug. The nucleus mask is the object the Ask tab's **Nuclear vs Cytoplasm**
template labels every measured point against (`nucleus_points.label_points`, called from
`ask_panel._ask_run_nuc_cyt` and its TOST equivalence twin). Points measured on well B's cells would
have been called *nuclear* or *cytoplasmic* according to where well A's nuclei happened to fall, and
the per-wavenumber paired permutation test would then have run on that mislabelled split and reported
significant wavenumbers from it — silently, with no error and a plausible-looking cell count.
`nucleus_cell_status` is worse in a quieter way: it is the `{cell_id: "auto"|"relaxed"|"none"}` map
that "Exclude cells with no nucleus" drops cells by, and an exclusion removes that cell's Raman from
**every** downstream viewer and statistic at the `analysis_ingest` choke-point, with an audit row
recording the removal as legitimate. Inherited from another well it is keyed on that well's ids, so
it would drop the wrong cells of this one — permanently, plausibly and auditably.

**What was implemented.** Both restores now assign unconditionally, matching the idiom the sibling
restorers already document. The nucleus mask could not be fixed by the assignment alone, which is why
it was split out from the earlier pair: `_show_nucleus_overlay` *contours the mask it is handed*, so
it cannot serve the no-mask case, and simply making the assignment unconditional would have left well
A's magenta outline — and the cyan hand-drawn outline, whose only redraw sits inside that same call —
painted over well B. So `SegmentationMixin` gained the clearing counterpart
`_clear_nucleus_overlay()` (`src/raman/targeting/targeting_segmentation.py`), which empties both
painter paths, hides the legacy image item, and drops the two runtime overlays `app_state` documents
as "rebuilt from `nucleus_mask` + interaction": the in-cell display mask `nucleus_mask_disp` and the
edit-mode selection `nucleus_sel_mask`, whose white highlight only `_draw_nuc_selection` takes down.
`_restore_labels` calls it on the no-mask branch and then runs `_apply_layer_display()` as before.

**Methodological decisions.**
- *`None` is the cleared value for both keys, and it was chosen because the consumers already handle
  it correctly rather than because it is convenient.* Both Ask nuclear-vs-cytoplasm templates test
  `mask is None` first and **refuse** — "Segment nuclei first (Targeting Setup → Segment nuclei), then
  Run." — before touching the spectra, so a well with no mask gets no answer instead of a wrong one.
  For the status map, `None` is the field default in `SegmentationState`, is what a re-segmentation
  already clears it to (`_apply_segmentation_result`, for the same id-restaling reason), and every
  reader dereferences it as `or {}`. An empty dict `{}` would have worked mechanically but would have
  introduced a second empty representation for one key.
- *Empty the overlay paths rather than hide them.* A hidden path still holds the previous well's
  geometry and can be re-shown by any later visibility toggle; an emptied one cannot. This follows
  what the BF load already does to the stale vector cell fills.
- *The exclude-cells-without-nucleus button is re-stated unconditionally too.* A cleared map knows of
  no no-nucleus cell, so the button must go back to disabled rather than stay armed against the
  previous well's ids.
- *A note on the premise.* It was expected that `_show_nucleus_overlay(None)` would raise, because it
  does `np.asarray(mask, dtype=bool)`. On the installed NumPy 2.4.4 it does **not**: that call yields
  the 0-d array `array(False)`, the shape comparison against the cell footprint then silently fails,
  a 0-d array is stored as the display mask, and the `find_contours` `IndexError` is swallowed into a
  debug log. So the naive one-line fix would not have crashed — it would have quietly written a
  garbage display mask and left the manual overlay stale. The explicit clearing path is used
  precisely so the no-mask case is expressed rather than stumbled through.
- No serialized data changed, and no session on disk is affected. As with the earlier two, this only
  governs what is left over in memory between opens: within a single run, a nuclear-vs-cytoplasm
  result or a no-nucleus exclusion performed on the **second or later** well opened is suspect; the
  first well opened in a run was always correct.

**Verification.** `src/raman/targeting/test_session_carryover.py` grew from 8 to 17 tests, driven
against the **real** `AppState` (every `nucleus_*` key is routed to `SegmentationState`, so a
plain-dict stand-in would not behave the same) and probed with **distinct** values for the previous
and incoming well — different masks, different hand-drawn mask, different status maps — so a wrong
binding cannot masquerade as a right one. Coverage: the absent member, the swallowed-decode-failure
shape, the control that an incoming mask still replaces the resident one and still *redraws* rather
than clearing, the clearing counterpart run for real against real `QGraphicsPathItem`s pre-loaded
with a recognisable "previous session" outline, the button re-state, an end-to-end
`_apply_session` well-A→well-B check with all three carryover-bearing restore leaves bound for real,
and a pin that the Ask nuclear-vs-cytoplasm template refuses (rather than crashes or answers) on the
cleared mask. Each of the nine production statements was mutation-verified **separately** — reverting
only that statement turns exactly its own test red, with the seeded well-A value or the un-cleared
canvas geometry in the assertion. Suites: targeting + app + codebase metrics 642 passed, analysis 608
passed. `MAX_SUBSCRIPTS` did **not** need ratcheting: the helper's two new `_state[` writes are offset
by two redundant re-reads of routed state that the fix replaced with locals, leaving the count at 424.

---

## 2026-07-20 — What "Open well" actually costs: the caching baseline was measuring half the work

**Motivation.** With the Experiment tab and the canonical staleness signature merged to `main`, the next
planned step was the caching payoff: persist the built `art` keyed by `recipe.signature()` and reload it on a
well swap, to turn the documented "swap-in ≈ 12.6 s" into something instant. Before building a persistence
layer over the analysis choke-point — a large correctness surface — I measured where the 12.6 s actually goes.
It turned out the premise was wrong in a way that changes the plan.

**What was found.** The quoted 12.6 s **contains no rebuild time at all.** `scripts/bench_swap.py` performs a
*self*-swap (it reloads the same bundle), and the forced rebuild inside the swap is gated on
`recipe.signature() != art["built_from"]`. Reloading identical content reproduces an identical signature, so
the rebuild short-circuits — correctly, but it means the benchmark timed the session **load** alone. Measured
on the real 1.5 GB session by instrumenting the two statements of `WellSwapDriver._materialize_destination`
separately (a subclass of the *production* driver, so the numbers come from the real path):

| Arm | Load | Rebuild | Total |
|---|---|---|---|
| Self-swap (signature unchanged — what was quoted) | 13,070 ms | 11 ms (no-op) | 13,081 ms |
| Cross-well (signature moved — the real cost) | 13,168 ms | 23,091 ms | **36,258 ms** |

**A real well→well "Open well" costs ≈ 36 s, ~3x the documented figure.** Both halves are large: caching the
built art removes only the ~23 s build and *structurally cannot* remove the ~13 s load, because the cache key
is derived from the loaded session state. So neither "cache the art" nor "target the load" was the whole
answer, and the prior entry's claim has been corrected in place above.

**Methodological decisions.** (1) The measurement drives the plan: the persistence layer is **deferred, not
cancelled**. The in-swap build (23.1 s) exceeds the uncontended cold build (19.7 s) because a cross-well swap
runs *two* `build_art_from_merged` passes concurrently — the mid-load async autobuild and the inline sync
rebuild, which never supersedes the async one, and whose cancel is cooperative-only. Caching a computation
that is both duplicated and known-inefficient (a fresh `pybaselines.Baseline` fitter constructed per call,
invoked once per cell for ~7,300 arPLS solves) would benchmark the cache against an inflated baseline and bank
the inefficiency permanently. Fix the computation first, re-measure, then decide. (2) A reload that returns a
stored art would skip `build_art_from_merged` and with it two *refuse-rather-than-mislead* guards — the
committed/frozen-labels refusal and `validate_or_raise` at the analysis choke-point. Any future cache must
re-run both; the full mandatory guard set is recorded in the spec so the analysis is not repeated.

**Correctness bugs found along the way (pre-existing, not caused by caching).** Reconning the cache surfaced
six defects in shipped code, two of which touch the scientific data directly and are being fixed independently
of any caching work: **(B1)** `_restore_labels`/`_restore_cells` assign only when the bundle carries the data,
so a session whose `labels.npz` is missing *or fails to decode* silently inherits the previously-loaded
session's segmentation mask — the build then derives cell membership, centroids and areas from the wrong mask
while using the new session's spectra. **(B2)** `background_spectrum` — the subtrahend for the co-primary RAW
arm, with one writer and four analysis-panel readers — is a runtime-only field that **no load path resets**, so
any route to analysis that does not complete a band build leaves the previous session's mean blank resident.
Also: `built_from` is stamped *before* validation (so a validation-failed art is never rebuilt), the bundled
embedding cache is clobbered rather than merged on load, and a quiesced embedding precompute is not actually
stopped and can write well-A's coordinates into well-B's cache. Full list with citations in the spec.

**Verification.** Numbers from n=2 per arm on `Save_Session_21_Date_7_7_26.zip`, native Qt platform with the
window painted invisibly (`QT_QPA_PLATFORM=offscreen` cannot be used — napari's vispy canvas dies with
`GLError 1282` before any timing runs; `scripts/bench_swap.py` defaulted to offscreen and therefore crashed on
its own documented invocation, fixed here). The cross-well arm was produced by invalidating
`_art["built_from"]` immediately before the swap, which is exactly the condition a different well's data
creates. Findings cross-checked by two independent adversarial reviews against the source; the "both halves
are large" correction came from a reviewer catching an over-correction in my own first reading.
## 2026-07-20 — Two cross-session state carryovers closed on the session LOAD path

**Motivation.** The app keeps ONE `AppState` for the whole run and mutates it in place on every
session open, so any restore step that writes only when its bundle carries a value silently leaves
the *previously-open* session's value resident. Two such leaks were found, and both corrupt the
quantitative result rather than merely the display.

1. **The segmentation mask (and the per-cell list).** `_restore_labels` / `_restore_cells` assigned
   `labels` / `mosaic_cells` only when the bundle held them. `session_io` reports "no member" and
   "the member failed to decode and the failure was swallowed" *identically* — both leave
   `bundle["labels"]` / `bundle["cells"]` as `None` — so opening session B after session A kept A's
   label mask. The analysis choke-point (`analysis_ingest.build`) derives cell **membership,
   centroids and per-cell areas** from that mask while taking the spectra from B. The output is a
   figure built from two different wells, with no error and no warning anywhere.
2. **The mean blank spectrum.** `background_spectrum` is the vector subtracted from the raw spectra
   in the co-primary **RAW** arm (read by the Ask, Group Stats and band-assignment panels). It is a
   runtime-only field — deliberately never serialized — with exactly one writer, the Explore
   band-build `_apply`. **No load path reset it.** So any route into analysis that does not complete
   a band build (a session with no band results, a cancelled build, an early-returning one) left the
   previous session's blank resident, and the panels subtracted one well's blank from another well's
   raw spectra.

**What was implemented.** In `src/raman/targeting/targeting_session.py`: `_restore_labels` and
`_restore_cells` now assign **unconditionally**, adopting the idiom the sibling restorers already
document (`_restore_analysis_results`, `_restore_sensor_placement`, and the `band_results` /
`tsne_gif_store` clears in `_restore_display` / `_restore_gates_and_overlays`) — a bundle with no
mask yields `labels = None`, a bundle with no cells yields a fresh empty list. Because clearing the
cell list to `[]` is as much a replacement of the cell set as installing new cells, the two cache
invalidations and the canvas redraw that followed the old assignment were moved out of the
has-cells branch, so a cleared session cannot leave the previous session's sample-point preview
cache, shape-cluster results, or drawn outlines behind. `_apply_session` now clears
`background_spectrum` before any `_restore_*` runs; a completed band build re-populates it exactly
as before.

**Methodological decisions.**
- *Clear rather than reconstruct.* `labels = None` is a fully supported state everywhere downstream:
  the Explore band build refuses to build and says so (`"Load a session + band results in Targeting
  Setup first."`), and the cells build rasterizes a mask from the restored outlines. Refusing to
  build is the correct response to a missing mask; building on the **wrong** mask was not. Nothing
  in the load path now guesses a mask on the operator's behalf.
- *The empty default for cells is a real mutable list*, not `None`, matching
  `SegmentationState.mosaic_cells` — the manual-cell-draw path appends to whatever the key returns.
- *The blank reset is placed first, not with the display restore*, so it cannot be skipped by a
  restore step that raises. It is a data field, not a display field, and the placement mirrors the
  same lesson already recorded for `subtract_background`.
- No serialized data changed: this only affects what is *left over* in memory between opens. Any
  figure produced from a second session opened in the same run before today is suspect; a figure
  produced from the first session opened in a run is not.

**Verification.** New co-located suite `src/raman/targeting/test_session_carryover.py` (8 tests),
driven against the **real** `AppState` — `labels`, `mosaic_cells` and `background_spectrum` are all
routed keys and behave differently from a plain-dict stand-in — and probed with **distinct**
recognisable values for the "previous" and "incoming" session, so a wrong binding cannot masquerade
as a right one. It covers the absent member, the swallowed-decode-failure shape, the control case
(an incoming value still replaces the resident one), the cache/redraw follow-through on the clearing
path, and an end-to-end `_apply_session` well-A→well-B test with the two carryover-bearing restore
leaves bound for real. Each of the three production changes was mutation-verified in isolation:
reverting only that change turns the corresponding tests red with the seeded well-A value in the
assertion (the previous mask, the previous cell ids, the previous blank vector). Full targeting
package (470 tests), session package (204) and the codebase-metrics gate pass; `MAX_SUBSCRIPTS` was
ratcheted 423→424 on purpose for the one new deliberate state write, per that guard's own contract.
## 2026-07-20 — Art build made ~2.3x faster (numbers bit-identical), plus arPLS convergence reporting

**Motivation.** Switching to a different well costs about 36 s: roughly 13 s to load the session and
23 s to rebuild the analysis `art`. The rebuild is the larger half, and it is pure recomputation of
something the user already waited for once. The standing suspicion (carried in
`docs/CODEBASE_HEALTH.md` and in the code itself) was that the cost lay in Raman preprocessing —
specifically that `RamanPreprocessor.transform` constructs a fresh `pybaselines.Baseline` fitter on
every call, and that `analysis_ingest` calls `transform` once per cell, so a well with ~2,000 cells
pays ~2,000 constructions. Before changing anything, that suspicion was measured.

**What the profile actually said.** A shape-realistic synthetic well was built to the dimensions of
Herb's real data — 2,045 cells, 5,255 per-point sub-spectra, 1,024 native detector channels cropped
to 667 over [370, 3100] cm-1, and a 13,294 x 14,375 int32 label mask (191 megapixels, ~3.3 of them
foreground) — and driven through the real `build_art_from_merged` via a real `BuildRecipe`. Segmented
wall clock over the 14.8 s build:

| segment | s | % |
| --- | --- | --- |
| `ndi.center_of_mass(np.ones(labels.shape), labels, ids)` | 6.73 | 45.3 |
| per-point `preprocessor.transform` x 2,044 | 4.41 | 29.7 |
| `preprocessor.fit_transform` (2,045 per-cell means) | 1.70 | 11.5 |
| `np.bincount(labels.ravel())` | 0.87 | 5.8 |
| `np.unique(labels)` (presence set) | 0.74 | 5.0 |
| `np.ones(labels.shape)` allocation (1.53 GB float64) | 0.31 | 2.1 |
| everything else | 0.08 | 0.5 |

(An independent pass on the real dataset put preprocessing higher and geometry lower than this
synthetic does — the synthetic's smooth Gaussian fluorescence backgrounds converge in fewer arPLS
iterations than real spectra do, and the mask here is Herb's largest. The ranking differs; the
conclusion that the full-frame geometry is multiple seconds of pure waste does not. These timings are
steady-state, not cold-start: the first-ever `transform` costs 375 ms because of the lazy
`pybaselines` import, but that is amortized inside the first of 2,046 calls, and every build was
repeated three times — the warm per-spectrum figure is 0.86-1.02 ms.)

The suspicion was **wrong**, and quantifiably so. Constructing a `Baseline` costs 7 microseconds, so
all 2,046 constructions together account for **14 ms — one tenth of one percent** of the build. Nor is
there per-call overhead worth batching away: the per-cell means (one call, 2,045 spectra) and the
per-point stacks (2,044 calls, 5,255 spectra) both run at 0.83-0.84 ms per spectrum, so the arPLS
solves are essentially the entire preprocessing cost and they are inherent to the algorithm. The real
hot spot was the **label mask**: 8.6 s (58 %) spent computing per-cell centroids and areas, dominated
by materializing a full-resolution float64 array of ones purely to serve as unit weights for
`scipy.ndimage.center_of_mass`, then sweeping the whole 191-megapixel frame five more times.

**What was implemented.** `analysis_ingest` now makes exactly one pass over the mask
(`_foreground_pixels`), collecting the flat raster indices and label values of the non-zero pixels.
Everything the mask is needed for is a function of that foreground: the set of present ids comes from
`np.unique` over the foreground labels, and `_label_geometry` recovers each cell's pixel count and
centroid with three `np.bincount` calls over the same small arrays. The full-frame `np.ones`,
`center_of_mass`, `np.unique` and `bincount` are all gone, along with the `scipy.ndimage` import.
`RamanPreprocessor` was left **untouched**: the profile gives no justification for touching the
scientific preprocessing path, and a change there would carry numerical risk for no measurable gain.

**Methodological decisions — this changes no scientific number, and that is provable.** Cell
centroids and areas feed the cell map, the spatial displays and every downstream per-cell statistic,
so the replacement had to be bit-identical, not merely close. It is, by construction rather than by
luck. With unit weights, `center_of_mass` reduces exactly to the mean row index and mean column index
over a label's pixels — the same quantity `_label_geometry` computes. Both implementations therefore
divide the same index sum by the same pixel count, and those sums and counts are **integers** bounded
by (pixels in a cell) x (frame dimension), of order 1e7 here, against float64's exact-integer range of
2^53. They are represented exactly regardless of the order in which either implementation accumulates
them, so summation order — the usual source of last-ULP drift when a reduction is restructured — cannot
matter here. The single division that follows rounds identical operands identically. The presence set
is likewise unchanged: `np.unique` over the foreground yields the same ids as `np.unique` over the
whole frame minus the background label 0, which the old code discarded explicitly anyway. One
deliberate behavioural addition: because the new centroid recovers (row, column) by dividing the flat
index by the frame width, a mask of any rank other than 2 would produce plausible but wrong
coordinates, so a non-2-D mask is now refused with a `ValueError` rather than silently miscentroided
(the scipy path happened to raise on tuple unpacking; this keeps that a hard error on purpose).

**A second, smaller change — arPLS convergence is no longer silent.** `pybaselines` returns a
`params` dict alongside every baseline, carrying `tol_history`; `_baseline_one` was discarding it. A
spectrum that exhausts `max_iter` (50) without meeting `tol` (1e-3) is therefore baselined on a
**non-converged fit**, and nothing anywhere said so. `_baseline_one` now returns `(baseline, params)`
and `transform` counts the non-converged fits into a new `last_baseline_nonconverged_` attribute,
alongside the existing `last_despike_counts_`; the stage-3 CLI prints it when non-zero and records it
in `preprocess_log.yaml`. The convergence threshold is read from the installed pybaselines method
signature rather than hardcoded, since we never pass `tol` and the library default IS the criterion
its `tol_history` must be judged against. This is **reporting only** — `max_iter`, `tol` and the fit
itself are untouched, and the counter reads a value that was already computed and thrown away. It is
not hypothetical: of six realistic spectra in the new test, one genuinely exhausts `max_iter`.

**Verification.** Equivalence is pinned by a reference oracle kept in the tests: `_reference_geometry`
is the *verbatim* pre-optimization code (`np.unique` over the frame, `center_of_mass` weighted by
`np.ones(labels.shape)`, `bincount` over the frame). On a sparse mask of 180 irregular, ragged,
non-convex blobs — deliberately not rectangles, so centroids land on ragged fractions that an
approximate method could not match by luck — the new path reproduces the presence set, `xs`, `ys` and
the areas under `np.array_equal` (**exact**, not `allclose`); the same equality holds end-to-end
through `build_art_from_merged`, including two ids absent from the mask. A performance guard
booby-traps `scipy.ndimage.center_of_mass` and requires the build to succeed, so the full-frame sweep
cannot creep back. Each guard was mutation-verified separately: reverting to the scipy path, swapping
the row/column axes, corrupting the column arithmetic, an off-by-one pixel count, dropping one
foreground pixel, and removing the rank check each turn their specific test RED. Full suite for the
touched packages (`src/raman/imaging`, `src/raman/analysis`, `src/test_codebase_metrics.py`): 948
passed (up from 944; the function-length metric gate needed no ratchet).
`test_build_recipe_purity`'s allowlist gained the two new helpers deliberately — they are pure
functions of their arguments, and the mask still reaches them from `recipe.labels`, so no build input
escapes the staleness fingerprint.

The decisive check is end-to-end rather than per-helper: the complete `art` was built from the same
synthetic well by the pre-change code and by the new code, and compared array by array — `ids`, `wn`,
`wn_raw`, the 2045 x 667 preprocessed matrix, the 2045 x 1024 raw matrix, `xs`, `ys`, `area`, and every
preprocessed and raw per-point spectrum concatenated (3,505,085 and 5,381,120 values). **All
12,354,171 numbers are bit-identical; maximum absolute deviation exactly 0.0.** The convergence
counter was mutation-verified separately (never counting, counting the wrong side of the comparison,
leaving the count stale when baselining is disabled, and hardcoding the tolerance to 0 each turned the
relevant test RED).

**Measured win.** Wall clock for `build_art_from_merged` on the synthetic well went from **16.05 s to
6.95 s (2.3x)** on the bit-identical head-to-head run above, and from 15.04 s to 7.01 s on a
best-of-three timing measured back-to-back in a single session (before and after were deliberately not
compared across machine states). The mask block itself went from 8.64 s to 0.42 s (~20x), and peak
transient allocation for the geometry from 1.53 GB to roughly 40 MB.

**Two further optimizations were measured and deliberately REJECTED.** Both are recorded because the
reasons are not obvious and would otherwise be re-proposed.

*Batching the per-cell `transform()` calls into one concatenated matrix changes the numbers.* This was
the standing suggestion, and it does not survive contact with the Savitzky-Golay stage: edge handling
fits the first and last half-windows with `scipy.linalg.lstsq`, so the number of rows in the call
becomes the number of right-hand sides handed to LAPACK, and LAPACK's blocking makes the result depend
on that count. Measured directly: 93 of 100 three-row sub-blocks differ from the same rows computed
inside a 600-row batched call, maximum absolute deviation 5.5e-12; a single row against the batch is
identical, which localizes the effect to multi-RHS blocking. The deviation is small, but it is a change
to published spectra bought for nothing, because the per-call overhead batching would remove is not
there to remove: the one 2,045-spectrum call and the 2,044 two-to-three-spectrum calls both run at
0.83-0.84 ms per spectrum. Two consequences worth flagging for the methods write-up: today's per-point
values already depend faintly on how many points a cell happens to have, and the current per-cell
grouping is therefore load-bearing for exact reproducibility.

*Parallelising the per-spectrum baseline loop is real, but it costs an architecture.* Each spectrum is
fitted independently, so parallelising **across** whole per-cell `transform()` calls — never merging
them, which keeps every Savitzky-Golay call's row grouping intact — was verified bit-identical.
Measured on the full 5,255-spectrum per-point workload: 5.69 s serial against 1.09 s with six worker
processes (5.2x), 0.66 s with twelve (8.6x) and 0.48 s with twenty-four (11.9x). The catch is Windows
`spawn`: standing the pool up costs 2.0-5.1 s one-off, which for a single build cuts the realized gain
to about 1.8x and makes a 24-worker pool a wash. It only pays as a **persistent** pool, and that is a
real architectural commitment inside a Qt app — pool lifetime, plus a `__main__` guard on the app
entry point, without which spawned children re-execute module-level code (observed for real while
probing). Deferred deliberately rather than bundled into a change whose entire claim is that no number
moved.

For the record, the remaining ~7 s is about 6 s of arPLS fitting, and there is no serial fat left in
it: building the penalized system is ~1% of a solve, the rest being the ~8.7 reweighting iterations the
algorithm requires. arPLS and `lam=1e6` were not touched.

---

## 2026-07-20 — Canonical staleness signature (full-purity `BuildRecipe`)

**Motivation.** Persistent caching of expensive derived results (the built `art`, embeddings) — the
"persist + reload, never recompute" plan to make well-switching feel instant (swap-in ≈ 12.6 s today) —
is only *safe* if a cached result is reused **exactly when its inputs are unchanged** and recomputed
otherwise. The app's old "what produced this art" fingerprint (`built_from`) was incomplete: the band
scheme was `f"{band_results_token}|bg=…|rv=…"`, a per-session generation counter that **omitted the
excluded-cell set, the preprocessing config, per-cell FL/geometry, the labels mask, and `um_per_px`**.
A cache keyed on it would serve a **stale scientific figure** (e.g. still containing an excluded cell, or
built with old preprocessing) after an exclude / re-segment / recalibrate / preprocess / FL-recompute
edit. This change delivers the *safe key* the future cache will use — no caching is built yet.

**What was implemented.** The built art is now a pure function of one explicit, frozen `BuildRecipe`
object (`src/raman/analysis/build_recipe.py`, Qt-free) holding *every* build input. `build_art_from_merged`
was refactored to read **only** from the recipe (a single `recipe` parameter). The fingerprint is
`recipe.signature()` — a canonical, mode-tagged (`band:` / `cells:`), sorted-JSON sha256 composed from
pre-stored cheap tokens: the band-content hash and labels fingerprint are computed once per *content
change* and memoized on `_state` (the band hash keyed on the generation counter, the labels hash on the
mask object identity), so the per-compare signature only recombines cheap scalars — the spectra/labels
matrices are never re-hashed on an Explore entry. Both `built_from` schemes (band + cells) route through
the one helper `recipe_from_explore_state(st, cfg)`, called on the MAIN thread by both the setter and the
autobuild comparer, so they are byte-identical for unchanged inputs (no rebuild storm). The band-content
hash was extracted into a single-source helper (`pointlist_results.band_results_content_hash`) shared by
session bundling and the signature, byte-compatible with the prior inline `session_io` block.

**Methodological decisions (affect the scientific data shown).**
- The fingerprint now **moves on every input that changes the built figure**: band-results content,
  excluded-cell set, preprocessing config **including crop enable/range**, the background-subtraction
  flag, round-view scope + per-cell round map, per-cell FL **values** (joined from `mosaic_cells`),
  per-cell geometry (`area_px`/`x`/`y`) and the labels mask (covers an outline edit that *reshapes* a
  still-present cell), and `um_per_px` (recalibration rescales area and flips the area label). A reload
  therefore can **never** show a stale figure — it recomputes after any such change.
- It is **content-derived**, not the session-local generation counter, so it is valid as a *persistent*
  cache key across a reload (the counter isn't stable across restart). The counter is used only as the
  memo-validity key for the expensive hash.
- FL is keyed by the **stable channel cid**, never the display name, so a pure channel rename does not
  spuriously invalidate the cache (no needless spectra rebuild).
- Completeness is guaranteed **by construction**: to make the build consume a new input you must add a
  `BuildRecipe` field, which automatically enters the fingerprint — a new input cannot be silently
  forgotten. A `background`-*vector* capability that the app never used (it only ever passed the derived
  mean blank) was removed in favour of a `background_on` flag; the build derives the blank internally.

**Verification.** TDD throughout. `signature()` MOVES on each input change and is STABLE across
irrelevant changes (FL reorder, display-only state), NaN-canonical, no band/cells cross-scheme collision,
setter==comparer, memoized-on-token (`test_build_recipe.py`). An AST/symtable **drift-guard**
(`test_build_recipe_purity.py`, mirroring `test_no_dangling_globals`) fails if `build_art_from_merged`
regains a loose input arg or reads a module-global outside a pure-helper allowlist — **mutation-verified**
that both assertions go RED on the corresponding regression and revert clean. The extracted band-content
hash is **byte-identical** to the historical `session_io` value (pinned by `test_pointlist_content_hash`).
Full fast suite (2092 passed) + offscreen `gui_capture` boot-check on the real 2044-cell session
(`coverage` + `perplexity_live`, both OK — the latter builds the Explore art through the recipe path
and drives t-SNE end-to-end). No caching, persistence, or reload hook was added; only `built_from`'s
value/scheme changed (verbatim-string round-trip through `RamanDataset`/`session_zarr` is unaffected).

**Post-implementation adversarial review (5-lens fan-out, findings adversarially refuted before
surviving) caught three issues, all fixed + mutation-verified:** (1) *important, real correctness bug* —
the labels-hash memo keyed on `id(labels)`, which CPython's `obmalloc` can alias to a freed array's
address, so after an outline reshape (which replaces `st['labels']` but triggers **no** rebuild — the
"explicit rebuild backstop" I'd claimed does not exist for the cell draw/redraw/delete path) the memo
could return a **stale** fingerprint and the Explore-entry comparer would skip the rebuild, showing
pre-edit cell geometry. Fixed to hold a strong reference and validate by identity (`is`), which pins the
address so no alias is possible. (2) *important, guard hole* — the AST drift-guard only scanned the
function's own symtable scope, but PEP 709 keeps generator-expression/lambda scopes separate (and this
function's dominant idiom is genexprs), so a future forgotten-input read inside a genexpr would evade it;
fixed to recurse into child scopes (genexpr + lambda mutations now both go RED). (3) *minor* — a migrated
static test matched any `.signature()` call in `_maybe_autobuild`, satisfied by the band branch alone;
tightened to require both comparers.
## 2026-07-20 — Phase-2: the Experiment tab wired into the app (mode + container swap)

**Motivation.** Phase-1 built the multi-well `Experiment` container, the active-well swap orchestration
(`session/experiment.swap_active`), and its live adapter (`app/well_swap.WellSwapDriver`); Phase-2 Task 2
built the tab UI (`app/experiment_panel.py` — a clickable 24-well plate, a cascade metadata inspector,
and an acquired-count status line). Nothing yet connected that UI to the running app. This change wires a
new central-swap **Experiment** mode into `napari_explorer.main()` so the plate is reachable from the
menubar and clicking a well drives the real active-sample swap.

**What was implemented.**
- A module-level factory `_make_experiment_controller(...)` (beside `_make_analysis_panel_controller`)
  holding the mode's `switch()` / `build_widget()` / `on_open_well()` closures. Keeping the closure
  bodies out of `main()` is deliberate: `main()` sits at the CI function-length ceiling.
- `main()` wiring (net-minimal): the **Experiment** `ModeSpec` is inserted **first**, so the menubar now
  reads **File · Experiment · Targeting Setup · Explore · Results**; a matching `ModeStyler` tuple bolds
  it when active; and `router.register("Experiment", …, kind="central")` makes it a full-window
  central-swap mode like the others.
- `on_open_well(well_id)` ensures both windows are built, then calls
  `swap_active(exp, well_id, driver)`; on a guarded abort (`None` — a dirty-decline or a save-timeout) it
  leaves the active well and mode untouched, otherwise it routes to Targeting Setup so the operator lands
  on the freshly-materialized well.

**Methodological decisions.** *(No effect on the quantitative/spectral data — this is app-shell wiring;
the swap itself reuses the proven, contamination-guarded single-session load path from the Phase-1 M2
entry below, which is where the data-integrity reasoning lives.)*
- **1-well bootstrap, derived lazily.** Per the Phase-2 plan (milestone: plate + inspector + status +
  active-well switch), the container is bootstrapped as a **1-well** experiment (well `A1`) via
  `import_legacy_session(<current session bundle>)`. Because no session is loaded at construction time, I
  derive it **lazily** through a holder keyed on `session_io._current_session_path` rather than capturing
  a bundle once at startup — so a later *Open Session* is reflected, and before any load the plate shows
  an empty 24-well grid (nothing acquired → *Open* disabled). This is a real deviation from the plan's
  literal "construct at :1283" and the more robust reading of its intent. Multi-well plate authoring
  waits for the on-disk plate index (M3).
- **CI length gate ratcheted +3 (793→796), deliberately.** The net-minimal call-site cost of the wiring
  (one ModeSpec + one styler tuple + a compact factory construction + one register) grew `main()` from
  788 to 796 lines. The available offsetting extractions were judged higher-risk than an honest ratchet:
  the session-menu closures late-bind `_mode_router` (an ordering entanglement), and `_results_token` /
  `_compute_results_snapshot` sit on the correctness-sensitive Results-window-reuse path. Per the plan's
  own guidance ("ratcheting a self-imposed gate for a real feature is acceptable when a clean extraction
  isn't available — don't contort the code to avoid it"), I raised `MAX_FN_LINES` to 796 with an
  explanatory comment. `main()` remains the global longest function; the next is
  `targeting_window.open()` at 742.

**Verification.** Strict TDD for the factory: five headless unit tests (fake deps, offscreen Qt) written
red first, then green — keyword-only signature, `build_widget()` returns a `QWidget`, `switch()` enters
Experiment mode, and `on_open_well()` routes to Targeting Setup on a successful swap but stays put on a
guarded abort. A static guard test pins the wiring that `main()` can't exercise without booting: the
Experiment `ModeSpec` precedes Targeting Setup and the register/styler entries are present. Scoped suite
green: `test_mode_wiring`, `test_codebase_metrics`, `test_no_dangling_globals`, `test_self_attrs_exist`,
`test_napari_explorer_helpers` (43), plus `test_experiment_panel` + `test_well_swap` (22) unaffected. The
offscreen `gui_capture` boot-check (this is a construction change) is run by the coordinator.

---

## 2026-07-20 — Phase-1 M2: active-well swap orchestration (contamination-guarded)

**Motivation.** The multi-well Experiment container needs to switch the *active* well by reusing the
proven single-session load path in place (mutating the one shared `AppState`), **without** contaminating
the destination well — no stale named groups, no in-flight worker applying well-A's result onto well-B,
no race with an in-flight save. A two-persona design review found the naive version would ship two
production-only contamination bugs invisible to the synchronous test harness; both are fixed here.

**What was implemented.** A pure orchestration `swap_active(exp, well_id, driver)` (in
`session/experiment.py`) over an injected `driver` protocol, so the exact call order and the two abort
guards are unit-testable with no Qt. Each `WellHandle` gained a `handle_transient` field carrying that
well's Explore view+group snapshot across a swap. The real adapter `WellSwapDriver` (new
`app/well_swap.py`) binds the protocol to the live `TargetingWindow` + `ExploreWindow`. The swap:
dirty-guard (confirm; decline aborts) → block on any in-flight save → quiesce in-flight compute workers →
snapshot the outgoing well onto its handle → load the destination bundle → restore the destination's own
snapshot → advance the active pointer. It returns a swap-out/swap-in millisecond split (swap-in — the
reload — dominates). A manual `scripts/bench_swap.py` times a self-swap on a real session.

**Methodological decisions.** These bear on *which cells and named groups a user sees per well*, so they
are scientific-integrity relevant even though no computed quantity changes. (1) **The destination art is
fully built before any state is restored.** In production the load kicks an *asynchronous* band-build
whose apply-step wipes `_groups`/`_gated`/`_gate`; restoring right after the load returns would be erased
by that trailing build. The adapter's `load` therefore runs the load *then* forces a **synchronous**
rebuild, whose inline apply supersedes the pending async one and does the wipe before the restore. (2)
**Worker quiesce cancels the band-build through a dedicated `cancel_build()`** that also clears the busy
flag (a bare group-cancel would strand it and make the destination never rebuild), plus a group-cancel of
the five grouped compute workers (embeddings, ask, group-stats, field-reconstruction, shape-clusters). A
static guard test enumerates every worker call-site and asserts each is quiesced or documented-safe, so a
newly added worker cannot silently contaminate a swap. (3) **The mid-save wait pumps the Qt event loop**
(the save's `_saving` flag clears in a main-thread queued callback, so a blocking wait would deadlock) and
**aborts the swap on timeout** — the app never swaps into a half-written well. (4) Excluding a cell and
every other data-integrity choke-point is untouched; the swap reuses the verbatim load path.

**Verification.** Headless: pure-orchestration call-order + both abort guards (fake driver); adapter unit
tests; a pumped-vs-timeout save-wait proof; an **asynchronous** guard on a real offscreen `ExploreWindow`
proving a restored named group survives the trailing async build (the case the sync harness cannot catch,
warming numba on the main thread first); and an offscreen swap round-trip proving no A→B group bleed and
that A's groups return on swap-back. Mutation-verified: dropping the dirty-guard reddens the decline test;
dropping the forced-synchronous rebuild reddens both the restore-survives and load-order tests. Scoped
suites (`test_experiment`, `test_well_swap`, `test_explore_window`) green.

---

## 2026-07-20 — Phase-1 M2: the active-well swap, with cross-well contamination guards

**Motivation.** The multi-well platform must let a scientist switch which well is "active" and have the
existing Targeting/Explore/Results views follow — without one well's analysis silently bleeding onto another.
A design review verified that the app already keeps exactly one shared in-memory session state and reloads
into it, so a swap can reuse the existing load path (materialise the destination well in place); the risk is
not memory but **contamination**.

**What was implemented (machinery only — not yet wired to a user-facing tab; that is Phase 2).** A pure
swap orchestration (`session/experiment.swap_active`) over a small injected "driver" protocol, plus the real
adapter (`app/well_swap.WellSwapDriver`) binding it to the live windows. The sequence: dirty-guard → wait for
any in-flight save → cancel in-flight compute → snapshot the outgoing well's transient view/group state →
load the destination well → restore its snapshot → activate.

**Methodological decisions (these protect the data a scientist sees).** Two contamination bugs the design
review caught, both guarded and regression-tested:
1. **Restored groups can't be silently wiped.** Loading a well kicks an *asynchronous* rebuild that would fire
   *after* the restore and clear the named cell-groups/gate. Named groups are a real analysis input (they feed
   Group Stats), so this would let well A's grouping vanish or well A's data linger on well B's screen. The
   swap forces a *synchronous* rebuild so the destination art is fully built (and cleared) *before* the
   restore — the restore is now the last word.
2. **In-flight calculations can't land on the wrong well.** A background computation (spectra-build, embedding,
   Group Stats, Ask, field reconstruction, shape clusters) started on well A is cancelled on swap so its result
   never applies to well B; a static guard test enumerates every background worker so a newly-added one cannot
   silently escape this. Cross-well cell-group/gate bleed is prevented by snapshotting per well.

**Verification.** 59 co-located tests, including an *async-mode* test (not just the deterministic inline mode)
that reproduces the wipe race and proves the restored groups survive — mutation-verified RED when the
synchronous-rebuild fix is removed. End-to-end on the real 1.6 GB session (`scripts/bench_swap.py`, native
GL): the swap completes correctly. **Measured cost: swap-in ≈ 12.6 s**, swap-out ≈ 0 ms — correct but not
yet smooth. That latency is the motivation for the next step (persistent, staleness-keyed caching of the
built art/embeddings so a revisit reloads rather than recomputes).

> **CORRECTION (2026-07-20, later the same day).** The parenthetical originally read "(re-load + re-preprocess the whole well)".
> **That is wrong: the 12.6 s contains no re-preprocessing at all.** `bench_swap.py` performs a *self*-swap,
> and the rebuild is gated on `recipe.signature() != art["built_from"]`, so reloading identical content
> reproduces an identical signature and the rebuild short-circuits (measured: 11 ms). The 12.6 s is the
> session **load** alone. Re-measured with the two steps timed separately on the same session: a real
> cross-well swap costs **load ≈ 13.2 s + rebuild ≈ 23.1 s ≈ 36.3 s**, ~3x the figure quoted here. Both
> halves are large, so neither "cache the art" nor "target the load" is the whole answer. See
> `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md`.

---

## 2026-07-20 — Phase-1 prep: the data-model spine now actually reaches the analysis art

**Motivation.** A design review of the forthcoming multi-well "Experiment container" verified against the
code that the Phase-0 spine columns, though correctly stamped at the ingest choke-point, were **not reaching
the object every analysis panel reads.** The Explore window builds its analysis art (`self._art`, a
`RamanDataset` read via `get_art()` by Group Stats, Ask, Results, the heatmap and field-reconstruction) on a
separate path that synced only the 13 legacy keys; the new spine keys landed in a sibling object no analysis
panel consumes. So any future pooled/cross-well analysis would have silently seen `batch_id`, identity, and
the raw spectra as `None`.

**What was implemented.** Two small, additive corrections. (1) The Explore art-build now copies the six
ingest-emitted spine/raw keys — `batch_id`, `experiment_id`, `well_id`, `spectra_raw`, `point_spectra_raw`,
`wn_raw` — onto `self._art` **in place** (never rebinding it, because Results holds it by identity), sourcing
them from the round-filtered output so they stay aligned to the on-screen cells. (2) A guard in the
round-view filter: the native raw wavenumber axis `wn_raw` is a shared axis, not a per-cell array, and is now
protected from positional masking — closing a latent case where a well with exactly as many cells as
wavenumbers (plausible for a dense well, ~668) would have had its raw axis silently corrupted on a
round-filtered view.

**Methodological note (affects the data).** These make the first-class raw spectra and the composite-key
identity genuinely available to the analysis layer, which is the prerequisite for the per-point / number-of-
spectra studies and honest pooled statistics. No published number changes today (nothing consumes the spine
yet, and the app path still supplies placeholder identity), but the plumbing is now correct end-to-end.

**Verification.** Two new headless Explore tests assert the spine/raw keys reach `get_art()` and stay
round-aligned; a new round-filter test pins the `wn_raw` protection in the collision case. Both are
mutation-verified (removing the fix turns the guarding test RED). Full fast suite green.

---

## 2026-07-20 — Experiment/plate Phase-0 foundations: the per-cell data-model spine

**Motivation.** The app is moving from a single-document tool (one saved session = one implicit
sample) toward a plate-based, multi-sample platform. Before any of that UI can exist, the *data model*
has to carry the structure that pooled, multi-sample, statistically honest analysis will need — and
several of those columns are impossible to reconstruct after acquisition, so they must be laid down
first. This entry records the "foundations-first" layer: the plumbing, deliberately with no user-facing
tab yet. (Design and the accepted decisions are in
`docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md`; the executed plan is
`docs/superpowers/plans/2026-07-20-phase0-foundations-plan.md`.)

### What was implemented

Two independent tracks, built in parallel and merged.

- **Menubar mode-wiring extracted** out of `napari_explorer.main()` into `app/mode_wiring.py`
  (`ModeSpec` + `build_mode_actions` + a delegator table). This is purely structural: it drops
  `main()` from the CI function-length ceiling (793 lines, zero headroom) to 788 with room to add the
  future Experiment tab as a one-line entry. Menu order and mode dispatch are behaviour-identical.
- **The per-cell data-model spine.** The typed `RamanDataset` contract grows from 13 to 22 keys, and
  every new column is stamped at the single ingest choke-point `analysis_ingest.build_art_from_merged`
  (so it appears identically on fresh acquisition and on session load):
  - `batch_id` — a per-cell batch label (new pure module `analysis/batch_grouping.py`);
  - `experiment_id` / `well_id` — the identity half of the eventual composite `(experiment, well, cell)`
    key;
  - `sample_meta` — an open dict of N per-cell metadata columns (generalizing the single `gate_group`
    label into arbitrary recorded/derived variables);
  - `spectra_raw` / `point_spectra_raw` — first-class **raw** per-cell and per-point spectra;
  - `point_xy` / `point_region` / `point_fl` — reserved (empty) per-point slots.

### Methodological decisions (these touch the quantitative data)

- **`batch_id` is *derived*, never typed by hand.** It is computed from each cell's acquisition-session
  `acq_date` (the operator-confirmed measurement date in `core/acquisition_session.py`) and reconciled
  with the already-shipped `round_id`. The distinction is deliberate and load-bearing for later
  statistics: a *round* is a measurement **visit** (a day the coverslip went on the scope; re-acquisition
  cells accumulate in the same well tagged by `round_id`), whereas a *batch* is an independent **prep**.
  Cells sharing an `acq_date` are grouped into one batch; a legacy/unknown well is a single `"batch0"`.
  **This is a deliberate Phase-0 *placeholder*, not yet a biological batch, and it is not the honest
  leave-one-batch-out unit.** An `acq_date` grouping is isomorphic to a measurement *visit* (`round_id`),
  so for a re-acquired well — one prep imaged on two days — it would *over-split* a single prep into two
  labels; treating those as independent batches in a leave-one-batch-out split would leak (the held-out
  "batch" shares the prep). A true biological batch needs the plate's Seed/prep event, which lands in
  Phase 1; only then does `batch_id` become the honest generalization unit. **The mechanism is also not
  wired into the running app yet** (the sole `build_art_from_merged` caller passes no `sessions=`), so
  production `batch_id` is uniformly `"batch0"` — which is the *correct* single-batch state for the
  current single-prep dataset. **Nothing gates on batch count:** single-batch modelling stays fully
  allowed (`n_batches()` is exposed only so a later advisor can *label* a single-batch result
  "within-batch / optimistic," never to block exploration).
- **Raw per-point spectra are now first-class and never collapsed to the mean.** The raw per-cell mean
  (`spectra_raw`) is captured *before* preprocessing, and each raw per-point spectrum
  (`point_spectra_raw`) is captured from the background-subtracted block *before* the preprocessing
  transform, keyed identically to the preprocessed `point_spectra`. This is what makes two planned
  studies possible: how model performance varies with the *number* of spectra per cell, and the
  per-point-FL vs. cell-level-FL comparison (the reserved `point_fl`/`point_xy` slots). Note the raw
  already lived in `band_results`; this surfaces it into the typed analysis contract so nothing is lost.
- **Additive and round-trip-lossless.** Every existing consumer reads `art[...]`/`art.get(...)`, so the
  new keys are invisible to them (the same reasoning by which `round_id` was previously added). Every new
  per-cell array (`batch_id`, `spectra_raw` rows, each `sample_meta` column) is length-checked in
  `RamanDataset.validate`, so the `validate_or_raise` choke-point still refuses a misaligned dataset.

### Verification

Test-driven throughout. The spine's pure logic has 53 co-located unit tests
(`batch_grouping`/`raman_dataset`/`analysis_ingest`), including a doubler-preprocessor test proving
`spectra_raw` is genuinely pre-preprocessing while `spectra` is transformed, and a mutation check
confirming the `batch_id` length guard goes RED when removed. The full fast suite passed
(**2003 passed, 41 skipped**) on the integrated branch, and — because the fast suite never boots the app —
the real offscreen GUI harness (`gui_capture --scenario coverage`, native platform + real GL, on a
1.6 GB acquired session) booted the app, built the menubar and all panels, and produced the coverage
capture cleanly, confirming the mode-wiring refactor did not break the panel build.

---

## 2026-07-20 — Shape clustering, phase 2: the Shape Clusters tab

**Motivation.** Phase 1 built the analysis; nothing could see it. This adds the Results sub-tab that
runs it and shows the answer — including, importantly, the answer "these cells do not divide into
classes", which for a monoculture is the expected outcome and has to look like a result rather than a
failure.

### What was implemented

`analysis/shape_clusters_panel.py`, wired in as the last tab of the Results `QTabWidget` via one
delegator in the existing panel-controller factory. 24 co-located tests. View only: nothing is
promoted to a grouping variable yet.

### Presentation decisions that carry scientific weight

**The legend of drawn prototypes comes first, above the scatter.** A screenshot of the top of the
panel should be a complete result. The glyph row answers "what shapes are in my well" — each card
shows the medoid outline (a real cell, not a reconstruction), the EFD-median dashed behind it, the
10th/90th percentile shapes as a spread band, the class name, n, median area, the two headline
descriptors and the bootstrap Jaccard. The embedding scatter is evidence for that, not the headline.
Cards are ordered by ascending elongation, so the row reads left-to-right as round → spindly and the
ordering itself carries information.

Shape is therefore also the **redundant channel for colour**: no class is distinguished by colour
alone. The palette is a reordering of the existing cluster palette rather than a new one, chosen so
red does not appear until k = 7 and is never adjacent to green. (A first ordering only *delayed* the
collision, placing them at positions 4 and 5 — still neighbours. The test caught it.)

**Every refusal states its reason.** No segmentation, too few cells, a continuum, a stale result:
each renders the sentence that justifies it, and disabled controls carry a tooltip. A greyed control
with no explanation is indistinguishable from a bug, and in this feature several of the refusals are
the scientifically correct outcome, so they must not read as breakage. The stale state keeps the
glyphs on screen for comparison rather than blanking the panel.

**Promotion is two-tier, matching the gates.** The structure gate is a wall with no override — a
continuum reported as classes is the failure mode the whole feature exists to prevent. Per-cluster
stability and the sample-size floors are warnings that travel with the result instead. Nothing is
actually promoted in this phase, and the button says so rather than being silently dead.

### Two wiring constraints, both load-bearing

The tab is appended **last**. `_results_tab_state["top"]` is a raw index with no index-to-label
mapping anywhere in the repo, so inserting mid-order would silently change which tab "reopen where
you left off" restores.

The tab is **not** gated on the no-Raman guard. Shape classes come from outlines, so a segmented well
with no band results yet is this tab's primary use case — precisely the state that phase 0 had to
restructure `AnalysisPanel.build()` to allow.

### Threading and caching

The whole compute runs in one `qt_worker` task over a deep-copied snapshot taken on the main thread,
with determinate progress and real cancellation; the worker touches no Qt and no live AppState.
Results are cached by the **outline signature**, reusing `sample_pts_cache.seg_signature` verbatim
rather than inventing a second geometry hash — that module documents that a coarser digest
double-rounds the persisted values and disagrees ~19 %/cell. Keying on the outline rather than the
cell id is what makes the cache correct: the redraw path mutates a cell's outline in place under a
stable id, so an id-keyed cache would serve stale features for a redrawn cell for the rest of the
session, and the same signature drives the amber "segmentation changed" bar.

### Verification

24 tests asserting on the **strings** the panel shows, not merely on widget existence, since "the
refusal explains itself" is the actual contract. Plus the structural gates, and the headless boot
check — which is not optional here, because a green fast suite never boots the app and a
widget-wiring mistake can crash the panel build while every unit test passes.

One testing note worth recording, because it produced two false failures: `isVisible()` is `False`
for *any* widget whose top-level window was never shown, so it cannot distinguish "the panel hid
this" from "there is no window on screen". `isHidden()` reflects the explicit `setVisible(False)` the
panel actually makes, and is the right query in an offscreen test.

Labels follow the repo's Title Case UI gate, which is an operator preference recorded in the codebase
and overrides the sentence-case wording used in the design spec.

---

## 2026-07-20 — One cell across a tiling seam was counted twice, with two wrong areas

**Motivation.** Found while checking a claim made in passing during the shape-clustering
verification pass: that `touches_border` only catches the outer mosaic frame, so cells truncated at
*internal* block seams slip through. Following that up turned out to expose a much more consequential
defect one level down, in the segmentation itself, entirely independent of shape clustering.

### The defect

`segment_mosaic` cannot segment a gigapixel mosaic in one pass, so it runs Cellpose on overlapping
blocks and de-duplicates cells that straddle seams by the standard **centroid-in-core** rule: each
block owns a non-overlapping core plus a halo, and a detected cell is kept only if its centroid falls
inside that block's core. Exactly one core can contain a given point, so each cell is kept once.

That rule is correct **only when the centroid it is applied to is the cell's real one.** Cells are
clipped by the read region, and clipping pulls the measured centroid away from the cut. For a cell
longer than about twice the halo, the shift is enough to drag the fragment's centroid across into the
*neighbouring* core — so both blocks keep it, and one cell enters the cell table as two, each with a
partial area.

Reproduced and bounded. A 20 × 100 px bar across a seam at margin = 20 returned as two cells of
1400 px against a true area of 2000; the fragments *sum above* the truth, because the halo overlap is
counted twice. Swept, the threshold is exactly **2 × margin**: correct at 40 px with margin 20,
duplicated at 60; correct at 80 with margin 40, duplicated at 100.

**Not hypothetical for this project.** The app sets `margin = max(128, round(diam))`, so the trigger
is a cell longer than roughly 256 px straddling a seam. Round Huh7 are comfortably safe. Spindly
pHDFs at typical brightfield magnification are not.

Nothing downstream could detect it. Cell ids stay contiguous, the areas are individually plausible,
and each fragment feeds per-cell area everywhere it is used — the Explore area × FL gating plot,
`art["area"]`, results snapshots — and is *independently targeted for acquisition*, so the same
physical cell could be measured twice under two different ids at two different stage coordinates.

### The fix, and the two wrong versions of it before this one

The centroid-in-core test is now applied only to cells **not cut by the tiling**: a label whose bbox
reaches a read-region edge that is not a mosaic edge is a fragment, and its centroid is not evidence
of anything. Cells clipped by the outer frame are genuinely truncated by the specimen rather than by
us, and keep the old behaviour.

A cell larger than the halo is clipped in *every* block that sees it, so rejecting fragments outright
would lose it entirely — a silent error of its own. One representative per real cell is recovered and
tagged `truncated`, so a consumer can tell that its area and outline describe part of a cell.

The interesting part is how the grouping had to be done, because the first two attempts were wrong in
ways that only a neighbour reveals:

1. **Bounding-box intersection is not object identity.** Dropping a fragment because its bbox
   overlapped any kept cell's bbox meant a small unrelated cell sitting inside a long fragment's bbox
   deleted the fragment that best represented the real cell — after which the surviving end fragments
   no longer overlapped *each other* and were all recovered. One cell returned as several: the very
   double-count the change was written to eliminate, now conditional on the neighbourhood instead of
   on cell length.
2. **The same proxy silently deleted whole cells.** Two parallel diagonal cells never touch, but
   their axis-aligned bboxes intersect heavily; the greedy suppression kept the larger and dropped
   the other. A real cell absent from the cell table — never targeted, never acquired, missing from
   every count — behind a contiguous 1..N id sequence that looks perfectly healthy.

Both failure modes are worst for precisely the cell type that motivated the work. A spindly cell is
diagonal, so its axis-aligned bbox is mostly empty space and intersects its neighbours' constantly; a
round cell has a tight bbox and is largely unaffected. A bbox proxy is therefore not merely imprecise
here, it is *biased against the population of interest*.

Identity is now **shared pixels**: fragments of the same cell are seen from adjacent blocks whose read
regions overlap by the halo, so within that strip both contain the same pixels, and different cells
never do. A fragment is credited to a kept cell only when the kept cell's bbox *contains* it — a
complete cell's bbox contains its own clipped view, while a cell that merely sits inside a fragment's
bbox does not contain the fragment.

3. And one more, found while fixing those: **identity is transitive and the relation is not
   complete.** A cell long enough to span several blocks yields end fragments that share no pixels
   with each other, only with the middle one, so a greedy pass against accepted representatives still
   returned it as two. Grouping is now connected components over the shares-pixels relation.

### Why the original tests missed all of this

Every seam test placed the straddling cell **in isolation**, and the only multi-cell test contained
no clipped cell at all. So no test ever put a fragment and an unrelated cell in the same
neighbourhood — which is the realistic case, and the only configuration in which any of these three
defects can appear. That is the generalisable lesson: a de-duplication rule cannot be tested on one
object, because de-duplication is precisely about telling two objects apart.

### What this means for existing data

Wells segmented before this change may contain duplicate entries for long cells crossing block seams,
each with a partial area. The duplicates are not distinguishable after the fact from the cell table
alone; the signature is two cells with adjacent bounding boxes meeting at a multiple of the block
size, whose areas sum to more than a plausible single cell. Any per-cell **area** from such a well
should be treated with the same suspicion as the stale-mask entry above recommends, and if both
duplicates were targeted, two acquisitions that appear to be different cells may be the same cell.

### Verification

21 seam tests. Mutation-proved twice over: reverting to the unconditional core rule turns 8 RED, and
reverting either identity rule to bbox overlap turns 3 RED. The controls are the load-bearing part —
small seam-adjacent cells must keep their *exact* area and no truncation tag (so "drop everything near
a seam" fails), mosaic-edge cells must not be treated as fragments (so "tag everything clipped"
fails), and a field of ordinary cells must preserve both count and total area exactly. Also covered:
the four-block corner, a cell spanning four blocks, a dense field of interleaved diagonals, contiguous
ids after recovery, and that neither internal scratch key reaches the cell table.

### Three wrong fixes, and why the fourth one stops trying

The first version of this fix was reviewed three times, and each round found it still broken. All
three failures were the same mistake in different clothing: using a **geometric proxy for object
identity** when deciding which fragments belong to the same cell.

* **bbox intersection** — an unrelated cell sitting inside a long fragment's bounding box suppressed
  the fragment that best represented the real cell, after which the surviving end fragments no longer
  overlapped each other and were all recovered. One cell returned as several. Separately, two
  parallel diagonal cells, which never touch but whose axis-aligned boxes intersect heavily,
  collapsed into one.
* **bbox containment**, with a pixel of slack — worse than the bug it replaced. A fragment's box by
  definition *reaches* its block's read edge while a complete cell stops at least a pixel short, so a
  single pixel of tolerance was exactly enough for an unrelated kept cell to swallow a fragment. The
  original defect at least left the cell present and detectable by its half area; this deleted it
  outright behind a contiguous 1..N id sequence.
* **intersection-over-union inside the bounding-box overlap window** — degenerate, and wrong in
  *both* directions at once. The window shrinks in step with the overlap, so two cells that merely
  touch score 1.000 and merge, while a thin diagonal process with 2 px of run disagreement scores
  0.204 and splits. No threshold fixes both.

Two things are worth recording beyond the individual errors. First, **each calibration was an
artifact of a fixture production could not produce.** The IoU thresholds were measured on fragments
whose bounding boxes were declared by hand; real ones come from `find_objects` and are tight around
the mask, and re-measuring with tight boxes moved the "touching cells" figure from 0.037 to 1.000.
The number was real; the setup was not. Second, **the whole test file drove every block from one
shared ground-truth array**, so the two segmenter runs always agreed exactly — and cross-run
disagreement is the entire difficulty. Thirty tests were green over two blocking defects.

The underlying problem is instance matching across two *independent* segmentation runs on different
crops, which is a genuinely hard problem in tiled segmentation and not one to solve with a heuristic
invented in passing. So this version does not attempt it.

### What the fix now does

The part that was always sound is kept: **the centroid-in-core rule is applied only to cells that are
not cut by the tiling.** That alone removes the duplicate, which was the original defect, and it
needs no cross-block identity — a cell complete in some block has a real centroid, and exactly one
core contains it.

A cell that *no* block saw whole — one larger than the halo — is now **reported rather than
reconstructed**. It is absent from the cell table, and a warning names how many were lost and the
halo size, which follows the cell-diameter setting and is therefore something the operator can act
on. Losing a small number of oversized cells visibly is strictly better than silently duplicating,
merging or deleting them, which is what all three clever versions actually did.

The honest cost: a cell longer than about twice the halo that straddles a seam is not measured. With
`margin = max(128, diam)` that means cells over roughly 256 px. Round Huh7 are unaffected; a long
spindly pHDF crossing a seam could be. Raising the diameter setting raises the halo with it.

The proper fix, for whenever it is worth doing, is to remove the need for matching rather than to
improve the matching: re-read a crop centred on the fragment, padded past the cell, and segment
*that*. The cell is then complete within a single run, so no cross-block identity is required at all,
and deduplicating those results is easy because two re-segments of one cell give the same centroid to
within a pixel. That deserves its own design and review, not a fourth metric bolted onto this one.

---

## 2026-07-20 — Shape clustering, phase 1: outline descriptors, and a structure gate that actually rejects a continuum

**Motivation.** Herb's cells show visibly distinct morphologies — round Huh7, spindly pHDFs, and
within each line a spread that may reflect real state (spreading, stress, senescence, division). Yet
the only morphology number that currently reaches analysis is the scalar `area`. We want three
things: an unsupervised answer to "how many distinct shape classes are in this well", *including the
honest answer "none, this is a continuum"*; a first-class `{cell_id: label}` grouping variable that
the existing stats machinery can compare on fluorescence or Raman spectra; and inspectable classes —
a drawn prototype outline with an automatically-derived descriptive name. Beyond the plot, a shape
class is a candidate covariate and stratifier for the virtual-staining models: if Raman→stain
prediction differs in spindly versus round cells that is a finding, and if the classes turn out to be
a proxy for cell area, focus, or hand-editing, that is a confound that must be surfaced rather than
buried.

This entry covers the pure analysis layer. The Results tab, persistence, and the grouping-variable
wiring follow in later phases.

### What was implemented

Three Qt-free modules with co-located tests: `raman/imaging/shape_descriptors.py` (contour
acquisition, arc-length resampling, elliptic Fourier descriptors and their invariants, five
interpretable scalars, two quality gates, medoid prototypes), `raman/analysis/shape_clustering.py`
(scaling, block weighting, PCA, the structure gate, k selection, bootstrap stability, descriptive
naming, and a persisted fitted transform), and `raman/analysis/shape_confounds.py` (an inferential
test of a continuous variable across groups, covariate contingency with Cramér's V, per-cell
covariate extraction, and a size-leakage report). 117 tests.

Ahead of them, three no-behaviour-change refactors: the embedding scatter was lifted out of the
clustering panel into `analysis/embedding_scatter.py` so a second panel can reuse the Results
selection spine, `AnalysisPanel.build()` was restructured so the tab widget always exists (its old
short-circuit would have blocked the shape tab in exactly its primary use case — a segmented well
with no band results yet), and the CI function-length ceiling was ratcheted 827 → 793.

### Methodological decisions

**The stored outline polygon is the sole source of shape.** `segment_mosaic` is block-streaming and
never builds a full label array; `state["labels"]` is *always* a reconstruction from these same
outlines via `fl_channels.outlines_to_labels`, whose rasterization is documented last-writer-wins on
overlap. There is no flag distinguishing an original mask from a reconstruction, and — found during
this work and filed separately — nothing ever clears the key, so a re-segmented well can hold a mask
keyed to the *old* cell numbering. Where a raster is genuinely needed (solidity; the perturbation
gate) exactly one cell's polygon is rasterized into a local bounding box, never the shared array.

**Two lossy upstream steps are recorded and mitigated, not assumed away.**
`segment_mosaic._cell_outline` keeps only the longest `find_contours` ring — holes and secondary
components are discarded — then applies `approximate_polygon(tolerance=1.0)`, Douglas–Peucker at 1 px,
which removes exactly the high-frequency boundary detail that perimeter-like descriptors depend on,
and removes it in a size-dependent way. Outlines are re-serialized to CSV at 2 decimal places, a
precision that is load-bearing: it is shared with `sample_pts_cache.seg_signature`, whose docstring
records that a coarser digest double-rounds the CSV values and disagrees ~19 %/cell. The mitigations
are arc-length resampling and wrapped smoothing, both verified rather than asserted (below).

**Rotation invariance via the complex phasor formulation, replacing Kuhl–Giardina phase alignment.**
The classical start-phase estimate is undefined as the first harmonic ellipse approaches a circle —
that is, for every round Huh7. Measured on 200 near-circles with 2 % radius noise, sd(psi) = 0.850
rad, spanning nearly the full range; that noise randomly rotates every higher harmonic, inflating
round cells' descriptor variance and manufacturing spurious "Round A / Round B" classes. The shipped
formulation scores max per-column sd = 0.0063 on the same inputs.

The obvious repair — phase differences `cos(phi_n − n·phi_1)` — is *not rotation invariant*, and this
was caught by prototype before any of it shipped. Rotation acts on the **left** of the coefficient
matrix while a start-vertex shift acts on the **right** by `R(n·tau)`, so under a rotation theta the
difference picks up `theta·(1 − n)`; measured error under a 37° rotation was 5.6e-02. Writing
`z(t) = x + iy = Σ [p_n e^{int} + q_n e^{−int}]` turns every nuisance transform into a pure phase
factor, and the shipped columns — `|p_n|`, `|q_n|`, and the real and absolute-imaginary parts of
`w_n·conj(w_1)/|w_1|` where `w_n = p_n q_n` — are invariant to all of them while retaining the
relative-phase information that magnitudes alone discard. Verified exact to 1e-15 for translation,
scale, rotation, start vertex and reflection when no interpolation intervenes.

**Harmonic 1 is retained.** The planning draft called it constant and proposed dropping it. Under
Kuhl–Giardina normalization A1 = 1 and B1 = C1 = 0 (verified to 1e-32), but D1 is the first ellipse's
aspect ratio and is among the most informative single numbers available: 1.0000 / 0.5869 / 0.3252 /
0.1704 for aspect 1:1 / 2:1 / 4:1 / 8:1, strictly monotone. A test checking only A1/B1/C1 would have
passed while silently certifying its loss.

**Reflection invariance was adopted** as a sign convention. No biological chirality is under test, it
costs zero descriptor dimensions under the phasor formulation, and without it a mosaic axis flip
would re-cluster the whole well and a shape plus its mirror could appear as two classes.

**Scale invariance plus one separable size column, default OFF.** Every descriptor is dimensionless
except a single optional `log10_area_px`. Area is a downstream *response* variable and an ML
stratifier, so including it would contaminate every shape-class comparison and reduce the confound
panel's headline row to a disclaimer; with it off, "do the classes differ in size?" is a clean,
testable question. The pipeline never reads `um_per_px` — it is unpersisted, is a routed AppState
field that can only be set to None, and is forcibly cleared when a committed well is reopened —
and `log10(area_px)` is monotone in `log10(area_µm²)` up to a constant the scaler removes.

**RobustScaler and variance-equalized block weighting.** `log10_area_px` and `elongation` have heavy
right tails from debris and doublets that would dominate every Euclidean distance under a mean/SD
z-score. Nothing else in this codebase's clustering scales anything, because spectra are commensurate
across channels; these features are not. Blocks are scaled to unit *total variance* rather than by
`1/sqrt(p)`: when a block's columns are correlated — the roughness scalars move together — its
effective dimension is far below its column count, and `1/sqrt(p)` over-shrinks it.

**"No clusters" is a first-class result, and the gap test alone does not deliver it.** This was the
central finding of the phase. Built as specified, the gap test passed *everything*: a realistic
continuum, an explicit 1-D curve, and genuine three-class mixtures all scored p = 0.0244, the floor
for the number of null draws used. The cause is structural rather than a coding slip — a gap test
detects departure from a **uniform** reference, and any continuum with curvature departs from
uniform. Cell shape descriptors are exactly that shape: a handful of biological parameters varying
smoothly, tracing a curved manifold in a 29-column space.

The structure verdict is therefore a **conjunction**. The second leg targets the real question — is
this boundary a valley, or a cut through one cloud? Each cluster *pair* is projected onto its
centroid-joining line, and a two-component Gaussian mixture is compared against a one-component fit
by BIC on that projection, normalized per cell so one threshold works at any sample size. Calibrated
across four continuum seeds and three mixture seeds: continuum 0.027 / 0.186 / 0.302 / 0.365 versus
genuine classes 4.023 / 4.451 / 4.678 — an 11× gap with nothing in between, and the threshold sits
near the geometric midpoint. The check **qualifies k during the sweep** rather than only vetoing the
final answer, which matters: on a clean three-class fixture at n = 120, silhouette-argmax prefers
k = 4, splitting one true class into 25 + 15 with a pairwise separation of 0.12. Disqualifying that k
during the sweep lets the correct k = 3 win, instead of rejecting the whole result at the end.

A known and documented limitation: a *degenerate* continuum — one parameter varying with zero noise,
tracing a sharply curved 1-D manifold — still passes, because projecting two arcs of a curve onto
their joining line really is bimodal. That configuration requires zero segmentation noise and exactly
one varying biological attribute, and is not physically realizable; the realistic case, which is the
actual scientific risk, is rejected with margin.

When the structure gate fails, promotion to a grouping variable is disabled with **no override**.
Every other gate — per-cluster bootstrap Jaccard below 0.75, the sample-size floors — is soft and
forces an explicit acknowledgement instead.

**The cell is the unit of analysis, and the primary null is stratified.** Shape classes differ in
cell size almost by construction, and size drives both Raman amplitude and fluorescence, so an
unrestricted label shuffle tests "are labels exchangeable at all", which they are not. The primary
null shuffles *within* area-quantile and focal-band strata. Kruskal–Wallis H and Cramér's V are both
evaluated against permutation nulls rather than their chi-square approximations, which are unreliable
at the per-class sample sizes here, and pairwise follow-ups carry a max-statistic FWER correction
that accounts for the dependence between pairs sharing a group. Because spectra are stored per
*point* with several points per cell, the spectral path must aggregate to a per-cell spectrum or
permute at the cell level keeping the point blocks intact; point-level rows carrying cell-level
labels would inflate n by the points-per-cell factor.

**Fluorescence is not geometry-independent, and the panel will say so.** `cell_mean_intensity`
integrates FL *inside the mask*, so FL and every shape descriptor are two functions of the same
boundary. The planning document's headline sentence — that FL is measured independently of the
segmentation geometry and the test is therefore non-circular — is false. The wording adopted is: *FL
is a different measurement channel but is extracted over the same geometry; shape→FL tests are valid
under label exchangeability but are confounded by segmentation error.* An eroded-mask sensitivity arm
accompanies it, and a total-intensity arm is refused outright because total FL scales with area.

**Clustering on brightfield geometry and testing Raman spectra gives valid inference but confounded
interpretation.** The measurements are different, so the label-shuffle test has valid type-I error
under the sharp null of exchangeability — but that does not license "shape predicts biochemical
composition", because shared nuisances (cell thickness driving both projected shape and Raman signal,
focus z, well position, confluency) produce a true-but-uninteresting dependence.
`feature_provenance()` records the feature source as `brightfield_outline`, so that the spectral run
paths can refuse to test a grouping variable derived from the spectra themselves: a grouping
variable's input features must be disjoint from the tested measurement.

To be precise about what is built, because an earlier draft of this entry was not: the provenance is
**recorded**, and the refusal is **not yet enforced**. Nothing outside this module's own tests reads
it, and the assertion belongs at the Group Stats / Ask spectral entry points, which are wired in a
later phase. An adversarial review caught the overclaim — and also that the accompanying test is
tautological, asserting only that the function returns the string it hardcodes, so it could never go
red on the circularity hazard it was cited for. The hazard is real and the policy stands; the
mechanism is pending.

**Class names are descriptive shorthand for a data-derived partition, not cell types.** They come
only from the interpretable-scalar medians, never from the cluster index or anything stochastic.
Collisions are broken by a descriptor-space sort key, so "Long Skinny A" is always the less elongated
of the two on every rerun, even though k-means permutes its integer labels freely. Names are
**well-local** until cross-well assignment is exercised on real multi-well data, and carry the
session id.

### Descriptor quality gates, and what they caught

Two gates run on the real cells rather than against a hardcoded blocklist — which descriptors survive
is a property of a given well's segmentation quality, not a universal constant. Both caught real
problems that were invisible by inspection.

*Repeatability across object size.* Every descriptor claims scale invariance; the gate sweeps
pixel-snapped disks and ellipses from r = 6 to 60 px and fails the build on a monotone trend, because
digitization inflates a small object's perimeter proportionally more and a naive circularity
therefore encodes size. It caught the curvature-extrema count: with peak prominence taken relative to
the curvature *range*, a perfect disk reported 16–56 "protrusions" at every smoothing level tried,
because on a smooth shape the range collapses to noise and the threshold collapses with it.
Prominence is now relative to mean |curvature| — 1/R for a circle, which does not collapse — and a
disk gives 0 protrusions at every radius tested while a 4:1 ellipse gives exactly 2.

*Reproducibility under a ±1 px boundary perturbation (ICC).* A descriptor that cannot survive a
one-pixel wobble is measuring the segmenter. This forced the smoothing default: mean ICC runs 0.790
at σ=0, 0.813 at σ=1, 0.887 at σ=2 and 0.886 at σ=3, so σ=2 is the knee — past it the gain flattens
while circularity begins washing out (0.883 → 0.870). At σ=2 all five scalars clear the 0.75 floor.
The curvature count drives the choice (0.40 → 0.91), being a second derivative that amplifies exactly
the digitization noise the smoothing exists to suppress.

This entry has now explained those figures wrongly **twice**, and the second attempt is the more
instructive error, so both are recorded.

The first draft reported the response as **non-monotonic** — σ=1 *worse* than no smoothing — and
explained it as "enough to distort, not enough to denoise". A review then found that the curvature
derivatives were being taken with `np.gradient`, which one-sides the two endpoints of what is a
closed ring: rolling an already-resampled ring, changing nothing but which sample is called first,
moved the protrusion count on **74 of 1,290** trials. Fixing that to a wrapped stencil took it to 0
of 1,290 — and the σ numbers moved, and the non-monotonicity disappeared. The second draft therefore
attributed the σ response to the one-sided endpoints.

That was wrong too, and wrong in the way worth guarding against: a bug was fixed, a number moved, and
the movement was attributed to the property that had been fixed — without ablating the *other*
property that changed alongside it. `np.gradient` applied twice gives, on the interior,
`(p[i+2] − 2p[i] + p[i−2])/4`, a **wider** second difference than the `p[i+1] − 2p[i] + p[i−1]` that
replaced it, and a wider stencil low-passes the curvature for free. A stencil that is fully periodic
but keeps that width reproduces the old non-monotonicity exactly (0.881 at σ=0 against 0.826 at σ=1)
while being perfectly start-invariant.

So the two effects are separable, and neither is what the earlier drafts said: **periodicity buys
start-invariance**, and the σ=0 ICC fell from 0.862 to 0.790 because the tight stencil stops
smoothing the *unsmoothed* contour for free. σ=0 only ever looked good because the derivative was
secretly smoothing it. At σ ≥ 2 the explicit smoothing dominates and all three stencils agree, which
is why the shipped σ has never changed — only the account of why.
The gate also exposed a fixture error of our own: the unperturbed reference ring was analytic while
both perturbed variants were rasterized, which confounded the perturbation with the rasterization and
understated the curvature count's ICC by ~0.3 — enough to have wrongly gated out a good descriptor.
All three variants now take the identical round trip.

`n_resample` was raised from the proposed 128 to 256 on the same kind of evidence: the descriptor's
residual dependence on the arbitrary contour start vertex, which carries no shape information, falls
as O(N^−2) — 4.1e-3 at 128 against 7.8e-4 at 256 — and EFD is O(N·order), so the extra samples are
free.

### Why elliptic Fourier descriptors rather than Procrustes

The real competitor is generalized Procrustes analysis on sliding arc-length semilandmarks, the
standard in geometric morphometrics, and that is the comparison a reviewer will make. It is the wrong
tool here for three reasons specific to this data. There is no **homology**: a Huh7 and a pHDF share
no corresponding boundary points, and the sliding step optimizes bending energy, a criterion that
presumes correspondence is meaningful — on unlabeled cell outlines it manufactures an arbitrary but
confident-looking alignment. The sliding optimization is **iterative and reference-dependent**, so
one cell's descriptor depends on the rest of the sample, and adding cells changes existing cells'
coordinates — which would silently break the persisted transform and the cross-well assignment it
exists to enable; EFD is a per-cell closed-form transform. And Procrustes superimposition solves the
same rotation/scale/reflection nuisance that the phasor invariants solve in closed form, but by
*estimation*, inheriting the same ill-conditioning on near-circular shapes that killed phase
alignment — and Huh7 are near-circular by construction. The cost is that EFD coefficients are less
directly interpretable than landmark displacements, and that is paid explicitly: the auto-namer and
the whole cluster-profile table read the interpretable scalars, not the EFD columns, and the
prototype glyph is a drawn medoid outline rather than a coefficient plot. If a future question
genuinely needs landmark homology, Procrustes on semilandmarks is the right method to add then.

### Verification

117 tests across the three modules, plus the full fast suite (1800 passed, 11 skipped) and a headless
boot check after the panel restructure. Invariance is probed on a genuinely asymmetric polygon — a
symmetric one passes rotation and reflection trivially — and every positive claim is paired with a
control that must fail: three different shapes must give different descriptors, a pure rotation must
be recognized as the *same* shape, stratification must still detect a genuine within-stratum effect,
and separated blobs must all clear the stability floor.

Every new guard is mutation-proved RED on the bug it guards. The repeatability gate is shown to catch
a raw-staircase perimeter *and* to pass the correctly-measured descriptor on the same radii, so its
failure is attributable to the mutation rather than to a strict threshold. The ICC gate is exercised
with an injected failing score, so it keeps testing the mechanism now that every real descriptor
passes. The no-Raman panel guard is proved by un-gating one tab. The three extractions carry static
proofs that the moved body is byte-identical.

Two fixture bugs were found by measurement rather than assumed away, and both are now recorded in the
tests so they are not reintroduced. The continuum fixture originally varied elongation alone with
zero roughness, which is not a filled cloud but a sharply curved 1-D manifold, and it made the
negative control look broken when the fixture was at fault. And several plausible-sounding "unstable
cluster" fixtures turned out to be perfectly stable under 80 % subsampling — k-means partitions them
identically every time — because diffuse is not the same as ambiguously partitioned; only genuine
partition ambiguity destabilizes.

### Decisions to revisit

- The **degenerate 1-D continuum** limitation above. If real wells ever produce descriptor clouds
  close to one-dimensional, the separation leg will need a third check.
- **Bootstrap sensitivity.** Clusterboot at 80 % subsampling with a fixed k-means seed is on the
  conservative side — it separated an ambiguous partition (0.73) from clean blobs (0.98), but the
  margin is not large. If unstable classes start slipping through on real data, a true bootstrap with
  replacement is the stronger perturbation.
- **`curvature_extrema` remains borderline.** It clears the floor at 0.91 with the shipped smoothing,
  but it is an integer count, so its ICC is structurally lower than the continuous descriptors'. It
  is the first descriptor the runtime gate will drop on a poorly-segmented well.

## 2026-07-20 — Two shared-state bugs around the cell label mask: a stale mask after re-segmentation, and blanks that could land on cells

**Motivation.** Both were found during the prerequisite verification pass for the shape-clustering
feature, by an agent tasked with *refuting* an earlier claim about how `state["labels"]` is
populated. Neither is in that feature's scope, and neither produces an error message — which is
precisely why they are worth a notebook entry: both fail silently, and one of them can quietly
contaminate a background reference spectrum.

### Bug 1 — a stale label mask survives re-segmentation

Nothing in `src/` ever cleared `state["labels"]`. The only assignment of `None` anywhere was
`session_io` initializing the load *bundle*, not the state.

The mask is only ever a **reconstruction**: `segment_mosaic` is block-streaming and never builds a
full label array, so the array is rasterized on demand from the stored cell outlines by one of three
lazy sites and cached back into the state key. If the key was already populated — restored from a
session zip, or filled by one of those sites — and the operator then re-segmented,
`_finish_ok` replaced `mosaic_cells` while `segment_mosaic_iter` renumbered every cell `i + 1`. The
mask left behind was keyed to the **old** numbering.

This does not fail loudly. Consumers resolve a cell *by indexing the mask* — `labels[y, x] -> cid` in
the Results brightfield click handler, `labels == cid` in the overlays — so a leftover mask returns
the **wrong cell** rather than nothing. Nor could it heal itself: the lazy reconstruction rebuilds
only when the key is `None`, so a stale array is indistinguishable from a correctly-cached one, and
would survive the rest of the session and be written into the next saved session zip.

The **same-count** re-segmentation is the worst case rather than a safe one: the id range still
matches, so nothing downstream can detect a mismatch, while the cells behind those ids have moved.

A telling detail: `_finish_ok` already invalidated the sample-point cache, with the comment *"ids
re-numbered → old points stale"*. The reasoning was sitting right there; it simply had not been
applied to the mask.

**What this could have affected — corrected after review.** My first write-up of this said
"selection and display, not stored measurements". That was too narrow, and an adversarial review of
the fix caught it. The raw spectra and their per-point coordinates are indeed stored independently of
the mask and are unaffected. But `build_art_from_merged`, the single analysis choke-point, derives
three *quantitative* things from the mask: cell **membership** (which measured cells enter the
analysis at all), per-cell **centroids**, and per-cell **area** (a `bincount` over the mask). Area is
a scatter axis in Explore's area × FL gating plot, travels in the art that Group Stats, Ask,
clustering and Results all read, and is written into results snapshots. A mismatched mask therefore
reached derived per-cell quantities, not just highlighting.

The reachable route is narrower than it first appears, and worth stating precisely because the
obvious scenario is wrong. Band-result cell ids are `source_label` values stamped at acquisition, so
in a "save → reopen → re-segment → load old band results" sequence the ids and the stale mask are
*both* from the old segmentation and pair correctly. The sequence that genuinely corrupts is:
segment, save, reopen, **re-segment while no Raman exists yet** (so neither the committed-well hard
lock nor the confirm dialog applies), then acquire and load band results keyed to the *new*
numbering — at which point each new cell is given the area and centroid of an old cell, silently,
with nothing unmatched to flag it.

Anyone who re-segmented mid-session before this fix should treat per-cell **areas** in results
snapshots exported from that session as suspect — and should also re-check any *no-nucleus exclusions* made after such a
re-segmentation, since the stale `nucleus_cell_status` map excluded cells by their old ids. The audit
log records those as legitimate, so they are not distinguishable after the fact without re-deriving
the nucleus status. Spectra themselves are fine in both cases.

### Bug 2 — blank reference pixels could be chosen on top of a real cell

Checking whether the three reconstruction sites agree on what belongs in the shared key turned up a
second, more consequential inconsistency. The Explore path rasterized only **non-excluded** cells;
targeting's `_ensure_blank_labels` rasterized **all** of them. Same state key, two different notions
of cell membership, and whichever path ran first won.

That key feeds `_auto_pick_blanks`, which chooses pixels for **blank reference spectra** by looking
for label 0, i.e. background. If Explore populated the key first, an excluded cell's pixels read as
background, and a blank could be placed **on top of a real cell** — so the "background" reference
would actually contain cell signal.

The methodological point is that **excluding a cell is a gating decision about analysis; it does not
stop the cell physically being there.** A mask that records where cells are must include every cell.
Exclusion belongs at draw and analysis time, and already is applied there: the Explore fill renderer
builds a zero-initialized lookup table and fills only measured ids, so cells outside the analysis set
render transparent whether or not they appear in the mask — which is why making the reconstruction
complete changes no display.

### What was changed

`state["labels"]` is cleared where `mosaic_cells` is replaced, so the existing lazy
reconstruction rebuilds against the new outlines the next time a consumer needs the mask. That repair
is less automatic than "lazy rebuild" suggests, and the review was right to press on it: Explore's
band-results path does not reconstruct at all, it bails when the mask is absent. So immediately after
a re-segmentation with band results loaded, Explore declines to build rather than silently rebuilding.
Refusing is the correct failure mode here — the alternative is assigning areas and centroids across a
numbering change — but it is a refusal, not a repair.

Two further consequences the review surfaced, both now handled. `nucleus_cell_status` is a
`{cell_id: status}` map and is stale in the same way; worse, `_on_exclude_no_nucleus` excludes every
cell whose status is `"none"`, and an excluded cell's Raman is dropped from every downstream statistic
with an audit row recording it as a legitimate exclusion — so a stale map removes the **wrong cells**
permanently, plausibly and auditably. It is now cleared alongside the mask. The nucleus *pixel* mask
is deliberately **not** cleared: it stays spatially valid across a re-segmentation, and discarding it
would throw away an expensive aiSEGcell run.

And the fix initially introduced a regression of its own. `_on_compute_readouts` was the one place in
the module reading `state["labels"]` directly rather than through the lazy rebuild. `cell_mask` is
what removes cell pixels from the background sample in the flat-field estimate; with it absent, the
illumination model is fitted over a background still containing every bright stained cell, inflating
the divisor where cells are dense and biasing the stored per-cell FL **low** exactly there — values
that are persisted, joined onto the Raman art, drive the FL gating axis, and are the continuous ML
target. Clearing the mask made that path reachable in the one case where a real mask had been
present, and the fix's own closing call tells the operator the readouts are stale — prompting exactly
the recompute that was degraded. That call site now uses the rebuild, matching its three siblings.

A second self-inflicted problem, found by the same re-review: clearing `nucleus_cell_status` made
the next nucleus edit **forge provenance**. `status_from_mask` defaults an overlapping cell with no
prior entry to `"manual"`, which is right when the map exists and one cell has just gained a nucleus
by editing — but after an invalidation *every* cell has no prior entry, so the first hand-edit
rewrote the whole map to `"manual"`, recording an aiSEGcell segmentation as operator-drawn in the
very field that is the provenance, and persisting it. Nothing surfaced it, because gating only tests
`!= "none"`. An absent map and a missing cell are now distinguished: absent means the overlaps came
from the retained segmenter mask (`"auto"`), missing means this one cell was edited (`"manual"`).

Clearing rather than eagerly rebuilding keeps it
cheap: rasterizing every outline over a gigapixel mosaic is not free, and the repair path already
exists — it just could never fire while a stale array occupied the key. The Explore reconstruction
now rasterizes the full cell list. Both are documented at `_ensure_blank_labels`, whose `labels is
None` guard makes it a *fill-an-empty-key* path and **not** a repair path — so every writer that
renumbers cells must clear the key itself.

To make the invalidation set testable at all, the state-mutation half of the `_finish_ok` closure was
extracted to `SegmentationMixin._apply_segmentation_result`; as a nested closure inside the
segmentation handler it could not be exercised without standing up the whole Qt window and running
Cellpose.

### Verification

10 tests, with both guards mutation-proved: removing the clear turns four of them RED, and reverting
Explore to the filtered list turns the static guard RED. The blank-placement test asserts the hazard
is **real before** asserting it is fixed — blanks *do* land on the excluded cell under the filtered
mask, and none land on any cell under the full one — so it cannot pass vacuously. Distinct cell ids
(7 kept, 9 excluded) are used so a wrong binding cannot pass by coincidence. Plus the full fast suite
and `gui_capture --scenario coverage` on a real session.

---

## 2026-07-19 — Band-score axes SHELVED, and two findings that outlive them

**Decision.** Herb's call: the band-score axes are not useful enough to pursue. The work was fully
built and reviewed on `feat/band-score-axes` (17 commits, 1828 tests green) and is **not merged**; the
branch is parked, and the spec and plan carry a SHELVED banner so neither is picked up and executed by
mistake. Only the lab record and the audit figure were brought onto `main` — a negative result is still
a result, and the point of writing it down is that nobody spends another day rediscovering it.

**Two things worth keeping, both independent of the shelved feature.**

1. **The D1 evidence is a real result about the assignment table, not about the axes.** On this
   session, including multi-class ("shared") rows makes the protein and lipid projections almost the
   same variable (per-cell r = **+0.93**); restricting to class-specific rows decouples them
   (r = **−0.25**), against a structural kernel overlap of 0.251. Any future work that projects
   spectra onto these band sets — the ML chemical prior in ML-spec §6.5 included — should restrict to
   class-specific bands, and should quote the kernel overlap rather than assert independence. The
   residual coupling is one physical collision that no band-window method can remove: protein amide I
   (1655, 1670) sits on the lipid C=C stretch (1660).

2. **The nucleus mask has quality issues worth a look on their own terms.** Independent of the axes:
   8366 connected components for ~6400 cells with a tail of tiny blobs (10th percentile = 3 px), and
   46.5 % of nuclear pixels lying outside any cell — the latter mostly where *cell* segmentation missed
   a cell whose nucleus was still detected. The overlay (`docs/audit/2026-07-19-nucleus-mask-audit.png`)
   shows the mask is fundamentally working (one centrally-placed nucleus per cell), so this is a
   cleanup question, not a correctness emergency. Note explicitly: the earlier suspicion that the
   shipped "Nuclear Vs Cytoplasm" Ask template was compromised is **withdrawn** — the labelling was
   shown to be faithful (7.6 % of points nuclear against an 8.7 % nuclear area fraction).

**Latent hazard noted while auditing, not triggered here.**
`nucleus_points.reconstruct_point_positions` documents its return as "Full-res BF-pixel position", but
it returns whatever frame the *outline* is in — `cell_sampling.points_for_outline` is explicit that it
works in the outline's own frame. The nucleus mask, by contrast, is always segmented on full-res
`bf_img`. These agree only while `stitch.overview_factor` is 1, which is the case for this session
(it is unset) — but a session stitched with an overview factor > 1 would silently mislabel every point
by that factor, with no error. The acquisition path already multiplies by `overview_factor` in six
places; this path does not. Worth either applying the factor or asserting the frames match, whichever
is cheaper, next time anything touches that chain.

---

## 2026-07-19 — Band-score axes: real-data validation gate — the biological positive control FAILED

**Motivation.** The band-score axes (protein-/lipid-/nucleic-acid-associated bands, spec
`docs/superpowers/specs/2026-07-19-band-score-axes-design.md`) project each cell's spectrum onto
confidence-weighted, class-specific kernels built from the cited `band_assignments.json` asset. Tasks
1–7 built and wired that layer (Explore axes, BF heatmap, CSV export, Ask template). Spec §6
pre-registered a **gate**: before the axes ship, a biological positive control must show the
nucleic-acid score is *higher* in nuclear points than in cytoplasmic points of the same cell. If it
fails, the axes ship disabled or not at all rather than shipping a labelled artefact.

**What was implemented.** A `band_scores` scenario in `src/raman/app/gui_capture.py`, registered in
`_SCENARIOS` with a bit-rot guard in `src/raman/app/test_gui_capture_scenarios.py`. The Explore `art`
has no standalone loader — it is assembled by `analysis_ingest` inside the running app — so the
validation runs through the headless capture harness on a real session bundle.

**Deviation from the plan (an improvement).** The plan ran only the *diagnostic* in the scenario and
asked for the positive control to be performed by hand in the app. The session
`Save_Session_21_Date_7_7_26.zip` ships both `nucleus_mask` and per-point spectra, so the control was
moved into the scenario as well: it now runs headlessly, reproducibly, and re-runs on demand. Each
acquired point is re-registered with `nucleus_points.reconstruct_point_positions` (the same
deterministic acquisition sampler), labelled nuclear/cytoplasm against the mask, reduced to its three
class scores, paired within cell by `paired_cell_deltas` (which is dimension-generic — it does not
care that the "spectrum" is now a 3-vector), and tested with
`group_stats.paired_permutation_test(n_perm=10000, alpha=0.05, seed=0)`.

**Methodological decisions.** The all-bands control variant is built from the *public*
band-assignment API only (`row.classes` + `membership_kernel`), with a row belonging to k classes
contributing to each with weight 1/k, and the same confidence-weighted-mean normalisation as the
shipped path — so the only difference between the two correlations is the shared-row policy (D1),
nothing else. Nothing in the scenario is hardcoded: the kernel overlap is read off the measured
`score_matrix(...).overlap`, and any branch that cannot be computed records *why* in the JSON rather
than emitting a number.

**Measured results** (`out/gate/band_scores_diagnostic.json`, n = 2044 cells):

| quantity | value |
|---|---|
| kernel cosine overlap, protein↔lipid (D1, measured) | **0.251** |
| empirical per-cell correlation, protein↔lipid (specific-only, shipped) | **−0.2493** |
| empirical per-cell correlation, protein↔lipid (all-bands control) | **+0.9275** |
| ratio undefined | 2 cells non-positive denominator, 0 below ε |

D1 is strongly vindicated on real data: keeping shared rows (1450 cm⁻¹ CH₂ and friends) makes the two
axes nearly the same variable (r = 0.93); dropping them decouples them completely (r = −0.25). The
measured kernel overlap of 0.251 is the structural, session-independent number and matches the
pre-registered value — the two numbers answer different questions and both belong in the record.

**Positive control — 259 paired cells (1785 cells excluded as single-region), 400 nuclear points vs
4839 cytoplasm points.** Mean paired delta (nuclear − cytoplasm) with its bootstrap 95 % CI
(n_boot = 2000), the matched-pairs rank-biserial effect size, and — the operative decision rule for
this project — significance **under dependence** (max-statistic FWER, primary; permutation-FDR,
secondary) rather than the raw p:

| class | Δ (nuclear − cytoplasm) | 95 % CI | rank-biserial | FWER @0.05 | FDR @0.05 | raw p | median point score (IQR) |
|---|---|---|---|---|---|---|---|
| protein-associated | +0.001449 | [+0.00119, +0.00172] | +0.647 | **no** | yes | <1e-4 | 0.0136 (0.0032) |
| lipid-associated | +0.009486 | [+0.00828, +0.01065] | +0.877 | yes | yes | <1e-4 | 0.0242 (0.0210) |
| **nucleic-acid-associated** | **−0.005435** | [−0.00610, −0.00473] | **−0.892** | **yes** | yes | <1e-4 | 0.0303 (0.0088) |

Two reporting points that matter for how these numbers are quoted. First, **all three raw p-values
sit at the permutation resolution floor**: with 10 000 sign-flips, `p_raw = (count_ge+1)/(n_perm+1)`
and zero permutations reached the observed statistic, so the honest statement is *p < 1e-4*, bounded
below by the permutation count — not an exact p of 1e-4. The JSON flags this per class with
`p_at_permutation_floor` and `p_floor`. Second, **the protein-associated class does not survive the
max-statistic FWER** (|Δ| = 0.001449 against a max-null threshold of 0.001643); it survives only the
permutation-FDR. Since this project decides significance under dependence, protein must be reported
as an FDR-only result, and any argument that leans on protein moving *up* is correspondingly weak.
The rank-biserial column supplies the magnitude the raw L2-unit delta cannot: the nucleic-acid
reversal is not a marginal wobble — it is a −0.89 matched-pairs effect, i.e. nearly every paired
cell moves the same (wrong) way, and it is about 18 % of the median nucleic-acid point score.

**Gate decision: FAILED — do not ship the axes as-is.** The pre-registered prediction was a
*positive* nucleic-acid delta. The measured delta is negative and, under the FWER rule, reliable:
the nucleic-acid score is *lower* inside the nucleus. Low power does not explain it (n = 259 paired
cells, rank-biserial −0.89). Per spec §6 this is evidence that either the projection or the
point→cell registration needs work before these axes can be labelled and trusted. Candidate
explanations to work through before any re-run: (a) the nucleic-acid specific-band set after the D1
shared-row drop may be dominated by bands that are not nucleus-selective at 532 nm in these cells;
(b) the `reconstruct_point_positions` re-registration may be mislabelling points (only 400 of 5239
points land inside the mask — a low nuclear fraction worth auditing independently); (c) the
per-point spectra carry acquisition confounds (focus, dwell, depth-of-field) that the scores do not
correct for; **(d) compositional closure** — the spectra are L2-normalised (spec §1.1), so the three
scores live under a sum-like constraint and a rise in one class mechanically depresses another with
no underlying change in it. The observed pattern (two classes up, one down, deltas summing to
+0.0055) is exactly what a closed system produces, so closure is the candidate that would invalidate
the gate's *design* rather than the data. Note this is a sum constraint, not a common additive
offset: the earlier draft of this entry argued closure away by pointing out that the classes move in
opposite directions, which does not bear on the mechanism at all — that sentence has been withdrawn.

**Closure-immune companion.** The lipid/protein *ratio* is provably invariant to the L2 scale factor
(D6), so the scenario now also runs the paired test on it. Result: Δ(ratio) = **+0.504** [95 % CI
+0.397, +0.611], rank-biserial +0.606, FWER-significant, on 258 paired cells (7 points had a
non-positive protein denominator and were dropped). So there *is* a genuine, norm-invariant
lipid-vs-protein compositional shift between the two regions — that part is not an artefact of the
normalisation. It does not, however, rescue the nucleic-acid axis: the ratio says nothing about the
third class, and the gate verdict stands. The axes remain implemented but must **not** be presented
as meaningful until this resolves.

**CORRECTION (same day, after auditing the labelling).** The paragraph below was written before the
audit and **two of its claims are wrong**. They are struck here rather than deleted, because the
reasoning error is worth keeping:

1. *"only 400 of 5239 points (7.6 %) are labelled nuclear; for round Huh7 the nucleus occupies a far
   larger share"* — **wrong on both counts.** These cells are not round Huh7: measured bounding-box
   aspect ratio is median 1.50, p90 2.75, and the brightfield shows spindly fibroblast-like cells with
   long thin extensions. And the mask itself only marks **8.7 %** of the median cell's area as nuclear
   (median nucleus 365 px vs median cell 4192 px). An observed **7.6 %** nuclear-point rate against an
   **8.7 %** nuclear area fraction means **the point labelling is behaving exactly as the mask geometry
   predicts.** I inferred a bug from a number that was in fact the expected number, using the wrong
   cell type as the reference.
2. *"a biologically backwards lipid result points at the region labels"* — **unsupported.** Lipid
   rising near the nucleus is not backwards: the perinuclear region is where ER, Golgi and mitochondria
   concentrate, so a point sampling the thick perinuclear volume plausibly sees more lipid signal.

**What the audit actually established.** The nucleus mask was rendered over the brightfield with the
cell outlines (`nucleus_mask_audit.png`): nuclei are detected roughly one per cell, centrally placed,
inside the outlines. The coordinate frames are consistent — `labels.npz` and `nucleus_mask.npz` are
both 13294×14375, this session's `overview_factor` is unset (=1), and `points_in_mask` indexes
`mask[y, x]` correctly with bounds checking. **There is no coordinate-frame bug and no gross labelling
defect.** Two genuine mask-quality issues remain, neither large enough to explain a −0.89 effect:
8366 connected components for ~6400 cells with a long tail of tiny blobs (p10 = 3 px), and 46.5 % of
nuclear pixels falling outside any cell — the latter mostly where *cell* segmentation missed a cell
whose nucleus was still detected, i.e. a cell-segmentation gap rather than a nucleus error.

**So the gate failure is not a code defect, and the leading explanation is that the control's premise
was wrong.** The "nucleic-acid-associated" set (785, 1094, 1578 …) reports **RNA as well as DNA**, and
the cytoplasm is dense with ribosomal RNA. Per unit sampled volume there is no strong reason to expect
more nucleic-acid Raman signal inside the nucleus than in translating cytoplasm — so a *negative*
delta is a plausible biological result rather than evidence the axis is broken. The pre-registered
prediction was naive about what the band set measures. A defensible nuclear-specific control would need
a DNA-selective contrast (or an orthogonal DNA stain), not "nucleic-acid-associated bands". Secondary,
still-uncontrolled candidate: nuclear points sample a thick region and peripheral points a very thin
one, so the two populations differ in how much cell versus substrate is in the probe volume, which
under L2 closure moves all three scores.

**Status: the gate result stands as recorded (do not ship the axes as validated), but the reason is
now "the control cannot decide this" rather than "the axes are wrong".** Re-running the same control
would answer the same mis-posed question. The next step is to design a control the band scores could
actually fail.

~~**This implicates more than the new axes.**~~ (superseded — retained for the record) Candidate (b) is not confined to this feature: the
already-shipped Ask template "Nuclear Vs Cytoplasm" builds its result from the *same*
`reconstruct_point_positions` → `label_points` → `paired_cell_deltas` chain. If the nuclear labelling
is wrong, every result that template has produced is wrong in the same way, and nothing about the new
band scores caused it — the scores merely surfaced it. Two observations sharpen the suspicion. First,
only **400 of 5239 points (7.6 %)** are labelled nuclear; for round Huh7 the nucleus occupies a far
larger share of the projected cell footprint than that, so either the mask is very conservative or the
re-registered point positions are offset. Second, the **lipid**-associated score is the one that rises
most inside the "nuclear" region (Δ +0.0095, rank-biserial +0.88) — nuclei are not lipid-rich relative
to cytoplasm, where the ER, membranes and lipid droplets live. A biologically backwards lipid result
points at the region labels rather than at the projection. **Auditing the nuclear point labelling is
therefore the first thing to do, ahead of any change to the scores**, and it should be treated as a
possible defect in existing, shipped analysis rather than as a new-feature problem.

**Self-describing artefact.** `band_scores_diagnostic.json` now carries the pre-registered
`prediction`, a `gate_result` *derived* from the measured control (not asserted in text), a
one-sentence `interpretation`, a `score_definition`, and fully qualified class keys
(`nucleic_acid_associated_bands`, never `nucleic acid`) per the spec's labelling rule. A reader
opening only the JSON can now see that this gate failed.

**Verification.** `python -m pytest src/raman/app/test_gui_capture_scenarios.py -q` green;
`ruff check` clean; the scenario ran for real against the session above and reported `1/1 captured`,
writing `out/gate/band_scores_diagnostic.json` and `out/gate/explore_band_scores.png`.

---

## 2026-07-19 — Band Assignments viewer tab (Results): a cited literature chemical prior, display only

**Motivation.** Before building the ML chemical-prior layer (ML-spec §6.5), we want to QC literature
band assignments against our own real 532 nm single-cell spectra. This tab is the low-risk *viewer*
precursor: it draws the session mean spectrum with cited vibrational-mode / biomolecule assignments
overlaid, so the assignment table can be inspected against actual data before anything depends on it.
Its data asset is schema-identical to §6.5.2's `analysis/chem_priors/band_assignments`, so curating it
here simultaneously curates the prior the ML work will reuse. Scope is deliberately Route-A *display
only* — no prediction, no spectral decomposition, no new dependencies.

**What was implemented.**
- **`raman/analysis/chem_priors/band_assignments.json`** — a curated, **cited** asset of 40 well-
  established bands (20 protein / 10 lipid / 7 nucleic-acid / 3 carbohydrate; 11 multi-contributor
  overlap rows) in the §6.5.2 schema (`center_cm1, lo_cm1, hi_cm1, biomolecule, mode, source,
  source_confidence, n_sources`) plus a schema version and a SHA-256 content fingerprint. Every row
  traces to Movasaghi 2007, Talari 2015, De Gelder 2007, or Czamara 2015 (DOIs recorded in the asset).
- **`raman/analysis/chem_priors/band_assignments.py`** (pure numpy/json, no Qt): strict schema
  validation (rejects missing/unknown fields, non-monotonic ranges, bad tiers, bool/zero `n_sources`,
  off-registry sources), content-fingerprint verification, the §6.5.4 Gaussian membership kernel
  (`c=(lo+hi)/2`, `σ=(hi−lo)/4`, × confidence κ), the measured-window partition, and an Okabe-Ito
  colour-blind-safe per-class palette.
- **`raman/analysis/band_assignments_panel.py`** — `_BandAssignmentsPanel` class-wrap + a thin
  `build_band_assignments_widget(...)` factory returning `.root` (mirrors `_AskPanel` /
  `field_reconstruction_panel`). Plots the mean ± std spectrum (Preprocessed L2 default, or the truly-
  raw co-primary arm via `coprimary.raw_coprimary_matrix`) and overlays each in-window band as a shaded
  `[lo, hi]` region (colour = biomolecule class, opacity ∝ source confidence) with a linked, sortable,
  filterable table, a selected/hovered-band readout, and a provenance footer.
- **Wiring:** `AnalysisPanel` gained an optional `build_band_assignments`; the tab sits immediately
  right of Group Stats. As a prerequisite, the analysis-panel wiring (five builder closures + the
  `AnalysisPanel` construction) was lifted out of `napari_explorer.main()` into a module-level
  `_make_analysis_panel_controller(...)` — behaviour-preserving, `main()` 821 → 793, back under the CI
  827-line ceiling without ratcheting the gate.

**Methodological decisions (these affect the scientific display).**
- **Nothing fabricated.** Every assignment value comes from a cited source; where a source did not
  clearly list a value the row was *omitted* rather than invented. Only textbook-solid ("core") and
  well-reported ("extended") bands are included.
- **Positions transfer, intensities do not (§6.5.5 L1).** Stated in the intro and the footer: band
  *positions* (cm⁻¹) are excitation-independent and transfer to 532 nm, but relative *intensities* do
  not — peak heights here must not be read as 532 nm amplitudes.
- **Assignment range ≠ intrinsic lineshape (§6.5.4).** The shaded `[lo, hi]` width is the cross-study
  reporting spread of the band *centre* (epistemic), not the physical peak width; the Gaussian kernel
  `σ=(hi−lo)/4` encodes that range, not a lineshape. Stated in the UI and in the asset's caveats.
- **Overlap is preserved, never collapsed.** A region may list several biomolecules (one row) and
  several rows may cover one span; both forms appear in the asset and neither is merged to one label.
  On the plot a region is coloured by its *primary* class (a region can carry only one fill) — the
  table and the selected-band readout list every contributor, and the footer says so explicitly.
- **Windowing honesty (decision 5).** Only assignments whose centre lies inside the measured/cropped
  wavenumber range are overlaid; out-of-window ones are listed greyed and tagged "outside measured
  range" — nothing is silently dropped. On this session's 374–3097 cm⁻¹ window all 40 are in-window.
- **`n_sources` caveat.** Movasaghi 2007 and Talari 2015 share senior authorship (Rehman group), so
  corroboration resting only on those two is weaker than two independent groups; `source_confidence`
  reflects textbook-solidity, not merely the count. The footer states that each row's `Source` is its
  *primary* citation while `n` counts corroborating reviews (so a consulted review such as De Gelder
  2007 can appear in the registry without being any row's primary source), and the full caveat list is
  exposed on hover.
- **Colour-blind safety.** Biomolecule classes use the Okabe-Ito qualitative palette, and class is
  always *also* available as text (table column + selected-band readout), never colour alone.

**Verification.**
- Qt-free unit tests (28) over the loader/geometry: schema validation and every rejection path, the
  in/out-of-window partition with multi-membership preserved, confidence→opacity and
  range→region/kernel mappings (the kernel peaks at the *curated* centre, probed with an asymmetric
  row so the midpoint is a distinct value), fingerprint stability + tamper detection, and an
  integration check that the shipped asset loads, validates, and traces every row to a cited source.
- Headless panel tests (12, offscreen): the tab lists every assignment, overlays in-window bands, greys
  and tags out-of-window ones *and restores them* (including with the table sorted by the very column
  the styling pass rewrites), filters by class/confidence, drops a single overlay via the per-row
  visibility box and restores all via "Show All Bands", links row→plot, switches to the raw arm, sorts
  numerically without losing cell text, and degrades gracefully with no data.
- **Headless GUI boot:** `gui_capture --scenario band_assignments` builds and renders the tab on
  `Save_Session_21_Date_7_7_26.zip` — real mean spectrum over 374–3097 cm⁻¹, 40 class-coloured overlays,
  the cited table, and the provenance footer — confirming this construction change cannot hide a
  panel-build crash behind a green suite.
- Full fast suite green (1761 passed / 42 skipped) including `test_codebase_metrics`,
  `test_no_dangling_globals`, `test_self_attrs_exist`, `test_ui_titlecase`.
- **Adversarial review, two rounds** with three personas (senior software engineer, research
  ML/data-scientist, UI/UX designer) on the actual diff and the offscreen render, every finding
  adversarially refuted before action. Three real defects were confirmed and fixed, each with a
  regression guard **mutation-proved** to fail on the original bug:
  1. *Out-of-window styling was monotonic.* A render with no spectrum (an unavailable Raw arm) left the
     whole coverage table permanently greyed and tagged "outside measured range" while the plot
     overlaid every band — the decision-5 honesty readout silently lied. The pass is now symmetric.
  2. *Nucleic-acid bands mislabelled protein.* A bare "backbone" keyword in the protein class list also
     matched the nucleic-acid phosphodiester "DNA/RNA backbone", so bands 785 and 1094 cm⁻¹ carried a
     spurious protein class and surfaced under a protein-only filter.
  3. *Styling mutated a live sort key.* The styling pass rewrites the Vibrational-mode text; with
     sorting enabled that is a sort-key write, so Qt re-sorted mid-loop and skipped rows — only 37 of
     40 were tagged when the table was sorted by Mode. Sorting is now suspended for the pass, and the
     visual-row-keyed hiding runs only after the ordering settles.
  Reviewing the render also caught a self-inflicted regression: a numeric sort key stashed in Qt's
  `EditRole` clobbered the Range column's displayed text (`470–490` → `470`), because
  `QTableWidgetItem` aliases `DisplayRole` and `EditRole`; sorting now uses a `__lt__` subclass. Two
  further changes came from looking at the real render rather than from tests: the 40 band labels
  collapsed into an illegible smear, so they are off by default and capped with the selected/hovered
  band shown in a dedicated text readout; and the plot was given more vertical weight than the table.
  On rigour grounds we also adopted several findings the refutation stage had dismissed as
  non-blocking: the membership kernel now peaks at the *curated* `center_cm1` rather than `(lo+hi)/2`
  (they differ for asymmetric ranges such as amide I 1655 in 1650–1680, and the midpoint version
  disagreed with the centre line the plot draws), the provenance caveats moved from a hover-only
  tooltip into a collapsible "What This Shows — Caveats" box matching the sibling tabs, and the footer
  now distinguishes each row's *primary* citation from the corroboration count.
- **Known follow-up:** the `RAMAN_GUI_GOLDEN` Results image/tree goldens intentionally drift (a new tab)
  and need one re-bless on the golden box. No scientific data path is affected.

**Follow-up the same day — the tab shipped inert, and why nothing caught it.** On first real launch every
control was dead: the spectrum-arm dropdown, the class/confidence filters, the label toggle, the
Show-All button and the hover/select readout all did nothing, while the tab *rendered* perfectly. One
root cause: `build_band_assignments_widget` returns `.root` and kept no reference to the
`_BandAssignmentsPanel`, so Python garbage-collected the controller the moment the factory returned.
Qt holds bound-method slots by **weak** reference, so every signal connection died at once; the widget
tree survived because Qt owns it. The controller is now anchored to the widget it returns
(`w._band_assignments_panel = self`) — the same explicit-retention trick `clustering_panel` already uses
for the perplexity controller. The other analysis panels were never exposed to this because they connect
nested *closures*, which the signal holds strongly.

The verification lesson is worth recording, because two green signals were both blind to it: the headless
`gui_capture` render exercises only the initial paint (static), and every unit test instantiated
`_BandAssignmentsPanel` directly, which keeps a strong reference — precisely the case that works. Neither
drove the **factory** path the app actually uses. The regression guard now builds through the factory,
forces `gc.collect()`, and drives the widgets black-box; it was mutation-proved (removing the anchor
turns three tests red). Also fixed from the same report: the X axis now spans exactly the measured
window (the hidden highlight region parked at x=0 had dragged the view down to zero, opening an empty
gap before ~370 cm⁻¹); band shading renders explicitly behind the spectrum with a user opacity slider
(default 30 %, `extended` at half strength) so the curve reads through a dense 40-band overlay; the
label toggle now honours an explicit opt-in instead of silently suppressing labels above a cap; and
class/tier labels display Title Case ("Nucleic Acid", "Core") while the stored keys stay lowercase.

---

## 2026-07-19 — Pre-experiment precision/power for sensor placement + the data round-trip

**Motivation.** Before spending hours acquiring a dense grid, the operator should know whether the
chosen number of cells will yield a usefully precise result — and not waste time on an underpowered
experiment. This adds a statistical planning layer to the Optimal Sensor Placement work, plus makes the
result exportable/traceable.

**What is the right statistic (methodological decision).** The primary OSP deliverable is an *estimate*
(the plateau/knee + a bootstrap CI across cells), not a reject/accept decision, so the a-priori quantity
is **precision** — the expected width of the confidence interval — *not* classic hypothesis-test power.
Precision has a clean closed form the science plan already uses: the 95% CI half-width on the across-cell
mean R² is ≈ z·SD/√n (n = cells, the unit of replication). Classic **power** re-enters only for the
*optional* greedy-vs-random placement comparison, which genuinely is a paired hypothesis test; that uses
the exact noncentral-t paired power. Keeping these two as separate, correctly-typed functions is
deliberate — conflating "how tight is my estimate" with "can I reject a null" is the most common way a
power analysis goes wrong.

**What was implemented.**
- **`raman/analysis/sensor_power.py`** (pure numpy + scipy.stats): `ci_halfwidth`,
  `min_cells_for_halfwidth`, the 1/√n sequential `cells_needed_projection`; the paired-test
  `paired_power` / `paired_min_cells_for_power`; empirical summaries `empirical_precision` /
  `empirical_paired_gain` from the measured cells; and `precision_verdict` (the stop/keep-going rule).
- **Pre-run readout** in the Targeting "Optimal Sensor Placement" section: from the count of *scorable*
  selected cells (those with ≥ n_max+min_heldout grid points) and the assumed across-cell SD prior, it
  shows the expected CI half-width on mean R² (green when it clears the target) and the placement power
  at an assumed effect — so an underpowered selection is flagged *before* acquisition.
- **Live/empirical layer** in the Results "Field Reconstruction" tab: a "Compare greedy vs random"
  checkbox, an empirical-precision line at the operating-budget knee with a sequential "you could stop /
  need ~N more cells" projection, a paired greedy-minus-random advantage line, and **Save Result →
  Session** (a new first-class `field_reconstruction_result` savable key mirroring `group_stats_result`)
  + **Export Table CSV**.

**Methodological decisions that affect the numbers (autonomous calls, all documented).**
- *The across-cell SD is unknown before data*, so the pre-run readout uses an assumed prior (the plan's
  0.05–0.15, default 0.10, adjustable in config), and the Results tab re-estimates it *empirically* from
  the measured cells. The a-priori number is a normal approximation; the empirical one is the actual
  percentile bootstrap.
- *A tight CI at tiny n is luck, not precision* — the across-cell SD estimate itself is unreliable there.
  So the "you could stop" green verdict requires BOTH the half-width ≤ target AND at least
  `min_cells_for_stop` (default 10) cells; below the floor the readout stays provisional ("too few to
  judge; keep acquiring"). Without this, a fluke-narrow CI at n=3 would tell the operator to stop.
- *The placement advantage is reported where it is largest, not at the knee.* The greedy-vs-random gain
  is a sparse-to-mid-budget phenomenon: at the plateau both strategies have saturated and the gain
  vanishes (empirically the fixture's gain is +0.19 at N=8 but +0.005 at N≈knee). Reporting it "at the
  knee" would understate it, so `peak_gain_N` reports the paired advantage at the N of maximum gain.
  Precision, by contrast, stays reported at the knee — that is the operating budget the operator cares
  about.

**Two-persona adversarial review (10-agent workflow) — this one earned its keep, finding 5 real bugs the
green suite missed, all confirmed and fixed:**
- *(HIGH, dev + data-scientist)* the Results panel hardcoded "greedy" in the precision/strategy/CSV/save
  path, so choosing Maximin or Random as the primary ordering left the precision line blank, printed a
  nonsensical "Δ=nan across 0 cells" strategy claim, and **exported an empty CSV that silently
  contradicted the on-screen table**. Fixed by keying everything off the actually-run
  `res.strategies[0]`/`[1]`.
- *(HIGH, dev)* `field_reconstruction_result` (and the pre-existing `group_stats_result`/`ask_results`)
  **leaked across sessions**: the restore path set them only when present and never cleared, so opening a
  well with no saved result inherited the previous well's provenance-stamped result and silently
  re-saved it under the wrong sample. Fixed with a `_restore_analysis_results` that wipes each key to its
  default before the truthy restore (the same rule `band_results` already followed) — this also closes
  the two pre-existing leaks.
- *(HIGH, data-scientist)* the empirical precision could fire the green "you could stop" at n=2–4 — fixed
  by the `min_cells_for_stop` floor above.
A focused re-verification workflow after the fixes returned all areas clean. Verification: TDD throughout
(regression tests that a maximin primary populates precision + a non-empty CSV, that a no-result session
wipes the prior leak, the `precision_verdict` boundary rule, and that `peak_gain_N` lands mid-curve not at
the plateau); full fast suite 1749 green; both panels boot-checked on the real 1.6 GB session; the
coverage golden fingerprint is unchanged.

---

## 2026-07-19 — Optimal Sensor Placement, Phase 2: the accuracy-vs-N field-reconstruction analysis

**Motivation.** Phase 1 lays a dense mask-clipped grid of Raman points over each selected cell and —
the load-bearing part — persists each measured spectrum's true grid position end-to-end. Phase 2 turns
that one dense acquisition per cell into a quantitative answer to the sampling-budget question: *how
many Raman points per cell do we actually need?* Every sparse budget N is **simulated by hiding
measured points** — one dense acquisition yields the whole accuracy-vs-N curve, and its plateau/knee
sets the standard sampling budget for every future cell. This is the tie between our dense pilot and
sparse-sensor virtual staining.

**What was implemented.**
- **`raman/analysis/field_reconstruction.py`** (pure, no Qt): target reduction (each point spectrum →
  the first 3 pooled-PCA scores + the CH-stretch band intensity); kriging over cell **area** with a
  `ConstantKernel·Matern(ν=1.5)+WhiteKernel` Gaussian process (GP == kriging, giving the per-location
  predictive SD directly); nested-greedy submodular mutual-information point ordering
  (Krause–Singh–Guestrin), plus maximin and random comparison strategies; the accuracy-vs-N sweep
  (fit on the first N greedy points, predict every held-out point, score); and across-cell aggregation
  with a bootstrap CI and a saturating-curve plateau/knee fit.
- **`raman/analysis/field_reconstruction_panel.py`**: a fifth Results sub-tab ("Field Reconstruction")
  next to Ask/Clustering/Heatmap/Group Stats. It wires the loaded `MergedResult.sample_points` (each
  spectrum's persisted grid location) into `provenance_from_cells(sample_points=…)`, feeds the
  per-point spectra + provenance into the reconstruction on a worker thread, and renders the deliverable
  table (`N | Mean R² | Across-cell SD | 95% CI | Normalized RMSE | Mean kriging SD | Cells (n)`), the
  plateau sentence, and the scientific-integrity caveats. The pure wire lives in a Qt-free
  `reconstruct_from_session()` so it is unit-tested without the GUI.
- The `field_reconstruction:` block in `configs/config.yaml` records every pre-registered knob.

**Methodological decisions (these affect the quantitative results — read before reusing in methods).**
- *Pre-registered before any real data (LOCKED):* krigeable target = the first 3 pooled-PCA scores (PCA
  fit on the pooled preprocessed spectra across all cells, seeded with the project analysis seed) plus
  the CH-stretch band (centre 2900, half-width 80) as a secondary interpretable check; kernel family =
  Matern ν=1.5 (once-differentiable — the robust default for cellular chemical fields, neither
  RBF-oversmooth nor exponential-rough) with length-scale + noise fit by marginal likelihood; N swept
  1…15 with deliverable rows at N∈{1,3,5,8,10,15}; a cell needs ≥15 held-out points at the top N (so ≥30
  grid points) or it is **skipped and counted**, never scored on an inadequate grid; the knee = the
  smallest N at which R²(N) ≥ 0.95·A, A the fitted asymptote of R²(N)=A(1−exp(−N/τ)); bootstrap = 2000
  resamples **across cells** (the cell is the unit of replication). The headline metric is the mean R²
  across the 3 PCA components, and the worst component is also reported.
- *Leave-one-cell-out kernel provenance — the honest scoring protocol, and an autonomous refinement of
  it.* The plan requires that the kernel used to score a cell is never fit on that cell's own data. I
  implemented this as: for each target component, fit a per-cell length-scale by marginal likelihood on
  every OTHER cell, take the across-other-cell **median** length-scale, and freeze it (a fixed kernel
  length-scale) when kriging the scored cell. The signal **amplitude** and **noise** are re-fit on the
  scored cell's own training points (via `normalize_y`), because those are cell-specific scales — only
  the spatial autocorrelation **range** is the transferable, potentially-leaking quantity, and it is the
  one held out. This "transfer the range, re-fit the scale" reading was examined by the adversarial
  review (below) and judged a faithful, non-leaking LOCO, not a violation.
- *One greedy ordering per cell.* Greedy selection is over spatial positions, so there is one nested
  ordered sequence per cell (the spec's "one ordered sequence per cell"), using a single per-cell
  spatial scale = the median LOCO length-scale across the PCA components. Each component is then kriged
  and scored with its **own** LOCO length-scale.
- *Plateau fit bounds A to [0, 1].* An asymptotic R² cannot exceed 1, so the saturating-curve fit is
  bounded accordingly. This is not cosmetic: a real per-cell R²-vs-N curve is S-shaped (R² near 0 or
  negative at N=1–2 — correct behaviour, a one-point reconstruction is worse than predicting the cell
  mean — then a rise, then saturation). The monotone-from-zero model cannot represent the negative dip;
  with an unbounded A the optimizer drove A to a large value and the knee (0.95·A) became unreachable.
  Bounding A to its physical support both regularizes the fit and keeps the knee defined, and the
  negative dip is fit as the model's near-zero floor.
- *Normalized RMSE* is normalized by each component's own across-the-cell standard deviation, so it is
  comparable across components and cells. *Mean kriging SD* is the mean predictive SD over held-out
  points — an absolute error magnitude in the component's value units (per the plan, "the model's own
  estimate of its error", what enables extrapolation to never-densely-sampled cells); it is raw-averaged
  across the PCA components, so it is dominated by PC1's scale and is a diagnostic that should **shrink
  with N**, not a cross-component-comparable quantity (the normalized RMSE beside it is the comparable
  one). Reported as-is deliberately; noted here so it is not over-read.
- *Headline transparency (autonomous, review-endorsed).* The plateau sentence reports the plateau
  **level** (the fitted asymptote R²) next to the knee — "plateaus at about N=8 (plateau R²≈0.90)" — so a
  cell set that saturates at a low R² can never be misread as a real "N points suffice" result. The knee
  alone is scale-free (it marks *where* the curve saturates, not *how well*); pairing it with the level
  is the §8 "surface so results aren't over-read" safeguard.
- *Caveats surfaced in the panel (§8 scientific integrity):* the single fixed hex pitch makes structure
  finer than the spacing unidentifiable, so "N suffices" is conditional on that scale; edge-margin
  erosion means every R²/RMSE is over the eroded **interior**, not the periphery; one-band cell selection
  is a spatially clustered convenience sample, so the across-cell CI carries within-band variance only;
  and a spacing below ~2× the laser-spot diameter risks pseudo-replication. The companion
  marginal-gain knee (smallest N with R²(N+1)−R²(N)<0.01) is computed and available in the result object
  but is deliberately **not** the headline, because on a noisy low-N curve it can fire early; the
  asymptote-based knee is the deliverable.

**Verification.**
- TDD throughout: 30 co-located tests in `test_field_reconstruction.py` on a synthetic fixture that
  plants three independent smooth chemical fields per cell (so all three pooled-PCA components track
  real spatial structure). They assert kriging recovers a known field, the greedy ordering is a
  permutation whose k-set is a strict subset of its (k+1)-set (the nesting property) and whose first pick
  matches the KSG criterion by brute force, LOCO excludes a cell's own fitted scale, the accuracy curve
  rises then plateaus, the plateau fit recovers a known asymptote and knee, the bootstrap CI is seeded
  and stays under the R²=1 ceiling, and the whole thing flows fixture → `provenance_from_cells` →
  reconstruction → deliverable table (the Phase-1 seam is exercised end-to-end). Panel wiring tests
  (`test_field_reconstruction_panel.py`) drive the real tab: build → click Compute → the table fills,
  plus the two disabled/empty guards (no per-point spectra; no grid positions).
- Realistic-scale timing: 40 cells × 48 points × 668 wavenumbers at the default config runs in ~76 s
  (recovering the planted field at mean R²≈0.97 by N=15); it runs on a worker thread so the UI stays
  responsive.
- Boot-checked in the real app on the 1.6 GB golden session via `gui_capture --scenario perplexity_live`
  (opens Results and builds the full analysis panel, now including the new tab) — no crash, no blank
  welcome.
- **Two-persona adversarial review** (a developer lens on the diff + a data-scientist lens on the
  domain, run as a 10-agent fan-out workflow with each finding adversarially verified): the developer
  lenses found nothing; the five data-scientist findings all targeted the companion marginal-gain knee
  and the raw-averaged Mean-kriging-SD column and were all **refuted** — they faithfully implement the
  LOCKED pre-registered definitions (changing them post-hoc would be the researcher-degrees-of-freedom
  move pre-registration exists to prevent), and the claimed harms do not materialize (the companion knee
  is not surfaced in the UI; the "flat cell reports knee=1" input is unrealizable because a one-point
  reconstruction of a structureless field gives R²≤0). The one review-endorsed non-defect improvement —
  showing the plateau level in the headline — was adopted (above). Full fast suite green (1717 passed
  before this addition; the new tests bring it higher), codebase-metrics and UI-title-case gates green.

---

## 2026-07-19 — Surfacing focus-surface reliability + flagging a mistyped landmark

**Motivation.** Restoring the interpolating thin-plate-spline (below) reintroduced a property the adversarial
review flagged: the spline fits the hand-typed landmark Z with NO outlier rejection, so a single mistyped Z
carries full local authority — a plausible +5 µm typo can push hundreds of cells across band boundaries — yet
the only reliability signal (the surface's leave-one-out RMS) was buried in a grey status string and, unlike
the pixel→stage calibration RMS, was neither surfaced prominently nor gated. A wrong focus Z sends the laser
out of focus for those cells, so this needed to be visible.

**What was implemented.**
- *Per-landmark leave-one-out residuals* (`imaging/height_map.py`): the fit now retains the signed LOO
  residual for every landmark (`HeightMap.loo_residuals_um`, with a `kept_mask` recording which survived the
  finite-Z filter). The RMS is derived from these. For an interpolating spline the in-sample residual is ~0
  and tells the operator nothing; the leave-one-out residual is the honest per-landmark signal, and its worst
  entry pinpoints the least-consistent landmark.
- *A colour-coded "Focus surface fit" readout* in the Focal Z-Banding panel (`_refresh_focus_accuracy`),
  mirroring the laser-spot "Fit accuracy" readout: it shows the surface's LOO RMS, the model (spline/plane),
  the landmark count, and the single worst landmark by name (mapped back through the finite filter + the
  Z-complete subset to the operator's `L{n}` label). It turns red with a ⚠ + an operator warning log when
  the surface looks unreliable, gating on TWO thresholds (warn if either trips): the overall LOO RMS
  (`focus_surface_rms_warn_um`, 2.0 µm — a generally-noisy surface) and — the important one — the WORST
  single landmark's LOO residual (`focus_surface_worst_warn_um`, 4.0 µm ≈ one band width). An adversarial
  review caught that gating on RMS ALONE fails the headline case: averaging a single +8 µm typo over 40
  landmarks dilutes it to RMS ≈ 1.9 µm (< 2.0 → green), so one mistyped Z would slip through — the sibling
  pixel→stage calibration gate thresholds the worst residual for exactly this reason, and this now does too.

**Methodological decision.** The readout WARNS, it does not BLOCK banding/export — consistent with the
calibration-scale check, which also warns and defers to the operator (hand-typed Z are deliberate
measurements; the operator, not the code, adjudicates a flagged landmark). The threshold is config, not
hard-coded.

**Verification.** On the real well the readout renders green: "Focus surface fit: RMS 0.92 µm (spline, 40
landmarks); worst L18 off 2.0 µm" (0.92 < 2.0 → green). A unit test injects a +8 µm typo into one of 36
landmarks and confirms its leave-one-out residual is the largest (the in-sample fit would have hidden it);
mock tests confirm the green/red/hidden states, the ⚠ + operator log above threshold, and the worst-landmark
label mapping through a dropped landmark. Full fast suite green (1685). No behaviour change to banding for a
clean landmark set — the readout is purely additive.

---

## 2026-07-19 — Restoring the ORIGINAL thin-plate-spline focus surface (bands were still too straight)

**Motivation.** After the plane→quadratic fix (below), the operator checked the software and reported the
focal bands were *still* straighter than he remembered — they used to *undulate* along the focal-plane
contour. He is right: a single quadratic is one smooth global bend, whereas the surface used before the
2026-07-16 plane rewrite (and before that in the stage frame) was an **interpolating thin-plate-spline RBF**,
which follows the *local* topography and so draws visibly wavy bands. He asked to restore the original method.

**What was implemented.** `imaging/height_map.py` `HeightMap.fit_pixel_frame` now fits the **original
thin-plate-spline** (`scipy.interpolate.RBFInterpolator`, `kernel="thin_plate_spline"`, `smoothing=1.0`, ALL
landmarks — no outlier rejection, matching the pre-2026-07-16 band-path call) once there are
`_TPS_MIN_POINTS`(=10) landmarks; a sparser re-visit (4–9 landmarks) still falls back to an offset+tilt plane,
which an interpolating spline cannot be trusted to replace without wild swings. The quadratic model is
removed. `HeightMap` now records `kind` ("tps"/"plane") instead of `degree`; the round snapshot records the
surface kind honestly (a spline has no closed-form coefficients, so `coeffs` is `None` for a "tps").

**Methodological decisions (these touch the quantitative focus data).**
- *Spline over quadratic — deferring to the operator's domain knowledge, corroborated by the data.* The
  quadratic cross-validated marginally better (LOOCV 0.80 vs the spline's 0.92 µm) and I had chosen it on that
  basis. But the operator's eye — that the real focal surface is *wavier* than one quadratic bend — is borne
  out: reopening the well with the spline reproduces the 2026-07-05 collection's per-band cell counts almost
  EXACTLY (323/283/360/345/385/353 vs the 7/5 screenshot's 323/283/361/345/385/354 — 2 cells of 2051), because
  the spline **is** the surface the cells were collected under, whereas the quadratic drifted ~345 cells (17%)
  into adjacent bands. So the spline is not just what the operator prefers visually; it is the faithful
  reconstruction of the collection geometry. The ~0.12 µm-higher LOOCV is the price of that fidelity and is
  well within the band tolerance.
- *Pixel frame kept.* The spline is fit in the BF-pixel frame (not the pre-2026-07-16 stage frame), so the
  re-mount re-registration fix is retained; a thin-plate-spline is affine-covariant, so this does not change
  its shape. The RBF extrapolates steeply outside the landmark hull, which makes the same-day hull-gate fix
  (a cell outside the focus-surface hull is never banded/exported) more important, not less.

**Verification.** On the real well the fit selects the spline (`kind="tps"`, LOOCV 0.92, all 40 landmarks
kept — the original's MAD outlier rejection is disabled here, so none are dropped), z0 recomputes to 0.45 µm
(≈ the collection's 0.5), and the bands render **wavy** (confirmed by rendering the overlay — the stripes
undulate along the contour). Per-band counts match the 7/5 plan within 2 cells. Planar and sparse (<10-
landmark) controls fall back to a plane. Full fast suite green (1682). No collected spectrum is touched —
the surface only drives band drawing and future-export focus planning.

---

## 2026-07-19 — Restoring a curvature-aware focus surface (undoing the 2026-07-16 plane flattening)

**Motivation.** The operator noticed his focal bands, on reopening a completed well, now look "more
straight" — they used to follow the focal-plane contour (wavy). A 4-agent quantitative investigation traced
this to commit `e59252b` (2026-07-16), which rewired the band planner's focus surface from a **curved
thin-plate-spline** to a **flat tilted plane** `z = a·x + b·y + c` (bundled with a genuine improvement: a
stage→BF-pixel frame change that lets a re-mounted slide re-register). Only a flag + the landmarks are saved,
not the surface, so **every reopened pre-7/16 well is re-fit with today's model** — the curved surface the
cells were collected under is regenerated flat.

**Why it mattered (quantified on the real 40 landmarks).** This coverslip is genuinely non-planar, not just
tilted: the plane's held-out (leave-one-out) RMS is **1.54 µm** vs a curved fit's **0.80–0.92 µm** (~1.7×
worse); its residuals are spatially clustered (permutation p=0.0005, i.e. real structure, not autofocus
noise); and the flat vs curved prediction disagrees by up to **3.7 µm ≈ 0.9 of a 4 µm band** at the field
edges. This is not merely cosmetic: a **fresh export** planned on the plane would send the instrument to a Z
up to ~4 µm off for worst-case interior cells — beyond a high-NA objective's ~1–2 µm depth of field. It also
directly contradicts this project's own 2026-07-04 measurement, which had already called a planar model
"quantitatively inadequate" (±2.9 µm saddle/twist) for this rig.

**What was implemented.** `imaging/height_map.py` `HeightMap.fit_pixel_frame` is now **self-tuning**: it fits
an offset+tilt plane, then upgrades to a degree-2 curvature (saddle/twist) surface **only when** there are
comfortably more landmarks than the 6 quadratic parameters (`_QUAD_MIN_POINTS=10`) AND the curvature
cross-validates meaningfully better than the plane (LOOCV ≥5% lower). The chosen model is recorded in a new
`degree` field; `predict_pixel` evaluates whichever was selected. Everything downstream (`_focus_surface_or_none`,
`focal_bands.assign_bands`, the stage-frame adapter) is unchanged — it consumes the surface through the same
interface.

**Methodological decisions (these touch the quantitative focus data).**
- *A quadratic, not a thin-plate-spline.* On these landmarks a degree-2 surface cross-validated **better** than
  the TPS (LOOCV 0.80 vs 0.92 µm) and is far more robust: it is a 6-parameter global fit that cannot discard
  landmarks (the old RBF drops 16 of 40 under MAD outlier rejection on this steep well) and has no smoothing
  knob to tune. A "saddle/twist" — exactly what the 7/04 entry measured — *is* a quadratic, so degree 2 is the
  physically-motivated order; the TPS's extra flexibility was fitting noise (hence its worse held-out error).
- *Self-tuning by cross-validation, not a hard-coded model.* A genuinely planar well, or a sparse re-visit
  with only 4–6 landmarks, stays a plane (verified) — so the change cannot inject false curvature or
  destabilise the re-acquisition path, where few landmarks are the norm.
- *The pixel frame is kept.* The 7/16 stage→pixel change is a real fix (re-mount re-registration) and is
  retained; only the *model* (curved→flat) is reverted. We did **not** go back to the stage-frame RBF, which
  would reintroduce the day-0 staleness bug.
- *Scope: display AND future planning.* Reopened pre-7/16 wells now draw contoured bands, and — the real
  reason to fix it — new exports are planned on the accurate surface. **No already-collected spectrum is
  touched**: collection focus was set live at the instrument on the collection date; the surface only feeds
  band drawing and export planning.

**Verification.** On the real well: the new fit selects **degree 2, LOOCV 0.80 µm** (vs plane 1.54), and the
surface bends up to 4.7 µm from the plane. Reopening the un-repaired session now recomputes **z0 = 0.43 µm**
(≈ the collection's 0.5, vs the plane's 2.6) with band set-Z matching the 7/5 plan within 0.1 µm — i.e. the
z0 shift that had scattered the band list is gone at its root. A genuinely-planar control set stays degree 1;
a curved 6-point set stays degree 1 (too sparse). Full fast suite green (1680 passed) including the mypy
surface contract and save/restore. A residual ~17% of measured cells still fall in an adjacent band versus
the *exact* collection surface (the quadratic is a close but not identical match to the collection-time TPS),
which is why the per-well reconstructed snapshot remains the authoritative as-collected record.

**Fast-follow (same day) — don't band a cell on an extrapolated Z.** The adversarial review flagged a
pre-existing hull mismatch the curvature-aware surface makes riskier: cells are hull-clipped for banding
against the COMPLETE-landmark hull (pixel + stage — the calibration trust region), but the focus surface is
fit only on Z-complete landmarks (pixel + stage + Z). If a corner landmark is placed with a stage coordinate
but no focus Z, the clip hull is a *superset* of the surface hull, and a cell in the gap would be binned by
an EXTRAPOLATED Z and acquired at that band's set-Z — out of focus. The old flat plane extrapolated mildly;
the quadratic can be several µm off, the exact error this work removes. `_compute_band_plan` now calls
`assign_bands(..., include_extrapolated=False)`, so any cell outside the focus-surface hull gets **no band
and is never exported** (only flagged), with an orange warning telling the operator to add a landmark Z near
it. This is a **no-op on the real wells** (all 40 landmarks are Z-complete, so the two hulls coincide and 0
cells are dropped — verified: identical z0/degree/band counts before and after) and a safety net elsewhere.

---

## 2026-07-19 — Reconstructing a legacy well's focal bands from its own save history

**Motivation.** Reopening a completed collection (`Save_Session_21`, well HDF7_2D_26; 2051 cells in six
focal bands) showed a **scattered** band list — measured cells spread across ~12 bands with partial
fractions and gaps — instead of the six clean bands the operator had collected (confirmed against a 7/5
screenshot of the original plan). The operator was right that no data was lost; the display was wrong.

**Root cause (diagnosed, not assumed).** A band's index is `floor((predicted_Z − z0) / 4 µm)`, and
`z0` is the *minimum predicted-Z over the currently gated cell set*. The focus surface never moved — the
40 landmarks are byte-identical across every save (13→22), so every cell's predicted-Z is fixed. But
between collection (7/5, `z0 = 0.5`) and the reopened save (7/7, `z0 = 2.645`) a few low cells were
excluded/gated, lifting `z0` by ~2 µm — half a band — which renumbers every band and smears each original
band across two current bins. The earlier completion fix (deriving status from measured cells) made the
list *honest* but, under the shifted `z0`, honestly scattered. **Spectra were never affected**: each cell
was measured in focus at its band's set-Z; only the band *bookkeeping* drifted.

**What was implemented.**
- *Reconstruction from the incremental save series* (`tools/repair_legacy_focal_bands.py`). The provenance
  that was never written per-cell is nonetheless recoverable: the well was saved incrementally, and each
  save added exactly one collection event, so the cells present in save *N* but not *N−1* are exactly that
  band's cells. Diffing `measured_ids` across saves 13,14,16,18,20 recovers the six bands' membership
  exactly; the one save that added two bands at once (9 & 11) splits on a **clean, empty Z-gap** (41–43 µm,
  zero cells, because band 10 was never collected). Reconstructed counts reproduce the 7/5 screenshot
  band-for-band (323/283/361/345/385/354).
- *Display-only provenance, deliberately NOT an acquisition round.* The reconstruction is stored as a new
  `collected_band_snapshot` state key (a `band_plan_snapshot`, restored from `manifest.display`) plus a
  per-cell `cell_collect_z`. A new read-only branch in `_refresh_band_list` renders it, and
  `_band_review_active` treats its presence as review mode. The on-image band **overlay** is repainted
  from the snapshot's own `z0` (surface + transform are frame-invariant, so only the binning origin comes
  from the snapshot), so the stripes line up with the reconstructed list instead of the scattered live
  recompute — "Show bands on image" works in review, it does not silently do nothing. (A finished
  *multi-round* well, whose geometry lives inside an `AcquisitionSession`, still hides its overlay: there
  is no single-round field to paint.) The mechanism is kept **off** the `AcquisitionSession` path on
  purpose (see decision below).
- The repair writes a **new** `*_REPAIRED.zip`; the originals are untouched and every data file in the copy
  is byte-identical (only `manifest.json` gains the two provenance keys).

**Methodological decisions (affecting the scientific record).**
- *Band membership is exact; set-Z is nominal.* Which cells belong to which band comes from the recorded
  save-diffs (exact). Each band's displayed set-Z is the nominal band centre under the collection-time
  `z0 = 0.5` grid (matches the 7/5 screenshot). Set-Z is **displayed geometry only** — the spectra are
  independent of it — so the ~±2 µm spread of a band's cells around its nominal centre is not a data error.
- *No fabrication; reconstruction is flagged and surfaced.* Every stored value (indices, set-Z, dates,
  counts) is derived from fields already in the files (`bands_collected`, `band_timestamps`) and
  corroborated by the screenshot. The snapshot carries `reconstructed=true` + its source, and the band
  list header renders "**RECONSTRUCTED (from incremental saves 13–20)**" so it can never be mistaken for
  geometry recorded live. The one cell (id 579, itself excluded) that lacked a predicted-Z for the 9|11
  split was assigned to band 11 by nearest-band fallback; this is disclosed in the persisted
  `reconstruction_notes` and shown in the list.
- *Why display-only, not a backfilled round.* An initial attempt attached one `AcquisitionSession`, which
  reclassified the well as *committed*. An adversarial review caught that this (a) makes the frozen-labels
  guard **fatal** on six pre-existing orphan cells (measured ids absent from `labels.npz`) that the well
  had always tolerated — breaking Explore/Results/Group Stats/Ask/ML on the very well being repaired — and
  (b) nulls `um_per_px`, silently switching cell area from µm² to px². The display-only key avoids both:
  `committed` stays `False`, the orphans stay softly tolerated, and calibration is preserved. Analysis
  outputs are therefore unchanged by the repair.

**Verification.** Reconstructed counts match the 7/5 screenshot exactly. A three-lens adversarial review
(reconstruction logic / downstream effects / scientific honesty) verified the membership math independently,
caught the committed-well blocker in the first approach, and drove the honesty disclosures now in place.
After the fix, loading the repaired file through the real app confirms: `committed=False`; Explore and
Results build without error; `um_per_px` preserved (0.7566 µm/px); the band list shows the six clean bands
with the RECONSTRUCTED marker and fallback note; and "Show bands on image" repaints the on-image stripes
from the snapshot's z0 (verified visually — the stripes match the six reconstructed bands, isolated at
4/9/15 and contiguous at 11–12–13). Full fast suite green with new unit tests for `collected_review_header`,
the extended `_band_review_active`, the inert review-mode click handlers, and the snapshot overlay paint.

---

## 2026-07-18 — Multi-round focal bands: per-round scoping + per-cell provenance

**Motivation.** Acquisition proceeds in rounds: the operator returns to the same glued coverslip on later
dates and measures **new** cells (a cell is never re-hit — re-measuring records laser dose, not storage
time). Each round the coverslip is re-mounted and re-registered, so the focus surface — and therefore
every focal band's set-Z, boundaries, and index numbering — is genuinely different, and the candidate cell
set differs too. "Band 3" in round 1 is not the same physical Z-slice as "band 3" in round 2. This is the
same failure class as the completion bug fixed earlier the same day (band state keyed to a recompute-
dependent index), but across rounds the renumbering is guaranteed, not incidental.

**Principle (the design lesson made structural).** Focal bands are per-round, ephemeral acquisition
scaffolding. The durable, cross-round-safe record lives on the CELLS: each measured cell carries its round
(`round_of_cell`) and the focus-Z it was collected at (`cell_collect_z`). Cross-round questions join per
cell, never per band index. Because a cell belongs to exactly one round, these accumulate collision-free.

**What was implemented** (spec + plan in `docs/superpowers/specs|plans/2026-07-18-multi-round-focal-bands*`):
- *Draft-gated candidate scoping* (`acquisition_session.banding_candidates`): when a NEW round is being
  planned (a draft round is active), the band plan is built over only that round's unmeasured cells, so its
  `z0` and partition cover this round's targets; with no draft (single-round wells, reviewing a completed
  one) all cells are used — byte-unchanged from before, so legacy behaviour cannot regress.
- *Transient band-state reset* on a new round (`_reset_band_lifecycle`): the previous mount's band-index-
  keyed lifecycle state (`bands_exported`/`bands_collected`/`band_npts`/`band_timestamps`) and the cached
  plan/fill are cleared, since those indices name bands that no longer exist. `cell_collect_z` is **not**
  cleared — it is the per-cell provenance that must accumulate across rounds.
- *Per-round band-geometry snapshot* (`focal_bands.band_plan_snapshot` → `AcquisitionSession.focal_band_plan`):
  on commit, a compact JSON-native record (tolerance, z0, band-width, per-band set-Z + this round's cell
  counts, and the fitted plane coeffs when available) is written into the round's `acquisition_session`, so
  the round's focal geometry is faithfully reconstructable later — never re-derived from a mutable,
  mount-dependent recompute.
- *Snapshot review*: reopening a fully-collected well (no draft) shows the newest round's stored snapshot
  read-only, headed by the round id/date, instead of a blank list or a mislabeled current-surface plan.

**Methodological decisions.** No spectrum, coordinate transform, or focus math changed — this is provenance
and display correctness only. Cross-round comparison is explicitly cell-keyed; bands are never aligned or
renumbered across mounts (physically meaningless). The snapshot stores counts + set-Z (O(n_bands)), leaning
on `cell_collect_z` for the per-cell Z, so it stays small.

**Verification.** Built via subagent-driven development (a fresh opus-4.8 implementer per task, TDD), with a
developer + data-scientist persona review after each task standing in for the operator. Those reviews caught
two real HIGH defects the implementer missed — the reset omitted `bands_exported` (round-1 export markers
would bleed into round 2), and the snapshot-review branch was gated on the wrong condition (`band_plan is
None`, which never fires under draft-gated scoping, instead of `draft_round is None`) — both fixed and
mutation-verified. Pure unit tests for `banding_candidates`, `band_plan_snapshot`, `snapshot_review_rows`,
and `_reset_band_lifecycle`; a two-round provenance-join test proving per-cell (round, Z) reconstructs with
no band identity and no id collision; headless `_refresh_band_list` tests for the review mode. Full fast
suite green.

## 2026-07-18 — Snapshot-review panel: gate on draft state, name the round being reviewed

**Motivation.** Reviewing a completed multi-round well (reopened with no new draft) is supposed to show
each committed round's *stored* focal-band geometry read-only, because the recomputed all-cells plan
reflects the *current* surface, not the round's. A dual-persona review of that review path found two
defects: (1) the read-only rows were gated on `if band_plan is None`, which is the wrong condition — with
no draft, `banding_candidates(has_draft=False)` returns all cells so `band_plan` is non-None and the rows
never render; the branch instead only fires while a draft with zero remaining candidates is active, where
it mislabels a *prior* completed round's bands as "collected this round"; and (2) the rows carried no round
identity, and the fallback picked the first *reversed* session with a snapshot — not necessarily the latest
— so an operator could not tell which round's geometry they were seeing, and a stale older round could
render under a generic "collected this round" label.

**What changed.** In `targeting_acquisition.py::_refresh_band_list`, the snapshot review is now gated on
`draft_round is None` (a live draft suppresses it entirely) and takes precedence over the live band list in
that no-draft completed-well case, independent of whether the current-surface `band_plan` recomputed. It
selects the **true newest** committed session (`acquisition_sessions[-1]`, appended chronologically) and,
when that round has no stored `focal_band_plan`, prints "Round N band geometry not recorded." rather than
silently borrowing an older round's rows. A new pure `focal_bands.snapshot_review_header(session_id,
acq_date)` renders a "Reviewing round <id> (<date>) — read-only" header above the rows, and
`snapshot_review_rows` drops the misleading "(collected this round)" phrasing (there is no active round
during review) in favor of "<n> cells collected".

**Methodological decisions.** No quantitative or spectral data is touched — this is a review-panel
correctness/clarity fix. The durable per-cell provenance (`cell_round` / `cell_collect_z`) and the stored
snapshots are unchanged; only which snapshot is displayed, and how it is labeled, changed. The per-band
count shown remains the round's collected-cell count (`n_round_cells`); adding a planned-vs-collected
denominator would require extending the snapshot format and was left out of this minimal fix.

**Verification.** Added three headless tests (`test_targeting_window.py`) driving the real
`_refresh_band_list` against a real `QListWidget`: the review renders the newest round's header + row even
when `band_plan` is non-None (the exact scenario the old `bp is None` guard skipped); a live draft
suppresses the review so a prior round is never mislabeled; and a newest round lacking a snapshot reports
"not recorded" instead of falling back to an older round. Per the repo's mutation-testing rule, reverting
the guard to `if bp is None` was confirmed to turn all three RED. Updated the `snapshot_review_rows`
formatter test and added a `snapshot_review_header` test. Full imaging + targeting + core suites: 877
passed.

## 2026-07-18 — Focal-band completion: derive from measured cells + persist per-cell collection Z

**Motivation.** On reopening a multi-day-collected session the operator saw focal bands whose "complete"
status disagreed with the cells that were actually collected — measured (steel-blue) cells sat in bands the
list marked "remaining." Systematic investigation (reconciling the real session through the app's own load)
found that **38% of the 2051 measured cells fell into bands not marked collected**, and that this was
present from the very first collection. The initial "surface drifted" hypothesis was disproved: the focus
surface (40 landmarks + Z) and the recomputed `z0` (2.6451779387…) are byte-identical across all ten
incremental saves of the well, so the band plan reproduces exactly.

**Root cause.** Band completion was keyed to a bare **band index**, and a band index only means
`floor((predicted_Z − z0) / (2·tolerance))`. `z0` is the *minimum predicted-Z over the gated cell set*, so
it shifts whenever the gated set changes — a cell excluded, an FL gate/threshold edited — which happened
across this collection. `_load_band_result` records `measured_ids` = every cell in the loaded result file
but `bands_collected` = only the *mode* band, so once `z0` shifts the persisted index stops naming the band
its cells were collected under. The guard meant to catch this (`_band_plan_sig`) is reset to `None` on load
(so its clear is skipped) and only hashes `(z0, width, n_bins)`, missing a mid-session renumber — its audit
trail is empty. **No spectral data is affected**: each band's cells were exported and measured at that
band's set-Z *as defined at export time*, and a band's cells are within ±tolerance of their own set-Z by
construction, so every cell was measured in focus; only the per-band bookkeeping was wrong.

**What changed (two parts).**
- *Fix #1 — display derived from cells.* New pure `focal_bands.band_collection_status(band_cells,
  measured_ids) → {band_idx: (n_measured, n_total)}`. `_refresh_band_list` now shows **✓ complete** (all
  cells measured), **◐ N/M cells measured** (partial), or **remaining** (none) from this — never from a
  stored index. `_ensure_band_fill` derives its "has data" set the same way, so the exported-but-awaiting
  amber marker reflects reality. Self-consistent with whatever the current plan is; immune to `z0` shifts.
- *Fix #2 — per-cell collection-Z provenance.* `_export_one_band` now records `cell_collect_z[cell_id] =
  band.set_z_um` for every exported cell (new savable key `cell_collect_z`, persisted in the display block,
  JSON-native `{str(id): float(z)}`). The focus-Z each cell was collected at is now stored as data, never
  re-derived from a transient index. Absent on legacy sessions (read as `{}` — backward compatible).

**Methodological decisions.** Completion is now a property of the CELLS (reliably recorded), not of a band
index; a partially-measured band is honestly reported as partial rather than being forced to complete/
remaining. `cell_collect_z` is the durable record any Z-resolved analysis should use going forward — the
same lesson the per-point-XY provenance work applied. No change to any spectrum or coordinate.

**Verification.** Reproduced the failure by loading the real session (`Save_Session_21`) through the app and
reconciling: bands 3/8/10/14 held 784 measured cells while shown "remaining"; bands 11/12 were 100%
aligned. Pure unit tests for `band_collection_status` (incl. a z0-renumber regression that the old
index-based check would get wrong). `cell_collect_z` tested against a real `AppState` (savable, unrouted,
dirty-on-write) + a JSON manifest round-trip. Re-ran the real session end-to-end after the fix: the band
list now reads band 3 = "◐ 140/396", band 4 = "◐ 183/345", bands 11/12 = "✓ complete", and the
never-collected bands = "remaining" — no measured cells stranded. Full fast suite green (the two
`_ensure_band_fill` tests were updated to the new measured-cell contract). Panel boots headless; the legacy
session (no `cell_collect_z`) loads without error.

---

## 2026-07-18 — Optimal Sensor Placement experiment (Phase 1: acquisition, export, provenance)

**Motivation.** For a fixed measurement budget, where should Raman points be placed inside a cell to
model its chemistry most accurately, and how many points suffice? This is the optimal-sensor-placement /
optimal-experimental-design question (kriging + greedy submodular selection; Krause–Singh–Guestrin). The
key experimental trick (planning doc `docs/planning/optimal_sensor_placement_raman_plan.md`) is that
there is **no separate sparse acquisition**: every selected cell is sampled once on a *dense* grid, and
every sparse-N scenario is then simulated by hiding measured points. Because greedy submodular selection
is *nested*, one dense acquisition per cell yields the entire accuracy-versus-N curve in simulation — the
cost of the sweep collapses from triangular (`n(n+1)/2`) to linear (`n`). This entry is **Phase 1**: the
acquisition-planning, export, and provenance-persistence half. The kriging / R²-vs-N analysis (Phase 2)
is deliberately deferred, but Phase 1 was built so as not to corner it.

**What was implemented.**
- **Pure dense-grid generator** (`imaging/grid_sampling.py`): a hexagonal (default) or square lattice at
  a µm→px-resolved pitch, clipped to the cell's outline-rasterized mask and eroded by an edge margin
  (distance transform ≥ margin). Unlike `cell_sampling.points_for_outline` (a sparse radial/medial
  sampler that *prunes* to ≤N points), this keeps **every** lattice point inside the eroded mask — 36–50+
  per cell. Deterministic and versioned (`GRID_ALGO_VERSION`); optional seeded jitter creates short-lag
  point pairs for variogram estimation at no coverage cost.
- **Pure experiment core** (`targeting/sensor_placement.py`): grid generation over selected cells, the
  export-name → planned-XY sidecar, the honest time budget, the spot-independence ratio, and a
  self-describing JSON-native persisted block.
- **UI section** (`targeting/targeting_sensor_placement.py`, `SensorPlacementMixin`): an "Optimal Sensor
  Placement" group in the Targeting Setup coverage column (after Focal Z-Banding). A new mutually-exclusive
  "select cells" click mode, a spacing/margin/set-Z form, a live region-coloured grid preview (debounced),
  a count + budget + adequacy/spot-independence readout, and a distinct "Export Sensor-Placement Grid"
  button. It reuses the app's existing click-mode family, overlay idiom, and shared export planner/guards —
  a thin handler, not a parallel exporter.
- **Per-point XY provenance seam** (the Phase-2 unblocker): `pointlist_results.MergedResult` gained a
  `sample_points` field; `merge_band_results` threads planned XY from the export sidecar keyed by point
  name; `write/read_merged_npz` round-trip optional `point_x/point_y` arrays; `session_io._brhash` now
  folds those arrays in; and `point_provenance.provenance_from_cells` prefers a passed map, else recomputes
  exactly as before.
- **Persistence** (`app_state.SAVABLE_KEYS` += `sensor_placement`, restored by a new
  `_restore_sensor_placement`), config defaults (`configs/config.yaml → targeting.sensor_placement`), and a
  `sensor_placement` gui_capture scenario.

**Methodological decisions (several touch the scientific data — called out).**
- **Per-point measured XY is now persisted, and this is the scientific spine.** Kriging needs each
  spectrum's *true* measured location. Previously that location was *recomputed* from the point count via
  the radial sampler — which for a mask-clipped grid is both the wrong pattern and non-reconstructible
  (edge points are dropped, so count no longer determines geometry). The export writes a sidecar mapping
  each point's export name (`c{cid}_p{k}`, the exact string WITec reads back) to its planned pixel `(x,y)`;
  calibration guarantees planned == measured. That map is joined at merge time and persisted, so Phase-2
  reads the real grid. The change is strictly additive/opt-in: a normal (non-grid) acquisition and every
  legacy session behave byte-identically (the live `pointfl_colocalization_experiment` caller is
  unchanged). Folding XY into the npz content hash was essential — otherwise the incremental-save
  copy-forward would silently reuse a stale, XY-less bundle and drop the load-bearing positions.
- **One constant Z for the whole experiment (not per-point Z).** A focal band *is* a set of cells within
  one Z tolerance, so the experiment runs at a single operator-focused `set_z` (the selected band's Z,
  auto-filled and editable). The grid generator produces XY only; the export is a single CSV at that one Z,
  recorded once in the manifest. Kriging is over cell *area* only — wavenumber and Z are not interpolation
  axes.
- **The reconstruction is over the *eroded interior*, not the whole cell.** The edge margin (single-cell
  purity — the laser must not straddle the boundary) removes a peripheral annulus, which is exactly the
  cytoplasm/periphery that is hardest to reconstruct and where kriging extrapolates. Any future
  "R²/RMSE over the cell area" is really over the sampled interior; this is surfaced as a panel caveat.
- **Grid density is a µm spacing, giving a variable count per cell.** The time budget is therefore
  computed from the *actual* exported point total × per-spot time (`n_cell_points`), never `n_cells ×
  nominal`; the panel shows min/mean/max counts, warns when spacing drops below ~2× the laser spot
  (pseudo-replication), and warns when a cell can't reach a useful N cap.
- **Region (nuclear/cytoplasm) is derived live at read-back, never frozen** into the saved grid, so a
  later nucleus re-draw cannot mislabel stored points; the export sidecar keeps an export-time region
  snapshot only as a record.
- **One-band selection is a spatially clustered convenience sample** (cells share a constant-Z stripe of a
  tilted coverslip); per-cell kriging is unaffected, but any across-cell plateau CI carries within-band
  variance only — a noted caveat, not a code issue.

**Verification.** TDD throughout, with the repo's mutation-testing discipline on the load-bearing guards:
the grid edge-margin guard and the `_brhash` XY-fold were each shown to turn the guarding test RED when
neutralised and GREEN when restored. New pure tests: `test_grid_sampling.py` (count ∝ 1/spacing², all
points inside the eroded mask, determinism, hex/square, seeded jitter, degenerate→[]),
`test_sensor_placement.py` (generation, the export-name join, sidecar, budget, additive manifest block,
JSON-native persisted block). Seam tests: the persisted grid ≠ the radial recompute, and provenance reads
the persisted grid (`test_point_provenance.py`); XY survives the incremental copy-forward
(`test_session_io.py`); the merge threads/round-trips XY (`test_pointlist_results.py`). Persistence is
tested against a **real `AppState`** (savable-and-unrouted, whole-value write marks dirty, restore
clears a prior session's grids, seg-signature drift warns without discarding). The full fast suite is
green (1647 passed), including the codebase-metrics length gate and the restore-order pin (updated for the
new `_restore_sensor_placement`). Critically, the panel was booted headless (`gui_capture --scenario
coverage` and the new `--scenario sensor_placement`) — the fast suite never builds the panel, and the
boot caught a real widget-ordering bug (`_pxsz_spin` read before its section is built) that no unit test
would have. The end-to-end scenario exports a real grid (3 cells → ~900 points at one set-Z), writes the
CSV + the per-point-sidecar manifest with the shared export `schema` string **unchanged** (additive
block), and persists the experiment block.

A final **5-agent adversarial review** of the seams (provenance, persistence, export, generator, UI)
found seven real defects the green suite had missed — most importantly two data-integrity bugs: (a)
session restore wrote the block into state but never rehydrated the runtime mirrors / spinners, so a
reopened experiment was silently overwritten by the next edit and a re-export used the wrong constant Z;
and (b) the grid mask was not False-padded on its min-x/min-y sides, so `distance_transform_edt`
overestimated edge distance there and the edge-margin erosion silently failed on flat left/top cell edges
(a single-cell-purity violation reproduced on a thin rectangle). Both were fixed with regression tests;
the padding fix is mutation-consistent (it removes exactly the boundary-leaking points). Also fixed: the
band set-Z read the wrong `band_plan` shape (`{'plan': …}`), band-click and cell-select were not mutually
exclusive, the export region snapshot was taken against a stale preview grid, an empty `sample_points`
map skipped the outline recompute, the XY join was by raw name rather than parsed `(cell,sub)` identity,
and an absurdly small (mis-scaled) spacing could OOM the generator (now capped). The full fast suite is
green after the fixes.

A second, complementary **dual-persona review** (two developer lenses + two data-scientist lenses, each
finding then adversarially refuting) confirmed five more real defects out of sixteen raw findings — the
data-scientist lens earning its place by catching a domain bug the engineering pass missed: **(1)** after
an export, nudging the spacing spinner plus any commit (a cell click, "use band Z", clear) overwrote the
persisted grid, and since the merge joins acquired point names to the *persisted* grid, `c{cid}_p{k}`
would silently re-map onto a different lattice position — every variogram corrupted with no error. Fixed
by freezing the exported geometry into a separate `block['exported']` snapshot that preview edits never
touch and the merge prefers. **(2)** The grid-density adequacy warning keyed on the *densest* cell, so one
dense cell silenced it while most cells were too sparse — inverted logic (the ≥30-held-out rule is
per-cell); now keys on the sparsest. **(3)** `make_block` copied config verbatim, but `margin_px =
margin_um / abs(cal.transform.a)` is `np.float64` on the real calibrated path, which would make the
manifest's `json.dumps` raise and abort the *entire* Save Session — now coerced to native. **(4)** A
pre-existing sibling of the XY-hash bug: `session_io._brhash` also omitted `round_id/cell_round/
blank_round`, so a round-only backfill could copy a stale npz forward and lose the cross-visit round
binding — now folded in. **(5)** The generator's OOM cap only covered small spacing; a mis-scaled *large*
edge margin blew up `np.pad` — now guarded symmetrically. All five fixed with regression tests
(TDD/mutation where applicable); full fast suite green.

---

## 2026-07-18 — Focal-band overlay: collection-independent color + smoothed boundary

**Motivation.** Two operator-reported issues with the focal Z-band overlay in Targeting Setup (the
alternating dark-/light-blue fill that shows which cells fall in which focal band). (1) The yellow
boundary outline of a *selected* band was a visible pixel staircase. (2) Collecting a band's cells
recolored that band's fill grey, which broke the blue/light-blue alternation the operator uses to *read
the focal banding itself*. The operator's point: collection status is already shown by the cells (measured
cells render steel-blue), so collecting a band should not disturb the band-color pattern.

**What changed.**
- *Boundary smoothing.* The selected-band outline (`_update_band_sel_edge`) now traces `find_contours`
  on the coarse band mask after a 4× bilinear upscale + light Gaussian, the same smooth-edge trick the
  band FILL already used. The drawn edge on the operator's real band went from a ~31° mean vertex turn
  (staircase) to ~1.1° (smooth), with the boundary POSITION unchanged.
- *Collection-independent color.* `_ensure_band_fill` now paints the dark-/light-blue parity colors for
  every in-band region — live AND collected alike. Only a band that has been **exported but not yet
  collected** is still tinted amber (an in-flight marker the cells do not otherwise carry). The grey
  "collected" recolor was removed entirely.

**Methodological decisions (display only — no quantitative data touched).** Both changes are purely about
the *appearance* of the band overlay; band index assignment, the focus surface, the export coordinates,
and every spectrum are byte-for-byte unaffected. The deliberate semantic decision is that the band FILL is
now a **focal-banding indicator**, decoupled from acquisition workflow status — which is read from the
cells (steel-blue = measured/collected) and, transiently, from the amber exported-not-collected tint. The
fill cache still invalidates on a collected/exported-set change, because a band going exported→collected
must flip amber→blue.

**Verification.** TDD: a new test asserts a collected band keeps its parity color and is never greyed, and
a guard test pins that exported-not-collected stays amber (both in `test_targeting_window.py`; the parity
test was watched fail RED — the collected bands came back all-grey — before the fix). Full targeting suite
243 passed; whole fast suite 1608 passed. Real-session boot (Save_Session_21, collected bands
{4,9,11,12,13,15}, show-bands on): every collected band renders 97% its expected parity color with **zero**
grey pixels, and the selected-band edge measures smooth (mean vertex turn ~1.1°). The GUI golden suite
verified UNCHANGED (30/30) for both edits: the selected-band edge is only drawn on a band click (no golden
selects one), and the compute-bands golden's fill carries no surviving collected set, so the collected→blue
recolor does not reach it — the behavior is pinned by the two unit tests and the real-session boot instead
of a new golden (per the project's fewer-goldens discipline).

---

## 2026-07-18 — Ask tab: equivalence (TOST) test + honest wavenumber-coverage disclosure

**Motivation.** The operator asked (a) to confirm the per-wavenumber statistics run at EVERY wavenumber
rather than a ~600 subset, and (b) to add an **equivalence test** as an option — a test that can positively
conclude two groups are the SAME, which a non-significant difference cannot.

**Wavenumber coverage — investigated, not a bug.** The WITec detector records **1024** native samples
per spectrum spanning ≈ −330 to +3806 cm⁻¹ (the raw axis is far wider than the fingerprint region; the
step is ~4 cm⁻¹/pixel because the CCD is linear in wavelength, not wavenumber). The ONLY spectral-axis
reduction in the whole pipeline is a single contiguous crop to the informative window
`crop_range = (370, 3100)` (`preprocess.py`), which keeps **668** of the 1024 points on the operator's real
data — there is NO decimation, binning, or resampling anywhere, and every per-wavenumber test
(`permutation_test`, `paired_permutation_test`, `spearman_perm`, and the new equivalence test) iterates
ALL columns it is handed. The operator's "~600" is exactly that cropped fingerprint window. The Compare and
Correlate results already disclosed the tested window ("Analysis: …–… cm⁻¹ (N points)"); the
Nuclear-vs-Cytoplasm result did not, so it now shows the same note — closing the perception gap that
prompted the question.

**Equivalence test — what and how.** Equivalence is a per-wavenumber **TOST via the confidence-interval
duality**: a wavenumber is declared equivalent when the two-sided `(1 − 2α)` percentile-bootstrap CI on the
mean difference lies entirely inside an equivalence band `(−margin, +margin)`. It is exposed as a
**question toggle** — "Test for a difference" vs "Test for equivalence" — that applies to BOTH group-mean
comparisons: **Compare** (two named groups, unpaired → `group_stats.equivalence_test`) and **Nuclear vs
Cytoplasm** (within-cell paired → `group_stats.paired_equivalence_test`, on the per-cell nuclear−cytoplasm
deltas). It is hidden for Correlate. (An earlier draft made equivalence a standalone template that could
only take two *named* groups — which meant you could not run it on the nucleus-mask-derived
nuclear/cytoplasm regions; the operator flagged this, so it became a question toggle over the existing
comparisons.) Both compute functions reuse the existing (previously dormant) bootstrap-CI machinery
(stratified for two-group, cell-resampled for paired), each run with its own generator so no other test's
numbers change; both return a new `EquivResult`.

**Methodological decisions (quantitative).**
- **Margin is data-derived, not invented.** The default equivalence bound is a *standardized* effect size,
  **Cohen's d = 0.20** (Lakens 2017 "small"), converted per wavenumber to Δ-units via the pooled
  within-group SD the code already computes. On L2-normalized, baseline-subtracted spectra the Δ scale is
  ~1e-3, so a fixed absolute margin would be a fabricated number of the wrong order; the standardized bound
  self-scales to each band's dispersion. Where a band has zero within-group dispersion the standardized
  bound is undefined (NaN) and that wavenumber is reported **not equivalent** — never fabricated as
  equivalent despite Δ ≈ 0. The margin is operator-adjustable in the UI.
- **Margin kind is selectable (Cohen's d vs raw Δ), added after a literature check.** A four-angle
  literature search (2026-07-18) found there is **no Raman/cell-imaging convention** for an equivalence
  margin to copy — the field tests for *difference*, not equivalence — and the general-statistics anchors
  are Cohen's d = 0.2 (strict) / 0.3 (Lakens' worked example) / 0.5 (lenient), with the methodology
  leaders (Lakens 2017/2018) explicitly deprecating benchmark bounds in favour of a justified SESOI, and
  cautioning that a *standardized* (d) bound is slightly biased because the same sample estimates the SD
  used to standardize — they prefer raw-unit bounds when a meaningful raw scale exists. So the UI now
  offers a **"Cohen's d / Raw Δ"** toggle: Cohen's d (default 0.20, self-scaling) or an absolute Δ bound in
  the same raw (L2-residual) units as the difference plot (the d=0.2 equivalent is ≈ 0.001 on this data, so
  the raw spin is reconfigured to a 5-decimal ~1e-3 scale). The margin-guidance tooltip states the 0.2/0.5
  sensitivity-pair recommendation and that the bound should be justified from biological meaningfulness,
  not the label. `equivalence_test` / `paired_equivalence_test` already accept `margin_kind`; the header +
  saved provenance record which kind was used.
- **Equivalence needs precision, and the UI says so.** TOST is not "failure to reject": an under-powered
  band (CI wider than the margin) is reported "not established", which is explicitly labelled as NOT
  evidence of a difference. Verified by test (`test_underpowered_study_cannot_declare_equivalence`).
- **Multiplicity — v1 is per-wavenumber, uncorrected, and labelled as such.** The equivalence decisions are
  not corrected for testing the whole spectrum simultaneously; the status line and the saved provenance
  record state this plainly. The difference-test correction dropdown (FWER/FDR/raw) is hidden in
  equivalence mode because it does not apply. A simultaneous-band correction is the documented follow-on.
- The equivalence plot inverts the difference plot's colour meaning (a coloured point = "same"), so it uses
  its own two-class palette + legend (teal "equivalent" / grey "not established"), swapped in when the
  template is selected, to avoid reusing the green/red "significant change" colours.

**Verification.** New pure tests in `test_group_stats.py` (planted-difference bands never equivalent while
quiet bands are; determinism under seed; wider margin ⇒ superset equivalent; NaN margin where SD = 0;
input guards) and `test_diff_display.py` (equivalence partition + distinct palette). A behavioral
`test_ask_panel.py::test_ask_equivalence_run_and_save_match_a_direct_call` drives the real panel end-to-end
(select template → Run → Save) and asserts the persisted numbers equal a direct `equivalence_test` call.
While wiring it I found and fixed a latent test-fragility bug: the compare test read the alpha spinbox by
child-index, which the new margin spinbox displaced — it now selects by the `α=` prefix. Real-app boots
confirmed both arms: Compare + equivalence (margin control shows, correction dropdown hides, legend swaps)
and, end-to-end on the real session, **Nuclear vs Cytoplasm + equivalence — "259 cells paired; EQUIVALENT
at 365 of 668 wavenumbers (Cohen's d = 0.5)"** — saved as a JSON-serializable `nuc_cyt_equiv` record. Full
fast suite green.

---

## 2026-07-18 — Load/switch polish: no stacked load dialogs, no BF orientation flash

Two follow-up fixes to the eager-load + orientation work, both display-only (no scientific data touched).

**Two "Processing Raman spectra" dialogs stacked during a load.** The determinate load-progress dialog
now stays up through the whole load (read → restore → warm-build), but the eager Explore autobuild opened
its OWN busy dialog on top of it — two modal dialogs at once. Fixed with a shared transient
`_suppress_busy` flag (set on the AppState for the duration of the interactive apply+warm, cleared in a
finally): `explore_window._ex_show_busy` no-ops while it is set, so the load dialog is the single
indicator. Headless/scripted loads never set the flag, so their behaviour is unchanged.

**Brightfield flashed un-oriented (Targeting) or blank-loaded (Explore/Results) on a mode switch.** The 90°
view rotation is a `QGraphicsView` viewport transform that pyqtgraph resets when the panel is
reparented+resized by the central-widget swap. A timing probe pinned it: *immediately* after a switch the
transform is identity (un-rotated) and only becomes correct one event-loop turn later — the old code
re-applied it via `singleShot(0)`, and that gap is exactly when the compositor showed the bad frame. A first
attempt added a paint-hold with a **deferred** (`singleShot`) reveal; it removed the Targeting rotation
flash but traded it for a *blank* "load" flash on Explore/Results (the held-but-blank widget was composited
during the deferred gap) — the operator caught this. The real fix makes the reveal **synchronous**: a shared
`_reveal_oriented(central, show, hold, reapply)` freezes the plot's paints, shows, flushes the switch resize
with `sendPostedEvents` (pyqtgraph does its reset now, paints suppressed), then re-applies flips+rotation and
releases paint — all before returning to the event loop, so the ONLY frame ever composited is the final
oriented one. All three switches (Targeting / Explore / Results-reuse) route through it. Display-only:
rotation stays a viewport transform, coordinates unchanged. A boot confirms the transform is `ROT`
**immediately** after every switch (was identity) with paint re-enabled; unit tests pin the helper's
hold→show→reapply ordering, its refusal to hold without a releaser, and that the switches no longer defer.

---

## 2026-07-18 — Load a session fully up front (eager-build every mode) + determinate progress

**Motivation.** The operator preferred one longer load over a per-tab stall the first time each tab is
opened ("I'd rather wait longer up front"). Previously every mode's panel (Explore, Results with its four
analysis tabs, Help) was built lazily on first click, and the load dialog was an indeterminate spinner.

**What.** An interactive session load now, after restoring the bundle, runs a `warm_all_modes` pass that
eagerly builds Explore + the per-cell art, Results (BF overview + all four analysis tabs) while seeding its
reuse token, and Help — all on the main thread (Qt construction must be) — so the first click into each tab
is an instant reuse. The busy dialog is now a **determinate percent bar**: the worker read reports
fractional milestones (0–45%) and the main-thread restore + warm stages drive 45–100%.

**Methodological / integrity decisions.** Warm runs only on the INTERACTIVE path (`_load_session`); the
headless/scripting `_load_session_path` (used by the GUI-capture golden and unit tests) does NOT warm, so
the goldens and scripted loads are behaviourally unchanged. The read-progress callback threaded through
`session_io.read_session` is optional, side-effect-only, and fully guarded — a throwing progress sink cannot
corrupt the decoded bundle (pinned by test). Each warm stage is independently guarded, so a mode that fails
to warm just rebuilds lazily on click instead of blocking the load. No scientific data is touched.

**Verification.** New tests: `session_io` reports non-decreasing progress fractions ending at 1.0 and
survives a throwing callback; the `_load_session` worker-kickoff tests updated for the new `run_task`
(progress-capable) API. Real-app boot confirmed `warm_all_modes` builds Explore/Results/Help (~22 s on the
real well), the progress reaches 100%, and every subsequent mode switch is a fast reuse (~0.5 s) with all
seven analysis tabs present. Full fast suite green.

---

## 2026-07-18 — Display fixes: view-orientation glitch, silent Save icon, instant FL-name dirty flag

Three operator-reported UI fixes, none touching quantitative data.

**View orientation "glitches and rotates back to a previous state" (Targeting Setup).** The 90° view
rotation is a `QGraphicsView` viewport transform, which pyqtgraph resets to identity on every resize;
Targeting re-applied it with a bare, un-debounced `singleShot(0)` per resize event, so during any
resize/mode-switch burst the brightfield flashed to the un-rotated orientation and could even stick there if
the final deferred call was starved. Explore and Results were already glitch-free because they debounce the
re-apply. Targeting now uses the same persistent 30 ms debounce timer (stored on `self` so it is not
garbage-collected) feeding a single combined `_apply_view_orient` (flips + rotation + scale-bar re-counter),
which the return-from-Explore hook also calls — so the three paths cannot drift. **Coordinate safety:**
rotation stays a `QGraphicsView` transform and flips stay `ViewBox` axis inversions, both transparent to
`mapSceneToView`, so recorded landmarks and exported WITec stage coordinates are unchanged (guarded by a
test asserting rotation is not moved onto the data/ViewBox).

**Floppy Save icon opened the "Save As" dialog even when the session was already named.** The icon shared
the File-menu handler, which forced `save_as=True`. It now has its own handler calling `save_as=False`, so a
named session re-saves silently (the first/unnamed save still prompts); File ▸ "Save As" still always
prompts for renaming.

**FL-channel rename didn't mark the session dirty until focus left the field.** The Targeting FL
channel-name field had no dirty wiring at all and the Explore gate-group names only fired on
`editingFinished`. Both now mark dirty on `textEdited` (user keystrokes only — NOT `textChanged`, which
would false-dirty the programmatic `setText` during session restore); the Explore path additionally flushes
the typed name into the gate config per keystroke so a save can't persist a stale name.

**Verification.** New `test_view_orientation.py` (combined re-apply calls flip+rotate+scale-bar and survives
a scale-bar error; the resize re-apply is debounced not a bare per-event singleShot — a mutation guard on
the old glitchy pattern; rotation stays a GraphicsView transform) and static guards in `test_save_state.py`
for the silent-icon-save vs menu-Save-As split and the `textEdited` dirty wiring. Real-app boot
(coverage scenario) confirmed the app still boots and Targeting Setup renders. Full fast suite green.

---

## 2026-07-18 — Fix: physical scale bar drew vertical when the view was rotated for camera-matching

**Bug (operator-reported).** With a session whose view had been rotated to match the Raman camera, the
physical scale bar (and its "50 µm" label) rendered **vertical**, even though nobody had rotated the bar
itself. The expectation is that the bar defaults to **horizontal on screen** and only tilts if the user
rotates it.

**Cause.** The scale bar is a pyqtgraph ROI that lives *inside* the plot's ViewBox, so it is subject to
the same `QGraphicsView.rotate(view_rot)` viewport rotation that the "⟳ Rotate 90°" camera-matching aid
applies to the whole image. The bar was stored and applied as a *data-space* angle (default 0 = horizontal
in image coordinates); a `view_rot` of 90° or 270° therefore turned that data-horizontal bar into a
device-**vertical** one on screen. The image itself looks upright to the operator (that is the point of the
rotation), so only the bar appeared wrong. Confirmed by booting the app on a real `view_rot=270` session
and reading the ROI's device-space endpoints (data-horizontal → device-vertical).

**Methodological note (does NOT touch quantitative data).** This is purely how the annotation is *drawn*;
it changes no measurement. The scale bar's physical length is `length_um / pixel_size_um` pixels and the
pixel size is isotropic (aspect-locked view), so re-orienting the bar leaves the 50 µm it denotes exactly
correct. The label continues to use pyqtgraph `TextItem.rotateAxis` (aligns to the bar's on-screen
direction), so it follows the bar automatically.

**Fix.** The stored scale-bar angle is now **screen-relative** (0 = horizontal on screen). Three pure
helpers in `scale_bar.py` (`_base_roi_angle`, `screen_to_roi_angle`, `roi_to_screen_angle`) convert
between the stored screen angle and the data-space angle handed to `ROI.setAngle`, counter-rotating the
90°-step viewport rotation (axis flips only reflect, so the tilt depends solely on `view_rot` mod 180).
`_refresh_scale_bar` applies the compensation; `_on_scalebar_moved` strips it back out when persisting a
user drag (so a manual rotation round-trips); `_on_rotate` and the session-restore path re-counter after
`view_rot` changes. The restore ordering mattered: the bar is drawn by `_restore_gates_and_overlays`
*before* `_restore_display` sets `view_rot`, so a second `_refresh_scale_bar()` was added right after the
rotation is applied on load.

**Verification.** New pure unit tests in `test_scale_bar.py` (default angle draws horizontal at every
`view_rot`; screen↔ROI round-trip is stable; bad-input fallbacks), mutation-checked (breaking the base
angle to always-0 turns the guard RED). End-to-end, the real app was booted on the `view_rot=270` session
and the targeting plot grabbed to PNG: the bar and label render **horizontal**; driving the real
"⟳ Rotate 90°" button (270 → 0) keeps them horizontal while the stored angle stays 0. Full fast suite
green (1580 passed); GUI goldens verified green (30 passed, images unchanged — the golden session renders
the bar hidden, so a forced-visible boot on the `view_rot=270` session was used to confirm the fix).

---

## 2026-07-17 — Fix: legacy-well round backfill made the session save fail (data loss)

**Bug (operator-reported).** Appending an acquisition round to a LEGACY well (existing measured cells but
no round on record) and then saving failed with *"Object of type AcquisitionSession is not JSON
serializable"* — the whole session, including the just-folded round, could not be written. This is a
data-loss defect, not cosmetic.

**Cause.** The legacy backfill built round 1 as an `AcquisitionSession` **dataclass object** and stored
it directly in `_state["acquisition_sessions"]` (targeting_acquisition.py). Everywhere else that list is
JSONABLE DICTS (loaded rounds, and the freshly-committed draft, come through `sessions_to_jsonable`). On
the next save, `assemble_committed_round` combined the prior sessions with the new draft but coerced only
the DRAFT (`list(prior_sessions) + _s2j([draft])`), so the prior object passed through un-converted and
`json.dumps` raised.

**Fix (source + two serialization-boundary safety nets).**
- The legacy backfill now stores round 1 as a jsonable dict (via `sessions_to_jsonable`), matching every
  other path.
- A shared `session_io.jsonable_sessions(sessions)` coerces objects→dicts / passes dicts through; it now
  normalises the PRIOR sessions in `assemble_committed_round` and is the final net in `write_session_zip`
  just before the JSON write — so a stray dataclass anywhere upstream can never fail a save again.

**Verification.** `test_session_io.py::test_jsonable_sessions_coerces_objects_so_a_backfilled_round_can_save`
(mixed object+dict list → all dicts, `json.dumps` succeeds, this is the exact bug); the legacy-backfill
targeting test updated to assert the stored round is a jsonable dict. Also this session: **File ▸ Save
Session → "Save As"** (always prompts, so the operator can rename the file); the floppy button remains
"Save" (silent re-save to the current file once named).

## 2026-07-17 — Robust unsaved-changes tracking + GIF colorbar matches the live view

**Unsaved-changes gaps.** The first-pass dirty indicator marked only ~12 targeting handlers and missed
real edits (the operator saw "Saved" after changing things). Root causes, from an audit: (i) many edits
mutate nested containers in place (`landmarks[i][...]`, `region_polys.append`, `fl['gates'][…]=`) so a
whole-value hook can't see them; (ii) acquisition VALUES (blanks, pixel size, laser power, objective,
integration, …) live in widgets with no state key; (iii) Explore-side edits (naming a group, saving a
t-SNE animation) happen in a different window and never touch the shared state.

Fix — a hybrid built on the fact that Targeting, Explore, and every panel share ONE `AppState`:
- **`AppState.__setitem__` hook** keyed on a `SAVABLE_KEYS` allowlist (the keys `_save_session`
  persists, minus derived caches/bookkeeping): a whole-value write of a savable key from ANY window
  fires the window's `_mark_dirty`. This alone covers most edits and is future-proof. A re-entrant
  `suspend_dirty()` guard is available for the load/save windows; the load/save paths also end with
  `_mark_clean`, so a just-loaded/just-saved session is clean regardless.
- **Explicit `_mark_dirty()`** at the nested-mutation handlers the hook can't see: landmark
  pixel/stage/Z edits, region/include gate polygons, blanks, exclusions, plus the original 12.
- **Widget signals → `_mark_dirty`** for the manifest-backed acquisition/config values (no state key).
- **A bridge `mark_dirty()` channel** so Explore-side edits (named groups, FL-gate write, saved/deleted
  t-SNE animations) flag the session through the same `_mark_dirty`.
- Wiring order matters: `_dirty_cb` is attached AFTER the initial default-state seeding, so a fresh
  launch does not self-mark. `test_save_state.py` gains hook + suppression tests and an expanded static
  coverage guard.

**GIF colorbar now matches the live view.** The saved t-SNE animation's colorbar text sat in different
positions than the live in-app colorbar. Both are drawn by the SAME helper (`sweep_gif`
`render_colorbar_image`), but the GIF caller passed a region-derived physical size (~2.20×3.75 in) and
omitted the Qt font, while the live view uses the helper's defaults (2.35×3.5 in) + the app font. Because
the label/ticks are fixed POINT sizes positioned in figure FRACTIONS, the different size/aspect moved the
text. Fix: the GIF now renders the colorbar at the helper's default geometry + the threaded Qt font, and
places it in a region of matching aspect (uniform scale, no stretch) — so the embedded colorbar is the
same render as the live one. (An older *vertical-label* saved GIF predates this horizontal-top colorbar;
re-saving regenerates it in the matching style.) Verified by a headless render comparison; perplexity +
sweep_gif suites green.

## 2026-07-17 — Two-Band Scatter: floor the band axes to 0 for DISPLAY ONLY

**Motivation.** The Two-Band Scatter plotted per-cell "Mean Intensity in Band A/B" with many cells
below zero, which reads as impossible ("negative Raman intensity"). Investigation (same day) established
the true cause: the plotted value is the window-mean of the **preprocessed** spectrum
(baseline-subtracted with arPLS, then L2-normalized), i.e. a **signed residual** — for a weak/near-absent
band (789 cm⁻¹) the noise scatters symmetrically about zero, so the window mean is legitimately negative
for some cells. It is NOT raw intensity and NOT a bug.

**Decision (operator, after a 3-analysis methodology review).** Keep the pipeline values **signed** and
floor the band axes to a 0 minimum for **display only**.

**What was implemented.** A per-axis additive shift (`ExploreWindow._display_floor`) applied inside
`_axis_values` for the `band_a`/`band_b` metrics: `v - min(v)` when the min is negative (a pure
translation; already-non-negative arrays are untouched). Because it is a single additive constant it
preserves every cell's rank and all pairwise differences.

**Methodological guarantees (why this is display-only and safe).**
- The shift is applied ONLY in `_axis_values`, which feeds the scatter, the polygon gate, and the
  threshold split. The gate and threshold read the *same* shifted array, and an additive shift is
  selection-invariant, so they select **exactly the same cells** as on the signed values.
- The true signed values are preserved everywhere they matter for quantitation: `art['spectra']` (the
  stats permutation tests and ML feature vectors), the `band_means` op consumed by Results / Group Stats,
  and the BF heatmap (which calls `_band_means` directly) are all **unshifted**.
- The floored zero is **arbitrary** — anchored to the current view's most-negative cell, so it moves when
  the cell set changes (exclusion, round filter, band-window change). It is a viewing convenience, not a
  physical intensity, and must not be reported as an absolute value. A genuinely non-negative *and*
  physical metric would require changing the metric itself (integrated peak area / local-baseline height),
  which is deferred; note that no unbiased band-intensity estimator can be non-negative by construction.
- The alternative discussed but not chosen — clamping `max(x,0)` on the stored values — was rejected: it
  is a non-affine transform that manufactures ~0.4σ of positive "signal" from noise at zero, destroys
  rank among sub-noise cells, and (with unequal group noise) can fabricate a significant permutation-test
  difference. A shift has none of these effects.

**Verification.** `test_display_floor_shifts_negatives_to_zero_preserving_shape` (pure: min→0, pure
translation, non-negative untouched, None/NaN tolerant) and `test_band_axis_values_are_floored_for_display`
(the band `_axis_values` are floored while `_band_means` stays signed). Full fast suite green; band-scatter
golden re-blessed.

## 2026-07-17 — Save button, unsaved-changes indicator, and menu cleanup

**Motivation (operator request).** Three menubar/session ergonomics: (a) the napari built-in menus
(View/Layers/Plugins/Window) and the "Show/Hide Extra Menus" toggle were clutter; (b) there was no
one-click save and every save re-prompted for a filename; (c) no cue for which session file is open or
whether the current work is saved.

**What was implemented.**
- **Menus:** the four napari built-in top menus are now *removed* outright (previously hidden behind a
  toggle), and the "Show/Hide Extra Menus" action is gone. The menubar is File · Targeting Setup ·
  Explore · Results · Help. (Removing rather than hiding also drops napari's shortcuts for those menus,
  unused here.)
- **Save button + Ctrl+S:** a floppy-disk button sits left of the File menu (menubar top-left corner
  widget) and, with Ctrl+S, runs the full session save. The first save still prompts for a name; every
  save after that writes silently to the same file. Two one-line gaps were closed to make this work:
  `_save_session` now reuses `session_path` instead of always prompting (prompt only on the first save
  or an explicit Save As), and a successful save writes `session_path` back so it persists across
  re-saves within a run.
- **Title bar:** `Raman Cell Explorer — <session file> — <Saved | Unsaved changes>`, updated live; a
  never-saved/never-edited launch shows the plain app name, and unsaved new work before its first save
  shows "Untitled session".
- **Unsaved-changes tracking:** a lightweight `_dirty` flag drives the indicator. It is set by the
  coarse user-edit handlers (`_mark_dirty`) — BF/FL load, FL rotate, segment cells, segment nuclei,
  compute readouts, add/clear landmarks, set band results, exclude a cell, place/clear blanks — and
  cleared on a successful save and on a fresh load (`_mark_clean`).

**Methodological decision.** The dirty flag is deliberately driven by explicit edit-handler calls, NOT
by a blanket `AppState.__setitem__` hook. `__setitem__` fires on internal bookkeeping (rebuilds,
refreshes, navigation) and — because many edits mutate nested lists in place (`landmarks.append`,
`mosaic_cells[...]`) — it both over-reports (flickers "unsaved" on mere navigation) and under-reports
(misses in-place mutations, the dangerous false-clean). Explicit handler marking is predictable and
never false-clean on the covered actions; a static guard test (`test_save_state.py`) enumerates the
covered handlers so the coverage is auditable and a removed hook fails CI. Coverage is the common
data-editing surface; a few secondary edits (region/include gate polygons, editing an already-placed
landmark's coordinates, per-round include toggles which are a transient VIEW not saved data) are not
yet hooked and are easy to extend.

**Verification.** `test_save_state.py`: title strings for fresh/untitled/named states, the
dirty→clean flag transitions driving the title, the static handler-coverage guard, and the
save-reuses-the-name / marks-clean guards. `test_app_shell.py` updated for the removed toggle. Full
fast suite green.

## 2026-07-17 — Acquisition-rounds table with per-round include control + right-panel polish

**Motivation.** A re-acquired well accumulates cells across several dated visits ("rounds"). The
Targeting-Setup panel exposed the rounds only through a single-select combo ("view one round, or all
combined") that appeared just for >1 round, plus a free-text status line. The operator asked to (a) see
each round summarised — its collect date, how many cells and how many total point spectra it measured —
and (b) be able to **deselect** an individual round from everything downstream, i.e. combine an
arbitrary *subset* of rounds rather than only "one" or "all". Several smaller right-panel fixes rode
along.

**What was implemented.**
- **Rounds table** (replaces the single-select combo). One row per round present in the analysis art —
  `Round | Date | Cells | Spectra | Show` — with a per-round "Show" checkbox. The whole block is hidden
  on a well that has no rounds yet. Unchecking a round holds its cells out of Explore *and* Results.
- **Multi-round view model.** `round_view` (in `_state`, ephemeral, never persisted) now holds `None`
  when every round is included (the default, and the filter's zero-cost identity path) or a
  `frozenset` of the included round ids when a strict subset is shown. The filter core
  (`round_filter.round_mask`/`filter_art`) already accepted an iterable of round ids, so no change was
  needed there; the *label* helpers (`describe`, `view_banner`) were made set-aware so the Explore and
  Results banners read correctly ("Showing: Round 1 + Round 2 (2 of 3) only"; a set covering every
  round reads as "all rounds combined", never "2 of 2"). At least one round must stay checked —
  unchecking the last is refused and the box restored, because an empty include-set would feed a
  zero-cell dataset downstream (which reads as "my cells vanished", not as a filter).
- **Status text moved to a tooltip.** The "Not yet acquired…" line under Acquisition Rounds was
  removed; the disabled "Append Acquisition" button already explains why it is unavailable
  (`append_round_blocker`), so a fresh well now shows no status line (the empty label is collapsed).
- Landmarks panel title → "Landmarks: Pixel ↔ WITec Stage Coordinates (in µm)"; a little breathing room
  added between the last landmark row and the buttons; the empty fit-accuracy readout is now hidden
  (its row collapses, tightening the gap between the "Fit Accuracy & Laser Spot" title and its first
  button); the objective combo was widened so the "×" in "20×"/"50×" is no longer clipped.
- Removed the now-orphaned `round_choices` (its only caller, the combo, is gone) and its tests.
- The Title-Case UI guard learned the real title-case rule: minor words (articles/short
  prepositions/conjunctions) may be lowercase when not the first word, so "…Coordinates (in µm)" is
  accepted without weakening the check.

**Methodological decisions (data provenance).** Per-round **counts are read from the analysis art**,
not from a session's `measured_cell_ids`: the art (`round_id` obs column aligned to `ids`, plus the
per-cell `point_spectra` dict) is the same aligned, filter-consistent source every downstream
consumer reads, whereas `measured_cell_ids` is empty on a draft/legacy session and a legacy
`session0` cell has no session row at all. **# cells** for round *r* = the number of art cells tagged
`round_id == r`; **# spectra** = the sum over those cells of `len(point_spectra[cell_id])` (each
cell's number of measured points). The collect **date** is the operator-confirmed `acq_date` joined
from `acquisition_sessions` by `session_id` (blank, not invented, when a round has no session row).
Deselecting a round routes through the *same* single filter choke-point (`apply_round_view` in the
Explore/Results build), so a hidden round is withheld from every plot, statistic and export at once —
there is no path by which one tab could disagree with another about which cells are in play.

**Verification.** New pure unit tests for `round_table` (per-round cell/spectra counts, date join,
legacy-well emptiness, missing-date tolerance) and for set-aware `describe`/`view_banner`; the round
handler tests were rewritten from the combo to the table (`_round_ids_included` mapping, subset →
`frozenset`, all-checked → `None`, last-uncheck refused-and-restored) plus two real-widget tests that
the table builds one row per round and reflects a subset selection / hides for a legacy well. The
"append greyed-out" test now asserts the guidance is in the button tooltip and the status line is
empty. `test_round_filter.py` (19) and the targeting round/append suite (59) pass; the full fast
suite and the GUI golden were re-run (see below). The panel was also rendered headlessly with a
synthetic two-round dataset to eyeball column widths and checkbox alignment; counts matched by hand
(r1: 3 cells / 6 spectra = 3+2+1; r2: 2 cells / 6 spectra = 4+2).

**Adversarial review + fixes (this is why the review runs).** Two rounds of fan-out adversarial review
(4 lenses + independent per-finding verification) caught defects the unit tests and I both missed —
all now fixed:

- *The critical one:* the Explore build is debounced on a cache token (`band_results_token|bg`) that did
  NOT include `round_view`. So unchecking a round called `autobuild()` but the rebuild was SKIPPED as
  "unchanged" — the excluded round stayed fully fed to Group Stats / ML / the WITec export. The whole
  control was silently a no-op through the real toggle path; my first tests passed only because they
  called `_build_from_band_results(sync=True)` directly, bypassing the debounce gate. Fix: fold the
  round-view selection into the build signature (exactly as the background-subtraction flag already is).
  The regression test now drives the real `_maybe_autobuild` gate and was mutation-checked (it goes red
  when the token ignores `round_view`).
- *Filtered-vs-unfiltered art:* the rounds table and both round banners were reading the round-view-
  FILTERED art, so an excluded round vanished from its own table (unselectable) and a "2 of 3" subset
  was mislabeled "all rounds combined". Fix: publish the UNFILTERED art (`get_raw_art`) and feed the
  table + banners from it; the DATA is still the filtered subset. The per-round counts therefore reflect
  the whole inventory (`sum(round_id==r)`; spectra = `sum(len(point_spectra[cid]))`), independent of the
  view.
- *Stale selection:* `round_view` is reset to all-rounds on well/session load (a prior well's frozenset
  no longer filters a new well to zero cells), and `_refresh_rounds_table` self-heals a selection that
  names no present round (resetting to all-rounds + re-feeding) so the "≥1 shown" invariant always holds.
- *Cross-well `round_id` staleness:* the cells-only build (BF+FL, no Raman) left a prior band-built
  well's `round_id`/`_art_raw` in place; cleared so a bands-less well never shows a previous well's rounds.

- *Async build lag (found while blessing the golden):* the rounds table reads `get_raw_art`, which an
  ASYNCHRONOUS Explore build only populates *after* the load has already refreshed the table once — so
  on a normally-loaded well the table would sit empty (or, after a within-session well switch, show the
  previous well's rounds) until the operator triggered another refresh. This was worse than a rare edge:
  it broke the table's primary display. Fixed with an order-independent post-build listener — the Explore
  build fires `art_rebuilt_listeners` (kept in the shared ops dict via
  `ExploreDataSource.add_art_rebuilt_listener`, so registration works regardless of the explore/targeting
  build order), and Targeting Setup registers `_refresh_rounds_table`. get_raw_art stays the single
  source of truth; the table just re-reads it once the build lands.

**Golden harness fix (pre-existing breakage).** The GUI-golden scenario driver still clicked a button
by the literal text "Load band results…", which an earlier app-wide ellipsis-strip + Title-Case had
renamed to "Load Band Results"; the driver was repointed. This was a stale test-harness reference, not
an app regression.

## 2026-07-17 — Fluorescence-panel labels + a flat-field-correction Q&A

**UI (no quantitative impact).** The Fluorescence-load panel was clarified per operator request:
panel title "Fluorescence Channels (Optional)" → "Load Fluorescence Channel Image"; both load buttons
("Open File", "Load Multichannel Fluorescence Tiff") → "Add Tiff File"; the FL status line now shows
**just the tiff's filename** (like the brightfield name above it), and the interactive load now
captures the picked file's real name (was showing the temp-extract name because `_apply_fl_loaded`
forced `orig_name=None`); "Flat-field correct" → "Apply Flatfield Correction"; "method" → "Method";
the method options → "Local Patchy" / "Smooth Polynomial"; "readouts computed (N cells)" →
"Readout Computed: N Cells"; and its tooltip was simplified. Ellipses were removed from all buttons
app-wide. The "Rotate Fluorescence 90°" button was KEPT — it is wired and functional
(`_on_rotate_fl` rotates the FL stack to align a differently-oriented tiff with the BF).

**Default method + guardrail (follow-up).** Acting on the answer below, **"Smooth Polynomial" is now
the default** flat-field method (it removes only a smooth vignette, the conservative choice for
intensity-based sorting). Selecting the more-aggressive **"Local Patchy" now raises a warning dialog
before it is applied** — explaining it can absorb a real large-scale staining gradient — and reverts
to Smooth Polynomial if declined (`_on_flatfield_method_changed`; session-restore + programmatic sets
are signal-blocked so they never warn).

**Flat-field correction — does it distort intensity-based cell sorting? (operator question).** No —
for ranking cells by fluorescence it should make the ranking *more* faithful, not less. What the code
does (`fl_channels.estimate_flatfield` + `correct_readouts` + `compute_readouts_dual`): it estimates a
smooth multiplicative **illumination field from the image's own background** (cells, saturation, and
debris EXCLUDED), then divides each cell's mean by the normalized field at its centroid — i.e. it
removes uneven *excitation* (an instrument artifact), returning what each cell would read under
uniform illumination. It does NOT flatten cell-to-cell or within-cell staining differences: the field
is estimated from cell-free background and is low-frequency, so real (higher-frequency) staining
variation survives. Without correction a cell's value = true stain × local illumination, so raw
ranking conflates staining with field position. Caveats recorded for methods: "Smooth Polynomial"
(one low-order global surface) is the conservative choice that can only remove a smooth vignette;
"Local Patchy" is more thorough but could, in principle, absorb a genuine large-scale biological
gradient; the correction is **divide-only** (gain, no dark/offset subtraction — deliberate, since a
single image without a dark reference can't separate offset from gain); and the RAW readouts are
ALWAYS retained alongside the corrected ones (provenance records method + applied-flag), so raw-vs-
corrected rankings can be compared and the correction is fully reversible.

---

## 2026-07-17 — Wheel guard + dropdown Title Case + spell out "Fluorescence"

**Scope note.** UI-only; no quantitative impact. Combo *display* text changed but the underlying
*data* values (matplotlib colormap ids, gate/mode/template keys, colour-LUT names) are preserved via
`addItem(display, data)` + `currentData()`/`findData()`, so no behaviour or saved-session round-trip
changes.

**Wheel guard (the main fix).** Operator complaint: scrolling a side panel silently changed whatever
spin box / slider / combo the cursor passed over (image brightness, a numeric field, a dropdown).
New module `raman/app/wheel_guard.py` installs ONE application-wide event filter (in
`napari_explorer.main`) that, for a wheel event over an UNFOCUSED `QAbstractSpinBox` /
`QAbstractSlider` / `QComboBox` inside a scroll area, **redirects the wheel to that scroll area** (the
panel scrolls) instead of letting the widget change its value. A deliberately focused widget still
takes the wheel; outside a scroll area behaviour is unchanged. (This also makes the perplexity panel's
ad-hoc per-combo `wheelEvent = ignore` hack redundant.)

**Dropdown Title Case.** Every user-facing combo's option text is now Title Case with the data value
kept separate: Fluorescence-colour (Blue/Green/…), FL-readout mode (Intensity/Object), flat-field
method (Local (Patchy)/Smooth (Poly)), the perplexity colormap (Magma/…) + colouring/threshold modes,
the Ask-tab templates + variables (Storage Days, Band A/B Mean), and the group-stats source
("Fluorescence Gate"). Genuinely technical/proper-noun options were left (matplotlib ids are the
data, not the display; K-means/HDBSCAN; the "20× (NA 0.50)" objective presets; data-derived channel
names).

**Spell out "Fluorescence".** Per operator preference, "FL" is no longer used as an abbreviation in
user-facing labels: "FL colour"→"Fluorescence Color", "FL opacity"→"Fluorescence Opacity",
"Rotate FL 90°"→"Rotate Fluorescence 90°", "Load Multichannel FL Tiff"→"…Fluorescence Tiff",
"(no FL loaded)"/"FL loaded:"/the Explore status headers, and "Mirror H"/"Flip V" →
"Mirror Horizontal"/"Flip Vertical". (The `.ico`/log-only internals keep "FL".)

**Verification.** Fast suite green (new `test_wheel_guard.py` pins the redirect decision; combo/label
tests updated for the new display text); the GUI golden's affected panel image+tree references
re-blessed and re-run.

---

## 2026-07-17 — Targeting Setup panel adjustments (usability + cleanup)

**Scope note.** UI-only; no quantitative impact.

Follow-up tweaks to the right-hand Targeting Setup panel: (1) **fixed a regression** — the wider
landmark columns (from the "Residual" rename) had pushed each row's delete-X button off the 390 px
panel, so it was unclickable; the `_LM_COLUMNS` widths were narrowed so the row (incl. X) fits;
(2) added spacing between the "Landmarks (Pixel ↔ WITec Stage Coordinates)" title and the column
header row; (3) **removed the dev-only "Fill test defaults (temp)" checkbox** (handler, the
`_STAGE_TEST_DEFAULTS` constant, imports, protocol stub, and its two tests) — no longer needed;
(4) **removed the persistent "Fit accuracy: need ≥3 complete landmarks…" placeholder** — the readout
is now blank until a real fit exists (then it shows the RMS), and a **fit-dependent action attempted
with < 3 landmarks now explains the requirement via a dialog** (the Show-Error-Circle / Show-Laser-Spot
gates warn instead of writing an inline status line); (5) label spell-outs: **Obj → Objective**,
**NA → Numerical Aperture**, **Band ± tol → Band ± tolerance**.

**Verification.** Fast suite green (the two toggle tests updated to expect the dialog); the GUI golden's
Targeting panel image+tree references re-blessed and re-run.

---

## 2026-07-17 — Landmarks panel rework + app-wide Title-Case label convention

**Scope note.** UI-only. No measurement, fit, or exported value changes. (Landmark *labels* are
cosmetic identifiers; the pixel↔stage fit reads coordinates, not labels.)

**Landmarks panel (Targeting Setup).** Per operator request: (1) removed the "Quick-add 4 corners"
button (and its now-dead handler + tests) — landmarks are added only via "Add Landmark"; (2)
landmarks are **auto-labeled L1, L2, …** by position and are no longer user-nameable — the name field
is a read-only, centered label and the table renumbers on add/delete (the stored label is normalized
in `_rebuild_landmark_table` so the audit trail matches what the operator sees); (3) the panel title
is now **"Landmarks (Pixel ↔ WITec Stage Coordinates)"**; (4) column headers are Title Case and
**centered over their inputs** via a shared `_LM_COLUMNS` width spec — Name / Pixel / Stage X /
Stage Y / Focus Z / **Residual** (was "resid"); (5) the "Set" pixel button is capitalized; (6) the
"Next: (load BF first)" guidance line was removed from the panel; and (7) the **"Clear All" button
now warns and requires confirmation** (`dialogs.confirm`) before wiping placed pixels + entered stage
coordinates — the programmatic `_clear_all_landmarks` used by Append Acquisition stays confirm-free.

**App-wide label convention.** Operator style: every button and panel title is **Title Case** (first
letter of each word capitalized). All `QGroupBox`/`QPushButton` labels were de-numbered (e.g.
"1. Load Bright Field image" → "Load Bright Field Image") and Title-Cased across the Targeting,
Explore, and analysis panels. Rather than a runtime transform (Qt has no `text-transform`, and blind
capitalization would mangle `WITec`/`FL`/`µm`/`t-SNE`/`cm⁻¹`/`aiSEGcell`), the convention is enforced
by a lint-style **guard test** (`src/test_ui_titlecase.py`) with an explicit allowlist for proper
nouns/units — new buttons/panels that break the rule now fail the fast suite.

**Verification.** Fast suite green (incl. the new guard + its mutation-style self-check and the
Clear-All-confirm tests); the GUI golden's Targeting/Explore panel image+tree references were re-blessed
(the visible labels/table structure changed by design) and re-run green.

---

## 2026-07-17 — Dialog styling refinements + a keyboard-default regression fix

**Scope note.** UI style, plus one genuine behavioural fix (below). No quantitative impact.

**Style (operator preference).** Following review of the themed dialogs, the house convention was
tightened: (1) **no colour accent on the default button** — all message-box buttons are neutral;
(2) message boxes are **type-titled** — the window title AND the bold first line are the dialog's
TYPE ("Warning" / "Question" / "Information" / "Error") with the message as the body below, rather
than a descriptive per-dialog title; (3) progress/busy dialogs are titled by their **operation in
Title Case** ("Segmenting Nuclei", "Computing Focal Bands") instead of a generic "Working"/"Loading";
(4) **no "…"** anywhere in dialogs. Implemented centrally: `dialogs.confirm/question/info/warn/error`
drop the descriptive-title argument and set title+heading from the type; `_title_case` / `_strip_ellipsis`
helpers clean progress titles and labels; the startup-splash status lines lost their ellipses.

**Behavioural fix (found by adversarial review, verified on-platform).** The shared-layer migration
had a subtle regression: Qt's 3-arg `QMessageBox.question(...)` static makes **Yes** the Enter/keyboard
default, but the new `question()` helper defaulted to No. On two prompts where Yes is the
data-preserving action — recovering an **interrupted acquisition round** (No discards its
unreconstructable operator-confirmed date) and the one-time **nucleus-model download** (No silently
aborts segmentation) — a reflexive Enter now did the wrong thing. Confirmed empirically on the real
platform (PyQt5 5.15.2, `Yes.isDefault()` True for the 3-arg static). Fixed by defaulting
`question(default_no=False)` to match Qt; destructive `confirm()` keeps its safe No default. A module
guard (`test_question_is_a_question_defaulting_to_yes`) pins the affirmative default so it cannot
regress again.

**Verification.** Full fast suite green; new/updated `test_dialogs.py` covers the type-titling,
default-button contract, and Title-Case/no-ellipsis helpers; the final look was rendered from the real
module for confirmation; the 7-minute GUI golden was run as a belt-and-suspenders check.

---

## 2026-07-17 — Startup splash: app-styled, with an honest progress bar

**Scope note (no quantitative impact).** UI-only, like the dialog entry below; recorded for
completeness. No measurement or exported value is affected.

**Motivation.** The startup loading window was a dark `QLabel` (`#1e1e1e`) with the static text
"Loading… preparing viewer, please wait." — visually inconsistent with the (light) app, a small
title, and no sense of progress during the ~5–8 s cold start.

**What was implemented.** `napari_explorer._build_splash` now builds a light, app-styled splash (the
app icon, a large 30 px "Raman Cell Explorer" title, a status line, and a **determinate** blue
progress bar matching the app accent). The bar is advanced by the *existing* startup milestones: the
already-present `_t_mark(...)` markers double as progress steps via a `_SPLASH_STAGES` map
(napari import → Viewer built → panels built → shown). Because startup is single-threaded, the bar
reflects **real completed work** stage-by-stage rather than a timed animation — it is accurate, not
decorative. Driving progress through the existing markers also meant `main()` (which sits exactly at
the codebase-metrics length ceiling) actually *shrank* rather than grew.

**Icon resolution.** The splash icon initially read as low-res because `QPixmap(icon_path)` grabs a
default (small) frame from the multi-resolution `.ico` and upscaling it to 56 px was pixelated. Fixed
to `QIcon(icon_path).pixmap(64 × devicePixelRatio)` — QIcon selects the best-matching frame (the
`.ico` bundles up to 256×256) and the DPR factor keeps it crisp on high-DPI displays.

**Verification.** Rendered the real `_build_splash`/`_splash_step` output offscreen at three
milestones (8 % / 50 % / 94 %) to confirm the look; a new `TestStartupSplash` guard pins every
`_SPLASH_STAGES` key to an actual `_t_mark` message (so a renamed milestone can't silently freeze the
bar) and checks the percentages are monotonic and terminate at 100; the codebase-metrics,
dangling-globals and self-attrs guards and the full fast suite stay green.

---

## 2026-07-17 — One dialog layer: making every pop-up look and behave the same

**Scope note (no quantitative impact).** This entry documents a **UI-only** refactor. It changes how
pop-up dialogs are *built and styled*; it does not touch any measurement, preprocessing, statistic,
gating threshold, or exported value. It is recorded because it is a non-trivial architectural change
worth having on file, not because it affects the science — it does not.

**Motivation.** The app's pop-ups (confirmations, warnings, the busy/loading spinner, text prompts,
file pickers, and a couple of hand-built dialogs) had been written one at a time across many sessions,
with no shared layer. They had drifted: three different parent-window expressions, one message box
still on Qt's legacy button enum, an untitled progress dialog that showed "python" in its title bar,
and — the clearest tell — two byte-for-byte-duplicated busy-spinner helpers with different titles
("Loading" in Targeting vs "Working" in Explore). Only 5 of ~26 pop-ups were flagged invisible under
the headless capture harness. The inconsistency was the visible symptom of a missing abstraction.

**What was implemented.** A single shared module, `raman/app/dialogs.py`, that every pop-up now routes
through: `confirm` / `question` / `info` / `warn` / `error` (message boxes), `text_input`, the file and
colour pickers, a `make_progress` factory, and one `Busy` class that replaces both duplicated
spinners. It centralises parent resolution (always the main window, so a dialog centres identically
whichever tab is active), capture-hiding, button/enum style, title conventions, and the busy-dialog
teardown (`reset()+close()+deleteLater()`, never a bare `hide()` — preserving the documented
stale-flash fix). ~35 call sites across 8 modules were migrated (targeting acquisition / segmentation
/ session / gating / display / window, explore, and the perplexity panel), and the missed
`targeting_display` BF/FL pickers were caught in the process.

**Methodological / design decisions.**
- **Look:** the app now ships a *themed* light look (blue accent, rounded buttons, consistent
  padding), chosen by Herb after comparing rendered native-vs-themed examples. It is one editable
  stylesheet constant (`APP_QSS`) and one switch (`set_theme`); the plain native look remains a
  one-line fallback.
- **Themed message boxes require instances** (a stylesheet cannot attach to Qt's static convenience
  calls), which bypass the static-method patches the capture harness and unit tests used to
  auto-answer dialogs. Those patches were therefore repointed to the module functions
  (`dialogs.confirm` / `dialogs.question`). This is the one load-bearing consequence of going themed.
- **Text-input and file/colour pickers are deliberately kept on the Qt statics** (native OS pickers;
  nobody themes the Windows file dialog). A useful side effect: every existing
  `QInputDialog.getText` / `QFileDialog.*` test and harness patch keeps working untouched.
- The busy/progress dialogs stay hidden under the capture harness, so no dialog appears in any
  screenshot; the GUI golden is unaffected by construction.

**Verification.** Full fast suite green (1,533 passed, incl. the codebase-metrics length gate, the
dangling-globals and self-attrs guards, and the `gui_capture` scenario tests that exercise the
repointed harness auto-confirm); a new `test_dialogs.py` unit-tests the module (parent resolution,
native/themed routing, static delegation, `Busy`/`make_progress` lifecycle); and the two looks were
rendered from the real app Qt (offscreen `QWidget.grab`) for side-by-side comparison before the choice
was made. The migration was verified to leave zero remaining direct `QMessageBox` / `QProgressDialog`
/ `QInputDialog` / `QFileDialog` constructions outside the shared module, the harness, and tests.

---

## 2026-07-17 — The stage is square: measuring the instrument instead of arguing about it

> **Corrected the same day.** The first version of this entry measured the WRONG FILE — an early
> 4-corner session that happened to be lying in `Downloads/` — and on that basis claimed "day 0 used 4
> landmarks, not 40". That is false. The real acquisition session
> (`Save_Session_21_Date_7_7_26.zip`) uses **40 landmarks**, exactly as the operator said. Every number
> below is re-measured from that file. The conclusion is unchanged and in fact stronger; the error was
> in the evidence. It surfaced by looking at a rendered screenshot of the real session and counting the
> landmark rows. Recorded rather than silently overwritten: an entry that quietly changes its numbers
> is worse than one that says why.

**Motivation.** A constrained landmark fit (`fit_rotation_translation_given_linear`) had sat in
`landmark_fit.py` since 2026-07-16 with zero callers, waiting on a design decision. It implements one
side of a real question: on a return visit, should the app re-fit the whole pixel→stage map from that
day's landmarks, or inherit day 0's stretch/skew and solve only the re-mount rotation and shift?

The question had been argued twice from *assumed* premises — first that a re-visit gets ~5 landmarks
(a scale lock was built on it), then that it might get 40 (the lock was reverted, `d5947cf`). Neither
number came from the instrument. The question is not a matter of taste; it is a measurement, and the
data to settle it was in the session file the whole time.

**What was measured.** The day-0 landmarks of the real acquisition session
(`Save_Session_21_Date_7_7_26.zip`, created 2026-07-07): **40 complete landmarks** spanning x 1701–13866,
y 447–12743 px of a 13294×14375 bright field. Via `fit_pixel_to_stage` (the live similarity fit) and
`affine_gain_um` (full affine vs similarity):

| quantity | value | reference |
|---|---|---|
| fitted scale | 0.7566 µm/px | stored nominal `pixel_size_um` is 0.363 |
| similarity fit RMS | 2.21 µm | operator gate is 5 µm |
| worst landmark residual | 4.17 µm | under gate |
| worst leave-one-out residual | 4.44 µm (median 1.95) | under gate: no masked mis-click |
| stage axis orthogonality | **89.9903°** (0.0097° off square) | — |
| axis anisotropy (\|x\| vs \|y\|) | **0.071%** | warn threshold 2% |
| affine gain over similarity | 0.75 µm RMS (2.21 → 1.46) | **74 residual DOF, not overfitting** |

Then, by perturbation (600 draws per row, ±1 px click noise and ±2.21 µm stage-readout noise matching
the observed residual), how much the fitted µm/px wobbles between visits — and hence cell area, which
goes as µm/px²:

| landmarks (random subset of the 40) | µm/px SD | **cell-area SD** |
|---|---|---|
| 4 | 0.022% | **0.04%** |
| 5 | 0.030% | **0.06%** |
| 8 | 0.018% | 0.04% |
| 20 | 0.012% | 0.02% |
| 40 | 0.008% | 0.02% |

**Methodological decisions — this is the part that matters for methods.**

*A fresh per-visit fit cannot meaningfully move a cell area on this instrument.* Even a 4-landmark
re-visit reproduces µm/px to 0.022%, i.e. **0.04% on area**, against ~30–50% biological spread in cell
area — three orders of magnitude smaller — and against the 2% scale-drift warning. The concern that
motivated inheriting day-0's scale is real in principle and negligible here. **The operator's own fit
drives the laser, and that is safe.**

*Landmark count was never the variable; their spread is.* A 4-landmark subset of this spread-out set is
only ~3× noisier than all 40, and both are far below anything that matters. What actually degrades the
scale is *clustering*: landmarks bunched into one corner of the field have almost no lever arm. The
bench rule this yields for a re-visit is "spread them across the field", not "place more of them".

*The stage has no shear worth carrying.* 0.0097° off orthogonal and 0.071% anisotropic. Unlike the
first (mis-measured) pass, the 0.75 µm affine gain here rests on 74 residual degrees of freedom, so it
is a **real** effect rather than overfitting — the stage genuinely is very slightly non-orthogonal. It
is nonetheless ~⅓ of the 5 µm registration gate, below the 2.21 µm fit RMS it would have to beat to
matter, and it does not touch cell area, which depends on scale rather than skew. If it is ever worth
correcting, the tool is `affine_gain_um` (live) — a *fresh* affine on the visit's own landmarks — not a
fit that inherits day-0's `L`.

**What changed in the code.** `fit_rotation_translation_given_linear` and its `InheritedFit` dataclass
are **deleted**, with their one test (restorable from `87428f9`). They corrected a distortion this
stage barely has and guarded against a scale wobble ~1000× below what matters. `verify_inherited_scale`
stays and is live, but its docstring was rewritten: it had still described the *reverted* lock ("a
re-visit should INHERIT day-0's scale", "do not trust the new scale") rather than what the app does,
which is compare, warn past 2%, record the comparison in the round's `CalibrationRecord`, and let the
operator's own fit drive the laser. That stale docstring — not the unused function — was the real
hazard: a methods section written from it would have described behaviour the software does not have.

**`gate_ok`, also deleted, but for the opposite reason, and the distinction matters.** It had zero
callers too, which made it *look* like the same "built but never fed" pattern. It was not. `gate_ok`
was a three-line bool wrapper (`max(loo) <= threshold`) around `loo_residuals_um`, and the gate it
names is **live**: the export path in `targeting_acquisition` computes the held-out residuals itself,
aborts above `landmark_max_loo_residual_um`, names the offending landmark, and files the result in the
round's `CalibrationRecord`. It calls `loo_residuals_um` directly precisely because a pass/fail bool
cannot say *which* landmark is bad, and "recheck landmark #3" is the entire value of a held-out
residual. So no protection was missing and nothing changed behaviourally; the wrapper was deleted only
because a function named `gate_ok` implies the gate lives in `landmark_fit`, when it lives in the
export path. A comment there now says so.

The methodological content was preserved rather than dropped with the wrapper: its two tests were
re-expressed against `loo_residuals_um` directly, keeping the **control** that a flawless calibration
does *not* trip the check (without it, a gate that simply always failed would look correct). Both
re-written tests were mutation-tested: breaking the leave-one-out flip inheritance fails the first, and
stubbing the residuals to zero fails the second, so they still fail on the bugs they guard.

**Verification.** Measurements are from the real 40-landmark acquisition session, not a fixture. Full
fast suite green after the deletions; zero remaining references to any deleted symbol in `src/`; the
module's live exports (`fit_pixel_to_stage`, `loo_residuals_um`, `affine_gain_um`,
`verify_inherited_scale`) import and pass unchanged.

**Two lessons, both about evidence rather than code.**

*"Zero non-test callers" is a symptom, not a diagnosis.* It covered two opposite conditions here: a real
capability that never ran (the constrained fit, deleted because its premise was false) and a redundant
alias for a capability that does run (`gate_ok`, deleted because nothing was missing). Reporting the
count without tracing what it wrapped implied a missing safety check that was never missing.

*Check that the file you measured is the file you meant.* Three arguments in a row rested on an invented
or mis-sourced landmark count ("~5", "maybe 40", "actually 4"). The first two were assumptions; the
third was worse, because it *looked* like evidence. It was a real measurement of the wrong file, used to
tell the operator he had misremembered his own experiment. He had not. A measurement carries the
authority of data only if its provenance is checked as carefully as its arithmetic.

## 2026-07-17 — Per-round blank provenance: each visit's background is its own (spec §4.4)

**Motivation.** Re-acquisition asks a question of the blanks that a single-visit
experiment never had to: *which visit measured this blank, and when?* Cells already
carried that provenance (`cell_round`), but blanks did not. A blank is measured in a
round exactly as a cell is, and the operator will be placing new blanks on each return
visit, so the asymmetry was a gap in the audit trail rather than a simplification.

The deeper problem was quantitative. `mean_blank_spectrum` averaged **every** blank in
the dataset regardless of round, and the `round_backgrounds` map — the structure meant
to hold each visit's own background — was read at commit time from a state key that
nothing in the application ever wrote. It was therefore permanently empty: the feature
was built but never fed, and the per-round normalisation it exists to support had
nothing to run on.

**What was implemented.**

- `MergedResult.blank_round` (`{blank_id: round_id}`), mirroring `cell_round`: stamped
  by `with_round` via the same `setdefault` rule (only unstamped blanks inherit the new
  round, so a union never re-labels an earlier visit's blanks), carried through merges,
  and persisted in the npz as `round_blank_ids`/`round_blank_labels`.
- `mean_blank_spectrum(point_spectra, blank_round=None, round_id=None)` — restricted to
  one round's blanks when a round is named; unchanged pooled behaviour when it is not.
- `backgrounds_by_round` — the whole `{round_id: background}` map for a session.
- `assemble_committed_round` now **derives** each round's background from the blanks that
  round measured, instead of accepting one from a caller that never supplied it.

**Methodological decisions — these affect the quantitative data.**

*A round's background is the mean of that round's own blanks, never a pooled mean.* Each
visit re-mounts the well and re-warms the instrument, so the background is a property of
a visit. A pooled mean belongs to no visit: subtracting it over-corrects the
low-background rounds and under-corrects the high ones by equal and opposite amounts,
manufacturing a between-round difference **out of the correction itself** — along
precisely the axis (storage time) the study is measuring. The blank's cross-visit drift
*is* the instrument-drift monitor, so averaging it away destroys the signal that
distinguishes instrument drift from biological change.

*A round with no blanks of its own records no background, rather than borrowing one.*
Falling back to a neighbouring round's background would silently reintroduce exactly the
cross-visit drift the per-round separation removes. Absent is recoverable; wrong is not.

*The background is derived at fold time, not at read time.* A background derived lazily
would be computed from whatever blanks exist at the moment of the query, so round 1's
background would silently change the day round 2's blanks landed. Freezing it with the
round that measured it makes it an audit record rather than a moving quantity.

*Legacy and single-visit sessions are unaffected by construction.* With no round named,
the pooled mean is the whole dataset and the prior behaviour is exact.

**Verification.** Eleven new unit tests across `test_background.py`,
`test_pointlist_results.py` and `test_session_io.py`, including an end-to-end case that
appends a round, saves, reloads, and asserts a blank resolves to its round *and* that
round's acquisition date. Each guard was **mutation-tested**: re-introducing the pooled
average (deleting the round filter) turns six tests red, including the end-to-end one, so
the tests fail on the bug they exist to catch rather than merely passing alongside the
fix. Full fast suite green (1523 passed, 41 skipped).

## 2026-07-16 — Storage-QC: FL gates scoped to their imaging round, and a variance-components readout (stat-5, stat-7)

**Motivation.** Two remaining pieces of the within-sample storage-QC readout, both of which exist to
stop us drawing a confident conclusion from a confounded number.

**FL gates are valid only for the round their FL image was taken in (stat-5).** A fluorescence image
labels every *segmented* cell in the well, including cells we will not measure with Raman until a
later visit. So a day-0 gate quietly has a label waiting for a cell whose spectrum is not collected
until day 21, and nothing in the data model previously stopped that label from riding along into the
analysis. Applying it is a **time-correlated mislabeling**, which is the worst kind here: the cell's
own state may have changed over three weeks of storage, and the fluorophore itself bleaches and
degrades — so the labelling error grows with *exactly the variable under study*, and would masquerade
as a storage effect. `fl_gate_applies(cell_round, fl_round)` now decides this, and the ingest
choke-point `build_art_from_merged(..., fl_round=...)` applies gate labels only to cells measured in
the FL-imaged round, counting any dropped label in `n_gate_out_of_round` rather than discarding it
silently. To label later rounds legitimately, the FL must be re-imaged that visit. Legacy and
single-round wells pass `fl_round=None` and are byte-identical to before — there is only one visit
there, so the gate cannot be stale, and refusing would break every pre-re-acquisition session. The
helper is built and the choke-point is ready, but nothing calls it with a real `fl_round` yet: the
data model has no record of *which* round the FL was imaged in, and inventing that provenance (plus
the UI that asks "was FL re-imaged this visit?") is a design decision left for Herb rather than
guessed at.

**A variance-components readout (stat-7).** Before believing any storage-time result, we should know
whether the timepoint-to-timepoint spread is even large compared with the spread between cells and
within a single cell. `variance_components(spectra, cell_id, round_id)` decomposes the nested design
(points within cells within timepoints) into `within_cell` / `between_cell` / `between_timepoint` per
wavenumber, and `timepoint_sufficiency` reports how precisely each timepoint's mean is pinned.

**Methodological decisions — these affect the quantitative result.**

*1. The variance components use the ANOVA method of moments, not the naive read.* The obvious
calculation — take the variance of the cell means — is **biased upward**: it estimates
`var_cell + var_err/n_points`, because within-cell measurement noise leaks up a level. The
consequence is not academic. It inflates apparent cell-to-cell heterogeneity, which is the very yard-
stick the storage effect is measured against, so a real storage signal would look smaller than it is.
Each level therefore has its expected contamination from the level below subtracted. We use Searle's
coefficients for an unbalanced design, since cells-per-visit will not be equal in practice; on a
balanced design they collapse exactly to the textbook `(MS_C − MS_E)/n` and `(MS_T − MS_C)/(b·n)`,
which is checked as an exact algebraic identity rather than a tolerance.

*2. A negative variance estimate is reported as zero, meaning "no variance detectable at this level".*
This is a known and standard property of ANOVA-based variance components when a true component is near
zero — the mean square for a level can dip below the one beneath it by chance. It is worth recording
that this is a *different* clamp from the one in the Jonckheere–Terpstra null variance, which corrects
floating-point cancellation rather than an estimation artifact; both are documented in place so the
distinction is not lost by a later reader.

*3. A cell measured in two rounds is refused.* The decomposition presumes a nested design — one cell,
one round. A cell spanning rounds is not a nesting it can describe, and would silently attribute
cross-round drift to between-cell variance.

*4. No sufficiency threshold is invented.* "Are there enough cells at this timepoint?" needs a cutoff,
and a cutoff is a scientific judgement, not a value to bake into a library. So `min_cells` has no
default and the `sufficient` flag stays `None` unless the caller supplies one. What we report instead
is `se_of_mean = sqrt(between_cell_variance / n_cells)` — how tightly that timepoint's mean is
actually pinned, which is what the question is really asking, and it needs no invented number. This
follows the same stance already taken for the background/cell drift ratio and the balance
standardized difference.

**Verification.** Test-first; each test watched fail for the right reason first. Beyond that, both
features were **mutation-proven** — and in one case the mutation exposed a weak test of ours, which is
the reason for doing it. Forcing `fl_gate_applies` to always return true turns two tests red, so the
scoping is genuinely guarded. Replacing the moment estimator with the naive one turns the
balanced-identity test red — but our *recovery* test still passed, because with quiet points
(`var_err=0.25`, 5 per cell) the naive bias is only 0.05 against a true 1.0, inside its tolerance. A
guard that cannot see the bias the estimator exists to remove is not a guard, so we added a
discriminating fixture with noisy, sparse points (`var_err=4.0`, 2 per cell), where the naive
estimator reads 2.9935 against a true 1.0 — a threefold overstatement, and now loudly caught. The
choke-point invariant is pinned separately: `fl_round=None` leaves `build_art_from_merged`
byte-identical, so no legacy well is affected. Full suite 1389 passed, 42 skipped.

---

## 2026-07-16 — Storage-time trend test: Jonckheere–Terpstra, null-centred, joint permutation (stat-4)

**Motivation.** The cross-session re-acquisition feature measures *new* cells from the same glued
coverslip on later dates, which raises the question the whole within-sample storage-QC readout exists
to answer: does this sample's single-cell Raman distribution change with storage time, net of its own
background? With three or more visits the scientifically appropriate question is not "do any two
timepoints differ" but "is there a monotone **trend** across ordered timepoints". Jonckheere–Terpstra
is the standard ordinal-trend test and, unlike a Kruskal–Wallis, spends its power on exactly the
ordered alternative we care about. Two timepoints do not need it (JT reduces to Mann–Whitney there);
the project's established two-group path, `group_stats.permutation_test`, remains correct for that.

**What was implemented.** `raman/analysis/storage_qc.py` gains `jonckheere_terpstra` (the statistic for
ordered groups, vectorised to one JT per wavenumber), `jt_null_moments` (the exact permutation-null
mean and tie-corrected variance), `jt_standardised` (the null-centred z), and `jt_trend_test` — the
per-wavenumber trend test that feeds the project's established max-statistic FWER / permutation-FDR
finalizer (`group_stats._finalize`), never Benjamini–Hochberg, consistent with the dependence-safe
correction policy used throughout. Its result type `JTResult` subclasses `PermResult`, so `group_stats`
— an integrity choke-point — is untouched while callers read `fwer_sig` / `fdr_sig` / `p_raw` exactly
as they do for every other test in the project. As with every test here, RAW and preprocessed spectra
are **co-primary**: the caller runs it on each.

**Methodological decisions — these affect the quantitative result.**

*1. The statistic must be null-centred, and this is not cosmetic.* `_finalize` folds the observed
statistic with `abs()` to make it two-tailed. That is a valid device only if the statistic is centred
on zero under the null. Raw JT is not: its null mean is `E[JT] = (N² − Σn_k²)/4`, which is large and
positive, so `abs()` would be a **no-op** and the "two-tailed" test would silently degrade into a
one-sided *increasing-trend-only* test — a decrease in a band with storage would simply go undetected —
while the FWER threshold would read the 95th percentile of the max *offset* rather than of any
evidence. We therefore feed `_finalize` the standardised `z = (JT − E)/sd`. Centring additionally puts
every wavenumber on a common scale, without which the max-statistic FWER (a maximum *across*
wavenumbers) would be governed by whichever wavenumber happens to have the widest null rather than by
the strongest evidence.

*2. The standardisation is exact, not approximate, and involves no double-dipping.* Permuting the
timepoint labels changes neither the group sizes nor the multiset of values at a wavenumber, so both
null moments are permutation-**invariant** constants. They are computed once and applied as the same
fixed affine map to the observed statistic and to every permuted one. We use the analytic moments (with
the Kendall-tau-style tie correction) rather than an empirical null, so the centring cannot borrow
information from the very null it is used to assess.

*3. The permutation null is joint and cell-level.* Each iteration reshuffles the per-cell timepoint
labels **once** and recomputes z at **every** wavenumber under that single reshuffle. This preserves
the cross-wavenumber dependence that the max-statistic FWER and permutation-FDR corrections exist to
handle; permuting each wavenumber independently would destroy it. Cell-level is the valid unit for the
within-sample question (no cross-sample generalisation is claimed).

*4. Rounds measured on the same calendar date pool into one timepoint.* The ordinal variable is
storage **time**, not round identity. Two rounds from one date represent the same storage duration, so
ordering them against each other would fabricate a trend direction the data cannot support. Pooling by
day-offset is the only handling that does not invent information. (The plan did not specify this; it
was decided here.)

*5. The reported effect size is a bounded tau, not the z.* `tau = 2·JT/Σ_{i<j} n_i n_j − 1` lies in
[−1, 1] — zero under no trend, ±1 at a perfect monotone separation. The z grows with √N and therefore
measures detectability, not magnitude; reporting it as an effect size would let a large cell count
masquerade as a large effect. Tau is additive reporting only and enters no correction, matching the
existing `cohens_d` / `rank_biserial` convention.

*6. Missing timestamps and non-finite spectra are dropped and counted, never dropped silently.* Cells
whose round has no dated session, or whose spectrum carries any non-finite value, are excluded and
surfaced in `n_dropped`. This is not merely tidiness: a NaN never increments `count_ge` (NaN
comparisons are False), which would manufacture a false-positive p ≈ 1/(n_perm+1) at that wavenumber,
and it would poison the max-statistic null through `d.max()`.

**Verification.** Test-first throughout; every test was watched fail for the right reason before the
implementation existed. The statistic is pinned against an independent brute-force oracle written from
the definition (including heavy-tie fixtures, where ties score one half) and to hand-computed values on
tiny ordered examples. The null moments are proven against the **exact** permutation null by
enumerating every distinct label assignment — a proof rather than a sampling approximation — on both
untied and tied fixtures; the tie-corrected variance is separately proven to collapse to the textbook
no-tie formula `[N²(2N+3) − Σn_k²(2n_k+3)]/72`.

Two guards were mutation-proven rather than merely observed to pass. Replacing the standardised z with
the raw uncentred JT makes the decreasing-trend test go red — confirming empirically that the
degradation described in decision (1) is real and that the guard catches it. Replacing the joint
reshuffle with an independent per-wavenumber shuffle inflates the FWER threshold from 1.979 to 2.395 on
perfectly correlated wavenumbers (over-conservative), and the jointness guard catches that too. A
planted single-wavenumber trend is FWER-significant while flat wavenumbers are not; results are
seed-deterministic. Analysis + core suites 462 passed, structural guards 50 passed.

**Cost, measured.** ~37 ms per permutation at 300 cells × 1000 wavenumbers — roughly 35 s at
`n_perm=1000` and ~6 min at the `n_perm=10000` default; it must run off the UI thread, as every other
permutation test here does. Rank-based trend work is inherently heavier than a mean difference. A
sort-free fast path (hoisting the permutation-invariant sort out of the loop via a prefix-sum
reformulation) was built and measured at 1.35× at N=300, rising to 2.1× at N=1800; since that changes
no user-visible outcome class in either the ~35 s or the ~6 min regime, it was dropped in favour of the
readable, definition-matching implementation, and the finding recorded for any future profiling.

---

## 2026-07-16 — Re-acquisition Phase 3: the reopen/commit workflow engine (data-integrity decisions)

**Motivation.** Phase 1 gave every cell a round tag and Phase 2 gave a re-mounted slide a verified
re-registration. Phase 3 answers the operational question those raise: when we re-open a well weeks
later to measure new cells on the same glued coverslip, what is the app allowed to do *before* the
operator has proven the slide is where it was? Every hazard here is a silent-corruption hazard — none
produces an error, each produces plausible-looking wrong data.

**Scope — read this before citing Phase 3 in a methods section.** Only the Qt-free *decision logic* is
built. The buttons are not. Concretely: the guards on the reopen / export / segment paths are live and
protecting sessions today, but the draft→commit round workflow **is not reachable from the app** and
must not be described as available. Verified by booting the real app headlessly against
`Save_Session_21`: all four modes render and the Targeting Setup panel has no acquisition-round
controls; `_on_new_acquisition_round`, `_commit_draft_round` and `_discard_draft_round` exist and have
no callers.

**Methodological decisions.**

*1. Re-opening a committed well invalidates the day-0 calibration rather than restoring it (P1-1, the
spec's "#1 hazard").* The previous restore path repopulated day-0 landmark stage µm, refit, published
`um_per_px`, and enabled export — so on a re-mounted slide the app looked fully green while holding the
*previous mount's* pixel→stage transform. The laser would then visit coordinates wrong by the
re-seating error while every downstream label, gate and round tag claimed otherwise. The safe state now
costs zero clicks, and re-registration is the deliberate act.

*2. Segmentation is hard-locked — refused, not confirm-gated — once a well has committed rounds.* Cell
ids *are* cellpose label ids, so re-segmenting renumbers every cell and each prior round's committed
Raman silently re-attaches to a different cell, across the whole well, unrecoverably and with no record
that it happened. Two structural backstops enforce the same invariant beneath the UI: `read_session`
raises when a committed well's `labels_sha256` no longer matches, while a legacy well with the same
mismatch still loads.

*3. Commit unions the draft into the loaded result; it never overwrites (P0-2).* `band_results.npz` is
re-serialized on every save rather than copy-forwarded, and the incremental verify only checks CRC,
entry set and manifest parse. A naive draft-only commit therefore writes cleanly, verifies cleanly, and
**permanently drops the prior round** — destroying the earlier timepoint, the one measurement in this
experiment that can never be re-made. The union is what makes a storage-time comparison possible at all.

*4. Discard reverts the in-memory union; it does not merely skip saving.* "Discard = don't save" holds
only until the operator's next ordinary Save. Because the acquisition path merges bands into the live
`band_results` incrementally, an abandoned round sits in the in-memory union, and a later plain Save
would persist discarded data as a committed round with no draft record to mark it.

*5. The durable definition is measured == has point spectra; targeted is not measured (P2-1).* The
`measured_cell_ids` union is the auto-exclude pool, so any cell in it is frozen out of every future
round. Persisting a merely *targeted* set as measured would burn cells permanently while holding zero
spectra for them — silently shrinking an already-scarce single-coverslip sample and biasing which cells
later timepoints can draw from. The WITec files remain the source of truth for what was actually
measured.

*6. A monotonic manifest revision guards concurrent writes (crit-5),* re-read at the last moment before
the atomic replace. A well file now lives for weeks and is opened repeatedly, so two stale copies
overwriting each other is a realistic way to lose a round. The check is deliberately one-directional
(only a higher on-disk revision refuses), and placing it immediately before the replace minimises the
race rather than pretending to close it.

**Honest gaps recorded rather than papered over.** The interleave/disjoint-region warning (P2-2) is
decided but has **no data source**: `AcquisitionSession.coverslip_region` is never set or read in
production code and `is_disjoint` has no caller, so no warning can fire today. This matters
scientifically — a round targeted at a patch of coverslip disjoint from every prior round makes storage
time inseparable from position, and any difference found could be the location rather than the storage.
The predicate is correct and tested; the persistence and the overlay are not built.

**Verification.** All Phase 3 work was test-first, and the two guards protecting irreplaceable data were
additionally mutation-checked rather than trusted to a green suite. Replacing the union's `seed=loaded`
with a draft-only merge made the union test fail with `{6} != {5, 6}` — the prior round silently
dropped, exactly the P0-2 bug — and restoring it returned green. Neutering the revision guard likewise
turned its test red.

---

## 2026-07-16 — Re-acquisition Phase 2: re-registration and re-focus metrology

**Motivation.** Re-acquisition returns to the same glued coverslip weeks later. Between visits exactly
two quantities drift — the pixel→stage transform and the focal Z. Everything in the bright-field pixel
frame (cell identity, outlines, nucleus masks, exclusions, the images themselves) is invariant, because
the same pre-stitched BF `.tiff` is reused every visit and is bit-identical. This is metrology, not
bookkeeping: a wrong transform does not produce a visible error, it produces spectra confidently
labelled with the wrong cell. And because storage time is the study's independent variable, **any
registration error that grows across visits is collinear with the effect being measured** — a
mis-registered day-14 round manufactures a "storage effect" out of geometry.

**Scope — this is the sentence that matters for methods.** The mathematics below is implemented and
validated, but as of this commit **none of it runs on a real acquisition**. Verified directly:
`gate_ok`, `verify_inherited_scale` and `fit_rotation_translation_given_linear` have zero non-test
callers; `loo_residuals_um`'s only real call site is inside `gate_ok` itself, and `affine_gain_um`'s is
a docstring mention; nothing in `targeting/` or `app/` reaches any of them; nothing constructs a
`CalibrationRecord` outside its own deserializer; and `AcquisitionSession` has no `stage_transform` or
`height_map` field, so no per-round transform or surface is persisted. Only the BF-pixel-frame height
map is live. **"Re-registration was gated on leave-one-out residuals" would therefore be a false claim
for any data acquired at this commit.** What the code supports is: "a leave-one-out gate was implemented
and validated; wiring is Phase 3."

**Methodological decisions.**

*1. Gate re-registration on leave-one-out (PRESS) residuals, not in-sample RMS.* This is the
quantitative core. Least squares has a breakdown point of zero, and re-registration runs at N = 4–6
landmarks — exactly the regime where one mis-click bends the fit toward itself, shrinking its own
residual and smearing the error across the others. On the committed 5-landmark fixture carrying a
deliberate 10 µm mis-click: in-sample **RMS = 3.814 µm, which passes the legacy ≤5 µm gate**, while
leave-one-out gives **[4.685, 4.685, 10.0, 2.46, 2.46]** — the held-out residual recovers the true
10 µm mis-click exactly, because that point took no part in the fit that predicts it. In-sample RMS
reports the fit's agreement with data it has already absorbed; that is not an accuracy estimate.

*2. Report similarity-vs-affine adequacy; never auto-switch to an affine.* A similarity cannot express
stage shear or anisotropic per-axis scale. Day-0's ~90 spread landmarks average such an error out; a
re-visit's 4–6 clustered landmarks instead absorb it into a **biased rotation** — a spatially-structured
position error that grows with distance from the landmark cluster, which is precisely where the new
target cells are. Measured: a `[[1, 0.1], [0, 1]]` shear stage gives an affine gain of **3.1623 µm**
with the linear part recovered exactly, against **3.65e-14** for a clean similarity.

*3. Carry the day-0 2×2 linear part as an invariant; refit only rotation and translation.* The physical
classification drives the mathematics: stage non-orthogonality is a property of the *instrument* and
does not change when a coverslip is re-mounted, whereas rotation and translation are properties of the
*mount* and change every visit. Fitting them together lets the re-mount rotation silently re-absorb or
re-introduce shear, so the geometry drifts visit to visit — and that drift is time-ordered, therefore
collinear with storage time. The negative control was run rather than trusting a small residual: on
sheared re-visit data the constrained fit gives **RMS = 0.0000**, recovering θ = 15.0000° and
t = [12, −7] exactly, while a naive similarity on the same data gives **RMS = 2.99**.

*4. Scale is locked-and-verified — neither blind-locked nor freely fitted.* µm/pixel is an optical
constant of the objective and of the same bit-identical BF file; it is not a property of how the
coverslip was re-mounted. Letting a 4–6-landmark re-visit re-estimate it hands a known constant to a
noisy estimator, where click noise becomes a scale error growing linearly across the field. But
blind-locking would suppress the one signal that reveals the optics changed or the landmarks are bad.
Verification spends the residual degree of freedom on a check rather than on a parameter already known.

*5. Anchor the focus height map in the BF-pixel frame, not the stage frame.* The superseded focus
surface was parameterised in stage µm — but translation and rotation are refit every visit, so the same
physical point has a *different* stage coordinate on day 14 than on day 0. Inheriting a stage-frame
surface evaluates the old warp at physically wrong locations, and it fails silently by returning a
plausible number. Reproduced end-to-end: for a target at frozen pixel (50, 50), reading the surface
through *this* visit's transform gives the correct Z = 5.0 µm, while reading the same stage coordinates
through the stale frame does not.

*6. The Z surface is a 3-parameter plane (offset + tilt), not an RBF,* requiring ≥4 points. The
coverslip is optically near-planar over a well, so a plane is the physically-motivated model, and with
the sparse hand-typed landmark Z of a re-visit it is robust where an RBF would interpolate noise into
fake topography. The fourth point is deliberate: it leaves a residual degree of freedom, so the fit can
be *verified* rather than merely performed.

*7. No Z reliability threshold was invented.* `needs_refocus` is hull-only — strictly outside the fit's
convex hull is a threshold-free criterion for "do not trust this prediction". A "surface too noisy"
tolerance is a genuine domain quantity (depth of field, objective, coverslip), so the leave-one-out CV
metric is exposed for the experimenter to threshold rather than a number being fabricated and presented
as a validated limit.

*8. `acquire_cli` was deliberately left on the stage-frame surface,* a reasoned deviation from the plan,
which had called for rewiring it and retiring the old module. It autofocuses at stage grid points with
the live instrument and has no BF image or pixel frame at all — a dense autofocus grid is exactly the
regime where a stage-frame RBF is the *right* model. Forcing it onto the pixel-frame plane to satisfy a
checklist item would have degraded a correct path.

**MEASURED CONSEQUENCE ON REAL DATA — the plane replaces the RBF, and the focus moves (2026-07-16,
flagged for Herb, NOT self-blessed).** The decisions above are not free: running the GUI golden suite on
`Save_Session_21` (6422 cells, 40 landmarks) against the pre-Phase-2 baseline shows exactly what the
rewire does to an export.

- **Every one of the 20 exported focal-band Z values moved +2.10 µm**, uniformly. The uniformity is
  explained rather than mysterious: the band grid is anchored at the minimum predicted Z, and that
  minimum moved 2.10 µm, so every band centre carries the same offset.
- **Band spacing (4.0 µm) and the total exported point count (23468) are unchanged** — no cell was
  gained or lost, and no coordinate in the pixel frame moved.
- **Cells redistributed substantially between bands** (band 00: 441 → 658 points; band 13: 1667 → 1384;
  band 19: 176 → 47). So the surface's *shape* changed, not merely its offset.
- **The surface fit went from `40/40 landmarks used, RMS 0.92 µm` to `40 landmarks used, RMS 1.54 µm
  (BF-pixel frame)`** — the same 40 landmarks, a different model.

The RMS increase is *expected and honest*: an RBF near-interpolates its own samples, so its in-sample
residual understates its accuracy for the same reason in-sample landmark RMS understates registration
error (decision 1 above). A 3-parameter plane cannot chase each landmark, so its residual reports
something closer to real disagreement.

The **+2.10 µm offset is the part that needs a microscopy judgement, and it is deliberately left open.**
It is on the order of the depth of field of a high-NA Raman objective, so it is not a rounding detail —
it changes where the laser actually focuses on every band. If the coverslip really is near-planar over a
well (the premise of choosing a plane), the plane and the RBF should agree closely over the cell region;
a systematic 2.10 µm difference is evidence that the RBF was tracking something — either real topography
the plane averages away, or noise it was overfitting. Which of those it is cannot be decided from the
code, only from the sample. **Recorded here rather than blessed:** the goldens were regenerated so the
suite is usable, but the change is flagged for Herb's decision before this branch merges.

Worth noting how this surfaced at all, because it is a methodological point about our own process: the
GUI golden suite is opt-in (`RAMAN_GUI_GOLDEN=1`) and needs a real desktop, so the autonomous overnight
run never executed it. Phase 2 therefore changed the quantitative export and *nothing said so* for a
day. The unit suite was green throughout — 1406 tests — because no unit test pins the end-to-end focal
Z of a real session. The golden is the only artifact that would ever have caught it.


---

## 2026-07-16 — Re-acquisition Phase 1: giving storage time a home in the data model

**Motivation.** The experiment is a within-sample storage-QC study: cells are segmented once on a glued
coverslip, and later visits measure *new* cells from that same frozen segmentation, so the sample's
single-cell Raman distribution can be compared across storage timepoints. That makes storage time the
study's independent variable — and the audit opening this work found it had **no home in the data model
at all**: `obs` was hard-coded to `(ids, xs, ys, area)` and the ingest choke-point emitted no round or
time field. The dependent variable of the experiment was literally unreachable by the tools meant to
test it. Phase 1 gives storage time a first-class, persisted, verified per-cell home, and closes the
silent-corruption paths that a multi-round append opens on a data model that had only ever seen one
round.

**What was built.** `AcquisitionSession(session_id, acq_date, measured_cell_ids, coverslip_region)`
models one round, with `round_of_cell` enforcing one-cell-one-round and `storage_days` deriving
whole-day offsets from the earliest round. One keyspace ties the feature together: `session_id` strings
*are* the values of the per-cell `round_id` column and the keys of `round_backgrounds`. That column was
threaded through the ingest choke-point, the dataset contract (12 → 13 keys), the band-results merge,
and session persistence.

**Methodological decisions.**

*1. Storage time is a first-class per-cell column, never derived from the band index (crit-3).* The
tempting shortcut was the existing `band_timestamps` map, which already records a time per collected
band and superficially looks like a free time axis. It is not, and the reason is concrete: it is keyed
by band *index*, its value is the load-time wall clock (`datetime.now()`), and when the band layout
changes **the app clears the entire map** — logged as "band layout changed — CLEARED tracking". So a
purely operational act, re-planning the focal bands, would silently destroy or renumber the study's time
axis. A round tag stamped per cell survives any re-planning because it is not a function of the plan.
Relatedly, the acquisition date is **operator-confirmed, never inferred** from a file-load clock (P1-5).

*2. A cross-round cell re-claim fails loudly rather than dropping or mean-pooling (crit-2).* The
pre-existing merge keyed on `(kind, cell_id)` with no round dimension, dedup was first-wins, and
sub-points were meaned. Both silent outcomes are quantitatively catastrophic and invisible.
Mean-pooling blends two storage times into one spectrum that belongs to neither while the round tag
claims one of them — manufacturing a cell whose Raman is a day-0/day-21 mixture, which is precisely the
contrast the study measures. First-wins-drop freezes the cell at the stale date, so a re-measured cell
reports its *old* spectrum against its *new* timepoint. Neither raises; both produce a plausible number.

*3. The cross-round refusal is cell-only; blanks and backgrounds are exempt.* A per-visit background
recurring every round is not a collision — it *is* the reference design. Each round's cells are
normalised against their own visit's background, never a pooled or day-0 one, because the background's
cross-visit drift is itself the instrument-drift monitor. A blanket refusal would have made the
reference methodology impossible to execute.

*4. The frozen-labels hash is enforced for committed wells only (P1-4).* A committed well whose current
label hash no longer matches the stored one raises, because re-segmentation after acquisition orphans
every prior round's spectra and makes every round-to-cell binding unreliable. Legacy wells with the same
mismatch still load with a warning — the invariant applies where there is prior data to protect, not
retroactively to every session already on disk.

*5. A duplicate `session_id` raises* (added later, from the adversarial review of the trend test).
`storage_days` built its date map by dict comprehension, making a duplicate id **last-wins**: the
surviving date reshuffled every day offset and, since that ordering *is* the trend direction, inverted a
measured Jonckheere–Terpstra result from z = +5.704 to −1.901, with the answer depending on the order
the sessions happened to be listed in. `round_of_cell` does not catch this — it enforces
one-*cell*-one-round, and two sessions sharing an id can hold disjoint cells.

**Verification.** Test-first throughout. The Phase-1 adversarial review additionally found and fixed one
confirmed correctness bug worth recording: the zarr session writer silently dropped the `round_id`
column on a round-trip — its column list was never updated for the 12 → 13 contract — while its
docstring claimed losslessness. Latent today, but zarr is the decided session format, so it would have
corrupted the feature's core provenance column the moment it went live.

---

## 2026-07-16 — Fix: long export-path status line widened the animation panel (scroll bar returned)

**Motivation.** Clicking a saved animation's **Export** button brought back the horizontal scroll bar
Herb had just had removed — the panel grew wider after export. No quantitative impact; a layout bug.

**Root cause.** On export the panel writes a status message containing the **full absolute file path**
(e.g. `Exported GIF (14683 KB): C:/…/sessions/tsne_area_top-bottom-25pct_p2-10_10fps.gif`). The status
`QLabel` had no word-wrap and a default size policy, so its `minimumSizeHint` width became the whole
path (~940 px measured) and drove the panel's minimum past the ~615 px Results pane → horizontal
scroll. Reproduced headlessly: a status label in a 615 px `widgetResizable` scroll area gave
`hbar_max=326` with a long path, `0` once fixed. A subtlety worth recording: **word-wrap alone is not
enough** — this user's project path contains spaces so it happened to wrap, but a no-space path (a
typical Linux path, or a spaceless Windows path) is a single unbreakable token that word-wrap can't
split and would still overflow.

**Fix.** The `_status` label is now built with `setWordWrap(True)` **and**
`setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)`. Ignored is the load-bearing half: the
layout disregards the label's preferred width, so any message — path with spaces or not — wraps within
the panel and can never widen it. One place, covering every status message (export, save-to-session,
errors, busy text).

**Verification.** New `test_status_long_path_does_not_widen_panel` puts the real panel in a 615 px
scroll area, sets a no-space long path, and asserts no horizontal scroll bar; a mutation check
(stripping the wrap + size policy) reproduced the overflow (`hbar_max` 0 → 326, panel min 498 → 939),
confirming the guard bites. Panel/clustering/metrics suites green.

---

## 2026-07-15 — Both live view and GIF now use one FIXED whole-sweep frame (reversed the per-frame decision)

**Motivation.** Having seen both behaviours side by side, Herb reversed the earlier call: instead of
per-frame rescaling he wants **both the live viewer and the GIF to use fixed axes, sized big enough to
contain every frame of the sweep**. A stable frame makes the point cloud's motion read honestly
(no meaningless "breathing") — the standard choice for an animation.

**What changed.** (1) `sweep_gif.render_frames` went back to computing `_axis_limits(frames)` once over
the whole sweep and fixing those limits on every frame. (2) The live pyqtgraph view no longer relies on
its default per-frame auto-ranging: on sweep-ready the panel calls a new `_fix_view_range()` that
`disableAutoRange()`s the ViewBox and `setRange()`s it to the SAME `_axis_limits(self._frames)` extent
the GIF uses, so the two are pinned to identical limits; a matching `_restore_view_range()` re-enables
auto-range when the animation stops so the static scatter fits itself again. Sharing `sweep_gif._axis_limits`
between both paths guarantees the live view and the export can't drift apart. This is a display choice
only — embedding coordinates and all quantitative outputs are unchanged.

**Verification.** End-to-end through the offscreen `perplexity_live` capture on `Save_Session_21`: the
live ViewBox range is byte-identical across frames 0/15/30 (`distinct ranges: 1`), spanning the full
sweep extent (x −73…89, y −91…71). Unit tests: `test_render_frames_uses_fixed_whole_sweep_axes` (frame
0 rendered alone differs from frame 0 inside `[small, big]`, proving the shared global frame) and
`test_live_view_pins_axes_to_whole_sweep_extent` (the ViewBox gets `disableAutoRange` + `setRange` at
the `_axis_limits` extent, and `enableAutoRange` again on stop). The two degenerate-frame tests reverted
to their simpler originals, which render distinctly under fixed axes. Full GIF/panel/clustering/metrics
suites green.

---

## 2026-07-15 — Exported GIF rescaled its axes per frame (SUPERSEDED same day — see entry above)

**Motivation.** Herb noticed the on-screen t-SNE animation rescales its axes each frame while the
exported GIF kept a fixed frame — a live/GIF discrepancy.

**Root cause.** The live pyqtgraph scatter auto-ranges on every `setData`, so its axes re-fit each
frame's extent. `sweep_gif.render_frames`, by contrast, computed one **global** min/max over *all*
frames (`_axis_limits(frames)`) and fixed `set_xlim/set_ylim` for every frame — it was deliberately
built with fixed axes.

**Methodological decision (asked, not assumed).** Fixed-vs-per-frame axes is a genuine presentation
fork: a stable global frame makes motion read as honest morphing, whereas per-frame rescaling makes
every frame fill the canvas but the cloud's apparent size "breathes" (t-SNE's absolute scale is
arbitrary, so that size change is not meaningful). I put the trade-off to Herb and he chose **per-frame
rescaling to match the live view**. This is a display choice only — it changes neither the embedding
coordinates nor any quantitative output.

**What changed.** `render_frames` now computes `_axis_limits(frames[k])` inside the per-frame loop
(each frame re-fits its own extent, 6 % padding as before) instead of once globally; docstrings
updated from "FIXED axes" to per-frame. A caveat surfaced while fixing two collateral tests and is
worth recording: **under per-frame auto-ranging, frames that differ only by a translation or uniform
scale normalize to identical pixels** — so degenerate all-coincident test frames (which previously
looked different only because the global frame placed them in different corners) now collapse. Both
affected tests were switched to independent random point *shapes*, which is what actually differs
across an independent-inits sweep.

**Verification.** New `test_render_frames_axes_rescale_per_frame`: frame 0 rendered alone is pixel-
identical to frame 0 followed by a 100×-larger frame — impossible under global axes (confirmed RED
before the fix, GREEN after). Full `sweep_gif`, perplexity-panel, and codebase-metrics suites green.

---

## 2026-07-15 — Fix t-SNE panel horizontal-scroll overflow on HiDPI (side colorbar too wide for the pane)

**Motivation.** After opening a session, the live t-SNE figure grew wider than the Results pane and
gained an unexpected horizontal scroll bar, with the side colorbar clipped off the right edge. No
quantitative output is affected — this is purely the on-screen layout of the t-SNE view.

**Root cause (measured, not guessed).** The colorbar sits in a fixed ~258 px column to the *right* of
the scatter (a layout Herb requested). The shared embedding scatter carries a hard 420 px minimum
width. Once an animation is generated the colorbar appears, so the figure's minimum width jumps to
scatter 420 + colorbar 258 + box/stack margins ≈ **736 px**. I instrumented the real app through the
offscreen `perplexity_live` capture on `Save_Session_21` and read the live geometry: the display runs
at **devicePixelRatio 1.5**, so the Results pane is only ~**615 logical px** — narrower than 736, which
forces the horizontal scroll bar. A standalone reproduction with the real `pyqtgraph` widget matched
the app's white-box minimum (694 px) exactly and showed the overflow appear/disappear as the scatter
minimum crossed the pane width, confirming the mechanism. An earlier hypothesis (the long caption
driving the width) was **falsified** by measurement — the word-wrapped caption's `sizeHint` is only
~280 px.

**What changed.** `clustering_panel` now overrides just the **t-SNE** scatter's minimum width to a new
documented constant `_TSNE_SCATTER_MIN_W = 240` (PCA/UMAP keep 420 — they have no side colorbar). The
tab's minimum width is `scatter_min + 316`, so this lands at ~**556 px**, comfortably inside the
~615 px pane (≈59 px headroom, and it shrinks down to ~556 px panes). The scatter keeps its Expanding
policy, so on wide panels it still fills the space and only shrinks to make room for the colorbar when
the pane is narrow. Verified end-to-end in the harness: the t-SNE tab minimum dropped 736 → 556 px and
no horizontal scroll bar appears.

**Verification.** A new regression test (`test_tsne_figure_box_fits_narrow_pane_without_hscroll`)
rebuilds the real white-box layout with a `pyqtgraph` scatter and the real caption at a 600 px
viewport and asserts no horizontal scroll bar at `_TSNE_SCATTER_MIN_W`, plus an inline mutation proof
that the old 420 px minimum *did* overflow the same pane. Clustering-panel, perplexity-panel,
gui-capture-registry, and codebase-metrics suites all green.

---

## 2026-07-15 — Saved-GIF Export button, sessions-folder dialogs, large-GIF Photos advisory

Three usability fixes on the perplexity-animation GIF gallery (no change to any quantitative or
scientific output — GIF pixels are unaffected). **Motivation:** Herb could re-save animations into a
session but not easily get a saved one back out to a file; the "Open from another session…" dialog
opened at the home directory rather than where sessions live; and a 600-DPI exported GIF failed to
open in Windows Photos with a confusing message.

**What was implemented.** (1) An **Export** button on every saved-animation row (between View and
Apply settings), handled by `_export_saved_gif`, which reads the GIF bytes lazily from the store and
writes them byte-for-byte to a user-chosen path — no re-render, so it also works for imported/foreign
GIFs. (2) A `_sessions_dir_hint()` helper that anchors the open/save dialogs at the folder where
sessions actually live: it prefers the directory of the currently loaded/saved session (exposed via a
new read-only `ZipGifStore.source_zip` property), falls back to `<repo>/data/targeting/sessions`
derived from the package location, and finally the home directory — it never raises, so a dialog
always opens somewhere. "Open from another session…" now uses it. (3) A `_large_gif_note` advisory:
after an export the status line warns, only when the file is ≥25 MB, that a GIF this large is valid
but may not open in Windows Photos and suggests a web browser or a lower DPI. This is advisory only —
it does not block or alter high-DPI exports.

**Methodological decisions.** Empirically confirmed the 600-DPI export is a *well-formed* animated
GIF (Pillow reopens it, correct frame count, `loop=0`) at 3000×3000 px per frame; a full ~240-frame
sweep is on the order of 15 MB+. The Windows Photos failure is therefore a viewer limitation on large
animated GIFs, not file corruption — hence an advisory rather than a change to the GIF writer. For an
*animation*, ≈150–200 DPI is ample (GIF is an 8-bit-palette format); the 600-DPI path is retained for
those who want it.

**Verification.** Six new unit tests in `test_perplexity_animation_panel.py`
(`source_zip` property incl. `retarget`; `_large_gif_note` thresholds; the gallery row carries an
Export button alongside the existing three; `_export_saved_gif` writes byte-exact store bytes and
writes nothing on cancel; `_sessions_dir_hint` prefers the loaded session's folder). Full panel +
gif-store + clustering-panel + codebase-metrics suites green (`MPLBACKEND=Agg`).

---

## 2026-07-15 — Review round 2: viewer loop-glitch, live/GIF parity, colorbar spacing, title de-dup

Four review fixes on the perplexity animation. (1) **Viewer loop glitch** — the saved-GIF viewer
shifted at the end of each loop cycle: `QMovie(CacheAll)` cached frame 0 at native size before
`setScaledSize` ran, so it redrew oversized every loop. Fixed with `CacheNone` (re-decode each frame
at the current scaled size) + setting the scaled size BEFORE `start()`. NOTE: this glitch does not
reproduce under the offscreen harness (a real-GUI playback-timing effect), so the fix is a reasoned
hypothesis pending Herb's in-app confirmation; a headless invariant test still guards "frame size
constant across a loop". (2) **Live/GIF parity** — the exported figure's auto title + caption were
absent from the live window (a discrepancy). The t-SNE tab's white box is now a VBox: title on top,
scatter + colorbar in the middle, caption at the bottom, filled by the animation panel from the SAME
`figure_texts` as the export — so the live view and GIF read identically. (3) **Colorbar spacing** —
`render_colorbar_image` now lays the title lines + bar out as one group, centred vertically (lines up
with the plot centre) with only a small gap above the bar (was a large void). (4) **Title de-dup** —
the figure title was "Single-Cell Raman t-SNE — Raman Band Intensity, …", repeating the colorbar; it
is now just "Single-Cell Raman t-SNE" (the coloring variable/band lives on the colorbar alone).

**Verification.** Fast suite green; the live view (title + caption + tightened colorbar) confirmed
headlessly via the `perplexity_live` capture on the real `Save_Session_21`, and the matching titled
export confirmed by a standalone `render_frames` render.

---

## 2026-07-15 — Live colorbar polish (Title Case, end-labelled, unified white panel, font-matched)

**Motivation.** Review of the (now headlessly-renderable) live t-SNE colorbar surfaced a set of
presentation fixes. **What.** (1) Title-Case the scale label's descriptive words ("Raman Band
Intensity", units like "(a.u.)"/"cm⁻¹"/"µm²" left as-is). (2) `render_colorbar_image` now labels the
very top and bottom of the bar (evenly-spaced ticks from vmin to vmax, adaptive decimals) so the ends
are read, not extrapolated. (3) The title keeps each author line intact — the unit stays INLINE with
its phrase (no mid-phrase wrap) — and both the title lines and the bar are centred. (4) The static
"Perplexity: N" caption below the plot is hidden while an animation is active (the plot's live
per-frame label supersedes it), restored when it stops. (5) The scatter + colorbar sit in one
white-backgrounded box so they read as a single figure. (6) The colorbar text is now NON-bold at
plot-matching sizes and rendered in the plot's Qt font family, so it is visually consistent with the
pyqtgraph axis titles (previously only the colorbar was bold).

(7) The EXPORTED animation (and the Save-to-session copy — same deliverable; the live interactive
view is left clean) now carries an auto-generated **title** and **caption**, from a pure
`figure_texts(settings, n_cells)`. Title: "Single-Cell Raman t-SNE — <variable, band>". Caption:
"n = <N> cells · perplexity <a>–<b> (<continuity>) · <cmap/threshold> · t-SNE preserves local
neighborhood structure, not global distances or cluster sizes" — folding in two genuinely useful,
non-obvious things: what the continuity mode means (independent = an unbiased per-frame fit) and the
standard t-SNE interpretation caveat. `render_frames` insets the plot to reserve a top strip
(title) and a bottom strip (wrapped caption) so nothing overlaps; absent both, the layout is
unchanged.

**Verification.** Fast suite green; and — using the new `perplexity_live` capture on the real
`Save_Session_21` — the live view was rendered headlessly and every point confirmed in context: the
plot and colorbar on one white panel, the Title-Cased inline-unit label centred over an end-labelled
bar, non-bold matched fonts, and no static perplexity caption during the sweep. The titled/captioned
export was confirmed by a standalone `render_frames` render (title top-centred, caption wrapped at
the bottom, plot/colorbar inset with no overlap).

**Follow-up: the EXPORTED GIF's colorbar now matches the live view.** The GIF previously drew the
continuous scale with matplotlib's rotated side label (`_draw_scale`'s continuous branch). It now
EMBEDS the same `render_colorbar_image` the live panel uses — rendered at the reserved right region's
exact inch-size + the frame dpi and `imshow`-placed 1:1 (crisp) — so the GIF gets the identical
horizontal top label, Title Case, end-labelled bar, and centred layout. `_draw_scale` is now the
threshold legend only (dead continuous branch removed). One source of truth for the continuous
colorbar across both surfaces. Confirmed by a standalone titled export render.

---

## 2026-07-15 — Headless capture of the LIVE t-SNE perplexity animation (real session), in the one app harness

**Motivation.** Several recent changes were to the *live* pyqtgraph t-SNE view (the perplexity
animation on the scatter + the colour scale bar to the right of the plot), but that view could not be
rendered headlessly for review: the existing GUI harness (`gui_capture`) only tours the four static
window modes, and its Results capture shows the PCA sub-tab (the t-SNE sub-tab is built lazily and
never generates an animation). So the live view kept having to be verified by hand in the running app.
Herb asked for a rigorous harness to render it headlessly — **on real session data** (synthetic t-SNE
structure is unrepresentative), and **inside the single existing app harness** (a separate tool would
drift from the global one and mislead future sessions).

**What.** Added a `perplexity_live` scenario to `src/raman/app/gui_capture.py` (the same real-app,
real-session, offscreen `WA_DontShowOnScreen` harness the goldens use). It drives the actual app:
Results → Clustering tab → t-SNE sub-tab (triggering the lazy build), colours by **Raman band /
Continuous**, sets a small valid perplexity range, clicks **Generate** (a real background sweep on
the session's spectra), waits for it, freezes the auto-started playback, and captures: the whole
t-SNE page (`tsne_perp_live.png` — scatter + side colorbar + controls together), a colorbar-only PNG,
and three distinct animation frames driven by `_render_frame(k)`. Run it with
`python -m raman.app.gui_capture --scenario perplexity_live --session <Save_Session_*.zip> --out <dir>`
and Read the PNGs. A fast unit test (`app/test_gui_capture_scenarios.py`) pins the scenario stays
registered.

**Methodological decisions.** Real data only — the capture loads a real session bundle; it refuses if
the session has < 4 in-Raman cells (t-SNE / the sweep need them), and clamps the top perplexity below
`n_samples` (a sklearn requirement). Coloured by mean Raman band intensity (a.u.). Capture is
read-only: it never saves to the session or exports; it does not call `deactivate()` (which would
hide the colorbar and hand the scatter back). Panel handle is obtained by a `gc` type-scan
(the panel is not reachable through the capture `objs`); playback is frozen so `_render_frame(k)` is
deterministic. The ping-pong loop is a palindrome, so frames are sampled from the forward half only
(k and nf-1-k render the identical layout).

**Verification.** Ran it on `Save_Session_21_Date_7_7_26.zip` (~1.6 GB, 24 s load) and inspected the
PNGs: the live scatter renders coloured by band intensity, and the **colorbar sits to the right of the
plot with the horizontal top label** "Raman band intensity (a.u.) / 2850–2960 cm⁻¹" and a floor at 0
(ticks 0.02–0.14) — confirming, headlessly and on real data, the live-colorbar redesign that had only
been unit-verified before. A pixel diff across captured frames confirmed motion between frames (and
surfaced the ping-pong symmetry, which drove the forward-half sampling). This closes the "can't render
the live t-SNE tab headlessly" gap for this and future sessions.

---

## 2026-07-15 — Fix: exclusions audit log carried over between sessions in one app run

**Motivation.** The per-cell exclusion audit trail (`exclusions_log.csv`, bundled in each session and
cited in methods to record who removed which cell, when, and whether it had already been measured)
could be contaminated across samples. The working log is a single **per-process** temp file shared by
every session opened in one app run; on load, `session_io` restored it into that file *only when the
loaded session bundled one*. Loading a session that had no exclusions log therefore left the
**previously-open** session's rows in place, and the next save baked those foreign rows into the new
session's zip — silently attributing one sample's exclusions to another.

**What.** In `session_io._read_session_impl`, the working exclusions-log file is now cleared
(unlinked) **before** the conditional restore, so absence of a bundled log reads as absence. This
mirrors the existing carryover-clears for `band_results` and `tsne_gif_store` in `targeting_session`.
No other path changed; the append path (`_append_exclusion_log` / `_ensure_exclusion_log`) already
recreates the file and header from missing, so clearing is safe.

**Methodological decision.** This concerns **data provenance**, not quantitative values: it guarantees
each saved session's exclusion audit trail contains only that session's own exclude/restore events.
Sessions saved *before* this fix — in an app run where a prior session that had exclusions was open —
may contain foreign exclusion rows; these are auditable by `cell_id`s that do not match the session's
own cells.

**Verified.** New regression test `test_load_without_exclusions_log_clears_prior_session_carryover`
(`src/raman/session/test_session_io.py`) reproduces the exact scenario — load session A (with an
exclusion row for cell 999), load session B (no log), save B — and asserts B's working file and saved
zip carry no cell-999 row. Confirmed **RED** on the pre-fix code (the row carried over) and **GREEN**
after; the full `session/` package + `exclusion_log` suite (136 tests) and the codebase-metrics gate
pass.

---

## 2026-07-15 — Auto-named GIF export + a session-bundled "Saved animations" gallery

**Motivation.** Exported perplexity-sweep GIFs were loose files with a fixed default name
(`perplexity_sweep.gif`). They got orphaned — moved/renamed and lost, along with the exact settings
that produced them ("It looks like the file was moved or renamed") — and the user had to invent a
descriptive filename each time. The fix: auto-name the export from its settings, and let the user
*curate* keeper animations into the **session save file itself**, so they travel with the session,
replay, restore their settings, and can be pulled in from other session files.

**What.** (Spec: `docs/superpowers/specs/2026-07-15-perplexity-gif-session-gallery-design.md`; plan:
`docs/superpowers/plans/2026-07-15-perplexity-gif-session-gallery.md`.)
- **Defaults** changed to FPS 10, perplexity-stop 10.
- **Auto-named export** (`core/tsne_animation.suggested_gif_name`): a deterministic, filesystem-safe
  name from the settings, e.g. `tsne_band_2850-2960_top-bottom-10pct_p2-10_10fps.gif`, with a
  collision counter (`sweep_gif.unique_gif_path`) so re-exporting never silently overwrites.
- **Session-bundled gallery.** A new `session/gif_store.py` defines a `ZipGifStore`: GIF *metadata*
  (id/name/settings/sha256/size) lives in the live `AppState` (`tsne_gif_store`), while GIF *bytes*
  are read lazily on demand from a session-zip member or a scratch file — so dozens of multi-MB GIFs
  cost ~nothing resident. `session_io` serializes the store into the session zip (`tsne_gifs.json`
  manifest + `tsne_gifs/<id>.gif` members via the existing `stored=True, copyforward=True` rails)
  and reads it back lazily; `targeting_session` bridges it through save/load. In the panel: an
  explicit **"Save to session"** button (curate keepers — not every generated GIF is worth saving),
  a **"Saved animations"** gallery (View via `QMovie`, Apply settings, Delete), and **"Open from
  another session…"** to View/Import animations from any other session `.zip`.
- **Zarr-readiness.** The store is a small interface (`list_entries`/`get_bytes`/`put`/`delete`/
  `entries_for_save`/`retarget`) with backend-neutral metadata; the coming zarr migration supplies a
  `ZarrGifStore` and re-points the bridge without touching the panel.

**Methodological decisions.** Display/deliverable only — no quantitative value, spectrum, position,
or color changes. Stored GIF bytes are exactly what `render_frames`/`write_gif` produce for the saved
settings, and every member carries a **sha256** so a corrupt/tampered member is detected on read
(and on cross-session import). Saving is opt-in per animation. Loading a GIF-less session clears any
prior session's store so a saved file can never be contaminated with another session's animations.

**Verification.**
- Built via 11 TDD sub-tasks (Opus 4.8 implementer subagents, reviewed between tasks); an end-to-end
  smoke confirmed render → Save-to-session → zip → lazy reload → rebuild → re-save (carry-forward) →
  reload is byte-identical.
- A 5-lens adversarial-review workflow (store correctness / session regression / panel UI / zarr
  abstraction / test rigor) found **9 confirmed issues** (3 false positives dismissed). Fixed all
  real ones: a **HIGH** cross-session-contamination bug (a prior session's GIF store surviving a
  load and being baked into the next saved file — cleared unconditionally now, mutation-tested); a
  **MEDIUM** UI-freeze (Save-to-session rendered ~240 frames on the UI thread — now offloaded via
  `run_task` like Export); and LOWs (graceful import on a corrupt foreign member; persist the
  axis/grid toggles on toggle; retarget the store's lazy source to the just-written zip after a
  Save As). Added test-rigor guards: observable laziness (asserts the huge member is never read),
  the cross-session-import integrity guard, and an all-fields Apply-settings round-trip.
- Full fast suite green (1244 passed / 41 skipped after the feature + fixes). The GUI golden's
  save-session fingerprint was re-blessed — the only drift was the additive `tsne_gifs` (and
  previously-unblessed `tsne_animation`) session-data key; no scientific fingerprint changed.

**Follow-up fix (same day).** Closing the "View saved animation" dialog crashed the whole app. Root
cause: the `QMovie` was created unparented and held in a panel attribute that outlived the dialog,
while its `QBuffer` device was a child of the dialog — so on close the device was freed but the
movie's timer kept running and read freed memory (segfault). Fix: parent both the `QMovie` and its
`QBuffer` to the dialog (they tear down together) and stop the movie before teardown; folded the two
near-duplicate viewers (`_view_gif`/`_view_foreign`) into one `_show_gif_dialog` helper. Guarded by a
regression test that asserts the movie is parented to the dialog (mutation-tested).

**Follow-up (same day): live colour-scale bar moved beside the plot, horizontal top label, floor at 0.**
The live t-SNE colour scale was a floating pyqtgraph `GradientLegend` inside the plot (overlapping the
data, unlabelled). It now renders as a proper colorbar in a host to the **right of the plot** via a
new pure `sweep_gif.render_colorbar_image`, with the variable label as a **horizontal title on top**
(no head-turning) that states the unit — "Raman band intensity (a.u.)" over the "1400–1510 cm⁻¹"
window, "Fluorescence intensity (a.u.)", or the calibrated "Cell Area (µm²)/(px²)". The clustering
panel's t-SNE tab reserves a colorbar host (zero-width/hidden until an animation is generated) that the
animation panel fills. Separately, `continuous_range` now floors the scale **at 0** — cell area / FL intensity are
non-negative and a small negative Raman band mean (baseline-subtracted) reads as ~0 noise, so a
slightly-negative 2nd percentile no longer puts a negative tick on the bar. This function is shared
by the point colors (not display-only), so the floor is applied **only when a positive range
remains**: data that is entirely ≤ 0 (a band window sitting below the baseline, where the means are
genuinely negative) keeps its **true negative range** and stays distinguishable rather than
collapsing every cell onto one floor color. (An adversarial review caught the unguarded first cut,
which would have erased band contrast for below-baseline windows; the guard + a data-integrity test
close it.) Verified with unit tests (renderer, host wiring, floor clamp, all-negative guard) + a
headless colorbar render; the Results GUI golden is unaffected (the t-SNE sub-tab is lazily built,
so the PCA-default capture never renders it).

**Follow-up (same day): viewer zoom-glitch + GIF left padding.** In the saved-GIF viewer the plot
appeared to zoom/jitter in sync with the animation. Cause: the fit-to-window `QLabel`'s size hint
tracked the current movie frame, so each frame re-ran the layout → resized the label → `setScaledSize`
→ changed the hint again — a feedback loop. Fixed by giving the label `QSizePolicy.Ignored` (its size
comes from the layout, not its content) plus a re-entrancy guard, so it scales only on real dialog
resizes. Separately, increased the left margin of the exported frame (`render_frames`, axes-on layout)
so the "t-SNE 2" y-label no longer sits against the plot edge.

**Follow-up (same day): colorbar units + resizable viewer.** The exported/animated scale bar labelled
the color scale with the band's spectral position (e.g. "Raman band 1400–1510 cm⁻¹") even though the
color values are an *intensity*. Corrected the labels so the scale bar states its own unit, matching
the app's existing conventions: band → "Mean Raman intensity (a.u.)" with the "1400–1510 cm⁻¹" window
on a second line; fluorescence → "Fluorescence intensity (a.u.)"; cell area → the calibrated
`area_label` ("Cell Area (µm²)", or "(px²)" when uncalibrated — reconstructed from `um_per_px` exactly
as `analysis_ingest` does, so no unit is fabricated). Also made the saved-GIF viewer window freely
resizable: it previously showed the movie at native export-DPI size, forcing a huge un-shrinkable
window; now a fit-to-window label rescales the movie (aspect-preserving) on resize, with the initial
size capped to ~70% of the screen.

---

## 2026-07-15 — Perplexity animation: draw colored cells of interest ON TOP of neutral-grey cells

**Motivation.** In a dense t-SNE frame the cells of interest — the top/bottom-percentile
highlighted cells (red/blue) in threshold mode, or any finite-valued cell in continuous mode — were
being partially hidden under the "not of interest" neutral-grey background points, because points
were drawn in arbitrary cell-row order. A grey cell sitting on top of a red cell makes the red one
harder to see, exactly the cells the viewer is looking for. Herb asked to make it a rendering rule
that colored cells always take visual priority over grey ones (overlap between two colored cells
does not matter).

**What.**
- New pure helper `sweep_coloring.highlight_mask(colors)` → boolean (N,) marking cells that carry a
  real coloring value versus the `NEUTRAL_GREY` fill. `NEUTRAL_GREY` stays the single source of
  truth for "grey", so this is correct by construction if that constant ever changes.
- New pure helper `perplexity_animation_panel.zorder_indices(highlight, selected)` → a stable draw
  order that layers cells **grey < colored < selected** (a clicked/selected cell is always on top).
  Both renderers draw in this order.
- Exported GIF (`sweep_gif.render_frames`): gained a `highlight=` mask; when a valid mixed mask is
  present it draws the grey points first (`zorder=2`) then the colored points on top (`zorder=3`)
  in two scatter passes. When the mask is `None`, all one group, or a length mismatch, it falls
  back to the original single pass (backward compatible).
- Live pyqtgraph preview (`_render_frame`): builds the spots then reorders them via
  `zorder_indices` before `setData`, so later-drawn (colored/selected) spots render above the grey
  ones. `compute_animation` now returns the mask and `_on_ready` stores it (`self._highlight`).

**Methodological decisions.** Purely a **draw-order / visibility** change — no quantitative value,
point position, color, threshold, or spectrum is altered. It only decides which of two overlapping
markers is painted on top. The rule applies in both renderers so the live preview and the exported
GIF agree. In continuous mode with all-finite data every cell is "colored", so the two-pass path is
a no-op (single pass) — the rule only reorders when grey and colored cells actually coexist
(threshold mode, or continuous mode with NaN/no-data cells).

**Verification.**
- Regenerated the harness previews and visually confirmed every red/blue highlighted cell now sits
  clearly above the grey cluster (previously several were occluded).
- Unit tests: `highlight_mask` (threshold split, continuous-NaN, empty); `zorder_indices` (tier
  ordering, `None`/length-mismatch fallbacks); a `render_frames` **pixel** test placing a red and a
  grey point at the same spot and asserting — with a control — that `highlight` forces red on top;
  and a **live-path** test feeding a mixed mask through `_on_ready`/`_render_frame` and asserting
  the grey spots form the leading (bottom) block. Both the GIF-pixel guard and the live-path guard
  were **mutation-tested** (swapping the zorders, and making `_render_frame` ignore
  `self._highlight`, each turn the respective test RED).
- The change was put through a 4-lens adversarial-review workflow (correctness / regression /
  pyqtgraph draw-order soundness / test rigor). Three lenses found nothing; the fourth flagged that
  the live wiring was not mutation-resistant — a **coverage** gap, not a runtime bug (verify
  confirmed the production code correct) — which the new live-path test above closes.
- Full fast suite: **1217 passed, 41 skipped** (ratchets green).

---

## 2026-07-15 — Perplexity-animation GIF export: fix clipped legend, add axis/grid toggles, and a dev review harness

**Motivation.** The exported perplexity-sweep GIF had two problems visible in the file Herb
sent: (1) the color-scale label / threshold legend on the right was **clipped** at the frame
edge (a long variable name like "Raman band 2850–2960 cm⁻¹" or the "Fluorescence" colorbar title
ran off the canvas), and (2) there was **no way to toggle t-SNE axis labels or grid lines** on the
exported figure — it was always a bare scatter. Separately, an exported GIF can't be opened inside
a coding session, so neither I nor a future session could actually *see* what the export looked
like to catch regressions like the clipping — we were editing the renderer blind.

**What.**
- **Reserved legend column + wider canvas** in `src/raman/analysis/sweep_gif.py::render_frames`:
  when a colorbar/legend is present the figure is widened by a fixed factor (`w_factor = 1.42`) and
  the scatter axes are inset to leave a dedicated right-hand column for the scale, so a long label
  can never crowd or clip the scatter. In `_draw_scale`, the continuous colorbar title is drawn at a
  slightly smaller size, and the threshold legend title is now **word-wrapped** (`textwrap.wrap`,
  ~18 chars/line) and drawn inside the legend axes' own `[0,1]` coordinates so it stays on-frame.
- **`show_axes` / `show_grid` toggles** added to `render_frames`. `show_axes` draws "t-SNE 1" /
  "t-SNE 2" axis labels + tick numbers (with the scatter inset far enough left that the rotated
  y-label is not clipped); `show_grid` draws light grid lines and a light frame. Both default off,
  preserving the previous clean full-bleed look.
- **Settings persistence:** `show_axes` / `show_grid` added to
  `src/raman/core/tsne_animation.py` (`default_settings` both `False`, coerced to real booleans in
  `sanitize`, JSON round-tripped) so the choice saves/restores with the session like the other
  animation settings.
- **Panel UI:** two checkboxes ("Show axis labels", "Show grid lines") added to the playback form
  in `src/raman/analysis/perplexity_animation_panel.py`, threaded through `_current_settings` and
  passed to `render_frames` in `_on_export`.
- **New dev review harness** `tools/perp_frame_preview.py`: renders representative frames of the
  animation (via the *real* pure pipeline `compute_animation → sweep_gif.render_frames`) to PNGs
  plus small looping GIFs under `data/perp_preview/` (git-ignored), across four scenarios
  (band-threshold, FL-continuous, area-continuous, band-threshold-with-axes+grid). This lets a
  developer — or an AI session — open the PNGs and inspect the export for clipping, legend fit,
  labels, and grid. It uses a deliberately small perplexity sweep so it renders fast while keeping
  the layout/legend geometry identical to a full export.

**Methodological decisions.** This is a **display/export-only** change — it does not touch any
quantitative value. Point positions, colors, thresholds, and the underlying spectra are unchanged;
only the figure's chrome (legend placement, optional axes/grid) differs. The axis/grid toggles
affect **only the exported matplotlib GIF**, not the live pyqtgraph preview (which reuses the host
embedding scatter and already has its own axes); this keeps the live interaction untouched and
scopes the feature to exactly what Herb flagged (the exported GIF).

**Verification.**
- Used the new harness to render all four scenarios and visually confirmed: the previously clipped
  legend now wraps and fits, the continuous "Fluorescence"/"Cell area" colorbar and its title fit,
  the default export is clean (no axes/grid), and with the toggles on the "t-SNE 1"/"t-SNE 2"
  labels, tick numbers, and grid all render with the y-label no longer clipped.
- Unit tests: `test_sweep_gif.py` gains colorbar-widens-canvas, `show_axes`/`show_grid`
  pixel-change, and a **grid-off regression guard** (a solid-fill frame must have a uniform corner
  — no stray grid line). That guard was **mutation-tested**: reintroducing the matplotlib
  foot-gun `ax.grid(False, color=…, linewidth=…)` (which silently *enables* the grid) turns the
  test RED. `test_tsne_animation.py` gains the `show_axes`/`show_grid` default + boolean-coercion
  checks. A new `test_perp_preview_harness.py` guards the harness itself from bit-rot (it drives
  the real pipeline, so a signature drift would break it) and confirms the axes/grid toggles change
  the rendered frame.
- Full fast suite: **1209 passed, 41 skipped** (no failures; function-length/subscript ratchets
  still green after the UI additions).

---

## 2026-07-15 — Selected-cell spectrum viewer in the Results/clustering tab

**Motivation.** When exploring the PCA/UMAP/t-SNE embeddings in the Results tab, a dot is just a
point — there was no way to see the actual Raman spectrum behind a cell without leaving for the
separate Explore tab. Worse, the wiring for this already existed but was dead: the clustering panel's
dot-click handler captured a `print_diag` hook at build time, but the Results context hard-set that
hook to `None`, so `if diag is not None: diag(cid)` could never fire. This closes that loop so a
click anywhere the cell lives — an embedding dot OR the bright-field overview — shows its spectrum in
place.

**What.**
- Added one **shared** "Selected cell spectrum" pyqtgraph viewer to `_ClusteringPanel`
  (`src/raman/analysis/clustering_panel.py`), placed once beneath the PCA/UMAP/t-SNE sub-tab
  `QTabWidget` in the panel's root layout, so it is common to all three embeddings (the panel root is
  now a `QWidget` wrapping `[tabs, spectrum viewer]` instead of the bare `QTabWidget`).
- `_show_cell_spectrum(cid)` resolves the row by matching `int(ids[i]) == int(cid)` against
  `ctx.get_data()` / `ctx.wavenumbers` and sets the curve; `cid=None`, an unknown id, or missing
  data all just clear the curve. It is fully guarded (never raises) because it runs from click
  handlers.
- Registered the hook onto the shared context after build (`ctx.print_diag = self._show_cell_spectrum`)
  and changed the dot-click handler to read `ctx.print_diag` **live** at click time rather than the
  value captured at build — the registration necessarily happens after the scatter is built, so a
  build-time capture would always be the stale `None`.
- Wired the second click path in `src/raman/analysis/results_window.py::_on_bf_click`: a newly
  selected cell forwards its id to the same hook; a deselect or an empty-space click forwards `None`
  to clear. Both paths converge because the clustering panel and `ResultsWindow` share the *same* ctx
  object by reference.

**Methodological decisions.** This is a **display-only** feature — it changes nothing quantitative.
The spectrum shown is exactly the stored per-cell spectrum that the rest of the analysis consumes:
`ctx.get_data()` serves `art["spectra"]` widened to float64 (the store-float32 / compute-float64
convention), indexed by the same row↔id↔spectrum alignment the embedding scatters and Group Stats
already use. No preprocessing, averaging, or re-scaling is applied at display time; the y-axis is
labelled "Intensity (a.u.)" to avoid implying a specific normalization. The existing cluster-select
toggle, selection highlighting, and the perplexity-animation panel's `_perp_active` scatter ownership
are untouched.

**Verification.** TDD in `src/raman/analysis/test_clustering_panel.py` (new Qt fixtures): the viewer
maps a clicked id to the correct spectrum row (probed with two *distinct* ids so an equal-value/
wrong-binding no-op can't pass), `None`/unknown-id clear it, the panel registers `ctx.print_diag`
after build, and an emitted embedding dot-click routes through the live hook and fills the curve. The
last test was **mutation-checked** (suppressing the hook call turns it RED), proving it guards the
exact dead-hook bug. Full fast suite green: 1199 passed, 41 skipped.

---

## 2026-07-15 — Perplexity-sweep animation for t-SNE (sweep + per-cell coloring + looping GIF export)

**Motivation.** t-SNE's perplexity is a nuisance knob: a single fixed value can invent or dissolve
apparent clusters, and there is no principled default. Rather than pick one, we let the same cells be
watched as the map *reorganizes* across a swept perplexity range — a qualitative robustness check on how
stable the grouping is — while coloring each cell by a scientifically meaningful scalar (fluorescence
intensity, cell area, or a Raman-band mean). The result can be previewed live in the clustering tab and
exported as a high-DPI looping GIF for figures/talks.

**What.**
- Three pure, Qt-free, unit-tested compute modules under `src/raman/analysis/`:
  - `perplexity_sweep.py` — fits t-SNE once per perplexity, then removes t-SNE's arbitrary
    pose (rotation/reflection/isotropic-scale/translation) between consecutive fits with a similarity
    Procrustes alignment (`scipy.linalg.orthogonal_procrustes`), so the animation shows genuine
    regrouping rather than spurious flips/spins/rescaling. `interpolate_frames` eases (smoothstep)
    between aligned keyframes and optionally ping-pongs for a seamless loop.
  - `sweep_coloring.py` — turns a per-cell scalar into a fixed `(N,4)` RGBA: `band_scalar` (masked mean
    over a wavenumber window), `continuous_colors` (matplotlib colormap, percentile-normalized, NaN →
    neutral grey), and `threshold_colors` (top/bottom-percentile FL gating). Colors are computed once and
    held fixed across all frames (row *i* is the same cell in every frame).
  - `sweep_gif.py` — headless matplotlib-Agg frame rendering with **fixed axes** across all frames (the
    view never rescales), optional burned-in `perplexity = P` label, and Pillow looping-GIF assembly.
- A persisted settings model `core/tsne_animation.py` (mirrors `core/scale_bar.py`:
  `default_settings`/`sanitize`/`to_json`/`from_json`) serialized as a self-contained
  `tsne_animation.json` member of the session zip, wired through `session_io` (write/read, backward
  compatible → absent block yields `None`) and `targeting_session` (bundle + sanitize-on-restore).
- A dedicated Qt panel `perplexity_animation_panel.py`: the heavy work is a pure module function
  `compute_animation(spec, scalars, settings, *, progress)` run on a `qt_worker` background thread; the
  `PerplexityAnimationPanel` class (constructor-injected deps, no module globals) only wires controls,
  live pyqtgraph playback, and export. Embedded as a collapsible group in the clustering tab's t-SNE
  method only, with `area`/`fl`/`fl_cid`/`ids` newly exposed on the clustering ctx.

**Methodological decisions (affect interpretation of the figure).**
- **Warm-start vs independent** is a user toggle. *Warm-start* seeds each fit from the previous (aligned)
  layout for the smoothest motion, but that continuity is partly *imposed* by the initialization, not
  purely intrinsic to the data — so it is a visualization aid, not evidence of stability. *Independent*
  (PCA init per perplexity) is the honest robustness check: if groups persist across independent fits,
  that is meaningful. The panel exposes a short "?" explainer to keep this distinction in front of the
  user. The animation is exploratory/illustrative; it is not a quantitative clustering result.
- **Fixed axes and fixed colors** across frames are deliberate: motion in the GIF reflects only the
  changing embedding, never a rescaled view or re-thresholded color, so apparent movement is not an
  artifact of the rendering.
- The swept perplexity is clamped to `[2, N-1]` per fit, so small cell counts degrade gracefully rather
  than erroring.

**Verified.** TDD throughout — each pure module has co-located unit tests written to fail first, then
pass: `perplexity_sweep` (alignment recovers a known rotation+scale+reflection; seeded determinism;
consecutive keyframes already aligned; interpolation endpoints/count + ping-pong palindrome),
`sweep_coloring` (masked-mean band, empty-window → 0, continuous shape + NaN-grey, threshold top/bottom),
`sweep_gif` (frame shapes + DPI scaling, label toggle changes pixels, GIF round-trips with infinite
loop), the settings model (defaults/sanitize-clamps/JSON round-trip), the session block (round-trip +
backward-compat), and the panel (`compute_animation` returns frames/colors/perplexities with progress
callbacks; headless smoke test that Generate wires to the background task). Full fast suite green (1188
passed, 41 skipped) and the codebase-metrics ratchet passes. Kept local (not pushed) for Herb to test in
the live app.

---

## 2026-07-15 — Preserve raw AND flat-field-corrected per-cell FL; record the correction (data traceability)

**Motivation.** FL is the ML target, and the shipped per-cell readout is flat-field-*corrected* (validated
above). But `_on_compute_readouts` **overwrote** the raw readout with the corrected value whenever
flat-field was on — discarding the raw — and the only record of the correction was a *global display
toggle* (`display.flatfield`) that can drift from the actually-stored values. Per the standing principle
(never discard raw data; record modifications; keep raw and corrected both traceable), FL readouts now
keep both.

**What.**
- New pure `fl_channels.compute_readouts_dual(cells, image, *, flatfield_on, cell_mask, method)` →
  `(raw, active, provenance)`: `raw` = the uncorrected outline mean (always computed, never discarded);
  `active` = `raw`, or the flat-field-corrected value when a model fits (the value the app uses —
  semantics unchanged); `provenance` = `{"applied", "method"}`.
- `_on_compute_readouts` now stores `c["fl"]` = active **and** `c["fl_raw"]` = raw (always), plus a
  per-channel `self._state["fl"]["readout_flatfield"][cid]` = provenance, recorded **at compute time**
  (robust — unlike the display toggle it can't drift from the stored values).
- **Persistence:** `mosaic_cells.csv` gains an `fl_raw` column; the fluorescence manifest gains
  `readout_flatfield`. `session_io` parses/restores both, **backward-compatibly** (old sessions lack the
  column/key → `fl_raw` simply absent, no crash).
- **Invalidation:** loading a new FL image *or* a new brightfield (a new field of view) now clears
  `fl_raw` + the provenance alongside `fl`, so a stale raw can never be orphaned (raw belonging to one
  image, active to another).

**Decision (affects the data).** The ML default stays the *corrected* FL (accurate cross-cell), but the
raw is now explicitly preserved per cell and the correction recorded — so any analysis can revert to raw
or re-derive the correction, and the raw/corrected pairing is auditable.

**Verified.** Pure helper (3 unit tests: raw preserved, active == independently-computed corrected,
provenance) + save/load round-trip + backward-compat (pre-`fl_raw` CSV) + FL-path/BF-path invalidation
tests (the BF path was **mutation-proven** to go RED without the fix) + full fast suite (1163 passed).
A 3-lens adversarial review (round-trip / consumer-safety / wiring) caught one real bug — the new-BF
load path orphaned `fl_raw` + provenance (the twin of the FL-path clear) — now fixed and tested. The
`save_session` GUI golden was re-blessed for the new column + manifest key (the only two fields that
drifted).

---

## 2026-07-15 — Flat-field FL correction validated; the FL brightness gradient is largely a sample-tilt / focal-Z effect

**Motivation.** The per-point FL experiment surfaced that the shipped per-cell FL is
**flat-field-corrected** (not raw — see the FL-readout resolution in the entry below), and the correction is large
(±30–50 %, reordering the cross-cell ranking and ~⅔ of the top-k "dead" set). Before trusting it — and
before choosing which FL the ML pipeline should use — we validated the correction and probed its
physical cause.

**Validated (trustworthy).** Two *independent* illumination models — the app's "local" smoothed-background
field and a 2-D order-2 polynomial fit — agree on the per-cell correction at **Spearman 0.96 / Pearson
0.93**; the field is essentially **uncorrelated with cell density** (−0.10), so it is genuine optics, not
contamination by cell halos/scatter; and the correction **halves background non-uniformity** (CV
0.51 → 0.26). So the large correction is addressing real illumination unevenness, and default-on is
justified.

**Cause — the gradient is substantially a focal-Z / sample-tilt effect.** The 40 session landmarks'
measured focal-Z fit a **near-perfect tilted plane** (R² = 1.00): the sample tilts 6.67 µm/1000 px,
spanning **0–80 µm** high-to-low across the field (one side ~80 µm higher). FL brightness **tracks that
focal height at Pearson 0.92** — the higher side is brighter. So the FL "illumination unevenness" is
mostly a sample-tilt/defocus term (a secondary optical component rides on top, its gradient offset ~57°).
**Methodological note:** the flat-field correction therefore also absorbs this focal-tilt term — a
reasonable cross-cell normalisation, but it should be described in methods as not purely optical.

**Decision (affects the quantitative data).** The ML pipeline uses the **flat-field-corrected FL by
default** — it is the accurate cross-cell readout, matches the app's Explore gate and the published
ρ≈0.42 baseline, and the per-point locality result holds under both raw and corrected (flat-field is
~constant within a cell, so it only bites cross-cell / dead-detection). The **raw is always preserved and
the correction recorded** (traceability): the default is per-session-contingent — only as good as each
session's flat-field model — so raw must stay available to revert or re-derive.

**Figures + reproducibility.** `data/targeting/flatfield_sanity/` — `FIGURES.md` (full captions),
`fig1_flatfield_validation_S21.png`, `fig2_illumination_vs_focalZ_S21.png`, and the generating scripts.
(Under `data/`, so local-only — the repo tracks code, not generated outputs.)

---

## 2026-07-14 — Per-point fluorescence co-localization: local FL labels beat the whole-cell mean

**Motivation.** Fluorescence is the ML target for the stain-prediction platform, yet today every
Raman point inside a cell inherits a single **whole-cell-mean** FL value. For a spatially
heterogeneous stain that global mean is label noise, and because FL is the target it caps the
achievable Raman→stain correlation. We tested whether linking each Raman point to the FL measured
over **its laser-spot footprint** predicts the stain better — as a pre-registered, offline experiment
before touching the app pipeline.

**What.** A new pure sampler `cell_geometry.fl_over_spot` (averages a channel's FL over the physical
laser-spot disk, uniform or Airy-beam-weighted) plus a pre-registered experiment
(`experiments/pointfl_colocalization_experiment.py`) run on a real 1.6 GB session (2044 cells, 5239
measured points). Six training-label schemes — {raw, flat-field-corrected} × {global (whole-cell mean),
local-flat, local-Airy-weighted} — are each scored against **fixed** evaluation targets (T_local, the
footprint FL; T_cell, the whole-cell mean). The design (spec:
`docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md`) was hardened by a four-lens
adversarial review whose key correction was to **decouple the training label from the evaluation
target** — every scheme is scored against the *same* held-out target, so a higher ρ cannot merely mean
one target is intrinsically easier to predict.

**Methodological decisions (affecting the quantitative data).**
- Preprocessing is exact app parity via `preprocessor_from_config` (despike ON → crop[370,3100] →
  arPLS(1e6) → Savitzky–Golay(9,3) → **L2**). L2 means the model predicts from spectral *shape*, not
  intensity — this is what makes the within-cell result *not* the trivial "both Raman and FL scale with
  local thickness" confound.
- Laser spot = Airy disk Ø = 1.22·λ/NA (λ 532 nm, **NA 0.55** for the 50× Zeiss LD EC
  Epiplan-Neofluar, characterized in the code — but the session does NOT persist NA, so it is assumed;
  flagged). At `pixel_size_um` 0.363 the spot radius is **1.6 px** (~3.25 px across).
- Whole-cell FL = a `regionprops`/`ndimage` mask-mean of the saved `fluorescence.tif` (the spec's
  definition), used consistently. **Data-integrity flag:** the shipped per-cell `fl` scalar in
  `mosaic_cells.csv` correlates only ρ≈0.4–0.63 with that image mean, even though labels, outlines, and
  the FL plane are mutually consistent — so the shipped readout computes FL with *different* processing
  (background/flat-field/display scaling). The experiment is internally consistent, but its numbers are
  therefore **not comparable to the app's Explore gate or the published ρ≈0.42 baseline**, and any
  productionized per-point FL must match whatever the shipped readout actually computes.
  **RESOLVED (traced):** the shipped per-cell `fl` scalar is *exactly* the **flat-field-corrected**
  (`estimate_flatfield` local method → `correct_readouts`) outline mean — stored vs corrected ρ = 1.000
  — and the session's `display.flatfield` flag was `True`. So the shipped readout = raw outline mean ÷
  local illumination field, while the experiment's *raw* arm used the uncorrected mean. This session's FL
  has **strong illumination unevenness**: the correction rescales cells ±30–50 % by position (raw vs
  corrected ρ ≈ 0.44; ~⅔ of the top-k "dead" set changes). So the app-comparable arm is the experiment's
  **corrected** target (T_cell_corr ≈ the stored value), not the raw one; the locality win holds under
  both. The disagreement is illumination/position-driven, **not** cell-size-driven (corr with area ≈
  −0.09 — the earlier "bites small cells" reading was wrong; measured cells simply sit in better-lit
  regions). Open item: sanity-check the flat-field model isn't over-correcting (contaminated background).
- FL, brightfield, and the label mask are all on one (13294, 14375) mosaic grid, so a Raman point's
  (x, y) indexes the FL directly — no registration warp. Per-point positions are reconstructed via
  `point_provenance.provenance_from_cells` (deterministic outline placement). Flat-field is re-estimated
  from the raw FL (not the stored correction state) and applied per-pixel.

**Result.** Local labeling beats global. The paired Δ(local − global) at fixed T_local is
**+0.216 [+0.195, +0.238]** (CI excludes 0), and — decisively — the advantage is genuinely
**within-cell**: Δ(within-cell) = **+0.311 [+0.287, +0.336]** (local predicts the within-cell FL
variation that a cell-mean structurally cannot). Beam-profile **weighting makes no difference**
(Δ ≈ 0), exactly as expected at a ~3 px spot. This meets the pre-registered productionization trigger
(a separate decision + spec). The benefit is *point-level/subcellular*: it does **not** improve
cell-level dead-cell detection (local ≈ global there, since "dead" is defined on the cell mean).

**Verified.** Negative control (permuted labels) collapses to ρ ≈ 0.04 / −0.03; a synthetic positive
(sensitivity) control — injecting a known within-cell effect built from a real Raman band — **passes**
(local beats global on it, CI excludes 0), so a null would have been a real null, not underpowered. The
whole result **reproduces on an independent 600-cell subsample** (within-cell Δ +0.438 [+0.365, +0.500];
same direction and significance, magnitude noisier as expected at 2.56 points/cell). The statistics were
independently code-reviewed for leakage: grouped-by-cell out-of-fold CV (a test cell's points never
train), preprocessing fit once (learns only the crop from the wavenumber axis), scaler/model fit inside
each fold, bootstrap CIs resampling cells.

**Robustness — point-count is not the driver (added after review).** A fair challenge: 36 % of
measured cells (737/2051) have only a single point, and they were in the training set — could the win be
the known "more points per cell → better model" effect rather than the FL label? No. The paired Δ trains
global and local on the *same* points, so point count cancels; and restricting to well-sampled cells
confirms it empirically: at **≥4 points** (504 cells) within-cell Δ = +0.253 [+0.220, +0.290]; at
**>4 points** (212 cells, each with *exactly* 5 points, so point count is constant across every cell)
within-cell Δ = +0.267 [+0.210, +0.323], both CIs excluding 0. With point count removed as a variable,
the win is purely the label. (A `--min-points` knob was added for this.) Incidental: the stored-vs-image
FL agreement rises with sampling — ρ 0.63 (all) → 0.74 (≥4) → 0.92 (≥5) — but the trace below shows this
is *not* a size effect (the shipped-readout discrepancy is flat-field/illumination-driven, ~uncorrelated
with area); rather, the well-sampled/measured cells simply sit in more uniformly-lit regions.

**Caveats.** Single batch; 2.56 points/cell is thin for within-cell work. The within-cell *mechanism*
(stain biochemistry vs a shared local optical-path/focus effect that survives L2 in spectral shape) is
**not** disentangled — irrelevant to the labeling conclusion (local labels predict the local readout
better regardless of mechanism), but relevant to any biological interpretation. The real within-cell Δ
is larger than the positive control's injected-signal Δ, which hints the effect may carry a
non-purely-spectral component; the control certifies detectability, not a calibrated effect scale, so
this is a hint, not a measurement.

---

## 2026-07-14 — D6 (Explore): an explicit typed attribute contract for ExploreWindow

**Motivation (D6, external review — Explore half).** The review asked both windows to carry a *declared*
attribute contract. `TargetingWindow` needed a `Protocol` because it is six separate mixin classes whose shared
`self` surface was invisible to the type checker (see the Targeting entry). `ExploreWindow` is a **single class**,
so mypy already resolves every `self._X` — a baseline shows **0 undeclared self-attrs**. The remaining gap was
therefore not *existence* but *explicitness*: the ~72 instance attributes were declared nowhere and typed nowhere,
so the god-object's surface was undocumented and its attribute types were left to first-assignment inference
(which mis-inferred several — e.g. an attribute first set to `None`/`0`/`[]` was pinned to `None`/`int`/`list[str]`
and then flagged on every real later assignment).

**What.** Added an annotations-only block at the top of `ExploreWindow` (in `raman/app/explore_window.py`)
declaring all **71** instance attributes with types, keyed to the same naming conventions as the Targeting
Protocol (`_lbl_*`→`QLabel`, `_chk_*`→`QCheckBox`, `_btn_*`→`QPushButton`, `_*_combo`→`QComboBox`,
`_*_spin`→`QDoubleSpinBox`, `_*_w`/`_*_edit`→`QLineEdit`, `_*_item`/pg items→`pg.*`, `_art`→`RamanDataset`,
dicts/lists/sets as `…[…, Any]`). The heavy Qt/pyqtgraph/napari imports the annotations reference sit under
`if TYPE_CHECKING:`, and with the file's existing `from __future__ import annotations` every annotation is a
**PEP-563 string that is never evaluated** — so the block is provably runtime-neutral (the diff is purely
additive: 110 insertions, 0 deletions, no assignments, no code at class scope). The 72nd attribute, `_brush`,
is **deliberately not declared**: it is a method name (`def _brush(self, rgba)`) that the code separately
overwrites with `self._brush = pg.mkBrush(...)` — a *pre-existing* method/attribute collision (already a
`[method-assign]` error at baseline). Declaring it would only add a spurious `no-redef`; fixing the underlying
clash is out of D6's scope, so it is documented in-place instead.

**Methodological decision.** No science and no runtime change — annotations only. Explore gets *annotations*
rather than a *Protocol* because a Protocol solves cross-class invisibility that a single class does not have;
adding one would be redundant machinery. The chosen block gives the same two benefits that matter here —
a documented, type-checked surface — with zero runtime surface.

**Verified.** Runtime import unchanged. mypy `--check-untyped-defs` on the module: **0 `ExploreWindow has no
attribute`**, and a line-normalized error-set diff against the pre-block baseline shows **0 genuinely new
errors and 28 removed** (201 → 173 — the removed ones are the first-assignment mis-inferences the declared
types fixed). A second guard in `src/test_targeting_surface.py`
(`test_explore_window_self_surface_is_fully_declared`) pins the self-surface at 0 gaps so a future split of
Explore into mixins can't silently reintroduce the implicit-contract problem. Full fast suite green
(1149 passed, 41 skipped).

---

## 2026-07-14 — D6 (Targeting): a declared mypy-checkable contract for the TargetingWindow mixin surface

**Motivation (D6, external review).** `TargetingWindow` is composed of six subsystem mixins
(Segmentation/Acquisition/Registration/Gating/Display/Session) that all share one mutable `self` blob —
~123 `self._X` attributes assigned in `TargetingWindow.open()` and read across every mixin, plus ~53 methods
each mixin calls that are defined on a *different* mixin. Because each mixin is a separate class and the
attributes are assigned in a different class (`open()`), the contract was entirely **implicit**: nothing
declared it, and a type checker could not verify it — mypy `--check-untyped-defs` reported **1536 errors,
1428 of them "self has no attribute"** on the mixins.

**What.** Added `raman/targeting/targeting_surface.py::_TargetingSurface` — a `typing.Protocol` that declares
the full shared surface (the ~123 attributes with types inferred from their assignments — Qt widgets by
convention, pyqtgraph scene items, the `AppState`, dicts/lists — plus permissive method stubs for the ~53
cross-mixin calls). Each mixin now inherits it **under `TYPE_CHECKING` only** (`_Base = _TargetingSurface`
when type-checking, else `object`), so mypy sees the whole surface while the **runtime MRO and behaviour are
unchanged** (the six mixins still resolve through `TargetingWindow`, `object`-based). Result: the mixin-self
`has no attribute` errors dropped **1428 → 0** (total 1536 → 228; the remaining 228 are unrelated type debt on
non-`self` objects — item calls, `union-attr`, `var-annotated` — not the declared contract). A new guard,
`src/test_targeting_surface.py`, runs mypy on the package and fails if any *new* undeclared `self._X` appears
(catches contract drift); it skips when mypy isn't installed.

**Behavior-preserving.** No science, no runtime change — annotations + a `TYPE_CHECKING`-only base. Verified:
runtime import + full MRO unchanged; targeting/app suites + dangling-globals green; full fast suite green.

**Note on ExploreWindow.** The review lumped both windows, but `ExploreWindow` is a SINGLE class (its methods
assign + read `self._X` in the same class), so mypy already resolves its self-surface — a mypy baseline shows
**0 undeclared self-attrs**. The implicit-cross-class-contract problem that justified the Protocol for the
mixin-based `TargetingWindow` does not exist for Explore; a Protocol there would be redundant. (See the
session note on the lighter Explore treatment.)

---

## 2026-07-14 — D5: lift main()'s embedding-precompute closures off the CI ceiling

**Motivation (D5, external review).** `napari_explorer.main()` was the single longest function in the repo
at 927 lines — sitting exactly on the CI function-length ceiling (`MAX_FN_LINES`), so any addition would trip
it — with the background embedding-precompute machinery (the shared-npz cache accessors + the UMAP/t-SNE
auto-fit + its threading/token bookkeeping) still inline as nested closures.

**What.** Lifted that machinery VERBATIM into a new `raman/analysis/embedding_runner.py::EmbeddingPrecompute`
class (owns the single-writer lock + the in-flight/status + refresh dicts; methods `load_embedding` /
`save_embedding` / `dispatch` / `precompute`). `main()` now creates one `EmbeddingPrecompute(_embedding_cache_path,
lambda: _results_embcache_path)` and passes its bound methods / state dicts where the closures were used. The
`results_cache_path` is taken as a **getter** because `_results_embcache_path` is a closure defined *later* in
`main()` (it was a forward-referenced late binding before the extraction). `main()` 927 → 827; the ratchet was
lowered to 827 to lock it in.

**Behavior-preserving.** No science impact — the code moved verbatim; the token-guard concurrency logic
(stale-task writes gated by `token`) and the shared-dict identity between the precompute writer and the
Clustering widget reader (`_emb.state` / `_emb.refresh` are the same objects) are unchanged. Verified: full
fast suite green; the dangling-globals + codebase-metrics guards pass; and a headless smoke on the real
session (boot → load [triggers `_emb.precompute`] → switch to Results [builds the Clustering widget wired to
`_emb.state`/`_emb.refresh`], 240 widgets, no crash).

---

## 2026-07-14 — D2: one pure co-primary RAW join; + external-review cleanup batch

**Motivation (D2).** The truly-RAW arm of the co-primary permutation / correlation test was built by a block
copy-pasted across three Qt worker closures (Group-Stats `_run`, Ask `_ask_run_compare`,
`_ask_run_correlate`) and had DRIFTED despite comments claiming they were "identical": on an empty/degenerate
wavenumber window, compare + group-stats fell back to the UNcropped raw (so the raw arm covered a *different*
window than the preprocessed arm — not comparable), while correlate degraded to `res_raw=None`. This is the
one science path that was left untestable, and it selects which spectra become the headline RAW co-primary
result and the saved provenance.

**What (D2).** Extracted one pure, unit-tested `raman/analysis/coprimary.py::raw_coprimary_matrix(br,
cell_ids, wn_window, background) -> RawCoprimary | None` — the id→row join (None if any id is missing, never
mispair), optional background subtraction, and the searchsorted crop to the preprocessed window. All three
closures now call it.

**Methodological decision (affects a reported window).** The empty/degenerate-axis case is now CANONICAL
across all three panels: the cropped arm is `None` (the raw co-primary test is skipped) rather than silently
falling back to the uncropped raw — reporting the raw arm on the full axis while the preprocessed arm is
cropped to nothing would make "raw agrees with preprocessed on N wavenumbers" ill-defined (different windows).
The FULL (uncropped) arm is still retained for Group-Stats' sensitivity analysis (which crops its own
variants). **Normal-case numbers are unchanged** — the join, background subtraction, and searchsorted crop are
byte-identical to the old inline code, proven by unit tests plus a characterization on the real band-09
fixture (full arm == merged spectra; cropped arm == an independent searchsorted). Only the degenerate
empty-window case changes (uncropped-fallback → None in group-stats/compare; correlate was already effectively
None). The id-miss guard is mutation-proven (RED when removed).

**Cleanup batch (external review; done via parallel Opus subagents on disjoint files).** (a) Removed ~388 L
of dead stitch algorithms in `stitch_montage.py` (`refine_positions` / `_lsq` / `_constitch` + helpers — zero
callers); lowered the dual-use print ceiling 13→9 in the same commit; dropped the now-dead `constitch`
optional dependency (requirements + pyproject). (b) Fixed the D4 "stay LOUD" guard whose assertion failure
message referenced an undefined `{module}` and so raised `NameError` instead of the intended message.
(c) Moved `zarr`/`numcodecs` to an optional extra (zero app callers — only the Phase-1 `session_zarr` module +
its own test import them); added an advisory CI `mypy` step + a Python-3.12 floor CI job; corrected the stale
README test count and the `explore_window` docstrings that still described nested closures long since
flattened into methods.

**Verified.** coprimary unit tests (id-miss / empty-axis / crop-boundary / background-mismatch) + the
real-band-09 characterization; id-miss guard mutation-RED; the affected analysis / imaging / guard / zarr
suites green; full fast suite green.

---

## 2026-07-14 — One scope-aware export button drives the focal-band export (Stage 2 follow-up)

**Motivation.** Operator request: the focal-band listing had a per-band "Export" button on every row plus an
"Export all remaining bands" button, separate from the whole-population "Export WITec coordinates" button.
Collapse to ONE export button — select a focal band in the listing, and the single button (moved to sit
directly under the listing) finalizes the export of that band.

**What.** (1) Moved the "Export WITec coordinates" button + live preview from the left panel to the right
panel, under the focal-band list. (2) The button is **scope-aware**: a **selected focal band** → export that
band (via the existing `_export_one_band`, unchanged — same cells, sampling, gate-group name prefix, per-band
blanks, and band-specific filename); **no band plan** → all gated cells (whole-population, as before); a band
plan present but **no band selected** → the export is **blocked** ("select a focal band"). (3) Removed the
per-band "Export" buttons, the "Export all remaining bands" button, and the now-dead
`_export_band_from_button` / `_on_export_remaining` methods (+ their tests). (4) The preview follows the
scope — selecting a band re-renders it to "Scope: band #N (set-Z …)" with that band's cell/point/blank
counts, computed from the SAME planner so **preview == the written file**; the band export now also writes the
provenance-manifest sidecar.

**Methodological note — behavior-preserving for the DATA.** The band export writer `_export_one_band` is
untouched, so the point list written for a band is byte-for-byte what it was (same cells, sampling,
gate-group naming, per-band blanks, filename). Only the *trigger* (one selected-band-driven button instead of
per-row buttons) and the added preview + manifest are new. The whole-population path is unchanged. When a band
plan exists, the whole-population "all gated cells" export is intentionally not offered (per the operator's
choice — bands are the per-Z acquisition unit).

**Verified.** Unit tests for the three scopes: block-when-no-band, band-scope preview, and — the key
two-path check — **preview total == the written band file's line count** (the preview counts via
`plan_gated_targets(band_cells, sampler=cached)` while the export is `_export_one_band` (uncached); both call
the same deterministic `_sample_points_for_cell`, so they agree). A headless smoke test on the real session
confirmed: one export button, the per-band + export-all buttons gone, export blocked until a band is
selected, then selecting band #00 → preview "band #00 (set-Z +2.5 µm) … 98 cells → 98 exported … 441 total"
and export wrote `pts_band_00_z+2.5.csv` + a band-scoped manifest. This also caught a real **build-order bug**
(the export group is built in `_build_focal_z_banding`, which runs before `_out_csv_edit` exists — its
`textChanged` is now wired later in `open()`). A 3-lens adversarial review (11 findings + 1 uncertain, each
verified) surfaced one **real correctness defect** now fixed with a test: `_export_one_band` wrote the frozen
compute-time `band_cells` **without** an excluded-cell check, so a cell excluded *after* Compute Bands showed
as dropped in the preview (which filters excluded) but still landed in the CSV — the laser would visit an
excluded cell and preview ≠ file. It now skips `c['excluded']`, mirroring the planner's clip. Also fixed: the
export preview + button now refresh after Compute Bands (were stale-enabled); the Explore FL-gate export
forces the whole gated population (a named `_export_targets_bridge`, so it does NOT inherit the band-selection
block); a selected cell-less band now blocks with "band #N has no cells" instead of "all cells excluded"; the
band preview shows a plain "Cells in this band: N" (no misleading "0 outside hull"); and the orphaned
`_refresh_band_list_soon` + stale per-band-button comments were removed. Known deferred (low, noted): the band
manifest's per-group `groups` breakdown is empty (the `gates` config is still recorded), no overwrite cue on
re-exporting an already-exported band, and there is no UI to clear the band plan / deselect (whole-population
export is only reachable before bands are computed — per the operator's "selected band only" choice). Full
fast suite green; GUI goldens re-blessed.

---

## 2026-07-14 — Export-preview perf: route per-cell sampling through the memoized cache (Stage 2 follow-up)

**Motivation.** The Stage-2 live export preview recomputes the whole plan on every landmark-field, gate,
blank, and points-per-cell edit, and the planner re-sampled *every* in-hull cell's points from scratch
(rasterizing each cell outline). Timed on the real `Save_Session_21` (5277 in-hull cells × 5 pts/cell) that
was **~9.2 s per refresh** — a UI freeze on every edit (Stage-2 adversarial-review finding #4).

**What.** `plan_gated_targets` now takes a `sampler(cell, npts)` callable (default = the raw
`_sample_points_for_cell`), and the app's `_plan_targets` passes the existing memoized
`_cached_sample_points` (`sample_pts_cache`, keyed by `(npts, cell_id)`, cleared on any cell swap). The
sampled points live in the cell's own pixel frame and are **transform-independent** — only the pixel→stage
`apply_similarity` depends on the edited fit — so a landmark/gate/blank edit reuses cached geometry and only
re-runs the cheap transform. Also deleted the now-unreachable `_run_cellpose_setup` (the legacy single-image
Cellpose helper; its only caller was the removed `_on_run`).

**This is behavior-preserving — no data changes.** The cache returns points identical to a fresh sample
(`cached_points` calls the same deterministic `_sample_points_for_cell` on a miss), so the written point
list AND the preview counts are unchanged; only the recompute cost drops.

**Verified.** Measured on the real session: **~9200 ms → ~32 ms per `_preview_plan` (~290×)**, with identical
`n_cells_exported` (5277) and `n_total_spectra` (23468). The export write stays byte-for-byte the same (smoke
test: 23468 lines, manifest total 23468). A unit test pins that the planner calls the injected sampler
exactly once per in-hull cell. Full fast suite green. (Still deferred: a QTimer debounce is now unnecessary
at 32 ms/edit; the lost `_on_run` edge-width symmetry diagnostic was left out as YAGNI.)

---

## 2026-07-14 — Single "Export WITec coordinates" button + live preview; retire "Run pipeline" (D1 Stage 2)

**Motivation.** Stage 1 unified the export *planner* but left two export triggers (the Targeting-Setup
"Run pipeline" button and the Explore FL-gate "Export targets" button) plus an Explore preview label that
recomputed the gate counts **independently** of the planner — the exact "recreate the divergence one layer
up" trap the refactor plan warned about (that label never applied the landmark-hull clip, points/cell, or
blanks, so its "Will export: N" could disagree with the file). Stage 2 collapses export to a single
authoritative surface with a live preview rendered from the **same** `TargetPlan` the export writes, and
retires "Run pipeline" — whose only remaining unique job was the legacy single-image Cellpose path,
superseded by the "Segment cells" button on the stitched tiff.

**What was implemented.** (1) A single **"Export WITec coordinates"** button + a live **preview panel** in
Targeting Setup (replacing "Run pipeline"). The preview renders `TargetPlan.summary` — scope, gate, the
trust-region line `matched → dropped-outside-hull → exported`, points/cell, blanks placed, total spectra —
through a pure `format_plan_preview`, computed by a **side-effect-free probe** (`_preview_plan` runs the fit
+ planner with **no blanks built**, so previewing never mutates `_state`). (2) Removed "Run pipeline",
`_on_run`, and its single-image ROI/Cellpose export path. The landmark fit + `um_per_px` publish that
`_on_run` used to do already runs independently in `_refresh_fit_accuracy` (on any landmark change, for the
Explore Cell-Area axis); the hard **RMS abort** moved onto the export path. (3) Every export now writes a
**provenance sidecar** `{base}.manifest.json` — scope, gates (name/thresholds/rank/limit), fiducial set,
counts before/after the hull clip, pts/cell, tiles, blanks, total spectra, timestamp, and a dirty-aware git
commit. (4) **Confirm-on-surprise**: the Targeting export requires explicit confirmation when the hull clip
drops any cell. (5) The Explore FL-gate summary is now gate-level-**honest** (it no longer claims a post-hull
export count — that needs the clip only the planner applies) and it pushes a refresh to the Targeting preview
so it stays live as you gate.

**Key methodological decisions (provenance + which cells are measured).** The RMS hard-abort is now enforced
on **every** export (previously only "Run pipeline"): an export whose landmark-fit RMS exceeds
`landmark_max_rms_residual_um` refuses to write, because a bad calibration would place the laser off every
cell. Confirm-on-surprise makes the otherwise-silent loss of out-of-hull cells explicit before writing. Every
point list now ships a manifest recording exactly which cells were measured, the gate/thresholds, and the git
commit — for the paper's methods. The export **math is unchanged** (same planner as Stage 1); for a given
gate the measured cell set is identical, and the preview reads that same plan (preview == file by
construction).

**Verification.** The pure `format_plan_preview` / `build_export_manifest` / `export_block_reason` /
`export_needs_confirm` are unit-tested, including a regression pinning that the **no-blanks preview probe
still counts placed blanks in the total** — a real bug a headless smoke test caught (the preview total was 40
short of the written file on the real session). The export tests were rewritten around the single path, with
RMS-abort and manifest-sidecar tests and a "preview probe has no side effects" test. A **headless end-to-end
smoke test on the real 1.6 GB session** (Save_Session_21) booted the full app, loaded the session, and
confirmed: the "Export WITec coordinates" button present ("Run pipeline" gone), the preview rendering real
counts (5284 in scope → 7 outside hull → 5277 exported, ×5 pts/cell), **preview total == written file ==
23468**, and a manifest with the dirty-aware commit — this also caught a real `self._out_csv_edit` NameError
that would have crashed the panel (the unit-test stub bypasses `open()`, so only a real boot found it). Full
fast suite green. A 3-lens adversarial review of the diff (wiring / provenance / UX-edge-cases, each finding
independently verified) confirmed 11 findings; three substantive ones were fixed with tests: (a) the preview
total under-counted for the `combine=False` multi-file layout (each group file carries its own blank copy) —
the preview probe now feeds the planner the real blank *count* as dummy points so the plan's own
`n_total_spectra` is authoritative in every layout; (b) confirm-on-hull-drop was only on the Targeting button
— both export buttons (the Explore one reaches it through the bridge) now go through one guarded
`_export_with_confirm`, so neither can silently drop out-of-hull cells; (c) the preview went stale on
points/cell and blank edits — refreshed on both now. Deferred (non-correctness, noted): the preview
recomputes uncached on large sessions (a perf, not correctness, concern), a lost edge-width symmetry
diagnostic, and the now-orphaned unreachable `_run_cellpose_setup` helper. The GUI tree/image goldens were
re-blessed to the new "Export WITec coordinates" panel.

---

## 2026-07-14 — Unify the WITec coordinate export into one gated planner (D1); fix a latent mosaic-export naming bug

**Motivation.** An external review (finding D1, `docs/planning/EXTERNAL_REVIEW_2026-07-13.md`) flagged that
the app had several point-list export paths that did not agree on *which cells the laser visits*.
Characterized against the real band-09 WITec fixture before any change: the modern gate-panel path
(`_export_gated_targets`, the Explore "Export targets" button) clips candidate cells to the convex hull of
the calibration landmarks (the trust region), expands each cell to N sample points, focal-tiles the output,
and names points `c{id}_p{k}`. The legacy "Run pipeline" **mosaic** branch (`_on_run`) did **none** of the
hull clip / points-per-cell / focal tiling and named points `cell{id}`. Crucially, the `cell{id}` form (no
underscore) is **unparseable** by the canonical `parse_point_name` (proven empirically: it recognises
`c{id}_p{k}` and legacy `cell_{id}` *with* an underscore, but not `cell{id}`). So a Run-pipeline-mosaic
export silently broke two downstream steps — the coverage view (`scan_measured_cell_ids`) saw **zero**
measured cells, and "export remaining targets" (`remaining_point_list_rows`) re-exported
**already-measured** cells. Which export button the operator clicked therefore changed which cells were
measured *and* whether coverage/merge worked at all. (The bug escaped the existing fixture tests because
the real band-09 acquisition used the `c{id}_p{k}` naming, i.e. the gate-panel/banded path, not the mosaic
path.)

**Key methodological decision — this changes which cells enter the dataset.** The Run-pipeline-mosaic export
now routes through the *same* planner as the gate panel, so it measures the **identical** cell set the gate
panel would for the same inputs. Two concrete changes to the mosaic path: (1) it now **clips cells to the
landmark convex hull** (the calibration trust region) — cells lying outside the fiducial hull, which the old
mosaic path would have targeted by extrapolating the pixel→stage fit *past* the outer landmarks, are now
**dropped** (the "no coordinates beyond the outer points" rule already enforced on every other export path);
and (2) it now expands each cell to the **configured points-per-cell** (the same `points_per_cell` spinner the
gate panel uses) instead of the old single centroid, so within-cell sampling is consistent across export
buttons. A subtle third consequence when a per-gate **top-N cap** (`limit`) is set: because the hull clip now
runs *before* the cap (matching the gate panel), the "keep the N most extreme cells" ranking is now over the
**in-hull** target cells only, so a capped mosaic export can promote different (in-hull) cells than the old
path, which ranked over cells that included out-of-hull ones. (Focal tiling is wired through the planner identically for both paths, but the focal-tile control is
currently a hidden, fixed-`0` widget kept only for session back-compat, so **no tiling occurs** for either
path — this is not a behavior change.) Any point list produced by the old Run-pipeline-mosaic export may
therefore have contained out-of-hull (extrapolated, lower-trust) centroids under non-parseable names; such
acquisitions should be **re-exported** before reuse. The gate-panel and per-band export paths are unchanged
(they were already canonical), so no data acquired through them is affected.

**What was implemented.** A new pure, Qt-free module `raman/targeting/targeting_export.py` exposing
`plan_gated_targets(cells, hull, gates, transform, *, npts, tile_um, blanks, fac, combine, label_to_name)
-> TargetPlan`. It owns the one canonical pipeline order — drop manually-excluded cells → hull clip
(`cells_inside_hull`) → `resolve_gates` → `cap_gate_targets` (per-group top-N by the extremes-of-fluorescence
rule) → N points/cell (`_sample_points_for_cell`, centre first) → pixel→stage (`apply_similarity`) → focal
tiling (`assign_focal_tiles`) → blank interleave (`_interleave_cells_and_blanks`) — **reusing** the existing
pure helpers rather than reinventing them. The returned `TargetPlan` carries both the per-file target lists
**and** a summary whose counts are derived from that same `files` list, so a UI preview (the summary) and the
written file can never disagree — the structural root cause of the divergence. Both `_export_gated_targets`
and the `_on_run` mosaic branch now delegate through two thin Qt/`_state` glue methods (`_plan_targets`,
`_write_plan`) and standardize names on `c{id}_p{k}`, so downstream merge / coverage / export-remaining parse
them. Per Herb's decision, when target gates are set the default is **one combined labeled file** (each point
carries its gate-group prefix). This also removes the inline export closures from the 1,868-line
`AcquisitionMixin` (partial progress on finding D9).

**Verification.** (1) *Characterization-first, with a before/after control.* A characterization test drove
both real export methods headlessly on real-derived landmark/cell geometry and pinned the OLD disagreement
(distinct names, mosaic keeping out-of-hull cells, mosaic names failing the canonical parsers). After the
routing change, those exact assertions flipped **RED on all four divergence axes** — the control proving the
fix actually changed mosaic behavior — and were then replaced by an **equality/convergence** test asserting
that both entry points now emit the *identical* target set, canonical `c{id}_p{k}` names, the same hull clip,
and are recognised by `scan_measured_cell_ids` / `remaining_point_list_rows`. (2) The pure planner has unit +
property tests (a property test asserts **no exported target ever lies outside the landmark hull**) and a
**preview == file** invariant; its hull-clip and cap guards were **mutation-tested** — each proven to turn
its tests RED when disabled, then reverted. (3) Full fast suite green. (4) A dual-lens adversarial review of
the diff (dev-correctness / data-domain / parser-compat, each finding then independently verified) surfaced
two real, low-severity behavior-preservation gaps in the *gate-panel* path, both now fixed with regression
tests: the refactor had (a) moved the blank-target build (which mutates `_state`) *ahead* of the error
returns, so a failed export left `_state` diagnostics touched where the old code did not — restored by
probing the plan with no blanks first and building them only once a cell will be exported; and (b) the mosaic
abort logged "all cells excluded" even when the real cause was the hull clip — now distinguished. The
remaining findings were intended (the mosaic convergence above) or cosmetic (summary wording; the written CSV
is byte-identical, asserted by the equality test).

---

## 2026-07-14 — Unify the registration flip convention to numpy (H, W); fix a latent non-square mis-registration

**Motivation.** An external code review (finding D3, `docs/planning/EXTERNAL_REVIEW_2026-07-13.md`) flagged
that `registration.py` used two contradictory conventions for the `Similarity.source_size` field — the
image dimensions needed to mirror coordinates when the two instruments have opposite handedness
(`flip_axis`). `_apply_flip` (used by `fit_similarity` / `apply_similarity` / `apply_inverse_similarity`,
i.e. the entire live-app overlay path) reads `source_size` as `(H, W)` = `ndarray.shape`, mirroring the
x-coordinate about the image **width** `W = shape[1]`. But `warp_image_into_target_frame` read the *same*
tuple as `(W, H)` and mirrored about `source_size[0]`, and the legacy CLIs that call `warp`
(`register_landmarks.py`, `tools/overlay.py`) built their `Similarity` with `source_size=(W, H)` to match
`warp`. Registration is the spatial foundation of the whole overlay — every per-cell spectrum, coverage
class, and fluorescence readout depends on it — so a wrong mirror width silently mis-registers with no
error raised. The prior code (and a test, `test_registration.py`) documented the divergence but deferred
the fix, because "fixing warp in isolation would break the two CLIs."

**Key methodological decision — this is a trap-closing change, NOT a data correction.** Every Raman area
scan acquired to date is **square** (the 82×82 grid), so `H == W` and the two conventions produce
**numerically identical** results for all existing data. No previously computed registration, overlay,
coverage classification, or exported figure is affected, and nothing needs re-running. The bug is purely
**latent**: it would first manifest the moment a **non-square** area scan (or any warp of a flipped
non-square image) is used with a non-`None` `flip_axis`, at which point the fit and the warp would mirror
about different dimensions. Fixing it now — while it is provably inert — is the zero-risk moment; waiting
would mean discovering it as an unreproducible result on real data.

**What was implemented.** One canonical convention, `source_size = (H, W) = ndarray.shape`, everywhere
(this is what the live app already passed via `bf.shape` at all four of its fit sites). Concretely:
(1) `warp_image_into_target_frame` no longer re-derives the flip inline; it now routes its un-mirror
through the **same** `_apply_flip` helper the forward path uses, so the `(H, W)` convention has exactly
**one** definition and cannot re-diverge (the root cause was two copies drifting). (2) The legacy CLI
`register_landmarks.do_fit_and_save` now passes `source_size=(H, W)` instead of `(W, H)` — this also
corrects a pre-existing internal inconsistency there (its `fit` had already been reading the reversed
tuple through `_apply_flip`). (3) `tools/overlay.py` needs no change: it constructs no `source_size`, only
passing a loaded `Similarity` through to `warp`. (4) The `Similarity.source_size` docstring is corrected to
`(H, W)`.

**Verification.** Test-driven. Rewrote the warp test that had *locked the wrong `(W, H)` convention* to
assert the correct `(H, W)` one, and added a companion y-axis case — both on a deliberately **non-square**
(4×5) image so the convention is actually exercised (a square image cannot distinguish the two). Both
failed first (RED, mirroring about the wrong dimension), then passed after the fix. Mutation-proved the
tests genuinely guard the regression: reversing `source_size` inside `warp` reddens exactly those two
tests and nothing else; restoring greens all 15. Full fast suite green (**1116 passed, 11 skipped**);
registration is imported widely, so this exercises the downstream consumers. Coverage boundary noted
honestly: the two flip functions are unit-tested, but the legacy CLI `do_fit_and_save` (file-I/O
orchestrator) has no unit harness — its one-line convention edit was verified by reading, and it shares
the now-tested `(H, W)` behavior of the functions it calls.

## 2026-07-13 — Store the analysis spectra as float32 (store-float32 / compute-float64)

**Motivation.** The analysis engine's largest in-RAM arrays are the preprocessed spectra — the per-cell
mean matrix `art["spectra"]` (== `RamanDataset.X`) plus every per-point sub-spectrum in
`art["point_spectra"]` — and they were held eagerly as float64 for the app's lifetime. As the single-cell
dataset scales (more cells × more measured points per cell, toward the ML dataset), that doubles the memory
footprint of the data that matters most for interactivity. float32 halves it. The scientific question was
whether narrowing the *stored* precision to ~7 significant figures perturbs any downstream conclusion.

**What was implemented.** A single storage-dtype policy constant, `analysis_ingest._STORE_DTYPE = np.float32`,
applied at the three points where `build_art_from_merged` fixes the stored dtype: the per-cell mean matrix
(the `fit_transform` output), the per-point sub-spectra (the `transform` output), and the empty-dataset
branch. The preprocessing **math is unchanged and still runs in float64** — `preprocess.RamanPreprocessor`
computes despike → crop → arpls baseline → Savitzky-Golay → L2-normalize in float64 and only the final
*stored* array is narrowed. Every compute consumer already re-promotes to float64 at its own boundary
(`group_stats.permutation_test` / `paired_permutation_test` / `sensitivity` via `np.asarray(..., dtype=float)`;
`correlation.spearman_perm`; `results_snapshot`'s PCA/KMeans). The one consumer that did *not* re-promote —
the interactive PCA/UMAP/t-SNE in the Results clustering tab, fed by the `results_window` serving lambda — now
receives the spectra widened to float64 at that serving boundary, so PCA keeps double-precision compute. To
keep the **embedding cache** consistent, the *background* UMAP/t-SNE precompute (`_precompute_embeddings`) was
widened to float64 too: the cache fingerprint keys on dtype+bytes, so if the precompute fitted/cached on
float32 while the tab loaded float64 the keys would never match and every embedding open would cache-miss into
a blocking main-thread refit — the invariant is now "the embedding cache always operates on float64 spectra."
The Explore band-mean reduction (`_band_means`, feeding the scatter and the exported Results `band_a/band_b`
columns) uses a float64 accumulator over the float32 store. The `session_zarr` writer already preserves each
array's own dtype, so a saved session now carries float32 spectra faithfully with no format change; the live
`.zip` path stores the raw (un-preprocessed) `band_results` and rebuilds `art` on load, so it is unaffected.

**Methodological decisions — this touches the quantitative data, so the precision claim was proven, not
assumed.**
- **store-float32 / compute-float64.** Storage is narrowed; all statistics, effect sizes, correlations, and
  embeddings are computed in float64 (the widening back to float64 is lossless, and the transient widened copy
  is freed after each compute, so persistent RAM stays float32).
- **Scientific equivalence proven on REAL data, not synthetic.** `tools/prove_float32_storage.py` takes real
  Huh7 single-cell spectra (`data/processed/huh7_singlecell_5_26_26/per_cell_spectra.npz`), runs the actual
  `RamanPreprocessor` to produce a genuine float64 preprocessed matrix `M` (exactly what the app stored
  before this change), and compares the full analysis on `M` (float64 store) vs `M` narrowed to float32:
  - the permutation test's **significance decisions are identical** — `fwer_sig` and `fdr_sig` are equal —
    tested in BOTH a null-ish split (0 significant bands) and a real-difference split (10 FWER-significant / 14
    FDR-significant bands). On this data `p_raw` is even bit-for-bit identical, because away from ties the
    float32 rounding shifts every per-wavenumber statistic by the same ~1e-7 relative amount, preserving the
    permutation *ordering* and thus every count-based p-value. That bit-identity is a property of tie-free
    data, not a general guarantee (a flat/near-constant band or integer-valued raw counts can introduce ties
    that nudge `p_raw`); the always-true claim is that the **decisions** are unchanged;
  - the **KMeans partition of the PCA embedding is identical** (adjusted Rand index = 1.000000), and PCA
    explained-variance / coordinates agree to ~5e-8;
  - the continuous outputs (`delta`, Cohen's d, bootstrap CI) differ only at **float32 epsilon** — max relative
    drift ≈ 5e-6 to 9e-6, far inside the ~7 significant figures deemed sufficient.
  The only value that changes at all is the `fwer_threshold` scalar (a raw max-stat null quantile), by ≈7e-10;
  the *decision* it drives is identical.
- **Rank-based methods (Spearman correlate) get a separate, honest treatment.** The Ask-tab correlation ranks
  the spectra, and ranks are *discontinuous* — float32 rounding can flip a near-tie, so its `rho` moves more
  than the value-based epsilon (relative ≈1e-4, not ≈1e-6). This was flagged by the adversarial review (below),
  not by the suite or golden. On the real dispersed spectra only **1 of 668** bands acquired a float32 tie and
  **no significance decision changed**: `fwer_sig` (373 bands) and `fdr_sig` (528 bands) are identical and
  `p_raw` is bit-identical. So the honest claim for the correlation path is "decisions identical," not the
  stronger "epsilon everywhere" that holds only for the value-based statistics; the proof script and a CI guard
  cover this rank path explicitly.
- **The paired nuclear-vs-cytoplasm test — the numerically weakest regime — is covered and stable.** Its
  per-cell `delta = mean(nuclear) − mean(cytoplasm)` is a difference of near-equal means, so where a delta is
  ≈0 the *relative* float32 error is large (up to ~12%); but those near-zero deltas are non-significant, and
  `paired_cell_deltas` widens each sub-spectrum to float64 before the mean, so on realistic per-cell points the
  decisions (`fwer_sig`/`fdr_sig`) are identical (absolute delta error ≈1e-8). Covered by the proof script and
  a CI guard.
- **Near-threshold flips are possible in principle, not observed.** A band whose test statistic sits within the
  float32 perturbation of its (also-perturbed) decision threshold could in theory flip. The proof checks
  decision-equality on whatever bands the real data yields — no flip across the permutation, correlation, and
  paired regimes — rather than claiming impossibility; and such a band's significance is inherently borderline
  regardless of storage precision.

**Verification.**
- `tools/prove_float32_storage.py` — the real-data equivalence proof above; exits 0 iff every discrete output
  is identical and every continuous output is within a float32-epsilon tolerance (kept as reproducible
  evidence for the methods write-up).
- Fast, data-free CI guards covering all four compute regimes + the serving boundary: in
  `src/test_analysis_ingest.py`, `test_stored_spectra_and_point_spectra_are_float32` (the stored per-cell
  matrix, every per-point sub-spectrum, and the empty-dataset matrix are float32),
  `test_float32_storage_does_not_change_stats_decisions` (permutation test), `…_correlation_decisions` (the
  rank-based Spearman path), and `…_paired_decisions` (the nuclear-vs-cytoplasm paired path, built through the
  real `paired_cell_deltas`); and in `src/test_results_window.py`, `test_ctx_wiring` now asserts the Results
  serving lambda widens the float32 store to float64 (the one out-of-module promotion — the interactive PCA
  consumes it with no further astype).
- Two guards were **mutation-checked**: reverting `_STORE_DTYPE` to `np.float64` turns the dtype guard RED, and
  deleting the float64 widen from the serving lambda turns `test_ctx_wiring` RED — so both are bound to the
  change, not vacuously green.
- **A 3-lens adversarial review** (a background workflow: a missed-consumer sweep, a proof-soundness critique,
  and a persistence/round-trip check) was run in addition to the suite/golden, then **re-run after the fixes**.
  It earned its place: on the first pass it caught a real regression BOTH the suite and golden missed — the
  background embedding precompute fingerprinted on float32 while the Results serving path fingerprinted on
  float64, so the cache keys diverged and every UMAP/t-SNE open would have cache-missed into a blocking
  main-thread refit (fixed by widening the precompute to float64; the re-run's consumer-sweep and persistence
  lenses then came back clean). It also drove the correctness of the claims here: the rank-based correlation
  and paired regimes were added to the proof + guards, the serving promotion got its own guard, and the
  "`p_raw` bit-identical" wording was corrected to "decisions identical" (bit-identity holds only on tie-free
  data).
- The GUI golden's `save_session_fingerprint` pins the Results snapshot (band means to 6 dp, KMeans labels
  exactly, area/ids). It needed **no re-bless**: with float32 storage the KMeans labels stay bit-identical
  (the ~1e-8 PCA perturbation moves no cell across a cluster boundary) and the float64 band-mean accumulator
  keeps the band means within the golden's 6-dp tolerance. An intermediate version that used a *float32*
  accumulator for the band means DID trip the golden (a wide band drifted past 1e-6) — which is what surfaced
  the accumulator as worth widening; with the float64 accumulator the snapshot is bit-stable and the golden
  passes unchanged.
- Full fast suite + the GUI golden (boots the real app on Save_Session_21, exercising the Results/Ask/Group-
  Stats analysis paths that consume the now-float32 art).

## 2026-07-13 — Surface the standardized effect size in the saved Group-Stats / Ask provenance

**Motivation.** The three preceding entries added a per-wavenumber effect size (Cohen's d for the two-group
test, rank-biserial for the paired test) and an opt-in bootstrap CI to the `group_stats` compute layer, but
those values were only computed, not recorded: a *saved* Group-Stats or Ask result still stamped only the
signed `delta`, the p-values, and the significance masks. This step writes the effect size into the saved
provenance so a reader of a stored result (which feeds the paper methods) can see each significant band's
standardized magnitude, not just its detectability.

**What was implemented.** The save-payload builders in `group_stats_panel.py` and `ask_panel.py` — which
already assemble the provenance dict field-by-field — now also record `effect_size` (a per-wavenumber list)
and `effect_kind` (`"cohens_d"` or `"rank_biserial"`) alongside `delta` / `p_raw`. This covers all five
payloads that come from a permutation test: the Group-Stats preprocessed and raw (co-primary) blocks, and the
Ask tab's Compare (preprocessed + raw) and Nuclear-vs-Cytoplasm blocks. The Ask **Correlate** payload is a
Spearman-ρ result with no effect-size field and is deliberately left untouched. The effect size is written
through a small `provenance.jsonsafe_list` helper that maps any non-finite entry to `None`.

**Methodological decisions.**
- **Additive only — no existing recorded value changes.** Only new keys are added to the payload dicts; every
  pre-existing key's value is byte-unchanged (verified: the change is insertions-only, and no hash or
  signature is computed over the payload). The p-values, thresholds, and masks a saved result reports are
  identical to before.
- **Effect size persisted as JSON-safe.** An undefined Cohen's d (pooled SD = 0 at a constant band) is `NaN`,
  which is not valid JSON; `jsonsafe_list` records it as `None` so the persisted session stays spec-valid
  JSON rather than carrying a non-standard `NaN` token. On real preprocessed spectra this case does not
  arise (there is always within-group variance); the guard is for degenerate inputs. The paired rank-biserial
  is already finite by construction.
- **The bootstrap CI is NOT surfaced here.** Surfacing `ci_lo` / `ci_hi` would require the panels to pass
  `n_boot > 0`, which makes the bootstrap run — and the panels compute the statistics *synchronously on the
  GUI thread* (the run-button handler disables the button, shows a status line, and calls the test directly).
  Adding a 2000-resample bootstrap there would block the UI, so wiring the CI into the panels is deferred to a
  follow-up (D3e) that must first move the computation off the GUI thread or bound `n_boot`. The CI machinery
  itself already exists and is opt-in; only its panel wiring waits.
- **No re-ranking.** "Largest change" bands are still selected by raw `|delta|`; switching that to the
  standardized effect would change which bands are highlighted in both the display and the saved payload — a
  scientific call, routed to human sign-off rather than done automatically.

**Verification.** The panel edits are insertions-only (no existing line changed). `provenance.jsonsafe_list`
has a unit test (None → None, finite passthrough, NaN/inf → None, and the result serializes under
`json.dumps(..., allow_nan=False)`). The effect-size values themselves are the ones already unit-tested in
the compute layer (previous three entries). Full fast suite green.

---

## 2026-07-13 — Bootstrap 95% confidence interval on the group difference (delta), both tests

**Motivation.** Completes the effect-size work (previous two entries) with the interval the review explicitly
asked for: "a bootstrap 95% CI on delta from the same resampling." The point estimate `delta` and a p-value
say a band differs and by how much on average, but not how precisely that average is pinned down; a CI turns
each band's difference into an interval a reader can judge. Tracked as D3c.

**What was implemented.** Both `group_stats.permutation_test` and `paired_permutation_test` gained an
**opt-in** `n_boot` argument. When `n_boot > 0`, a percentile bootstrap CI on `delta` is attached to the
result as `ci_lo` / `ci_hi` (each shape `(n_wn,)`), with `n_boot` recorded; when `n_boot == 0` (the default)
nothing is computed and the fields stay `None`. The two-group CI is a **stratified** bootstrap — each group
is resampled with replacement independently, preserving n_a and n_b — recomputing `mean_B − mean_A` per
resample; the paired CI resamples the cells (rows) with replacement and recomputes the mean difference. The
CI bounds are the 2.5th and 97.5th percentiles of the resampled statistic per wavenumber.

**Methodological decisions (quantitative).**
- **The CI is on `delta`, not the standardized effect size.** This matches the review's wording, keeps a
  single consistent quantity across both tests, and avoids the boundary behaviour a bootstrap of a bounded
  statistic (rank-biserial) or a ratio (Cohen's d) can show. The standardized magnitudes remain available in
  `effect_size` from the earlier steps.
- **Opt-in (`n_boot = 0` default) — no silent cost or change to existing callers.** The panels call the
  tests without `n_boot`, so they are completely unaffected: byte-identical output and no added computation.
  Only a caller that explicitly asks for the CI pays for it. This also keeps the (separately-noted)
  GUI-thread-responsiveness question out of scope for this step — surfacing the CI in the panels is D3d.
- **Independent RNG — the permutation null is untouched.** The bootstrap draws from its own
  `numpy.random.default_rng(seed)` generator, a separate object from the one driving the permutation
  relabelling. Seeding it with the same `seed` makes the CI reproducible without consuming any draws from
  the permutation generator, so `delta`, `p_raw`, the FWER threshold and masks, the FDR mask, and the
  effect size are all bit-for-bit unchanged when the CI is enabled (verified — see below). Permutation and
  bootstrap are genuinely different resampling schemes (relabel-without-replacement vs resample-with-
  replacement), so they are computed independently rather than sharing draws.
- **Percentile method, B configurable.** A basic percentile interval (not BCa) is used, matching the
  bootstrap CIs already reported by the ML experiments; `n_boot` (suggested 2000) is the caller's knob.

**Verification.** New unit tests in `src/test_group_stats.py`: a well-separated band yields a CI that
excludes 0 while a null band's CI spans 0 (both tests); the point estimate lies within its CI and
`ci_lo <= ci_hi`; the CI is seeded-reproducible (same seed → identical bounds); and turning the CI on does
not change any permutation output (`delta` / `p_raw` / FWER / FDR / `effect_size` identical between
`n_boot=0` and `n_boot>0` at the same seed). Additionally the working functions were compared field-by-field
against the pre-change code with the bootstrap enabled — every pre-existing field was byte-identical for
both tests, confirming the independent-generator design. Full fast suite green.

---

## 2026-07-13 — Paired effect size: matched-pairs rank-biserial correlation for the nuclear-vs-cytoplasm test

**Motivation.** The companion to the two-group Cohen's d (previous entry) for the *paired* within-cell test
(`group_stats.paired_permutation_test`, the nuclear-vs-cytoplasm comparison). The same review point applies:
the paired output reported only a signed mean difference and a permutation p-value, so a significant band
could not be read for magnitude. Because the paired test is a distribution-free sign-flip permutation test,
the natural standardized magnitude is the nonparametric **matched-pairs rank-biserial correlation**, not a
Gaussian `d_z` — it matches the test's own assumptions and is bounded in [-1, +1]. (Tracked as D3b.)

**What was implemented.** Per wavenumber, over the n_cells paired differences at that band: drop exact-zero
differences (the Wilcoxon convention), average-rank the absolute differences (ties get the mean of their
ordinal ranks), and report `r = (W+ − W−) / (W+ + W−)`, where W+ and W− are the summed ranks of the
positive and negative differences. `r = +1` means every nonzero cell moved in the positive (e.g. nuclear >
cytoplasm) direction at that band, `−1` the negative direction, `~0` balanced. The value is carried on the
same `PermResult.effect_size` field added in the previous entry, with `effect_kind = "rank_biserial"`. Two
small pure-numpy helpers were added (`_avg_rank`, `_rank_biserial`) so `group_stats.py` stays scipy-free;
`_avg_rank` was verified to match `scipy.stats.rankdata(method="average")`.

**Methodological decisions (quantitative).**
- **Purely additive — no published number changes.** As with Cohen's d, the rank-biserial is computed only
  from the observed per-cell differences; it never enters the null-count accumulation, the max-statistic
  FWER threshold, or the permutation-FDR. The paired test's `delta`, `p_raw`, `fwer_threshold`, `fwer_sig`,
  and `fdr_sig` are therefore bit-for-bit identical to before (verified directly against the prior code).
- **Wilcoxon zero handling (drop), not Pratt.** Exact-zero per-cell differences carry no directional
  information and are excluded before ranking, matching the sign-flip test's treatment. A band whose
  differences are *all* exactly zero has both no directional evidence and a genuinely-zero effect, so it is
  reported as `0.0` — a real zero. (This differs deliberately from Cohen's d, which reports `NaN` when the
  pooled SD is zero, because there "zero dispersion" does not imply "zero effect".)
- **Bounded, sign-flip-consistent.** Rank-biserial ∈ [-1, +1] gives an interpretable magnitude on the same
  footing as the permutation p-value, and being rank-based it is robust to the heavy tails a few cells can
  introduce in a within-cell difference spectrum.

**Verification.** New unit tests in `src/test_group_stats.py`: `_avg_rank` matches the average-rank
convention (incl. ties); an all-positive band gives `r = +1`, an all-negative band `r = −1`, a symmetric
band `~0`, and an all-zero band exactly `0.0` (not NaN); the reported values match an independent
per-column reimplementation of the formula; and the paired `delta` / p-values / FWER threshold / FDR mask
are unchanged and deterministic across re-runs. The working `paired_permutation_test` was additionally
compared field-by-field against the pre-change version on identical input — all pre-existing fields were
byte-identical — and the two-group path was confirmed unaffected. Full fast suite green.

---

## 2026-07-13 — Standardized per-wavenumber effect size (Cohen's d) alongside the two-group permutation test

**Motivation.** The dual expert review (`docs/planning/REVIEW_FINDINGS.md`) noted that the Group-Stats / Ask-Compare
output reports only a signed per-wavenumber `delta` (in the ~1e-3-scale units of L2-normalized spectra) and a
permutation p-value. With a few hundred cells the permutation test flags very small compositional
differences as significant, so a reader cannot tell a *detectable* band from a *meaningful* one — significance
and magnitude are conflated. The recommended fix is a standardized effect size (and, later, a confidence
interval) so a significant band can be read for its size, and so "largest change" can eventually be ranked by
standardized magnitude rather than by raw `|delta|`. This entry covers the first, additive step of that work
(tracked as D3a in `docs/planning/ARCH_BACKLOG.md`; the paired-test effect size, the bootstrap CI, and surfacing the
values in the saved provenance / headline are separate follow-ups).

**What was implemented.** `group_stats.permutation_test` (the two-independent-groups test behind the Compare
tabs) now also computes, per wavenumber, **Cohen's d** = `delta / pooled within-group SD`, where
`delta = mean_B − mean_A` (unchanged) and the pooled SD uses the classic `(n_a−1),(n_b−1)` weighting,
`sqrt(((n_a−1)·var_A + (n_b−1)·var_B) / (n_a+n_b−2))` with unbiased (`ddof=1`) within-group variances. The
value is carried on the existing `PermResult` as two new fields, `effect_size` (shape `(n_wn,)`) and
`effect_kind` (`"cohens_d"`), both added with defaults so every other construction of `PermResult` — including
the paired test, which does not yet populate them — is unaffected.

**Methodological decisions (quantitative).**
- **Purely additive — no published number changes.** The effect size is derived only from the observed group
  means and variances; it is never used in the null-count accumulation, the max-statistic FWER threshold, or
  the permutation-FDR. So `delta`, `p_raw`, `fwer_threshold`, `fwer_sig`, and `fdr_sig` are bit-for-bit
  identical to before its addition (verified directly against the previous code — see Verification). It is a
  new *reporting* column, not a change to what is significant.
- **Undefined effect reported as NaN, never a fabricated 0.** Where the pooled within-group SD is exactly 0
  (a band with no within-group dispersion in either group), Cohen's d is mathematically undefined; it is
  reported as `NaN` rather than 0, so "no dispersion to standardize against" is never silently read as "no
  standardized effect." On real preprocessed spectra this case does not arise; it is a guard for degenerate /
  synthetic inputs.
- **Pooled (equal-variance) denominator.** The classic pooled-SD Cohen's d was chosen over Glass's Δ (which
  standardizes by only one group's SD) because neither Compare group is a designated control — the two gates
  are symmetric — so a symmetric pooled denominator is the honest default. (Hedges' small-sample correction
  and a bootstrap CI are deferred to the follow-up steps.)
- **Deterministic.** The effect size consumes no RNG draws, so the test remains reproducible given `seed`
  and the effect size itself is deterministic.

**Verification.** New unit tests in `src/test_group_stats.py`: (1) on a large planted input (group B shifted
by 3 SDs at one band) the reported effect size equals an independently-computed `delta / pooled SD` and is
≈3 at the shifted band, ≈0 at null bands; (2) an additivity test asserting `delta` is exactly
`mean_B − mean_A` and that the p-values / FWER threshold / FDR mask are unchanged and deterministic across
re-runs; (3) a degenerate band with zero pooled SD yields `NaN` while a band with real dispersion stays
finite; (4) the paired test's `effect_size` stays `None` (D3a scope). Additionally, the working
`permutation_test` output was compared field-by-field against the pre-change version on identical input:
`delta`, `p_raw`, `fwer_threshold`, `fwer_sig`, and `fdr_sig` were byte-identical, confirming the change is
non-perturbing. Full fast suite green.

---

## 2026-07-12 — Data-integrity hardening from a dual expert review: NaN handling in the permutation tests + stronger `validate()` invariants

**Motivation.** An independent two-perspective code review (a professional-developer lens and a big-data
data-scientist lens, run as a 13-agent workflow; findings in `docs/planning/REVIEW_FINDINGS.md`) flagged two
concrete silent-wrong-answer paths in the analysis. Both only change behaviour on *already-broken* input,
so they are correctness fixes, not methodology changes.

**What was implemented.**

1. **Finite-row filter in the permutation tests** (`group_stats.permutation_test` and
   `paired_permutation_test`). Both now drop any cell whose spectrum/delta vector contains a non-finite
   value *before* grouping, mirroring the filter their sibling functions already apply
   (`correlation.spearman_perm`, `results_snapshot.compute_snapshot`). **Why it mattered
   quantitatively:** a single `NaN` in the per-cell spectra made the observed group difference `NaN` at
   that wavenumber, where the null-count update `count_ge += d >= abs_obs` never increments (`NaN >= x`
   is `False`) — so that wavenumber received `p_raw ≈ 1/(n_perm+1)` and appeared **highly significant**
   (a manufactured false-positive band), while the same `NaN` also poisoned the max-stat FWER null
   (`d.max() → NaN`). After the fix the offending cell is excluded and a genuinely-null wavenumber stays
   null. This can change which significant wavenumbers are reported *only* for datasets that contained a
   non-finite spectrum value; a clean dataset is unaffected (the filter is a no-op).

2. **Stronger `RamanDataset.validate()` invariants** (the analysis-ingest / session-load choke-point).
   Added: (a) `X`'s wavenumber-column count must equal `len(wn)` — the var-axis alignment the choke-point
   advertises, which the previous row-only check never caught; (b) `ids` must be unique, integer-valued,
   and finite (they key the point/gate/FL joins, so a duplicate silently collapses two cells). The same
   spectra-columns-vs-wavenumbers guard was added to `pointlist_results.read_merged_npz`. `from_art`
   stays deliberately permissive (Phase-1 contract); only the two explicit `validate_or_raise`
   choke-points enforce.

3. **Housekeeping** (non-scientific): `write_merged_npz` now uses `np.savez_compressed` (the per-point
   spectra array is the dominant, fastest-growing session payload); the read path is unchanged.

**Methodological decisions.** The finite-row filter is a *drop*, matching the existing sibling functions,
so the co-primary RAW and preprocessed passes agree on which cells enter the test. Deferred to explicit
human sign-off (they would shift *every* reported number, not just broken-input cases, and need their own
notebook entry): FDR step-up monotonicity, Phipson–Smyth `(count+1)/(N+1)` consistency in `_finalize`,
the L2 near-zero-norm floor, and the small-n exact-p-resolution cap. Also deferred: the choice of a single
canonical per-cell spectrum (`preprocess(mean(points))` vs `mean(preprocess(points))`).

**Verification.** New unit tests: `test_a_nan_cell_is_dropped_not_turned_into_a_false_positive_band` and
`test_paired_test_drops_a_nan_cell` (`test_group_stats.py`); `test_validate_flags_wavenumber_column_mismatch`
and `test_validate_flags_duplicate_and_nonfinite_ids` (`test_raman_dataset.py`). The permutation-filter test
was **mutation-proven**: with the filter removed it reddens (the NaN wavenumber's `p_raw` drops below 0.05,
a false positive), and it passes with the filter restored.

## 2026-07-11 — Clearing landmarks now drops the stale fit calibration + error-circle (task_48230369)

**Motivation.** A dual review flagged that after the operator clears the landmark registration (e.g. the
"Clear all" button → `_clear_all_landmarks` → `_refresh_fit_accuracy`), two fit-derived state values were left
STALE: `_state["_fit_worst_px"]` (the worst registration error, which sizes the on-screen error circle) and
`_state["um_per_px"]` (the pixel→µm calibration). `_refresh_fit_accuracy` takes an early return when there are
<3 complete landmarks (or no BF image) that reset the *text* readout but did not clear those values. Downstream,
`_toggle_err_circle` gates on `_fit_worst_px` (not on landmark count), so the registration error circle stayed
drawable — at the DELETED fit's precision — while the text correctly said "need ≥3 landmarks"; and
`_laser_spot_radius_px` + the Explore Cell-Area axis kept reusing the stale `um_per_px`.

**What / methodological decision.** In that early return, `_refresh_fit_accuracy` now clears both fit-derived
values before returning: `_fit_worst_px` (a transient plain key) is `pop`ped, and `um_per_px` is **set to `None`**
— `um_per_px` is a *routed, typed field of the `AppState`* that cannot be popped/deleted (only assigned its empty
default). `um_per_px` is the calibration that converts pixels to microns for the Explore **Cell Area** axis and
the diffraction-limited laser-spot circle; clearing it when there is no valid landmark fit means those readouts
fall back to their no-calibration behaviour rather than silently scaling by a calibration from a registration that
no longer exists. Confirmed safe to clear here: all three `um_per_px` write sites in this window derive it from
the landmark/corner fit (there is no independent scan-calibration source to protect). `_fit_worst_px` sizes the
registration error circle; dropping it makes the existing "no fit yet" guard in `_toggle_err_circle` fire, so the
circle can no longer assert a deleted fit's precision. This is a state-/UX-integrity change — no scientific value
is re-computed here; it only prevents downstream code from READING a fit that has been cleared. (Re-adding ≥3
complete landmarks recomputes and republishes both values as before.)

*Verification note worth recording:* the first implementation `pop`ped both keys; the unit test (a plain-dict
`_state` stand-in) passed, but the **GUI golden — which boots the app on the real `AppState` — caught it**, because
popping the routed `um_per_px` raises `KeyError`. The unit test was then hardened to construct the real `AppState`,
so a future `pop`-vs-set regression is now caught without waiting on the 7.5-min golden.

**Verification.** New unit test (`test_refresh_fit_accuracy_clears_stale_fit_below_3_landmarks`) seeds distinct
sentinel values (`_fit_worst_px=5.0`, `um_per_px=0.25`) and asserts both are dropped after the <3-landmark early
return; both pops are mutation-proved (removing either reddens its assertion). The pre-existing
`test_toggle_err_circle_refuses_without_a_fit` proves the downstream error-circle guard fires once `_fit_worst_px`
is absent. Full unit suite + full GUI golden.

## 2026-07-11 — A hand-drawn nucleus now re-includes a cell excluded for "no nucleus" (data-integrity fix)

**Motivation.** A dual code review (senior-dev + data-scientist lenses) surfaced a silent data-loss bug that is
the REVERSE-ORDER twin of an earlier fix (commit `d88582f`, which closed the *annotate → then exclude* order).
The remaining, and more natural, operator order was still broken: (1) segment the brightfield; (2) click "Exclude
cells with no nucleus" to clean up the batch (this stamps every status-"none" cell `{excluded: True,
excl_reason: "no_nucleus"}`); (3) notice a real cell whose nucleus the segmenter missed and hand-draw it. The
hand-drawn nucleus correctly flipped the cell's `nucleus_cell_status` to "manual", **but the cell stayed
excluded** — and was therefore dropped from the WITec acquisition point list *and* from every analysis output via
the `analysis_ingest` excluded-ids choke-point. Nothing in the UI signalled this (the log only said "Added a
manual nucleus"). Because the "bulk-clean, then rescue stragglers by hand" order is the natural one, this
silently biased the dataset *against* exactly the ambiguous cells the operator deliberately rescued.

**What was implemented.** Two changes in `src/targeting_window.py`, both blessed by the PI as the intended
semantics before implementing (this changes acquisition scope, so it was flagged, not auto-fixed):
1. `_recompute_spatial_gates` — the `no_nucleus` exclusion is now **conditional**: it persists only while the
   cell's live `nucleus_cell_status` is still "none". Positive nucleus evidence (any status other than "none" —
   auto/relaxed/manual) *voids* it, and the cell falls through to the normal region/include re-derivation.
2. `_resync_after_nuc_edit` (the single choke-point every nucleus add/delete flows through) now calls
   `_recompute_spatial_gates()` after recomputing the status, and mirrors the manual exclude-toggle propagation
   (invalidate the sample-points cache, null both point-display caches, rerender coverage + counts, apply layer
   display) so the freed cell re-enters the point list and the coverage tally in one pass. Each re-included cell
   gets an audit row (`restored_no_nucleus`) in `exclusions_log.csv`.

**Methodological decisions (these DO affect the scientific dataset — read carefully).**
- **Semantics chosen: auto-re-include (option A).** Drawing a nucleus into a cell that was excluded *by the
  no-nucleus gate* now automatically clears that exclusion, so its Raman re-enters acquisition and all downstream
  statistics/plots/ML. This makes the "no_nucleus" exclusion behave as what it conceptually is — a *derived*
  consequence of nucleus status — so the two operator orders (annotate→exclude and exclude→annotate) now agree.
- **Scope is deliberately narrow.** Only exclusions with `excl_reason == "no_nucleus"` are voided, and only once
  the cell has positive nucleus evidence. A **manual click-exclude** (`excl_reason == "manual"`) is never
  touched. Re-inclusion is routed through `_recompute_spatial_gates`, not a blind `excluded = False`, so a cell
  that is *also* inside an exclude polygon or outside an include polygon correctly **stays excluded** for that
  independent, still-valid reason (`region` / `outside_include`).
- **No auto-*exclusion*.** Deleting a nucleus (status back to "none") does NOT auto-exclude the cell — the
  no-nucleus gate remains an explicit one-shot operator action (the "Exclude cells with no nucleus" button).
  The change only ever *re-includes*; it never silently removes a cell.
- **Retroactive caveat.** Sessions saved on the affected branch where a cell was excluded-for-no-nucleus and
  *then* hand-annotated may have wrongly dropped that cell from the point list / analysis. Such sessions should
  be re-opened and re-checked; re-running "Exclude cells with no nucleus" after this fix will no longer catch the
  now-nucleated cell.

**Verification.** Added a reverse-order behavioural test
(`test_exclude_no_nucleus_then_draw_re_includes_the_annotated_cell`) that runs the real exclusion, then the real
`_resync_after_nuc_edit` with the real `_recompute_spatial_gates` wired through the mock, and asserts the
annotated cell is re-included (reason cleared) while a genuinely nucleus-less sibling stays excluded, and that the
re-inclusion is audited. Both halves of the fix were mutation-proved to be load-bearing: reverting the
conditional stickiness OR removing the resync gate-recompute each reddens the new test. The pre-existing
forward-order test (`test_nucleus_edit_then_exclude_keeps_the_annotated_cell`) still passes, and the 21 related
nucleus/exclusion/gate tests are green. Full unit suite + the full GUI golden (which boots the real app) gate the
change. Because this is an intentional behaviour change (not a byte-identical refactor), correctness rests on the
mutation-proved reverse-order test + the unchanged forward-order test, not on an output-identity diff.

**Follow-up (same-day dual review).** A senior-dev + data-scientist review of the fix confirmed no data-integrity
hole (no path drops a cell that should be kept or keeps one that should be dropped) but surfaced three refinements,
all now applied: (1) the `restored_no_nucleus` **audit was moved into `_recompute_spatial_gates`** — the single
choke-point that actually frees a cell — so the provenance trail is complete no matter which caller triggers the
recompute (nucleus edit, re-segmentation, or a later gate change), closing a gap where re-segmentation could free a
cell with no audit row; (2) the nucleus **re-segmentation handler now calls `_recompute_spatial_gates()`**, so a
cell that gains a nucleus via re-seg re-enters acquisition immediately (and is audited) instead of lingering
excluded until an unrelated recompute; (3) `_resync_after_nuc_edit` now also calls `_show_mosaic_cells()` so a
re-included cell reappears in the mosaic overlay (previously a visual-only staleness). A new composition test pins
the data-integrity-critical guarantee that a re-annotated cell **still inside an exclude-region stays excluded**
(reason flips to `region`, not freed, not audited as restored) — mutation-proved by disabling the region branch.

## 2026-07-11 — The acquisition-time estimate updater became a method (B2.87)

**Motivation / what.** Continuing the `open()` decomposition, the acquisition-time estimate updater,
`_update_acq_estimate`, was lifted out of `open()` into a `TargetingWindow` method (its trivial cell-factory
leaf `_acq_cell` went first, B2.86). It reads the three acquisition spinners (integration time, accumulations,
points/cell), asks the app which cells/bands are in scope (`_acq_cells_and_bands`), and renders the estimated
whole-sample acquisition time — a per-band breakdown table when a band plan exists, a single whole-sample total
otherwise — plus a points/cell sensitivity table.

**Methodological note (does NOT change the estimate arithmetic).** Every number shown — time-per-spot, per-band
and whole-sample seconds, the sensitivity sweep — is computed by the separate, separately-tested
`acquisition_time` module (`time_per_spot_s`, `estimate`, `total_seconds`, `sensitivity`, `format_duration`);
this method only *orchestrates* (reads the spinners, calls those functions, fills the widgets). The conversion is
a pure name-rewrite: `_state → self._state` (one `.get("band_npts")`), the three spinner locals rewritten to
their existing `self._…_spin` attributes, and five display widgets (`lbl_acq_total`, the two tables, two labels)
promoted to instance attributes at their creation sites. No spinner value, argument order, band-vs-whole-sample
branch, or guard was altered.

**Verification.** The conversion emitted `[body-identity PROVED]` — AST-identical modulo the documented rewrites
— and 4 references were rewired, including the by-value registration `_state["_update_acq_estimate"] =
self._update_acq_estimate` that the toolbar/spinner callbacks retrieve by string key (the string-key `.get(...)`
retrievals are untouched and now return the bound method). Because the estimate is acquisition-planning display
(not a written WITec target, not a Raman statistic), I did not do a byte-identity worktree diff; instead I added
three mutation-proved unit tests that pin the science-adjacent ORCHESTRATION: the integration guard (`integ <= 0`
shows the prompt and runs no arithmetic — mutating it to `< 0` reddens), the whole-sample path calls
`total_seconds(total_cells, ppc, integ, accum)` in that exact argument order (swapping integ↔accum reddens), and
a present band plan routes through `estimate(bands, ppc, integ, accum, npts_by_band=…)` rather than the
whole-sample total (inverting the branch reddens). `open()` dropped 2,216 → 2,151 lines (−65); `_state[`/`art[`
subscripts held at 420; the `self_attrs_exist` guard confirms the five new promotions resolve; full non-golden
suite 876 passed; full GUI golden 31.

---

## 2026-07-11 — Removed the dead `_load_fl_from_path` fluorescence loader (B2.85)

**Motivation / what.** While decomposing `open()`, the depgraph surfaced `_load_fl_from_path` — a 14-line
synchronous "read an FL tiff from a path and apply it" closure whose docstring claimed it was "used by session
restore." Inspection showed the docstring is **stale**: a repo-wide grep found the name only at its own
definition (zero call sites), so it is orphaned dead code, not a live loader.

**Methodological note (does NOT touch the fluorescence data).** Deleting it changes no behaviour because nothing
invokes it. The two paths that actually load fluorescence both bypass it: the **interactive** load
(`_on_load_fl`) calls `_load_fl_async` (worker thread → `_read_fl_arrays` → `_apply_fl_loaded`), and the
**session-restore** path (`_restore_fl`) applies the already-decoded `bundle["fl"]` directly via
`_apply_fl_loaded` rather than re-reading from a path. `_load_fl_from_path` was superseded by those when the
session bundle format moved to session_io (E6) and interactive FL loading went async; its docstring simply never
got updated. So the fluorescence intensities that gate acquisition are produced entirely by the still-live
`_read_fl_arrays`/`_apply_fl_loaded` (both already methods, both unit-tested) — this deletion removes only an
unreachable duplicate.

**Verification.** Repo-wide grep confirms zero source references (only a stale `.pyc` byte-cache matched); the
`test_no_dangling_globals` guard passes (nothing referenced it); the full non-golden suite (873) and the GUI
golden (31, incl. the `save_session` scenario that exercises the real `_restore_fl` FL path) are unchanged, so
FL loading still works end-to-end without it. `open()` dropped 2,240 → 2,225 lines; `_state[`/`art[` subscripts
fell 422 → 420 (the two subscripts inside the dead function), and I ratcheted the `MAX_SUBSCRIPTS` ceiling down
to 420 to lock the gain.

---

## 2026-07-11 — The main-thread half of a brightfield load became a method (B2.80)

**Motivation / what.** Continuing the `open()` decomposition, the GUI-thread half of a brightfield load,
`_apply_bf_loaded(res)` (80 lines — the single largest closure of the `_load_session` cluster), was lifted out
of `open()` into a `TargetingWindow` method. It takes the dict produced by `_read_bf_arrays` (already a method,
B2.72) and pushes it into the viewer + resets all dependent UI/state: sets `bf_img`/`bf_path`/`bf_base_levels`,
draws the downsampled overview mapped onto the full-res coordinate box, resets the brightness/contrast sliders,
fits the view, and invalidates everything a new field-of-view makes stale (coverage overlay, per-cell status
fills, drawn gate polygons, the loaded FL overlay + per-cell FL readouts, corner landmarks).

**Methodological note (quantitative data).** This method sets the brightfield image and its percentile display
levels — the image every downstream step (segmentation, coverage, gating) sees. The conversion preserves all of
that byte-for-byte: it is a pure name-rewrite of `_state → self._state` plus fifteen already-existing widget /
plot-item / mutate-in-place-dict attributes promoted to `self.` (`_bf_item`, `_bc_vals`, `_coverage_item`,
`_cell_fill_items`, `_lod_detail_region`, `_fl_item`, the two B/C sliders, the plot, the two filename/corner
labels, etc.), with two of them (`lbl_bf_filename`, the `_CORNER_LABELS` alias) promoted to instance attributes
at their creation sites in this increment. No arithmetic, level, axis, or ordering was touched; the three
in-method imports (`QRectF`, `QPainterPath`, `os`) stay in the body.

**Verification.** The conversion emitted `[body-identity PROVED]` — the method body is AST-identical to the
deleted closure modulo the documented rewrites — and 3 call sites were rewired (the two BF loaders and the
session-restore `_restore_bf`). Verification calibration (**corrected 2026-07-11 after the B2.75–B2.83 dual
review**): my original claim here that the `save_session` GUI-golden "fingerprints `bf_img`/`bf_base_levels`"
was WRONG — the data-scientist reviewer verified that `_save_session_fingerprint` pins the re-*saved* `data`
dict, the display manifest carries `bc` but NOT `bf_base_levels`, and the restored BF image goes through a
volatile `<present>` path, so no golden value-pins the restored image or its levels. `_apply_bf_loaded` does run
during the golden's load (a wrong attribute binding would hard-fail `load_path` on every scenario, and the
render is unchanged — golden 31 green), but that is a *smoke/render* guard, not a value guard. To actually pin
the science-relevant effect, the review follow-up ADDED a dedicated mock-self unit test
(`test_apply_bf_loaded_sets_image_levels_and_invalidates_stale_state`) asserting `bf_base_levels == (res["lo"],
res["hi"])`, `setImage(ov, levels=(lo,hi), autoLevels=False)`, `setRect` only when `ds > 1`, and the new-FOV
invalidations — mutation-proved (swapping the levels to `(hi, lo)` reddens it). The *defensive resets* (gates,
corners, FL) are re-populated immediately by the restore, so they rest on the AST body-identity proof. `open()`
dropped 2,427 → 2,348 lines (the biggest single-increment cut of this cluster); `_state[`/`art[` subscripts held
at 422; full non-golden suite 860 passed at the time (870 after the review follow-up).

---

## 2026-07-11 — The "Compute bands" click handler became a method (B2.74)

**Motivation / what.** Continuing the `open()` decomposition, the "Compute bands" button handler,
`_on_compute_bands`, was lifted out of `open()` into a `TargetingWindow` method. It is orchestration only:
confirm the recompute (reverting the tolerance spinner if the user cancels), show a busy indicator, call the
science, set the status label, and refresh the band list/overlay and (if enabled) the sample-point preview.

**Methodological note (quantitative data).** The actual focal-band science — fitting the height surface and
evaluating it to bin cells into focal Z-bands — lives in `_compute_band_plan`, which this change does NOT
touch. The handler only *invokes* it. So the computed band plan (band count, per-band Z ranges, tolerance
binning) is unchanged by construction; the conversion is a pure `_state → self._state` plus three
already-promoted widget rewrites (`band_tol_spin`, `chk_preview_pts`, `lbl_fb_status`), proved AST-identical.

**Verification.** The conversion emitted `[body-identity PROVED]` (2 references rewired incl. the by-value
`clicked.connect(...)` hand-off). The band computation's OUTPUT is pinned byte-for-byte by the existing
`band_compute` GUI-golden (`band_compute_fingerprint.json` + the computed-panel render), which drives the real
"Compute bands" button; it was blessed before this change, so re-running it unblessed afterwards is the exact
before/after diff — no throwaway worktree needed. I additionally added two fast mock-self tests for the two
handler branches the golden's happy path does not exercise: the CANCEL path (reverts the spinner to the active
plan's tolerance and does NOT recompute) and a confirmed run surfacing the plan's status note; both were
mutation-proved. `open()` dropped 2,494 → 2,468 lines; `_state[`/`art[` subscripts held at 422; full non-golden
suite 853 passed; full GUI golden 31 passed (band_compute fingerprint unchanged).

---

## 2026-07-11 — The brightfield-read half of a BF load became a method + gained tests (B2.72)

**Motivation / what.** Continuing the `open()` decomposition, the Qt-free heavy half of a brightfield load,
`_read_bf_arrays(path)`, was lifted out of `open()` into a `TargetingWindow` method. It reads the BF file,
reduces it to a single-channel float32 image, builds the display overview, and computes the 2/98-percentile
display contrast — returning a plain dict, so it is safe to run on the BF-load worker thread.

**Methodological note (quantitative data).** The BF image `_read_bf_arrays` produces is the segmentation input,
so its numerics matter. Two decisions are preserved byte-for-byte by this conversion: (1) an RGB mosaic is
reduced to grayscale by the **channel mean accumulated directly in float32** (`img.mean(axis=-1,
dtype=np.float32)`), and a non-float32 single-channel image is cast to float32 — a deliberate memory choice
(on an ~800 Mpx RGB mosaic this halves a multi-GB transient) with no meaningful precision loss for an 8/16-bit
microscope image; (2) the display contrast is the **2nd and 98th percentiles of the downsampled overview** (not
the full image — faster and representative), with a degenerate flat-overview range (`hi <= lo`) widened by
`+1.0` to avoid a zero-width window. The conversion changes none of this: the only edits are adding `self`,
moving `numpy` and `skimage.io.imread` to in-method imports, and rewiring the three references (two calls plus
the by-value `read_bf_arrays=` hand-off to the async loader, now `self._read_bf_arrays`, symmetric with the
already-converted `self._read_fl_arrays`).

**Verification.** The conversion emitted `[body-identity PROVED]` (3 references rewired). Because this half is
deterministic (only the *downstream* Cellpose/aiSEGcell segmentation is not), I tested it directly rather than
relying on a render: two mock-self tests with `skimage.io.imread` patched pin the RGB→float32 channel-mean and
its dtype, the 2D→float32 cast, the exact 2/98 percentile contrast, and the degenerate-range `+1.0` widening.
Both were mutation-proved — switching the mean to float64 reddens the dtype test, and widening by `2.0` instead
of `1.0` reddens the degenerate-contrast test (the widen line recurs in the FL/overview readers, so the mutation
was line-targeted to this method). `open()` dropped 2,536 → 2,515 lines; `_state[`/`art[` subscripts held at
422; dangling-globals and self-attrs-exist guards pass. Full non-golden suite 849 passed; full GUI golden 31
passed.

---

## 2026-07-11 — The "export all remaining bands" batch handler became a method + gained tests (B2.69)

**Motivation / what.** Continuing the `open()` decomposition, the "Export all remaining bands" click handler
`_on_export_remaining` was lifted out into a `TargetingWindow` method. Each band it writes is a WITEc
acquisition target file (one CSV per focal band); this handler is the batch loop that writes every band that
has not yet been collected or exported.

**Methodological note (acquisition-file batch write).** The per-band writer it calls, `_export_one_band`, is
already guarded by the `export_bands` GUI-golden (which pins each written file's summary + order-sensitive
hash). What was unguarded is this handler's own selection logic — which bands the batch writes. The conversion
is a pure relocation: the todo filter (bands whose index is in neither `bands_collected` nor `bands_exported`),
the per-band export loop, and the analysis-fill invalidation are byte-for-byte unchanged; the only edit is
`_state → self._state` (the module-level `_reveal_folder` stays a module reference).

**Verification.** `convert_closure` reported `[body-identity PROVED]`; 1 call site rewired. Added two
behavioural tests: given a band plan with some bands already collected and some already exported, the handler
writes exactly the remaining ones (and invalidates the fill tint + refreshes the list/overlay); with no band
plan it writes nothing. Both were mutation-proved (dropping the collected/exported filter makes it write all
bands → the selection test reddens; breaking the band-plan guard reddens the no-plan test). `open()` dropped
2,587 → 2,571 lines; `_state[`/`art[` subscripts held at 422; dangling-globals and self-attrs-exist guards
pass. Full non-golden suite 843 passed; full GUI golden 31 passed.

---

## 2026-07-11 — The landmark-pixel click handler became a method + gained tests (B2.67)

**Motivation / what.** Continuing the `open()` decomposition, the landmark-placement click handler
`_click_landmark` was lifted out into a `TargetingWindow` method. Landmarks are the image↔stage registration
points: the operator clicks a recognizable feature in the brightfield, and that pixel is paired with the stage
coordinate the microscope reports for the same feature; the least-squares fit over the landmark pairs is what
converts every targeted cell's pixel position into the stage coordinates WITEc drives to.

**Methodological note (acquisition calibration).** The pixel this handler records feeds that coordinate
transform, so a wrong write would mis-register the whole acquisition. The conversion is a pure relocation: the
scene→view pixel mapping, the image-bounds guard, the double-click no-op, and the write of
`state["landmarks"][slot]["pixel"]` are byte-for-byte unchanged; the only edits are `_state → self._state` and
the already-promoted `plot` / `_lm_row_widgets` rewritten to their `self.` attributes.

**Verification.** `convert_closure` reported `[body-identity PROVED]`; 1 call site rewired. Since a landmark is
placed by a canvas click no golden performs, I added three behavioural tests: an in-bounds click records the
pixel at the next open slot and clears `active_landmark`; an out-of-bounds click records nothing; a
double-click is a no-op. The bounds guard and the double-click guard were mutation-proved (disabling either
reddens its test). `open()` dropped 2,632 → 2,605 lines; `_state[`/`art[` subscripts held at 422;
dangling-globals and self-attrs-exist guards pass. Full non-golden suite 838 passed; full GUI golden 31 passed.

---

## 2026-07-11 — FIXED: a hand-drawn nucleus now refreshes the no-nucleus status (dual-review MAJOR)

**Motivation.** The dual review's MAJOR finding (documented as a known issue below) was a real data-integrity
bug: a cell the automatic segmentation called "none" that the operator then hand-drew a nucleus into would
keep the status "none", so "Exclude cells with no nucleus" would still drop the just-annotated cell from
acquisition and all downstream analysis. Herb confirmed the intended semantics (a cell that now overlaps a
nucleus must no longer count as "none") and asked for the fix.

**What was implemented.** A new pure helper `nucleus_seg.status_from_mask(mask, labels, cell_ids, prev_status)`
recomputes the per-cell nucleus status from the *final boolean mask* (the probability map that seeded
`coverage_two_pass` is gone by edit time): a cell "has a nucleus" iff the mask overlaps its footprint. On no
overlap → "none" (excludable); on overlap → the cell's prior status if it already had a nucleus label
("auto"/"relaxed"/"manual"), else "manual" — so a cell that gains a nucleus via editing flips out of "none",
and a cell whose nucleus is erased flips back to "none". `_resync_after_nuc_edit` (which runs after every
nucleus draw/redraw/delete) now calls this against the edited mask and the cell footprints, keeping
`nucleus_cell_status` consistent with what the operator sees.

**Methodological decision (scientific behaviour).** This deliberately changes which cells the no-nucleus gate
excludes — that is the point, and it is not a body-identity refactor. The status vocabulary gains "manual" for
manually-annotated nuclei; the only consequential reader is the exclusion (which checks `== "none"`), and the
provenance breakdown ("auto"/"relaxed") is preserved for cells whose overlap did not change. Nothing about how
the nucleus mask itself is computed changed.

**Verification.** Pure-helper unit tests in `test_nucleus_seg.py` (overlap→not-"none"; no-overlap→"none";
none→"manual" on a new draw; has→"none" on erase; auto/relaxed preserved). Integration + end-to-end tests in
`test_targeting_window.py`: `_resync_after_nuc_edit` flips a painted cell out of "none", and after the resync a
two-cell scene excludes only the genuinely-empty cell while keeping the hand-annotated one. Mutation-proved:
disabling the recompute makes the annotated cell wrongly excluded again (both tests go red). Full non-golden
suite 835 passed; full GUI golden 31 passed. The old flagged task (task_365e4cfd) is now resolved.

---

## 2026-07-10 — The automatic blank-picking became methods + gained tests (B2.66)

**Motivation / what.** Continuing the blanks work, the two-closure auto-pick cluster was lifted out of `open()`
into `TargetingWindow` methods (leaf-first): `_blank_roi` (rasterizes the 4-corner selection polygon to a bool
ROI mask, falling back to the whole image) and `_auto_pick_blanks` (asks `targeting.pick_blank_pixels` for N
blank spots inside that ROI and replaces the blank target set).

**Methodological note (acquisition targets).** Auto-picked blanks are WITEc acquisition targets, same as
manually placed ones — they replace the current set (with all-new ids). The conversion changes none of that:
the pixel picker lives in the separately-tested `targeting` module and the id assignment in `blank_ids`; the
handler's own guards (a segmentation must exist, the Blanks count must be > 0) and the replace-with-fresh-ids
logic are byte-for-byte unchanged. The only edits are `_state → self._state`, the `blank_spin` widget rewritten
to its already-promoted `self.` attribute, and `numpy` moved to an in-method import for `_blank_roi` (the
skimage/targeting/blank_ids imports were already in-body).

**Verification.** Both conversions emitted `[body-identity PROVED]` (2 call sites rewired). Since auto-pick is a
button click no golden performs, I added three behavioural tests: with a stubbed picker, a valid run sets the
picked spots as targets and assigns a fresh id per blank; a run without a segmentation places nothing and does
not even call the picker; a Blanks count of 0 places nothing. Both guards were mutation-proved (breaking the
segmentation guard reddens the no-segmentation test; weakening the count guard reddens the zero-count test).
`open()` dropped 2,670 → 2,632 lines; `_state[`/`art[` subscripts held at 422; dangling-globals and
self-attrs-exist guards pass. Full non-golden suite 829 passed; full GUI golden 31 passed.

---

## 2026-07-10 — The manual blank-spot placement became a method + gained tests (B2.65)

**Motivation / what.** Continuing the decomposition, the two-closure blank-placement cluster was lifted out of
`open()` into `TargetingWindow` methods (leaf-first): `_update_blank_count_label` (the "blanks: N / target"
readout) and `_place_or_remove_blank` (the click handler that places or removes a blank background-reference
spot).

**Methodological note (acquisition targets).** Blanks are the background/reference measurement points the
operator places by clicking empty areas of the mosaic; they are exported alongside the cell point list as
WITEc acquisition targets, so which blanks exist and how many changes what the instrument collects. The
conversion changes none of that: the id bookkeeping lives in the separately-tested `blank_ids` module, and the
handler's decision logic — remove when clicking near an existing blank (a zoom-aware pixel tolerance), reject a
click that lands on a cell, cap the count at the "Blanks" spinbox value, otherwise place — is byte-for-byte
unchanged. The only edits are `_state → self._state`, the `plot` / `blank_spin` widgets rewritten to their
already-promoted `self.` attributes, the newly-promoted `lbl_blank_count` label, and the `blank_ids` module
kept as its in-method import.

**Verification.** Both conversions emitted `[body-identity PROVED]` (7 call sites rewired total). Since a blank
is placed by a canvas click that no golden performs, I added four behavioural tests of the handler's own logic:
an empty-spot click appends a blank (with an id) and refreshes the count; a click on a cell places nothing; a
click at the Blanks cap places nothing; and a click near an existing blank removes it and drops its id. All
were mutation-proved (breaking the cap guard reddens the cap test; breaking the on-cell reject reddens the
on-cell test). `open()` dropped 2,715 → 2,670 lines; `_state[`/`art[` subscripts held at 422; dangling-globals
and self-attrs-exist guards pass. Full non-golden suite 826 passed; full GUI golden 31 passed.

---

## 2026-07-10 — Behavioural guards for the post-edit resync orchestrators (dual-review MINOR fix)

**Motivation.** The dual review of the cell/nucleus-edit family noted that the two orchestrators run after every
manual edit — `_resync_after_cell_edit` and `_resync_after_nuc_edit` — were exercised under body-identity only:
every existing test stubbed them and asserted merely that they were called. Their own wiring, which is
science-adjacent, had no guard.

**Why it matters.** `_resync_after_cell_edit` rebuilds the label mask from the current cell outlines (which
pixels belong to which cell, and therefore what the FL readouts and coverage tally see) and re-runs the
spatial-gate recompute so the exclusion set stays consistent with the edited cell population; it also resets
`acquired_points_disp` to force a Raman-point relabel. `_resync_after_nuc_edit` repaints the nucleus overlay
and forces the same relabel. A future edit that dropped the label rebuild or the gate recompute would silently
desynchronise the analysis from the edited cells.

**What was implemented (test-only; production unchanged).** Four behavioural tests drive the real methods with
a mock `self` over a real `_state`, patching `fl_channels.outlines_to_labels` to a spy: the cell resync rebuilds
`labels` from the current outlines and BF shape, forces the relabel, and calls `_recompute_spatial_gates`; it
skips the label rebuild when there is no BF image but still re-gates; the nucleus resync repaints the overlay
(and skips it when there is no mask) and forces the relabel. All four were mutation-proved — dropping the gate
recompute reddens the cell tests, and skipping the overlay repaint reddens the nucleus test.

**Verification.** Full non-golden suite 822 passed; GUI golden unaffected (no application source changed). This
closes the MINOR guard gap the review raised; the separate MAJOR finding (a hand-drawn nucleus not refreshing
the no-nucleus status) remains flagged for a dedicated fix — see the known-issue entry below.

---

## 2026-07-10 — Known issue (flagged, not yet fixed): a hand-drawn nucleus does not refresh the no-nucleus status

**What the dual review found.** While reviewing the manual cell/nucleus-edit refactor, the data-scientist
persona surfaced a pre-existing data-integrity inconsistency (not caused by the refactor). The per-cell
"has a nucleus? / none" classification, `state["nucleus_cell_status"]`, is computed in only two places — the
automatic nucleus segmentation and session restore. The manual nucleus-edit path (draw/redraw a nucleus, which
paints into the nucleus mask) does **not** recompute it.

**Scientific consequence.** If the automatic segmentation classified a cell as having no nucleus, and the user
then hand-draws a nucleus into that cell to correct it, the cell's stored status remains "none". The
"exclude cells with no nucleus" action reads that stale status, so it would still exclude the cell the user
just annotated — dropping its Raman from acquisition and from all downstream analysis. The manual correction
is silently ignored by the exclusion, which is the opposite of the operator's intent.

**Status.** This is a scientific-behaviour question (the fix changes which cells are excluded), so it is
deliberately **not** being changed inside the mechanical refactor loop; it has been flagged for a dedicated
fix (recompute `nucleus_cell_status` from the edited mask on a nucleus edit, sharing the segmentation's
derivation, plus a regression test). Recording it here so the current behaviour is documented for the methods
section: **as of this commit, only automatically-segmented nuclei affect the no-nucleus exclusion; manually
drawn nuclei update the displayed mask but not the exclusion decision.**

---

## 2026-07-10 — The hand-drawn-nucleus commit became a method + gained tests (B2.63) — nucleus cluster COMPLETE

**Motivation / what.** The science parent of the nucleus-draw cluster, `_commit_nuc_draw`, was lifted out of
`open()` into a `TargetingWindow` method — completing the cluster. When the user hand-draws (or redraws) a
nucleus during segmentation cleanup, this rasterizes the drawn polygon and paints it into the nucleus mask
and the manual nucleus mask.

**Methodological note (data integrity).** The nucleus mask determines the nucleus↔cell status — which cells
are counted as having a nucleus — and that in turn drives the "exclude cells with no nucleus" gate (B2.53), so
which cells this paints into the mask changes which cells reach acquisition and analysis. The conversion
changes none of that: the polygon rasterization lives in the separately-tested `nucleus_edit.rasterize_polygon`,
and the paint-into-mask and redraw-removes-selected-component logic is byte-for-byte unchanged. The only edits
are `_state → self._state`, the already-promoted shared `_region_inprog` buffer rewritten to `self.`, and
`numpy` + `nucleus_edit` moved to in-method imports.

**Verification.** `convert_closure` reported `[body-identity PROVED]`; 1 call site rewired. Added three
behavioural tests (using the real `nucleus_edit` rasterizer): a valid ≥3-vertex draw paints exactly the
rasterized polygon into both the nucleus mask and the manual mask and resyncs; a <3-vertex draw is rejected by
its own guard (asserted via the guard's message, since a degenerate polygon is also caught by the empty-polygon
backstop) and paints nothing; and a "redraw" first removes the previously-selected component before painting
the new outline. All were mutation-proved (weakening the ≥3 guard reddens the reject test; skipping the
redraw-removal reddens the redraw test). `open()` dropped 2,779 → 2,735 lines; `_state[`/`art[` subscripts held
at 422; dangling-globals and self-attrs-exist guards pass. Full non-golden suite 818 passed; full GUI golden
31 passed. **The manual cell/nucleus-edit family (B2.58–B2.63) is now a complete, behaviourally-guarded cluster
— a dual review of it is due next.**

---

## 2026-07-10 — The nucleus-mask store + post-edit resync became methods (B2.62, leaves 3–4 of 5)

**Motivation / what.** Continuing the nucleus-draw cluster, the two now-unblocked leaves were lifted out of
`open()` into `TargetingWindow` methods: `_nuc_manual_store` (the lazily-created (H, W) bool hand-drawn nucleus
mask, sized to the nucleus/brightfield shape) and `_resync_after_nuc_edit` (the orchestrator run after a
nucleus edit: rebuild the nucleus overlay, relabel the Raman points against the edited mask, redraw the
selection). Only the 43-line committing parent `_commit_nuc_draw` now remains in this cluster.

**Methodological note.** `_nuc_manual_store` is lazy buffer allocation — it creates or reuses an all-False
boolean mask of the correct shape; it does not paint any nucleus (that is the parent's job). `_resync_after_nuc_edit`
is display/relabel orchestration. Neither recomputes a scientific quantity; the conversions are pure
relocations (`_state → self._state`, `numpy` moved to an in-method import for the store), and every downstream
call was already `self.`-qualified.

**Verification.** Both conversions emitted `[body-identity PROVED]` (5 call sites rewired total). `open()`
dropped 2,800 → 2,779 lines; `_state[`/`art[` subscripts held at 422; the dangling-globals and self-attrs-exist
guards pass. Full non-golden suite 815 passed; full GUI golden 31 passed. **Calibration:** these run on
nucleus-edit interactions, which no golden performs; body-identity is the guarantee. The one science-bearing
leaf left — `_commit_nuc_draw`, which paints the drawn polygon into the manual mask and recomputes the
nucleus↔cell status — will get a behavioural test when converted next.

---

## 2026-07-10 — The nucleus-mask helpers began decomposing (B2.61, 2 of 5 leaves)

**Motivation / what.** Starting the largest remaining cluster (the manual nucleus-draw commit, 5 closures):
the two independent leaves were lifted out of `open()` into `TargetingWindow` methods — `_nuc_mask_shape` (the
pure helper that returns the (H, W) shape to draw nucleus masks at: the existing nucleus mask, else the
brightfield) and `_draw_nuc_selection` (the display helper that outlines the currently-selected nucleus
component). The three dependent closures (`_nuc_manual_store`, `_resync_after_nuc_edit`, and the committing
`_commit_nuc_draw`) follow in later increments.

**Methodological note.** Neither leaf changes a scientific quantity: `_nuc_mask_shape` reads a shape from
state, and `_draw_nuc_selection` only paints a contour overlay. The conversions are pure relocations —
`_state → self._state`, the already-promoted `_nuc_sel_item` overlay rewritten to its `self.` attribute, and
`numpy` moved to an in-method import (the Qt/skimage imports were already in-body). No mask values are
recomputed here.

**Verification.** Both conversions emitted `[body-identity PROVED]` (8 call sites rewired total). `open()`
dropped 2,830 → 2,800 lines; `_state[`/`art[` subscripts held at 422; the dangling-globals and self-attrs-exist
guards pass. Full non-golden suite 815 passed; full GUI golden 31 passed. **Calibration:** these are display /
pure helpers driven by nucleus-edit interactions, which no golden performs; body-identity is the guarantee,
and the science-bearing leaf of this cluster — the one that writes the manual nucleus mask — will get a
behavioural test when it is converted.

---

## 2026-07-10 — The manual cell-draw commit became a method + gained tests (B2.60)

**Motivation / what.** Continuing the cell-editing family (top of the ranking): `_commit_cell_draw` — the
handler that finalises a hand-drawn cell outline — was lifted out of `open()` into a `TargetingWindow` method.
When the user manually draws (or redraws) a cell during segmentation cleanup, this is what turns the polygon
into a cell in `state["mosaic_cells"]`.

**Methodological note (data integrity).** A manually added cell becomes a real acquisition and analysis
target, and a redrawn cell replaces an existing outline — both change the cell set the Raman is collected on.
The conversion changes none of that: the polygon geometry (centroid, area, id assignment, the manual-tagged
cell dict) lives in the separately-tested `cell_edit` module, and the branch that either appends a new cell or
edits the selected one in place is byte-for-byte unchanged. The only edits are `_state → self._state`, the
already-promoted shared `_region_inprog` buffer rewritten to its `self.` attribute, and `cell_edit` moved to
an in-method import.

**Verification.** `convert_closure` reported `[body-identity PROVED]`; 1 call site rewired. Added three
behavioural tests of this method's own branching (using the real `cell_edit` geometry): a valid ≥3-vertex draw
appends exactly one new manual-tagged cell, selects it, clears the buffer, turns off draw mode and resyncs; a
<3-vertex draw creates no cell and does not resync; and a "redraw" purpose replaces the selected cell's outline
in place (marking it manual) without adding a second cell. All three were mutation-proved (weakening the ≥3
guard reddens the reject test; breaking the redraw-vs-new branch reddens the redraw test). `open()` dropped
2,862 → 2,830 lines; `_state[`/`art[` subscripts held at 422; dangling-globals and self-attrs-exist guards
pass. Full non-golden suite 815 passed; full GUI golden 31 passed.

---

## 2026-07-10 — The include-region commit became a method + gained tests (B2.59)

**Motivation / what.** `_commit_include_polygon` — the near-twin of the region-exclude commit — was lifted out
of `open()` into a `TargetingWindow` method. The dual review of the region cluster had flagged this as a real
duplicate (it differs only in target list, redraw call, log label, and message), so converting it keeps the
two commit paths symmetric and closes the loop the review opened.

**Methodological note (data integrity).** An INCLUDE region is a keep-gate: once any include polygon exists,
every cell that falls OUTSIDE all of them is excluded (reason `outside_include`) and drops from acquisition
and all downstream analysis. This method records the drawn include polygon in `state["include_polys"]` and
triggers `_recompute_spatial_gates`; the actual outside-include decision lives in that (now-tested) composition,
unchanged. The conversion is body-identity: `_state → self._state` and the shared `_region_inprog` in-progress
vertex buffer (already promoted for the region cluster) rewritten to its `self.` attribute; every collaborator
call was already `self.`-qualified.

**Verification.** `convert_closure` reported `[body-identity PROVED]`; 1 call site rewired. Mirroring the
region-commit tests, I added three behavioural tests of this method's own logic: a valid ≥3-vertex include
polygon is appended to `include_polys` and re-gates and logs `include_region_added`; a <3-vertex polygon is
rejected; and the double-click close vertex is dropped. All three were mutation-proved (weakening the ≥3 guard
reddens the reject test; disabling the de-dup reddens the close-vertex test). The include-gating itself
(`outside_include`) is already covered by the spatial-gate composition tests. `open()` dropped 2,885 → 2,862
lines; `_state[`/`art[` subscripts held at 422; dangling-globals and self-attrs-exist guards pass. Full
non-golden suite 812 passed; full GUI golden 31 passed.

---

## 2026-07-10 — The post-cell-edit resync + selection redraw became methods (B2.58)

**Motivation / what.** Continuing the decomposition (top of the ranking): the two-closure cell-edit resync
cluster was lifted out of `open()` into `TargetingWindow` methods, converted leaf-first — `_draw_cell_selection`
(the display helper that outlines the currently-selected cell) and `_resync_after_cell_edit` (the orchestrator
run after a manual segmentation edit: add / delete / redraw a cell).

**Methodological note.** `_resync_after_cell_edit` is data-integrity-adjacent: after a manual cell edit it
rebuilds `state["labels"]` from the current outlines (which pixels belong to which cell — this drives the FL
readouts and the coverage tally), invalidates the sample-points cache, and re-runs `_recompute_spatial_gates`
so the spatial gating stays consistent with the edited cell set. The conversion changes none of that: the
label rebuild (`fl_channels.outlines_to_labels`, a tested primitive), the gate recompute (tested directly as
of the previous entry), and the redraw/cache-invalidate calls are byte-for-byte unchanged; the only edits are
`_state → self._state`, the already-lifted `outlines_to_labels` in-method import, and the promoted
`_cell_sel_item` selection-outline plot item rewritten to its `self.` attribute.

**Verification.** Both conversions emitted `[body-identity PROVED]` (5 call sites rewired total). `open()`
dropped 2,919 → 2,885 lines; `_state[`/`art[` subscripts held at 422; the dangling-globals and self-attrs-exist
guards pass. Full non-golden suite 809 passed; full GUI golden 31 passed. **Calibration:** the resync fires on
a manual cell edit, which no golden scenario performs, so body-identity is the guarantee for the orchestration
itself; its two science-relevant steps are covered independently — the label rebuild by
`test_fl_channels`/`test_cell_geometry`, and the gate recompute by the composition tests added in the previous
increment.

---

## 2026-07-10 — Behavioural test for the spatial-gate composition (dual-review follow-up)

**Motivation.** The dual review of the region-gate cluster found no shipping bug, but the data-scientist
persona flagged a real coverage gap: `_recompute_spatial_gates` — the function that actually decides each
cell's exclusion when spatial gates change — had no direct test, and the region-commit test only stubs it (so
it proved the re-gate *fires*, not that it excludes the *right* cells). The inside/outside primitive
(`fl_channels.cells_in_polygon`) is unit-tested, but the *composition* on top of it was not. The review also
caught that a comment I had written claimed the composition was "separately tested," which was false.

**Why this matters scientifically.** An excluded cell is dropped from acquisition and from every downstream
analysis at the `analysis_ingest` choke-point. `_recompute_spatial_gates` is where the composition of gate
sources resolves into that exclusion set, with a specific precedence: a manual or no-nucleus exclude is
preserved; otherwise a cell is excluded if it falls inside any exclude polygon, or (when any include polygon
exists) if it falls outside all of them; and clearing a gate must idempotently re-include a cell that is no
longer gated out. A silent change to that precedence or to the outside-include sign would change which cells'
Raman data enters the analysis, with no visible error.

**What was implemented.** Two behavioural tests of the composition (no production change; the method is
untouched). By controlling containment through the tested primitive, they pin: region-over-include
precedence, the outside-include rule, that manual and no-nucleus excludes persist, that a stale spatial
`excl_reason` is recomputed rather than kept, and that clearing all gates re-includes a spatially-excluded
cell while a manual exclude survives. The false "separately tested" comment was corrected to point at these
tests.

**Verification.** Both tests pass; mutation-proved against `_recompute_spatial_gates` itself — dropping the
manual/no-nucleus precedence skip reddens both tests, and flipping the outside-include sign reddens the
composition test. Full non-golden suite 809 passed. GUI golden unaffected (no application source changed).
This closes the region-gate path's end-to-end guard: the geometry primitive, the composition, the commit
wiring, and the audit-log writer are now each tested.

---

## 2026-07-10 — The region-gate commit became a method + gained tests (B2.57) — region cluster COMPLETE

**Motivation / what.** Final leaf of the region-gate drawing cluster: `_commit_region_polygon` was lifted
out of `open()` into a `TargetingWindow` method. This is the science parent — when the user finishes drawing
an exclude region, it finalises the polygon, appends it to `state["region_polys"]`, and calls
`_recompute_spatial_gates()`, which re-decides which cells are excluded from acquisition and from all
downstream analysis.

**Methodological note (data integrity).** Region polygons are a spatial gate: any cell inside an exclude
region is dropped, exactly like a manually-excluded cell. This method decides that a drawn polygon becomes a
gate. The conversion changes nothing about the gating — the actual inside/outside math lives in
`_recompute_spatial_gates` (unchanged, separately tested); this method only validates the polygon (needs ≥ 3
vertices), records it, and triggers the recompute + the audit-log entry. Body-identity: the only edits are
`_state → self._state` and the already-promoted `_region_inprog` buffer rewritten to its `self.` attribute.

**Verification.** `convert_closure` reported `[body-identity PROVED]`; 1 call site rewired. Since no golden
drives a polygon draw, I added three behavioural tests of this method's own logic: a valid ≥3-vertex polygon
is appended to `region_polys` and re-gates (spy confirms `_recompute_spatial_gates` is called) and is logged;
a <3-vertex polygon is rejected (not recorded, no re-gate, no log); and the double-click close vertex (the
extra point pyqtgraph appends on the single-click preceding the double-click) is dropped so a double-click
only closes. All three were mutation-proved — weakening the ≥3 guard reddens the reject test, and disabling
the de-dup reddens the close-vertex test. A side-finding: the mutation anchors matched twice, revealing a
parallel `_commit_include_polygon` (include-region) with the same shape — a future cluster, logged. `open()`
dropped 2,945 → 2,919 lines; `_state[`/`art[` subscripts held at 422; dangling-globals and self-attrs-exist
guards pass. Full non-golden suite 807 passed; full GUI golden 31 passed. **The region-gate cluster
(`_redraw_region_inprog` B2.55, `_append_region_log` B2.56, `_commit_region_polygon` B2.57) is complete.**

---

## 2026-07-10 — The region-gate audit-log writer became a method + gained a test (B2.56, leaf 2 of 3)

**Motivation / what.** Second leaf of the region-gate drawing cluster: `_append_region_log` was lifted out of
`open()` into a `TargetingWindow` method. It appends a timestamped row to the append-only
`exclusions_log.csv` audit trail whenever an include/exclude region is added or the regions are cleared, so
every spatial gate applied during targeting is recorded for the methods section.

**Methodological note (provenance/traceability).** This is scientific-provenance data: the audit trail is
what lets a reader reconstruct exactly which cells were gated out and why. The conversion changes nothing
about what is logged — the note format (`"{action} (N pts, bbox xmin,ymin-xmax,ymax)"`), the column layout,
and the shared timestamp/user helpers are byte-for-byte unchanged; the only edit is adding `self`, and the
module-level helpers (`_exclusions_log_path`, `_exclusion_log_now`, `_exclusion_log_user`) stay as
module-global references.

**Verification.** `convert_closure` reported `[body-identity PROVED]`; 4 call sites rewired to
`self._append_region_log`. Because no GUI-golden drives a region draw (the `exclude_cell` golden covers a
manual-click audit row, not a region one), the audit writer previously had no behavioural test, so I added
two: driving the real method with a mock `self` over a real temp log (and the timestamp/user/path helpers
patched for determinism), one asserts a vertex list produces the exact bbox-note row in the right columns,
the other asserts a no-vertex event logs the bare action with no bbox. Both were mutation-proved (disabling
the bbox branch reddens the bbox test; shifting the note into the wrong CSV column reddens both). `open()`
dropped 2,966 → 2,945 lines; `_state[`/`art[` subscripts held at 422; dangling-globals clean. Full non-golden
suite 804 passed; full GUI golden 31 passed. **Remaining in the cluster:** `_commit_region_polygon` (leaf 3),
which actually adds the region and re-gates cells — the science-affecting parent — is next.

---

## 2026-07-10 — The in-progress region-polygon redraw became a method (B2.55, leaf 1 of 3)

**Motivation / what.** Starting the region-gate drawing cluster (the top of the decomposition ranking):
`_redraw_region_inprog` — the display helper that repaints the dots and connecting line of the polygon the
user is currently drawing on the mosaic — was lifted out of `open()` into a `TargetingWindow` method. This is
the first (display-only) leaf of a three-closure cluster; the audit-log writer `_append_region_log` and the
committing `_commit_region_polygon` (which actually adds an exclude region and re-gates cells) are the
science-affecting leaves and follow in later increments, the parent likely needing its own region golden.

**Methodological note.** This leaf touches no scientific quantity — it only calls `setData` on two pyqtgraph
overlay items with the current in-progress vertices scaled by the overview factor. The three shared drawing
objects it reads (`_region_inprog`, the vertex buffer; `_region_draw_dots`; `_region_draw_line`) were promoted
to instance attributes at their creation sites, keeping the locals so the other closures that still reference
the shared vertex buffer continue to work against the same mutate-in-place dict.

**Verification.** `convert_closure` reported `[body-identity PROVED]`; 16 call sites (this helper is invoked
from every polygon interaction handler) were rewired to `self._redraw_region_inprog`. `open()` dropped
2,972 → 2,966; `_state[`/`art[` subscripts held at 422; the dangling-globals and self-attrs-exist guards pass
(confirming the 3 promotions are real instance attributes). Full non-golden suite 802 passed; full GUI golden
31 passed. **Calibration:** the redraw is driven by user interaction, not by the golden load; body-identity is
its guarantee, and the golden confirms the 16 call-site rewires across the interaction handlers broke no
render.

---

## 2026-07-10 — Behavioural guard for the fluorescence-load pipeline (dual-review follow-up)

**Motivation.** The dual review of the B2.50–B2.54 cluster (both a senior-dev and a data-scientist persona;
findings in the session log) found no shipping bug, but the data-scientist persona flagged one genuine gap:
`_read_fl_arrays` — the step that turns a raw fluorescence tiff into the single-channel intensity image the
per-cell FL readouts are sampled from — ran under body-identity only. Its component functions
(`collapse_single_stain`, `rotate_stack`, `validate_fl_dims`) are unit-tested, but the *wiring* that composes
them was pinned by nothing, and that intensity is exactly what the FL gate thresholds on to decide which
cells get acquired. A future edit that collapsed a multi-plane stain by mean instead of max, or dropped the
rotation, would silently change the acquisition-driving intensity with no test going red.

**What was implemented.** Three headless behavioural tests for `_read_fl_arrays` (it uses no widget state, so
it is called unbound with a patched `fl_channels.load_fl_stack` and otherwise-real primitives): (1) a
two-plane stain with distinct hot pixels must collapse by per-pixel **max** — the bulk becomes max(10,20)=20,
not the mean 15 — and the per-plane peaks must be captured **before** the collapse; (2) `rot=1` must actually
rotate the collapsed image; (3) a single-plane input reports no per-plane peaks. No production code changed —
this is a test-only guard.

**Methodological note.** This does not alter how FL intensity is computed; it locks in the existing
computation so a regression is caught. The max-projection (not mean) is the scientifically load-bearing
choice: for a single stain arriving as an RGB/multi-plane tiff, max selects the signal plane's value at each
pixel with no averaging-in of the dark planes, which would otherwise depress and distort the per-cell
intensity the gate depends on.

**Verification.** All three tests pass; mutation-proved by editing `_read_fl_arrays` in place (via a file
backup, not `git checkout`): collapsing by mean reddens the max-projection test, and skipping the rotation
reddens the rotation test; restoring makes them green. Full non-golden suite 802 passed. The GUI golden is
unaffected (no application source changed — the app is byte-identical to the B2.54 commit, already 31 green
this session).

---

## 2026-07-10 — The "export remaining targets" writer became a method (B2.54), with the file-level before/after

**Motivation / what.** `_export_remaining` — the handler that writes the resume-collection point list, the
WITec acquisition target file of cells that still need a Raman spectrum — was lifted out of `open()` into a
`TargetingWindow` method. It was the top of the decomposition ranking and had been held until its written
output was guarded (previous entry). This completes the acquisition-writer pair: the classifier
(`_apply_scan_from_path`, B2.52) and now the exporter.

**Methodological note (acquisition-file writer).** The bytes this function writes become the next collection
run's point list, so a change to which rows it emits would change what gets acquired. The conversion is a
pure relocation: the measured/point-list reads, the `remaining_point_list_rows` filter, and the row write are
byte-for-byte unchanged; the only edits are `_state → self._state`, the already-promoted `central` dialog
parent rewritten to `self._central`, and `QFileDialog` moved to an in-method import.

**Verification — the file-level before/after.** `convert_closure` reported `[body-identity PROVED]`.
Independently, the `export_remaining` GUI-golden — whose fingerprint (including the **SHA-256 of the written
point list**) was blessed one commit earlier on the *pre-change* closure — was re-run unblessed against the
converted method: it drives the real "Export remaining targets…" button and re-writes the file, and the
SHA-256, row count (26) and remaining cell ids still match. Because that golden pins the exact bytes the
pre-change code wrote, its passing after the change is the byte-identical before/after diff on the acquisition
file itself. `open()` dropped 3,003 → 2,972 lines (now below 3,000); `_state[`/`art[` subscripts held at 422;
dangling-globals clean; the sole call site is now `self._export_remaining`. Full non-golden suite 799 passed;
full GUI golden 31 passed.

---

## 2026-07-10 — A regression golden now guards the "export remaining targets" acquisition-file writer

**Motivation.** `_export_remaining` writes the resume-collection point list — the WITec acquisition target
file listing the cells that still need a Raman spectrum, used to continue collection partway through a run.
It is a genuine acquisition-output writer, and no automated test covered it (the existing export goldens pin
gated-target and per-band exports, a different path). It is also the function whose row filter had a real
historical bug: an inline `cell_{id}` regex that matched none of the `c{id}_p{k}` names this app exports, so
it dropped nothing and re-exported already-measured points; the fix routed it through the canonical
`remaining_point_list_rows`. Before refactoring `_export_remaining` (the top of the decomposition ranking), it
needs a golden that pins the file it writes — this entry adds that golden.

**What was implemented.** A new `export_remaining` scenario in the headless GUI-capture harness. It loads
Save_Session_21, sets a partial-acquisition state, patches the save dialog to an output path, and clicks the
real "Export remaining targets…" button — so the genuine `_export_remaining` → `remaining_point_list_rows`
write runs. It pins the written file's SHA-256, its row count, and the remaining cell ids.

**Methodological decision — real data, honest partial state.** The band-09 fixture point list holds 10 cells
across 37 acquisition points. The scenario marks 3 of those cells as already measured, so the 7 not-yet-
measured cells' 26 points must be written. Nothing is synthesized: every written row is the fixture's own
real `c{id}_p{k}, stage_x_µm, stage_y_µm`. Choosing which 3 cells are "measured" is a simulated
partial-acquisition state (the exact use case for this button), not a fabricated measurement — the
coordinates written are real. The blessed result: 26 rows, remaining cells
{760,763,780,783,785,787,798}, no measured cell leaking into the output.

**Verification.** Blessed the golden, then mutation-tested it against the very regression it exists to
prevent: reverting the production filter to "drop nothing" (the old behaviour) makes both the SHA-256
fingerprint test and a guard-the-guard test (which asserts no already-measured cell appears in the output)
fail; restoring the filter makes them pass. So the golden catches a re-exported-measured-point regression at
the level of the bytes actually written. This is a guard-only change — no production code was modified — so it
establishes the pre-refactor "before" fingerprint that the upcoming `_export_remaining` method conversion
will be checked against. **Calibration:** the export button is normally enabled only when the coverage tally
finds remaining cells; the scenario sets that state directly and force-enables the button, so what is proven
is the writer and its row filter, not the enable gate (which `_refresh_cov_counts` owns and other tests
cover).

---

## 2026-07-10 — The "exclude cells with no nucleus" handler became a method + gained a test (B2.53)

**Motivation / what.** Continuing the `open()` decomposition, the button handler `_on_exclude_no_nucleus`
was lifted into a `TargetingWindow` method. It marks every cell the nucleus segmentation found no nucleus in
as excluded (`excluded=True`, `excl_reason="no_nucleus"`).

**Methodological note (data-integrity relevance).** Exclusion is not cosmetic: an excluded cell drops out of
**all** downstream analysis at the `analysis_ingest` choke-point, so it removes that cell's Raman from the
group statistics and the ML dataset. This handler decides that removal for the no-nucleus cohort. The
conversion itself changes nothing about that decision — the status scan (`nucleus_cell_status == "none"`),
the per-cell flag write, and crucially the `and not _c.get("excluded")` guard (which prevents an
already-excluded cell's reason from being overwritten) are byte-for-byte unchanged; the only edits are
`_state → self._state` and the already-promoted `_nuc_status` label rewritten to its `self.` attribute.

**Verification.** `convert_closure` reported `[body-identity PROVED]`. Beyond that, the handler previously had
**no behavioural test** (only the fill-colour display maths was unit-tested), so I added two headless tests
that drive the real method with a mock `self` over a real `_state`: one pins that a no-nucleus cell is
excluded with reason `no_nucleus`, a cell with a nucleus is left untouched, and an already-excluded cell's
reason is NOT clobbered; the other pins the all-cells-have-a-nucleus no-op. Both were mutation-proved —
changing the `"none"` status match, and dropping the `not excluded` clobber-guard, each turn a test red;
restoring makes them green. `open()` dropped 3,028 → 3,003 lines; `_state[`/`art[` subscripts held at 422;
dangling-globals clean; the sole call site is now `self._on_exclude_no_nucleus`. Full non-golden suite 799
passed; full GUI golden 29 passed. **Calibration:** the exclusion *action* is a button click not driven by
any golden scenario — the body-identity proof plus the new unit tests are what guarantee its behaviour; the
golden confirms the decomposition broke nothing else.

---

## 2026-07-10 — The Raman-coverage classifier became a method (B2.52), with a real before/after proof

**Motivation / what.** `_apply_scan_from_path` — the function that reads a WITec spectra export, works out
which targeted cells now have a Raman spectrum (measured / remaining / not-targeted), and drives the coverage
fills and tally — was the top of the decomposition ranking but had been deferred because it derives
acquisition data and so needs a real output-identity proof, which was impossible until the coverage path had
a golden. With that golden in place (previous entry), it was lifted out of `open()` into a `TargetingWindow`
method.

**Methodological note (this is acquisition-affecting code).** The measured-cell set this function computes is
what the "Export remaining targets" button later turns into the next acquisition point list — a silent change
here would change which cells get collected. The conversion is a pure relocation: the header parse
(`scan_measured_cell_ids`), the point-list read, the `np.unique(labels)` present-set, the 20%-overlap
mismatch guard, and the measured/target/coverage arithmetic are byte-for-byte unchanged. The only edits are
mechanical: `_state` → `self._state`; the two already-promoted plot items `_cells_item`/`_blanks_item` (the
scatter overlays hidden while the fills show) rewritten to their `self.` attributes; and `numpy` moved from a
captured name to an in-method import (its `os`/`pointlist_results` imports were already in-body).

**Verification — genuine before/after, not just body-identity.** The conversion tool emitted
`[body-identity PROVED]` (AST-identical modulo the documented rewrites). Independently, the `coverage`
GUI-golden — whose fingerprint was blessed one commit earlier on the *pre-change* code — was re-run
unblessed against the converted method: it drives the real "Load Raman scan file…" button with the band-09
fixture and re-derives the classification, and it still matches (`Measured: 10 / 10`,
`Segmented, not targeted: 5267`). Because that golden pins the pre-change output, its passing after the change
*is* the byte-identical before/after diff — the committed golden is the durable "before" state, which is
stronger than a throwaway worktree comparison. `open()` dropped 3,090 → 3,028 lines; `_state[`/`art[`
subscripts held at 422; dangling-globals clean; both call sites (session restore + the button) now
`self.`-prefixed. Full non-golden suite 797 passed; full GUI golden 29 passed.

---

## 2026-07-10 — A regression golden now guards the Raman coverage / cell-fill path

**Motivation.** The "coverage" view is how the operator sees which targeted cells already have a Raman
spectrum and which still need collecting: after acquisition you load the WITec spectra export, and the app
classifies every segmented cell as measured / remaining / not-targeted and paints the cell fills, then the
"Export remaining targets" button writes a point list of only the not-yet-measured cells. This whole path
(`_apply_scan_from_path` → `_show_coverage_image` / `_render_cell_fills` / `_refresh_cov_counts`) was run by
**no automated test**: the archived session bundle carries no scan file, so under the GUI golden the
"Measured …" label only ever showed its constructor default `(no scan loaded)`, and a silent break in the
classification would not have been caught. It is also the precondition for safely refactoring
`_apply_scan_from_path` (the top of the decomposition ranking), which is why I built the guard first.

**What was implemented.** A new `coverage` scenario in the headless GUI-capture harness. It loads the real
`Save_Session_21` bundle (as every golden scenario does), points the session's `point_list_path` at the
committed band-09 fixture point list, patches the file dialog to return the band-09 spectra export, and
clicks the real "Load Raman scan file…" button — so the genuine button → `_load_scan_file` →
`_apply_scan_from_path` chain runs. It then pins a fingerprint: the measured cell ids parsed from the export
header, the target ids from the point list, and the exact text the coverage label reports.

**Methodological decision — nothing is synthesized.** Both fixture files are real WITec output from the
acquisition that produced this very session (band 09, focal offset z+38.5 µm), a faithful 10-cell subset with
every value unchanged. The measured-cell classification is therefore computed from real instrument output
against the session's own segmentation labels. The blessed result is
`Measured: 10 / 10 targets (100%)`, `Remaining: 0`, `Segmented, not targeted: 5267` — i.e. all ten fixture
cells are found in both the scan and the point list, and the session's other 5267 segmented cells are
correctly reported as not-targeted. These counts are deterministic across runs (same bundle, same fixture).

**Verification.** Blessed the golden (`RAMAN_GUI_BLESS=1`), then re-ran without blessing — both the fingerprint
comparison and a "guard-the-guard" test (which asserts the classification actually ran: ≥1 measured id,
`_cov_args` cached, the label left its default) pass. Then mutation-tested the golden itself: corrupting the
blessed label to a wrong tally makes `test_scenario_coverage_fingerprint` fail against the freshly rendered
real output, proving the golden guards the value rather than sitting inert. **Calibration:** this guards the
coverage *classification and tally*; the cell-fill *pixels* are produced (`_render_cell_fills` runs and the
frame is captured) but not pixel-compared, to avoid cross-machine rendering flakiness — the numeric
fingerprint is the durable guarantee.

---

## 2026-07-10 — The asynchronous fluorescence loader became two methods (B2.51)

**Motivation / what.** Continuing the `open()` decomposition, the interactive fluorescence-load path was
lifted out into two `TargetingWindow` methods, converted leaf-first: `_read_fl_arrays` (the Qt-free half —
read the tiff, collapse a multi-plane single-stain image to one intensity channel by per-pixel max, rotate,
validate dimensions against the brightfield) and `_load_fl_async` (the interactive wrapper that runs
`_read_fl_arrays` on a worker thread behind the busy dialog, then applies the result on the main thread).

**Methodological note (why it touches the science).** `_read_fl_arrays` is where the raw fluorescence tiff
becomes the intensity image that the per-cell FL readouts are later sampled from — the max-projection over
color planes and the rotation both define what value each cell ultimately reports. This change is a pure
relocation: the collapse (`collapse_single_stain`), rotation (`rotate_stack`), dimension check
(`validate_fl_dims`) and the per-plane peak capture are byte-for-byte unchanged; the only edits are
mechanical (`_state` → `self._state`; the `fl_channels` and `numpy` module aliases moved from captured names
to in-method imports to preserve lazy-import startup). Notably `_read_fl_arrays` has no `_state` and no Qt —
it stays a genuinely thread-safe pure function, now callable as a bound method from the worker lambda.

**Verification.** Both conversions emitted `[body-identity PROVED]` (method bodies AST-identical to the
closures modulo the documented mechanical rewrites). `open()` dropped 3,142 → 3,090 lines; `_state[`/`art[`
subscripts held at 422; dangling-globals clean; all call sites now `self.`-prefixed — including a by-value
`read_fl_arrays=self._read_fl_arrays` keyword passed into the session-load helper, which the tool rewired
correctly. Full non-golden suite 797 passed; full GUI golden 27 scenarios passed. **Calibration:**
`_read_fl_arrays` is genuinely exercised by the golden — session restore loads the fluorescence image
synchronously through `_restore_fl` → `_load_fl_from_path` → `_read_fl_arrays`, so the golden's rendered FL
reflects this code running, not merely a stored array. The `_load_fl_async` wrapper (the interactive button)
is not itself golden-driven; body-identity is its guarantee, and everything it calls (`_read_fl_arrays`,
`_apply_fl_loaded`) is covered.

---

## 2026-07-10 — The interactive "rotate fluorescence 90°" handler became a method (B2.50)

**Motivation / what.** Continuing the decomposition of the `open()` god-method, the fluorescence-rotate
button handler `_on_rotate_fl` — the last free-standing FL closure the dependency ranker surfaced — was
lifted out of `open()` into a `TargetingWindow` method. It rotates the loaded FL stack by 90° on a worker
thread (a multi-gigabyte transpose for a full-resolution mosaic) and updates the stored rotation index.

**Methodological note (why it touches the science indirectly).** The FL rotation defines how the
fluorescence image is aligned to the brightfield mosaic, and that alignment is what the per-cell FL readout
step later samples through — so a change to this path *could* in principle move which FL pixels fall under
each cell. This change does not: it is a pure relocation. The rotation itself (`fl_channels.rotate_stack`
followed by `fl_channels.validate_fl_dims`) and every surrounding statement are byte-for-byte unchanged; the
only edits are mechanical (`_state` → `self._state`, and the `fl_channels` module alias moved from a captured
name to an in-method import so the lazy-import startup cost is preserved).

**Verification.** The conversion tool emitted `[body-identity PROVED]`: the method body is AST-identical to
the original closure modulo the two documented mechanical rewrites. `open()` dropped 3,174 → 3,142 lines;
the `_state[`/`art[` subscript ceiling held at 422 (rewriting `_state[` to `self._state[` preserves the
counted token); the dangling-globals guard is clean and the sole call site is now `self._on_rotate_fl`. Full
non-golden suite 797 passed; full GUI golden 27 scenarios passed (the golden renders the loaded session's FL
through the same `_show_fl_image` path this handler feeds). **Calibration:** the interactive rotate *action*
is a button click and is not itself driven by any golden — the body-identity proof is what guarantees its
behaviour is unchanged; the golden covers the FL *render* path, not the click.

---

## 2026-07-10 — Fixed a gate-wipe regression: re-entering Explore on a scan-loaded session erased in-progress FL gating

**Motivation.** The dual review of the FL-restore cluster caught a real regression I introduced two
increments earlier when the pilot area-scan analysis was removed. It is worth a methods-notebook entry
because the bug silently affected **which cells get acquired**: the fluorescence gate in the Explore tab
decides which cells are written to the WITec point list, and this bug could reset that gate without any
visible signal.

**The bug.** When the pilot analysis was deleted, `_build()` in `src/explore_window.py` stopped writing the
scan file path into `art["built_from"]` — but `_maybe_autobuild` (the guard that runs every time the user
enters the Explore tab) still had a branch that compared the *scan path* against `art["built_from"]`. After
the deletion, `built_from` is only ever written by `_build_cells`, which stores a **content token** derived
from the current cell set, never a path. So the comparison `scan_path != built_from` was structurally always
true, and every re-entry into Explore for a scan-loaded session re-ran `_build_cells()`, which clears the
group assignments, the gate, and the selection. A user who had drawn a fluorescence gate, then clicked away
and back, would silently lose it — and with it the record of which cells to acquire.

**What was implemented.** Removed the vestigial scan branch entirely. Scan-loaded sessions now fall through
to the same idempotent cells-token guard the non-scan path already used: the build only re-runs when the
cell set's content token actually changes, so re-entering Explore with unchanged cells is a genuine no-op and
in-progress gating survives. `scan_path` no longer drives any Explore build — it remains only an input to the
separate Targeting coverage overlay.

**Methodological note.** No change to how any Raman or fluorescence quantity is computed; this is purely a
control-flow idempotency fix. Its scientific relevance is integrity of the acquisition target set, not the
numbers themselves — it prevents a silent reset of the user's cell-selection gate.

**Verification.** Two AST-level structural guards were added to `src/test_explore_window.py`: one asserts
`_maybe_autobuild` contains no `scan_path` reference in code (walking the parse tree, so the explanatory
comment that mentions the name does not false-trip it), the other asserts the non-band build is guarded by
`cells_content_token(...)`. Both were mutation-proven: re-injecting a `scan = st.get("scan_path")` line turns
the first guard RED, and removing it turns it GREEN again. Full non-golden suite (795 passed, 10 skipped) and
the full GUI golden (27 scenarios) both pass unchanged. What remains *unproven by an automated test* is the
end-to-end runtime gate-preservation on a real scan-only session — the golden session carries banded results,
so `_maybe_autobuild` takes the band branch and returns before reaching this code; the structural guards pin
the fix's invariant, but no committed test drives the scan-only re-entry with a live gate. That gap is
recorded in the session log.

---

## 2026-07-10 — The session FL-image restorer became a method (B2.49), completing the FL-restore chain

**Motivation / what.** `_restore_fl` — the session-load step that brings the fluorescence image back — was
converted from a closure to a `TargetingWindow` method. On load it reconstructs the `FLState` (rotation,
per-channel names, original filename) from the bundle, re-applies the FL stack via
`_apply_fl_loaded(..., clear_readouts=False)` so the restored per-cell readouts and gates survive, writes the
saved channel names back into their fields, and refreshes the status. This closes the FL-restore
sub-cluster: `_refresh_fl_status`, `_fl_lut`, `_make_overview`, `_show_fl_image`, `_rebuild_fl_rows`,
`_apply_fl_loaded` and now `_restore_fl` are all methods (B2.43–B2.49).

**Verification calibration.** Pure closure→method relocation — `[body-identity PROVED]`, zero widget
promotions (only the `_state` seam; the `app_state` import stays in-method). The FL/channel-name/rotation
restore is byte-for-byte unchanged, and because it passes `clear_readouts=False` it preserves the restored
gates exactly (the plane-index-vs-stain guard in `_apply_fl_loaded` does not fire on restore). Golden-covered
and proven: the `Save_Session_21` fixture carries fluorescence, so this restorer runs during the golden's
session load and the fingerprint is unchanged. No numeric output changes. `open()` 3,198 → 3,174.

---

## 2026-07-10 — The main-thread FL loader became a method (B2.48), gate-integrity logic preserved

**Motivation / what.** Continuing the FL-restore chain, `_apply_fl_loaded` — the GUI-thread half of loading a
fluorescence image — was converted from a closure to a `TargetingWindow` method. It stores the collapsed FL
stack and refreshes the overlay and dependent UI. It also carries one piece of data-integrity logic worth
naming: when a *genuinely new* FL is loaded (`clear_readouts=True`), it drops the previous FL's per-cell
readouts and its id-keyed **gates**, because a new FL may map plane indices to different stains, so an old
gate silently applied to a different stain would be a wrong threshold. Session restore passes
`clear_readouts=False` and deliberately keeps its restored gates.

**Verification calibration.** Pure closure→method relocation: `[body-identity PROVED]`, so the gate/readout
clearing logic is byte-for-byte unchanged — the plane-index-vs-stain guard behaves exactly as before. Two
widgets were newly promoted (`_btn_rotate_fl`, `_btn_compute_readouts`); four (`_bc_vals`, the two B/C
sliders, `_tgl_fl`) were already instance attributes. Golden-covered: the session carries fluorescence, so
`_restore_fl` calls this method (with `clear_readouts=False`) during the golden's load, and the golden is
unchanged. No numeric output changes. `open()` 3,238 → 3,198.

---

## 2026-07-10 — The pilot whole-region area-scan analysis was removed (Herb-authorised)

**Motivation.** The pilot area-scan path — `explore_window._parse_scan` and the scan branch of
`explore_window._build` — read a whole-region WITec spectra export and produced ONE Raman spectrum per
cell. It has been superseded since the banded multi-point acquisition landed: banded results
(`merge_band_results` → `analysis_ingest`) are the Raman source, and they take precedence everywhere. The
pilot reader carried a `REMOVE-LATER` note and, structurally, was **the only component that assumed one
spectrum per cell** — it could not represent the multi-point model at all (yesterday it was made to raise
`MultiPointScanError` on such data). Herb confirmed the pilot scan and its legacy sessions can go, and — in
the same message — asked to be sure the system handles cells with **multiple and different numbers** of
Raman spectra. It does, and removing this path is exactly what removes the lone single-spectrum-limited
component.

**How the multi-spectra-per-cell model works (verified, not assumed).** Banded acquisition names each
sample `c{id}_p{k}`, so a cell may have any number of sub-points, varying between cells.
`merge_band_results` accumulates `(cell_id) → {sub_point: spectrum}` and reduces each cell to the **mean of
its sub-points**, while retaining every individual point spectrum in `art["point_spectra"]`
(`{cell_id: {sub: spectrum}}`). So the per-cell analysis uses the mean, and point-level analyses (e.g. the
within-cell nuclear-vs-cytoplasm test) use the retained individual spectra. Nothing is lost to averaging.

**What was removed.** `_parse_scan` (the closure), the `_build` scan branch (~100 lines of per-cell
area-scan analysis), and the pure `pointlist_results.parse_area_scan` + `MultiPointScanError` (extracted
yesterday as a stepping stone) with their tests. `_build` now has two branches: banded results →
`_build_from_band_results`; otherwise the cell/FL dot plot. **Kept deliberately:** the Targeting
scan-**coverage** overlay (`_apply_scan_from_path`) and `scan_path` session save/restore — coverage is a
separate, still-useful feature (it only tallies which cell ids were measured, and I fixed it for the current
`c{id}_p{k}` format earlier today). If the coverage overlay should also go, that is a follow-up.

**Verification.** No source reference to any deleted symbol remains; the dangling-globals guard passes (the
deletion orphaned nothing); the full suite (793, down 3 with the removed `parse_area_scan` tests) and the
GUI golden (27) are green. The golden session carries banded results, so `_build` takes the banded branch —
the deleted scan branch was never exercised by the golden, which is consistent with it being dead for the
current workflow. `_state[`/`art[` subscripts dropped 437 → 422.

*Verification calibration.* This is a deletion of superseded code, authorised by Herb; the banded path it
defers to is unchanged and independently tested (incl. on the real fixture). No scientific output changes
for any current (banded) session — only the ability to reanalyse a raw area scan via Explore is gone, by
design.

---

## 2026-07-10 — The pilot area-scan reader: last stale regex removed, and it now fails loudly on banded data

**Motivation.** The dual review of the acquisition cluster confirmed a third, live copy of the stale
`cell_{id}` regex in `explore_window._parse_scan` — the pilot whole-region area-scan reader that produces
per-cell Raman for the Explore tab when a session carries a raw scan but no band results. On the app's
current `c{id}_p{k}` export it matched nothing and the Explore view degraded to empty with a cryptic
"Preprocess error". A naive regex fix would be *worse*: `_parse_scan` assumes one spectrum per cell, so
`c739_p0, c739_p1, c739_p2` would parse to duplicate cell ids `[739, 739, 739]` and build a per-cell
analysis with three rows for one cell — silently wrong. The reader is fundamentally a single-point-per-cell
parser (its own REMOVE-LATER note says it is superseded by the banded multi-point path).

**What was implemented.** The reader body was extracted to a tested pure function
`pointlist_results.parse_area_scan(path, laser_nm)` and the closure reduced to a thin wrapper that resolves
the laser line from config and delegates. The extracted function parses cell ids with the canonical
`parse_point_name` (so legacy `cell_{id}` area scans still read), and raises a new `MultiPointScanError` the
moment a cell id repeats — i.e. the instant it is handed a banded `c{id}_p{k}` export it cannot represent.
The caller's existing `except` turns that into a clear on-screen message ("this is a banded multi-point
scan; its Raman is loaded via band results, not the pilot area-scan path") instead of an empty view.

**Methodological note — the science output is preserved for the format this reader supports.** The
nm → Raman-shift conversion now routes through `witec_nm_to_shift`, which I verified is byte-identical to the
previous inline `1e7*(1/laser − 1/x)` (same values to full float precision on sample input). So a legacy
one-spectrum-per-cell area scan yields exactly the same ids, wavenumbers and spectra as before. The only
behavioural change is that a banded `c{id}_p{k}` scan — which this reader could never correctly analyse —
now fails loudly and correctly instead of degrading to an empty plot.

**Verification.** Five tests in `test_band_fixture.py`: the real band-09 fixture (a `c{id}_p{k}` export)
raises `MultiPointScanError`; a synthetic legacy `cell_{id}` area scan parses to the right ids, shape and
Raman-shift axis; and a duplicate-column scan raises defensively. Mutation-proved the multi-point guard
(remove the raise → both raise-tests go red). The formula-identity check guards the legacy numeric path.
Full suite 793 → 796; golden 27 (unchanged — the golden session has no scan, so this path is not exercised
there, which is exactly why the stale regex survived).

*Verification calibration.* Legacy numeric output proved byte-identical by formula equivalence; the
multi-point failure mode proved by real-fixture + mutation. Not golden-covered (no scan in the golden), so
the unit tests are the guard. This is the last live instance of the stale `cell_` regex; the proper endgame
for this whole pilot path is deletion (its REMOVE-LATER note), which is deferred because it entangles with
`scan_path` session save/restore that the coverage feature now relies on — a call for Herb on whether any
pilot session should still reanalyse a raw scan.

---

## 2026-07-10 — "Export remaining targets" was re-exporting already-measured cells (fixed)

**Motivation.** The sibling of yesterday's scan-coverage bug. `_export_remaining` writes the point list of
cells still to be acquired, by reading the full point list and dropping the cells already measured. It
decided "already measured" with the same stale inline regex `\s*cell[_]?0*(\d+)` that matches only the
legacy `cell_{id}` name. Since this app exports `c{id}_p{k}` point names, the filter matched **nothing**, so
no measured cell was ever dropped and "Export remaining targets" re-exported the *entire* point list —
including cells that had already been acquired. On a real acquisition that means the microscope would be
sent back to re-measure cells it had already done.

**What was implemented.** A pure `remaining_point_list_rows(path, measured_ids)` generator in
`pointlist_results.py` that yields the rows whose name parses (via the canonical `parse_point_name`) to a
cell NOT in the measured set; blanks and unparseable rows are kept (they are not measured cells).
`_export_remaining` now writes exactly those rows.

**Methodological note.** This deliberately changes the exported acquisition target list for the current
`c{id}_p{k}` naming — from "all points" to "only the unmeasured points", which is the intended behaviour.
For legacy `cell_{id}` point lists the result is unchanged. No coordinates are altered; only *which rows*
are written.

**Verification.** Three tests on the real fixture point list: with two of the ten cells marked measured, the
remaining list excludes exactly those two cells' points and keeps the other eight; with nothing measured it
keeps everything; and a **control** confirms the old inline regex kept every row even for measured cells (so
the bug is demonstrated, not assumed). Full suite 788 → 791; golden 27 (unchanged — the golden session has
no measured cells, so this path is not exercised there, which is why the bug went unseen). This is not
guarded by a golden; the unit tests on real data are the guard.

*Verification calibration.* Proved by real-data unit tests plus a control and a legacy regression, not by a
golden drive of the button (which needs measured_ids + a mocked save dialog — a possible future scenario now
that the fixture exists). One stale instance of the same regex remains, in `explore_window._parse_scan`, the
pilot area-scan parser already marked REMOVE-LATER (superseded by banded results); it is logged for a
delete-or-fix decision rather than repaired blindly.

---

## 2026-07-10 — The scan-coverage view could not read a real WITec scan (fixed)

**Motivation.** With Herb's real band-09 export now in the test corpus, I drove the scan-coverage path with
it and found it broken. `TargetingWindow._apply_scan_from_path` — the "Load Raman scan file" handler that
tallies which targeted cells were measured — parsed the scan's column headers with an inline regex
`cell[_]?0*(\d+)` that matches **only** the legacy `cell_{id}` naming. But this application *exports* its
point names as `c{id}_p{k}` (e.g. `c739_p0`; see `targeting_window` lines 966/989/1496) and WITec returns
the same, so on a real scan the regex found **zero** measured cells and the handler aborted with
"no 'cell_<id>' columns found — is this a WITec spectra export?" — on a file that *is* a WITec spectra
export. The coverage view was effectively dead for the current acquisition format; it only ever worked for
legacy sessions. The same stale pattern parses the point list, so the target set was empty too.

**What was implemented.** Two pure functions in `pointlist_results.py` — `scan_measured_cell_ids(header)`
and `point_list_cell_ids(path)` — that use the canonical `parse_point_name` (the inverse of the export
naming, already used by the band loader), so they recognise `c{id}_p{k}`, gate-prefixed
`{group}c{id}_p{k}`, and legacy `cell_{nnnn}` alike, skipping blanks and the `X-Axis` column.
`_apply_scan_from_path` now calls them instead of the inline regex.

**Methodological note — this deliberately CHANGES output, and that is the point.** For a real
`c{id}_p{k}` scan the coverage tally goes from "nothing measured / error" to the correct measured-vs-target
counts. For legacy `cell_{id}` files the result is unchanged (`parse_point_name` handles them via its
simple-cell branch). No spectra or coordinates are touched — only *which cell ids* the header/point-list are
read to contain.

**Verification.** Six tests in `test_band_fixture.py` on the real fixture: the scan header and the point
list each parse to exactly the ten real cells; a **control** test confirms the OLD inline regex returns an
empty set on that same real header (so the bug is real, not imagined); a regression test confirms legacy
`cell_739` headers still parse; and blanks / `X-Axis` are skipped. Full suite 783 → 788; golden 27
(unchanged — the golden session carries no scan, so it never exercised this path, which is exactly why the
bug survived until a real scan was available).

*Verification calibration.* The fix is proved by unit tests on real WITec data plus a legacy-format
regression, not by a golden — no committed golden drives `_apply_scan_from_path` yet (the fixture now makes
that scenario possible; it is the next increment). The identical stale regex in `_export_remaining` (which
filters the point list by measured cells) is **not** fixed here and is logged as the next increment — it
would currently never drop a measured cell from a `c{id}_p{k}` point list.

---

## 2026-07-10 — A real WITec band export entered the test corpus (verification, not new science)

**Motivation.** Several verification claims about the acquisition path (the per-band spectra loader
`_load_band_result`, the scan classifier `_apply_scan_from_path`) had been resting on body-identity alone,
because the repository carried no real WITec output to drive them with — synthesising one was explicitly
ruled out, since a fabricated spectrum would manufacture a green proof that means nothing. Herb provided the
real band-09 export and point list from the `Save_Session_21` acquisition (focal offset z+38.5 µm).

**What was added.** A faithful **subset** of those files now lives in `data/targeting/fixtures/`: ten real
cells (283 → 10), keeping every one of their acquired points and all 1024 wavenumbers, with every value
exactly as the instrument wrote it. Only whole cell-columns and point-rows were dropped, to bring the band
export from 18 MB to ~650 KB so it can be committed. This is downsampling, not synthesis — the spectra, the
nm wavenumber axis, and the stage coordinates are real.

**Methodological note.** `data/` is normally git-ignored (the repo backs up source only), so the fixture was
force-added as a deliberate, documented exception for test purposes; its provenance is recorded in the
fixture README so it can never be mistaken for fabricated data. No analysis code or numeric output changed —
this commit only adds test inputs and a test.

**Verification.** `src/test_band_fixture.py` runs the exact functions the acquisition loader calls, now on
real data rather than the tiny synthetic arrays used before: `read_pointlist_result` parses the export and
converts the nm axis to a 532 nm Raman-shift axis spanning roughly −330 to +3806 cm⁻¹;
`merge_band_results` groups the 37 acquired points into the 10 cells; the per-cell spectrum equals the mean
of that cell's sub-points (checked directly for cell 739); and re-merging the band against itself as a seed
counts every point as a first-wins duplicate and leaves the spectra unchanged — the accumulation behaviour
`_load_band_result` depends on. All values are finite and in a plausible CCD-count range.

*Verification calibration.* This closes the "only synthetic data is tested" gap for the reader/merge math
with real instrument data. It does **not** yet drive `_load_band_result` or `_apply_scan_from_path`
end-to-end (those before/after proofs and a coverage-overlay golden are the next increments the fixture
unblocks); it establishes the trustworthy input they will use.

---

## 2026-07-10 — The acquisition-parameter restorer became a method (B2.42), golden-proven

**Motivation.** Continuing the `open()` decomposition on golden-covered `_apply_session` leaves.
`_restore_params` restores the **WITec acquisition settings** saved in a session's manifest into their
widgets: pixel size, blank count, points-per-cell, laser power (mW), objective, integration time (s),
accumulations, focal-tile size, output-CSV path, and average cell diameter. Laser power, integration time
and accumulations directly determine how the microscope acquires each spectrum, so a wrong restore would
change the acquisition.

**What was implemented.** A mechanical closure→method conversion. All nine widgets it writes
(`_pxsz_spin`, `_blank_spin`, `_pts_per_cell_spin`, `_laser_power_spin`, `_acq_obj_combo`,
`_integration_spin`, `_accum_spin`, `_focal_tile_spin`, `_out_csv_edit`) were **already** promoted to
instance attributes by the earlier save-session work, so this was a rewrite-only conversion — the
promote-list-vs-rewrite-list distinction again: depgraph flags them as "promote", but the correct action is
to pass them as rewrites, not to re-promote. The `_state` seam covers the remaining accesses (including the
`_update_acq_estimate` refresh callback read from state). No logic changed; `[body-identity PROVED]`.

**Verification.** Golden-covered and proven, and this is the round-trip case: the `save_session` golden loads
the real `Save_Session_21` (which runs `_restore_params`, pushing the saved settings into the spins) and then
saves, re-reading those spins into the fingerprint — and the fingerprint pins `acq_accumulations`,
`points_per_cell`, `laser_power_mw`, `acq_integration_s`, `pixel_size_um` and `acq_objective` (all confirmed
present). An unchanged fingerprint after the refactor is therefore a genuine before/after on the acquisition
parameters. Body-identity + the golden + the dangling/self-attrs guards.

*Verification calibration.* Strong case. One honest caveat carried forward from an earlier dual review: the
golden pins the acquisition parameter *values*, and in the real session some of them coincide, so the
save-session **binding** probe (distinct values per widget) is what guards against a widget-swap; this
conversion did not touch those bindings, only relocated the restore code, and body-identity proves that.
`open()` 3,360 → 3,332 lines.

---

## 2026-07-10 — The pixel↔stage landmark restorer became a method (B2.41), golden-proven

**Motivation.** Continuing the `open()` decomposition on golden-covered `_apply_session` leaves.
`_restore_landmarks` restores the **landmark registration** — the pixel↔stage-coordinate mapping. This is
acquisition-critical: the registration is what converts a cell's image position into the stage coordinates
the WITec microscope drives to, so a mis-restored landmark set would send the stage to the wrong place. It
prefers the modern `manifest["landmarks"]` field and falls back to the legacy `corner_pixel_pts` +
`stage_coords_um` for old sessions, and it is wrapped so a malformed record can never abort the rest of the
restore.

**What was implemented.** A mechanical closure→method conversion. The one non-`self` free name, `_lmk`, is
the `landmarks` module (aliased `import landmarks as _lmk`), so it was handled as an **in-method import**,
not promoted to an instance attribute — a module belongs in an import, never on `self`. Everything else is
the `self._state` seam and existing methods (`_rebuild_landmark_table`, `_redraw_corners`,
`_update_corner_ui`, `_refresh_fit_accuracy`). No logic changed; `[body-identity PROVED]`, and a check
confirmed no `self._lmk` leaked.

**Verification.** Golden-covered and proven: the `save_session` golden loads the real `Save_Session_21`,
whose `landmarks` are present in the fingerprint, so this restorer runs during the golden with a real
registration and the restored landmarks come out identical after the refactor. Body-identity + the golden +
the dangling/self-attrs guards.

*Verification calibration.* Strong case: body-identity plus a committed golden exercising the real saved
landmark registration and reporting an unchanged fingerprint. The `sanitize_landmarks` / `corners_to_landmarks`
math is unchanged code, not re-derived. No nondeterminism. `open()` 3,384 → 3,360 lines.

---

## 2026-07-10 — The session label/nucleus-mask restorer became a method (B2.40), golden-proven

**Motivation.** Continuing the `open()` decomposition on golden-covered targets. `_restore_labels` is a
15-line leaf of the session-load path: it restores the segmentation label mask (`_state["labels"]`, which
defines which cells exist and therefore underpins every per-cell readout) and the nucleus masks (the
Cellpose/aiSEGcell-derived `nucleus_mask` and the hand-drawn `nucleus_manual_mask`), redrawing the nucleus
overlay.

**What was implemented.** A mechanical closure→method conversion — the cleanest kind, with **zero widget
promotions**: the body only touches `_state` (via the `self._state` seam), two existing methods
(`_show_nucleus_overlay`, `_apply_layer_display`) and the module logger. No logic changed;
`[body-identity PROVED]`.

**Verification.** Golden-covered and proven, not merely rendered: the `save_session` scenario loads the real
`Save_Session_21`, which carries `labels`, `nucleus_mask`, `nucleus_manual_mask` and `nucleus_cell_status`
(all confirmed present in the golden fingerprint), so this restorer runs during the golden and the restored
segmentation comes out identical after the refactor. Body-identity + the golden + the dangling/self-attrs
guards.

*Verification calibration.* The strong case again: body-identity plus a committed golden exercising the real
saved segmentation, reporting an unchanged fingerprint. No nondeterminism. `open()` 3,400 → 3,384 lines.

*(Also this iteration: `_export_remaining` — the "Export remaining targets" acquisition-CSV writer — was
NOT converted. It writes WITec acquisition targets and is deterministic, so it needs the strict before/after
proof, but it can only run with scan-derived `measured_ids`, which the real session does not carry
(`manifest["scan"]` is null). Logged as blocked on the same missing fixture as `_apply_scan_from_path`.)*

---

## 2026-07-10 — The session gate/overlay restorer became a method (B2.39), golden-proven

**Motivation.** Continuing the `targeting_window.open()` decomposition. `_restore_gates_and_overlays` was
an 88-line closure that runs during a session load: it restores the saved **FL gates** (sanitising them and
migrating pre-Phase-2 name-keyed gates to cid-keyed so they line up with the id-keyed readouts), the
include/exclude region polygons, the blank spots and their monotonic id counter, the layer-display and
scale-bar settings, and the nucleus-cell status. The gates and the exclusion polygons are
acquisition-relevant — they decide which cells are targeted — so this is science-adjacent restore code.

**What was implemented.** A mechanical closure→method conversion. Five widgets it reads were promoted to
instance attributes at their creation sites (`_chk_scalebar`, `_sb_um`, `_sb_thick`, `_sb_font` newly, keeping
the local bindings for the surrounding configuration code; `_btn_excl_nonuc` was already promoted), then the
closure was converted with those five plus the `_state` seam as rewrites. No logic changed — the gate
`sanitize_gates` + `migrate_fl_identity` pipeline, the blank-id monotonicity guard, and every redraw call are
byte-for-byte the same, confirmed by the tool's AST body-identity check.

**Verification — the golden is a real before/after here.** Unlike the band-result loader (B2.37), this path
is exercised by the committed GUI golden: the `save_session` scenario loads the real
`Save_Session_21` session, and that session carries gates, region and include polygons, blank spots, a
scale bar, layer-display settings and nucleus-cell status — every one of which I confirmed is present in the
golden fingerprint, so every branch of this restorer runs during the golden. The golden passed unchanged,
which means the restored gate state (`artifacts.gates` in the fingerprint) and all the overlay state come out
identical after the refactor. Combined with the body-identity proof and the dangling/self-attrs guards, the
restore is proven output-identical, not merely rendered.

*Verification calibration.* This is the strong case: body-identity (the method is the closure) **and** a
committed golden that exercises the full restore on real saved gates and reports an unchanged fingerprint. No
new nondeterminism (no timestamps here). `open()` 3,485 → 3,400 lines.

---

## 2026-07-10 — The per-band WITec result loader became a method (B2.37), verified by body-identity

**Motivation.** Resuming the decomposition of `targeting_window.open()` (the god-method), the highest
value/cost target was `_load_band_result` — the handler behind the "Load band result…" button. It reads one
band's WITec point-list export, marks the cells it measured, identifies and completes the matching focal
band, and — the part that matters scientifically — **merges that band's spectra into the running
`band_results`** so the Explore spectral viewer fills in as bands are collected. It was a 77-line closure
nested in `open()`.

**What was implemented.** A mechanical closure→method conversion via the project's `convert_closure` tool:
the closure body becomes `TargetingWindow._load_band_result(self, path)`, `cfg` is rewritten to `self._cfg`,
the `_state` accesses go through the `self._state` identity seam, the module logger stays module-level, and
the one call site (inside the button-handler closure) is rewired to `self._load_band_result`. No logic was
changed; the merge still calls `pointlist_results.merge_band_results` with the existing `band_results` as
the seed, and still reuses the already-read `(names_spec, _wn)` rather than re-reading the file.

**Verification, and why it is by body-identity rather than a before/after fingerprint.** The conversion is
proved *output-identical by construction*: the tool's AST body-identity check confirms the method body is
identical to the closure body modulo the documented rewrites (self-prefixing, the `_state` seam, injected
imports), and it passed (`[body-identity PROVED]`). This is the appropriate proof here, and I want to be
explicit about why I did **not** add the usual before/after golden that the workflow prefers for
science-touching code:

1. `_load_band_result` is driven only by the live "Load band result…" acquisition button, not by the
   session-load path the GUI golden exercises — so the golden render does not reach it, and blessing a new
   scenario for it would require driving that button.
2. Driving it requires a **real WITec per-band export** as a fixture, which the repo does not carry (raw
   data is not tracked) and which remains a standing ask to Herb. This is the long-recorded blocker for
   `_load_band_result` / `_apply_scan_from_path`.
3. Even with that fixture, the method writes `band_timestamps` from `datetime.now()`, so a byte-for-byte
   before/after fingerprint of the resulting state would differ on the timestamp — a genuine
   nondeterminism, exactly the case where the workflow says *not* to fake a before/after.

So the guarantee rests on: the body-identity proof (the method **is** the closure), the dangling-globals
guard (no bare closure reference survives), the self-attrs guard (every promoted `self._x` exists), and the
full GUI golden confirming the application still loads and renders the real session identically. The
scientific merge path is unchanged code, not re-derived numbers.

*Verification calibration.* What is proved: the extracted method is behaviourally identical to the closure,
and the app is unbroken end-to-end. What is **not** proved by a committed runtime test: that driving the
"Load band result…" button with a real export produces the identical merged `band_results` — because no such
fixture exists and the path is timestamp-nondeterministic. When the fixture arrives, the right follow-up is a
scenario that drives the button and fingerprints the merged spectra with the timestamp field excluded.
`open()` 3,596 → 3,518 lines.

---

## 2026-07-10 — The Results PCA is now seeded, and its silent failures are loud

**Motivation.** Two problems in the same function, `results_snapshot.compute_snapshot`, found while
sweeping for the failure shape behind yesterday's `subtract_background` bug (an analysis value handled as if
it were cosmetic). First, the PCA that produces the Results embedding was constructed with no
`random_state`, while the module docstring stated the snapshot was "deterministic (PCA + KMeans
`random_state=42`)." Only KMeans was seeded. Second, the PCA fit, the KMeans clustering, and the Band A/B
join were each wrapped in a bare `except: pass`, so any of them could fail and vanish from the saved
snapshot without a trace.

**Why the seed matters here specifically.** `sklearn`'s `PCA(svd_solver='auto')` switches to a *randomized*
truncated SVD once the requested component count is small relative to the matrix — which is exactly this
app's regime (thousands of cells, ~1,000 wavenumbers, 10 components). The randomized solver draws from the
global RNG, so two runs on identical input differed. This is not academic: `cluster_kmeans3`, a per-cell
cluster label written into `results.csv` and stored in the session, is `KMeans.fit_predict` **on those PCA
coordinates**. Seeding KMeans alone never made the label reproducible, because its input was already
random. A cell near a cluster boundary could have been labelled differently on reload.

**What was implemented.** Both `PCA` constructions (in `results_snapshot` and in the live Results tab in
`napari_explorer`) now pass `random_state=42`, expressed through a single `_SEED` constant in
`results_snapshot`. The three silent handlers now log at `warning`, each naming what the snapshot loses —
the PCA embedding, the exported cluster labels, or the two band-measurement columns. The false docstring is
rewritten to say plainly which estimator was unseeded and why it mattered.

**Verification, including the trap.** PCA is only nondeterministic *at scale*: on a small matrix sklearn
picks an exact solver and an unseeded PCA is already reproducible, so a small test fixture would have passed
with the bug present and proved nothing. The test suite therefore uses a 600×120 matrix and includes a
guard-the-guard that asserts an **unseeded** PCA on that exact matrix genuinely diverges between runs — if
someone shrinks the fixture or the solver threshold changes, that guard fails first. With the fix in place,
`pca`, `pca_var`, and `cluster_kmeans3` are bit-identical across ten reruns; removing the seed turns the two
reproducibility tests red (mutation-tested). Full suite 753 → 759 passed; GUI golden 27 passed. The golden
pins `cluster_kmeans3`, and its hash was unchanged by seeding — on this dataset the old unseeded code
happened to land on the same labels, which is precisely the luck that seeding replaces with a guarantee.

*Verification calibration.* What is proved: with the seed, the exported labels and the PCA coordinates are
reproducible across repeated runs **on this machine**, by construction rather than by luck. What remains, and
is now stated in the code rather than as an open checklist item: a residual difference of order 1e-15 from
BLAS floating-point reduction order. That makes the result reproducible on a given machine but not
necessarily bit-identical across machines with different thread counts or BLAS builds — a deployment
concern, separate from the RNG, and immaterial to the scientific artifact (cluster assignments and scatter
geometry are stable). No previously saved session is retroactively corrected; the guarantee applies to
snapshots computed from now on.

---

## 2026-07-10 — A cosmetic failure could silently change the background subtraction of every spectrum

**Motivation.** While grading log levels yesterday, an adversarial reviewer flagged a handler labelled
`[session] display restore skipped` as being graded too quietly. Reading the code confirmed something worse
than a mis-graded log line. The `try` block that handler guards restores brightness, contrast, fluorescence
colour, opacity, layer visibility, flat-field method, mirroring and rotation — and, buried at its end,
`subtract_background`.

**Why that is not a display setting.** `subtract_background` decides whether the mean blank spectrum is
subtracted from **every cell's Raman spectrum**. `explore_window` folds it into the analysis build
signature, and the Explore autobuild runs moments after this restore. It was assigned in exactly one place
in the whole application, and roughly thirty-five widget calls that can raise sat above it inside the same
`try`: a combo index that does not resolve, a slider value out of range, a toggle on a layer that is not yet
enabled. Any one of them throwing meant the assignment never happened. The handler logged a line that read
like a cosmetic hiccup, the flag silently kept its default, and the session then rebuilt its analysis with
the **wrong preprocessing**. No error, no warning that meant anything, and a scientific result that differs
from the one the session was saved with.

**The reason it survived.** The struct carrying the flag is called `DisplayState`, and its docstring read
*"Display-only state: never touches the data or the coordinate math."* That sentence was false, and it is
almost certainly why the restore was put inside the display `try` in the first place. A name and a docstring
told everyone the field was cosmetic. Both are now corrected, and the field carries an inline warning.

**What was implemented.** The display block was extracted into `TargetingWindow._restore_display_settings`.
The flag is parsed and restored **first, before the `try` is entered**, so nothing that can fail runs above
it. Everything genuinely cosmetic stays inside the guarded block, unchanged. If the saved display block is
so corrupt it cannot be parsed at all, the flag is **left exactly as it was** and the failure is logged
loudly, naming the consequence — rather than being quietly replaced by a default, which is the original
defect wearing a different hat. Verified that the remaining fields really are cosmetic: the flips and the
rotation terminate at `vb.invertX` and a canvas rotation, and touch no coordinate that reaches the
microscope.

**Verification, and an uncomfortable finding about our own golden.** The GUI golden **cannot** catch this
bug, and I proved that rather than assuming it. The golden pins `subtract_background: false` — which is also
the dataclass default — so a restore that never happens produces a fingerprint identical to one that
succeeds. With the bug deliberately reintroduced, the full `save_session` golden still passed. Three of the
four new tests in `src/test_display_restore.py` went red. Those tests use a value **distinct** from the
default and force the widget failure by constructing the window without its widgets, so the real method
takes the real exception path. One of them asserts the control — that the display restore genuinely did blow
up partway — so the test cannot pass for the trivial reason that nothing failed. A fourth, structural test
asserts the assignment is not lexically inside that `try`, so the bug cannot be reintroduced by a future
edit. Full suite 737 → 753 passed; golden 27 passed. `_restore_display` shrank from 203 to 159 lines.

*Verification calibration.* What is proved: the flag survives a mid-block widget failure, in both directions
(a saved `true` is restored over a stale `false` and vice versa); a corrupt block does not overwrite it; and
the assignment sits outside the guarded region. What is **not** proved: that no other analysis-affecting
value hides inside a block named for display. `DisplayState` was the one that had a false docstring pointing
at it; the same audit has not been done for the other session sub-blocks. Also worth stating: this bug was
never observed in a real session — it requires a widget call to raise during load — so no previously
recorded result is known to be affected. What changed is that it can no longer happen silently.

---

## 2026-07-10 — The app's diagnostics became graded logs; what appears in `app_log.txt` has changed

**Motivation.** The project checklist recorded that the application's `print()` diagnostics had been
converted to the real logger. Counting them showed otherwise: 128 remained in code the application imports
at runtime, including 29 in the targeting window and 23 in the main module. The logging module's own
docstring is explicit that it "does NOT mass-rewrite the existing prints". A ticked box that is not true is
worse than an unticked one, because everything downstream is planned against it.

**Why this matters beyond tidiness.** A `print` has no level. In `logs/app_log.txt` a message reporting that
the **landmark registration failed to restore** — after which any point list would drive the microscope to
the wrong stage coordinates — looked exactly like a message reporting that a window icon failed to load.
There was no way to filter, route, or search for the ones that matter.

**What was implemented.** All 57 prints on the GUI application path (`targeting_window`, `napari_explorer`,
`explore_window`, `embedding_cache`) are now calls on that module's logger, each graded: 37 `debug`
(cosmetic — a repaint, an overlay, an icon), 2 `info` (lifecycle), 14 `warning` (the failure loses data,
session state, science, or acquisition targets), 4 `error` (an operation the user explicitly asked for
failed). The message text of every site is unchanged, character for character; the conversion tool proved
that per site rather than asserting it.

**A grading error, found by adversarial review.** Each site was graded, and the grading was then attacked
from two directions — one reviewer hunting for diagnostics graded too quietly, another for diagnostics
graded too loudly. The first found a genuine defect. The handler labelled `[session] display restore
skipped` was graded cosmetic on the reasonable reading that its `try` block restores brightness, contrast,
colour and rotation. It also restores `subtract_background` — and that is not a display setting. It is the
flag that decides whether the mean blank spectrum is subtracted from **every cell's Raman spectrum** in the
whole analysis; `explore_window` bakes it into the analysis build token. It is restored in exactly one
place, and roughly thirty widget calls that can throw sit above it inside the same `try`. So a failure early
in that block silently leaves the flag at its default, and the analysis is then built with the wrong
background-subtraction state. I confirmed this by reading the code before accepting the correction. The
message is now a `warning`. **The deeper defect — that a science flag is restored inside a display-only
`try`, after the throwing calls — is real and is NOT fixed here; it is the next increment.**

**Methodological consequence, stated plainly.** The default log level is `INFO`, so the 37 diagnostics graded
`debug` **no longer appear in `logs/app_log.txt`**. Previously every one of them always did. This is the
intended effect of having levels, but it removes information that used to be present, so there is now an
escape hatch: launching with `RAMAN_LOG_LEVEL=DEBUG` restores the full chatter (`WARNING` or `ERROR` quieten
it further; an unparseable value falls back to `INFO` rather than preventing the app from starting). If you
are diagnosing a session where an overlay or a cache misbehaved, set that variable.

**Verification.** The message expression at every one of the 57 sites was extracted before the edit and
proved byte-identical afterwards, so only the sink and the level changed. A new guard,
`test_no_bare_prints.py`, enforces three things, and each was mutation-proved to fail on the defect it
claims to catch: no bare `print` on the GUI path (reintroduce one → red); eleven named data-losing
diagnostics pinned at `warning` (downgrade the landmark one to `debug` → red); and a ratchet on the
remaining pipeline modules (convert one without lowering the ceiling → red). Full suite 721 → 737 passed;
GUI golden 27 passed, which exercises many of these sites during a real session load.

*Verification calibration.* What is proved: the text of every message, the absence of prints, the levels of
the eleven pinned sites, and that `RAMAN_STARTUP_TIMING` no longer raises. Two hazards were found by
prediction and then reproduced rather than assumed — the startup-timing marker is called at module scope
*before* the logger is bound, which would have raised `NameError`, but only with that environment variable
set, so no test in this repo would ever have caught it. What is **not** proved: that every one of the 37
`debug` gradings is correct. They were graded by reading each site, and audited from both directions, but a
message mis-graded as cosmetic is invisible to any test. The eleven whose loss would hurt are pinned.

---

## 2026-07-10 — Integrity enforced where a Raman spectrum is married to a fluorescence value

**Motivation.** The codebase audit named this the highest-consequence silent-correctness path: *"a misaligned
`art` flows into the permutation tests and gating → confidently-wrong significant bands."* `art` is the
analysis object holding, for each cell, its mean Raman spectrum, its centroid, its area and its fluorescence
readouts. If a fluorescence value is ever attached to the wrong spectrum, the FL gate selects the wrong cells
to acquire, and the group statistics compare the wrong populations. Nothing raises. A scatter of mismatched
values still looks like a scatter.

**What I found, by reading rather than assuming.** `RamanDataset.validate_or_raise()` existed and was called
in exactly one place, `analysis_ingest`. But `art` is built at **two further sites**, both in
`explore_window`, and both are where fluorescence is actually joined onto the cells: the BF+FL cell build,
and the Raman+FL join. Neither validated anything.

The roadmap also claimed the deferred work was "re-key FL by cell id; make FL align to obs order by
construction." Reading both builders shows that **it already does**. The BF+FL path derives the cell ids and
every fluorescence column from a single iteration over the same `cells` list, so row *i* describes the same
cell in both. The Raman path joins fluorescence onto the spectra explicitly by cell id, in the spectra's own
row order. The premise was stale.

**What was implemented.** `art.validate_or_raise(...)` at both explore build sites, each naming its site.
The check enforces that every fluorescence column has exactly one value per cell, and that the display-name
map and the channel-id map agree. A failure now raises `DataModelError` and the analysis refuses to build.

**The honest boundary, and why the checklist item stays open.** `validate()` compares *lengths and keys*. It
therefore catches a truncated column, an extra column, and a name/id map that disagree. It does **not** catch
a *reordering*: a permuted fluorescence column has the right length and the right keys, so it is accepted. I
have pinned that fact in a test named `test_validate_does_NOT_catch_a_reordered_fl_channel`, so nobody — me
included — mistakes this choke-point for more than it is. A reordering cannot arise today, because both
builders align by construction; detecting one would require fluorescence stored per cell id rather than per
row, which is the same change as the AnnData/`obs` migration and should be done there once, not twice.

**Verification.** Five new tests: two pin the enforcement at each site so it cannot be quietly deleted, two
pin what `validate()` catches, and one pins what it does not. Then the check that matters — a mutation in the
**running application**: I made the Raman+FL join drop a single fluorescence row, so 6,422 spectra faced
6,421 readouts. The dangling-globals and `self._x` guards stayed green. The session load failed with
`DataModelError: data-model integrity check failed (explore_window: Raman + FL join)`. That is the audit's
"loud failure" in place of silent wrongness, demonstrated rather than asserted. Full suite 710 → 715 passed;
golden 27 passed, which also proves the new checks run on the real session and that it is aligned.

*Verification calibration.* Enforcement is proved live at all three build sites. Alignment-by-construction is
established by reading both builders, not by a test that could catch a future reordering — no such test can
exist until FL is id-keyed. The codebase-metrics guard caught something worth mentioning: my first draft of
the explanatory comments contained the literal text `art["fl"]`, and the stringly-typed-subscript counter
counts occurrences in comments too. I reworded the prose rather than raise the ceiling.

---

## 2026-07-10 — The Results embedding cache is now per session (closing the loop on the stale-UMAP bug)

**Motivation.** Earlier today I found that the cached UMAP/t-SNE coordinates could be served for the wrong
spectra, because the cache key hashed only 512 bytes of the matrix. That was the dangerous half and it was
fixed the same day. It left a second, quieter problem: **every session wrote its cached coordinates into one
project-wide file**, `processed_dir/results_embeddings_cache.npz`. `read_session` overwrote it on load, and
a session that carried no cache simply left the previous session's file in place. The function that returned
that path had a docstring reading "Session-scoped cache…" — it was not.

**What was implemented.** The cache file is now named for the session that owns it:
`results_embeddings_cache_<session_key>.npz`, where `session_io.current_session_key()` is a short, stable
hash of the session's absolute path. `read_session` records which session is opening *before* anything asks
for a per-session path, so the restored cache lands under the right key rather than the previous session's.

**A deliberate departure from the plan.** The roadmap suggested putting the cache in the session *scratch
directory*, which is deleted at process exit. That would have been wrong: this cache exists precisely so a
5–30 second embedding fit is not repeated the next time the same dataset is opened, and the scratch
directory would throw it away every time the application closed. Keying the *filename* by session keeps the
"don't recompute" property intact while making cross-session reuse impossible.

**Methodological note.** With the full-array fingerprint already in place, sharing a file was no longer a
*correctness* hazard — a foreign entry can never match a different spectra matrix, so it would simply miss
and recompute. This change is therefore about hygiene and about the code meaning what it says. The two
together close the item: an embedding shown in the Results tab is now, provably, an embedding of the spectra
currently loaded.

**Verification.** Six new tests in `src/test_session_scratch.py` pin the key's stability across runs (it
hashes the path, not a counter), its distinctness between sessions, its normalisation of path spelling, that
`read_session` sets the session *before* placing the cache, and — the defect itself — that a session with no
cache cannot inherit the previous session's file. Mutation-proved: collapsing the key to a constant makes the
"session B inherits A's coordinates" test fail. Independently, the `save_session` golden still pins
`results_emb_path: <present>`, which is a real end-to-end check that the load → scoped-path → save
round-trip still finds and re-bundles the cache in the running application. Full suite 704 → 710 passed;
golden 27 passed.

*Verification calibration.* What is proved is the naming, the ordering inside `read_session`, and the
round-trip through the real app. The cache's *contents* are not re-verified here; the fingerprint change made
earlier today is what guarantees a hit is genuine. Orphaned copies of the old shared
`results_embeddings_cache.npz` are left on disk — they can never be read again, and deleting files this app
did not conclusively create is not something I will do silently.

---

## 2026-07-10 — The bulk band-result loader promoted to a method; a pre-blessed golden served as the before/after

**What.** Converted `_load_band_results(paths)`, the bulk loader behind *"Load band results…"*: it merges a
set of WITec band exports into one `MergedResult`, hands it to `_set_band_results` (which makes it the
active Raman analysis source), and writes the merged per-cell spectra to `merged_per_cell_spectra.npz`
beside the inputs. Zero promotions were needed. `open()` 4,027 → 3,990 lines — below four thousand, from
7,279 at the audit.

**A verification shortcut that is legitimate, and worth naming.** `_load_band_result` (the *per-band*
loader) is still blocked: it parses a raw WITec export and this repository holds none. But the *bulk* loader
is already driven end-to-end by the `set_band_results` golden scenario, which clicks the real button with
the parser injected. That golden was **blessed at commit `1b84065`, before this conversion existed**. So
running it unblessed against the converted code is not a re-derivation — it is a comparison against a
fingerprint committed earlier, which is exactly what a before/after worktree run produces, without the
worktree. It passes: spectra `6abb75ba…`, token `bandresults:live:1:2051`, generation 0 → 1, unchanged.

**Verification.** Body-identity proved by the converter, which now performs that check inline. Then
mutation-tested: replacing `self._set_band_results(res)` with `pass` — a loader that merges the files, writes
the npz, reports success, and silently never activates the result, so the analysis keeps the *previous*
spectra — leaves the dangling-globals and `self._x` guards **green** and fails only the golden. Full suite
690 passed / 10 skipped; golden 27 passed.

*Verification calibration.* What is exercised is the loader's orchestration: merge → activate → persist →
report. What is **not** is the WITec *parsing* it wraps, because `pointlist_results.merge_band_results` is
injected with the session's own real `MergedResult` (the repository has no raw export to feed it). That
parser has 25 unit tests of its own. The npz that the loader writes beside its inputs is produced during the
golden run but its contents are not fingerprinted — only the in-memory result that reaches the analysis is.

---

## 2026-07-10 — A pasted stage coordinate could silently lose its minus sign

**Motivation.** A dual review of the landmark cluster asked a question I had not: what happens when a stage
coordinate is *pasted* rather than typed? The landmark stage fields accept messy text on purpose — a paste
like `P6 13.78` should work, where a strict validator would reject the whole thing — and the tolerant parser
`_lm_num` extracts the first number it finds. I tested it against realistic pastes rather than assuming.

**What was wrong.** The parser was `re.search(r"[-+]?\d+\.\d+", t) or re.search(r"[-+]?\d+", t)`. It matches
only an **ASCII** hyphen-minus and an **ASCII** decimal point, and falls through to "first integer run".
Every one of these was reproduced directly:

| pasted text | parsed as | consequence |
|---|---|---|
| `−636.1` (U+2212 minus) | **`636.1`** | **sign dropped — the landmark moves 1,272 µm** |
| `8280,9` (decimal comma) | `8280.0` | 0.9 µm silently lost |
| `1,234.5` (digit grouping) | `234.5` | off by 1,000 µm |
| `8,280` | `8.0` | catastrophic |
| `3.2e3` | `3.2` | off by 1,000× |
| `1.2.3` | `1.2` | not a number at all |

U+2212 MINUS SIGN is what most user interfaces, PDFs and spreadsheets emit for a negative number. It is not
an exotic input; it is the *ordinary* result of copying a negative coordinate from almost anywhere.

**Why this is a scientific defect and not a UI annoyance.** These are stage coordinates in micrometres, and
they are the input to the pixel↔stage similarity fit. Every acquisition target this application writes is a
bright-field pixel pushed through that transform. A landmark that is wrong by 1,272 µm would be caught (the
fit RMS explodes, and there is a >5 µm abort before a run). **But a landmark wrong by 0.9 µm would not.** It
sits below every threshold, is absorbed into the least-squares fit, and biases every exported target by a
small, plausible amount. The reported RMS still looks healthy. This is precisely the failure mode this
refactor's verification work has been built to prevent, and it was sitting in the input path the whole time.

**Methodological decision — refuse, do not guess.** Where the text is ambiguous, `_lm_num` now returns
`None` rather than picking an interpretation. `_lm_stage_from_fields` already maps `None` to "this landmark
has no stage coordinates", so the landmark is simply not fitted, and the empty row is visible in the
landmark table. **A missing landmark is visible; a wrong one is not.** Concretely: decimal commas, digit
grouping, scientific notation and multi-dot text are all refused; and the Unicode minus, en dash, em dash and
Unicode hyphen are normalised to ASCII `-` before matching, so a negative coordinate keeps its sign. Every
legitimate paste still parses unchanged — `13.78`, `P6 13.78`, `x -3.5 y`, `42`, `-5`, `+7`, and a decimal
anywhere still beats an earlier bare integer.

I did *not* try to interpret `8280,9` as 8280.9. Deciding whether a comma is a decimal separator or digit
grouping requires knowing the operator's locale, and guessing wrong writes a wrong coordinate silently. The
whole point is to stop guessing.

**Verification.** `src/test_targeting_window_helpers.py` gains six tests, one per hazard, each asserting the
refusal *and* naming the wrong value it used to return. The old suite contained
`assert _lm_num("1,234") == 1.0`, described in its own comment as "documents (not endorses) existing
behaviour" — that assertion is now inverted, which is the honest record of a behaviour change. The
sign-normalisation guard was mutation-tested by removing the dash translation: only
`test_unicode_minus_is_honoured_not_dropped` fails. Full suite 685 → 690 passed / 10 skipped; golden 27
passed; `open()` untouched at 4,027 lines.

*Verification calibration.* This fixes the parser. It does not add a guard on the *fit* itself — that is
already pinned numerically by `test_landmark_fit.py`, `test_registration.py`, and the `transform_sig` field
of `band_compute_fingerprint.json`, which applies the session's actual transform to four fixed points. Nor
does it change any existing session: landmarks already stored in a bundle were parsed under the old rules,
and if any were pasted with a Unicode minus their stored value is wrong. **Sessions whose landmark stage
coordinates were entered by pasting a negative number should have those values re-checked against the
microscope.** I cannot tell from the data which, if any, were.

---

## 2026-07-10 — The landmark fit-accuracy readout promoted to a method, and its guard finally tested

**What.** Converted `_refresh_fit_accuracy`, which recomputes the pixel↔stage similarity fit from the placed
landmarks and reports its residuals: the RMS in micrometres and pixels, the worst single-landmark residual,
how many landmarks were used, and the per-row residual shown beside each landmark in the table. It also
drives the laser-spot label and the two overlay circles. `open()` 4,241 → 4,169 lines.

**Why this one is the most consequential small function in the file.** The transform it evaluates is what
converts a clicked bright-field pixel into the stage coordinate the microscope drives to. Its RMS is the
number an operator looks at to decide whether the registration is good enough to acquire. A silent error
here would not corrupt data visibly — it would move every acquisition target by a small, plausible amount,
and the reported accuracy would look fine.

**Verification, and a gap that had gone unexamined.** The `targeting_setup` tree golden already contained
the line `Fit RMS: 2.21 µm (2.9 px) over 40 landmarks; worst 4.17 µm`, and I confirmed by reading the code
that this string is produced by this method (`targeting_window.py:4340` before the move). So the output was
pinned. But *pinned* is not the same as *guarded*: nobody had ever checked that the golden would actually
fail if the number were wrong.

So I mutation-tested it: inflate the reported RMS by 5% — the size of error a subtly mis-scaled transform
would produce. The dangling-globals guard and the `self._x` existence guard **both stay green**, and only
the tree golden fails. The guard is real. The conversion itself was proved AST-identical by the converter,
which now performs that check inline and refuses to write a body it cannot prove unchanged.

Two locals were promoted: the fit-accuracy label, and `_lm_row_widgets`, the list of per-row table widget
references — verified to be mutated in place (`.clear()`, index writes) and never rebound, so the instance
attribute and the surviving local remain the same object.

*Verification calibration.* What is guarded is the **reported** RMS, worst residual and landmark count, for
this session's 40 landmarks, as rendered into the widget tree. The transform's own mathematics lives in
`landmarks.py` / `landmark_fit.py` and has its own unit tests; this method's arithmetic on top of it — the
µm↔px conversion and the per-row residual assignment — is covered only by that one golden string. The
"fewer than 3 landmarks" and "no stage coordinates yet" branches are not exercised: the fixture session
always has a complete fit.

---

## 2026-07-10 — The laser-spot physics promoted to methods (pure helpers; the computed value is guarded)

**What.** Converted the three pure helpers that compute the illuminated spot on the sample:
`_laser_na()` (reads the objective's numerical aperture from its field), `_laser_spot_diam_um()` (the
diffraction-limited spot diameter, 1.22·λ/NA), and `_laser_spot_radius_px()` (that radius expressed in
bright-field pixels using the fitted `um_per_px`). Two locals were promoted: the NA field, and `_laser_nm`,
the excitation wavelength read from config. `open()` 4,313 → 4,295 lines.

**Why it matters despite being small.** These three produce a *physical* number that is displayed to the
operator and drawn as the laser circle over each targeted cell, and the same quantity is what a future
PSF-weighted single-cell purity score would be built on. Nothing here writes acquisition data, but a wrong
value would misrepresent the measured spot size, which is the kind of number that ends up in a methods
section unexamined.

**Verification.** All three were proved AST-identical by the converter itself, which now performs that check
inline and aborts on any difference. Beyond that, I checked — rather than assumed — that the computed value
is actually pinned: the `targeting_setup` tree golden contains the literal string
`532 nm spot Ø 1.30 µm  (1.7 px)`. That is the real output of all three functions chained together, and it
reconciles with the physics: 1.22 × 0.532 µm / 0.50 = 1.298 µm, and 1.30 µm ÷ 0.765 µm/px = 1.7 px, where
0.765 µm/px is the calibration implied by the session's own landmark fit (2.21 µm over 2.9 px).

I then mutation-tested that claim by binding `self._laser_nm` to 405 nm instead of the config's 532 nm — a
wrong excitation wavelength, which would silently rescale every reported spot size. The dangling-globals
guard and the `self._x` existence guard **both stay green**: the attribute exists, it simply holds the wrong
number. Only the tree golden fails. Full suite 683 passed / 10 skipped; golden 27 passed.

*Verification calibration.* What is guarded is the value produced for **this** session's NA (0.50) and
calibration, at 532 nm — which is the only excitation this instrument uses. The `NA is invalid → None`
branches, and the "run fit for px" path taken when no calibration exists yet, are exercised by neither the
golden nor a unit test; they are reached only from UI states the fixture session never occupies.

---

## 2026-07-10 — The band-result ingest promoted to a method, and how it was proved without a WITec fixture

**What.** Converted `_set_band_results(res)`, the point at which a merged band result becomes the **active
Raman analysis source**: it stores the result, increments a monotonic generation counter, mints the token
Explore keys its rebuild on, and refreshes the spectral viewer. Every band-result load — per-band or bulk —
funnels through it, so it is the ingest that feeds the group statistics, the cell map, and the ML dataset.
`open()` 4,338 → 4,313 lines.

**The verification problem, and how it was solved honestly.** By the rule I have been applying — decide the
proof by what a function *writes* — this needed a real before/after. But it cannot be reached without input:
its only callers are the two WITec loaders, and **this repository contains no raw WITec export** (`data/`
holds zero `.csv`/`.txt` files; the session bundles the already-merged `band_results.npz`, not the exports it
was merged from). I logged that as a blocker rather than convert it quietly.

Fabricating a WITec file would have produced a green proof over invented numbers, which is worth nothing.
Instead the driver clicks the **real** *"Load band results…"* button with the file dialog answered
non-interactively, and injects the session's **own real `MergedResult`** — read from its own
`band_results.npz` by the real `read_merged_npz` — at the `pointlist_results.merge_band_results` boundary.
No value is invented: the spectra are the genuinely acquired ones. What executes for real is the loader
logic and `_set_band_results` itself.

**Result.** Identical across a `git worktree` at the pre-change commit and the converted tree: the
generation counter advances 0 → 1, the rebuild token is `bandresults:live:1:2051`, the injected result *is*
the active analysis source, and the merged content hashes match — per-cell mean spectra (2,051 × 1,024)
`6abb75ba…`, and 2,051 per-point sub-spectra entries `3a9c2040…`. That spectra hash is the same one the
`save_session` golden independently pins for this session's bundled `band_results.npz`, which is a pleasing
cross-check: two different code paths, two different fingerprint helpers, one number.

The fingerprint is now a permanent `set_band_results` golden. Blessed, re-run unblessed to confirm it
guards, and mutation-tested by removing the `+ 1` from the generation counter. That mutation is precisely
the bug the function's own docstring warns about — a token that does not change means Explore's
`_maybe_autobuild` skips the rebuild and **keeps displaying the previous session's spectra**. The
dangling-globals and `self._x` guards stay green; only this golden fails.

*Verification calibration.* What is proved is that the ingest — storing the result, advancing the
generation, minting the token, making it active — is unchanged, on real acquired spectra, through the real
button. What is **not** exercised is the WITec *parsing* branch (`read_pointlist_result` /
`merge_band_results`), because it was deliberately replaced by the injection; that parser has its own 25
unit tests in `test_pointlist_results.py`. `_load_band_result`, the per-band wrapper that calls the parser
and then this method, remains unconverted and blocked on the same missing fixture. One real WITec band
export placed in `data/targeting/fixtures/` would close that, and two other verification gaps with it.

---

## 2026-07-10 — The manual cell-exclusion chain promoted to methods; the audit trail proved byte-identical

**What.** Converted the three closures behind manual cell exclusion — `_ensure_exclusion_log` (creates the
audit CSV, migrating an older narrower header in place), `_append_exclusion_log` (writes one row per
action), and `_toggle_cell_exclusion` (hit-tests a click against cell outlines, flips the cell's excluded
flag, recomputes spatial gates, and appends the audit row). `open()` 4,447 → 4,338 lines. No widget
promotions were needed at all: the three read only `_state`, each other, and one module.

**Why this needed a real proof.** Excluding a cell is a scientific act. The cell drops out of *all*
downstream analysis through the `analysis_ingest` choke-point, and the audit trail is what makes that
defensible: each row records the cell id, its position and area, the action, the reason, **whether the cell
had already been measured on the microscope**, and by whom and when. If a refactor silently changed which
cell a click selects, or what the log records, the loss would be invisible and permanent.

**Verification.** The exclusion path is deterministic, so it earned a genuine before/after. A driver boots
the real application offscreen against the real session, turns on exclude mode, and fires a **real**
`sigMouseClicked` at a deterministically chosen cell — the lowest id not already excluded — so that the
actual `_on_plot_mouse_clicked` → `CanvasClickDispatcher` → `_click_exclude` → `_toggle_cell_exclusion` →
`_append_exclusion_log` chain executes. It ran against a `git worktree` at the pre-change commit and then
against the converted tree.

The result is identical on both sides: cell **34** at (3415.8, 1160.9) px, area 5,831 px, excluded with
reason `manual`, `was_measured=false`; the excluded set went 1,138 → 1,139; and the audit-log rows hash to
`8898201b…` before and after. The two inherently volatile columns, `timestamp` and `user`, are excluded from
the fingerprint — they are wall-clock and machine identity, not behaviour.

That fingerprint is now a permanent `exclude_cell` golden scenario carrying the same `8898201b…` hash, so
the guard pins exactly the value the proof established. It was blessed, re-run unblessed to confirm it
guards, and mutation-tested: changing the recorded reason from `manual` to `auto` — an audit trail that lies
about who excluded the cell — leaves the dangling-globals and `self._x` guards **green** and fails only this
golden. A guard-the-guard test additionally asserts the click actually excluded a cell, that exactly one new
cell was excluded, that a row was written, and that the `was_measured` column still exists.

*A guard caught a real mistake mid-conversion.* On the first attempt I rewrote the module alias `_elog` to
`self._elog` as though it were a widget. Nothing assigns `self._elog`, so every call would have raised
`AttributeError` the moment a user excluded a cell. The dangling-globals guard passed — the name resolves —
and only `test_self_attrs_exist` caught it, naming `targeting_window.py:2994 TargetingWindow.self._elog`.
That test was written three days ago for exactly this failure mode. A module belongs in an in-method import,
not an instance attribute.

*Verification calibration.* What is proved is that one manual exclusion, on the real session, through the
real click dispatcher, produces an identical audit row and identical excluded-cell set. The *restore* branch
(clicking an already-excluded cell to un-exclude it, which also recomputes spatial gates and may find the
cell still gated out by a polygon) is exercised by neither the proof nor the golden — the scenario performs
one exclusion, not a round trip. The log-migration path in `_ensure_exclusion_log`, which rewrites an older
narrower header, is covered by `exclusion_log.py`'s own unit tests rather than here.

---

## 2026-07-10 — Nucleus segmentation promoted to a method; why this one gets no before/after proof

**What.** Converted `_on_segment_nuclei`, the handler that runs aiSEGcell over the bright field to produce a
nucleus probability map, thresholds it into a nucleus mask, and computes per-cell nucleus coverage. It is
the last node of the nucleus cluster; its four dependencies were converted in the two preceding increments.
`open()` 4,632 → 4,518 lines — 7,279 → 4,518 since the audit began.

**A design decision worth recording.** `_NucSegSignals`, a small `QObject` subclass carrying the worker
thread's completion signal, is *defined inside* `open()`, and its base class is imported lazily so that the
Qt import cost is not paid at module import. Two tempting moves were both wrong. Lifting the class to module
scope would force `qtpy` to be imported when `targeting_window` is imported, undoing deliberate startup
work. Moving the class definition *into* the method would rebuild the class object on every click — harmless
in practice, but a real behavioural change. Instead the **class object itself** is promoted to an instance
attribute at its definition site, exactly as a widget would be: constructed once, in `open()`, and read as
`self._NucSegSignals` from the method. The lazy import is preserved and the body stays identical.

**Verification, and its honest limits.** I did not run a before/after comparison of this function's output,
of the kind I ran for the session save and the fluorescence readouts. The conversion is instead established
by proving the method body AST-identical to the closure it replaced (no statement, constant or branch
changed), by the dangling-globals guard (every call site rewired), by the `self._x` existence guard (every
promoted attribute defined), and by the golden render of the loaded session. The full suite (673) and all
23 golden scenarios pass.

*Verification calibration — corrected after review, and the correction matters.* My first draft of this
entry made two claims that do not survive checking, and both are recorded here rather than quietly edited
away.

First, I wrote that the golden "exercises the nucleus overlay, outlines **and per-cell coverage status**."
The coverage-status clause is **false**. `nucleus_cell_status` is `null` in
`gui_golden/save_session_fingerprint.json`; the golden loads a session whose nucleus mask is already stored,
round-trips that mask (its bytes *are* content-hashed) and renders it — it never calls
`segment_nuclei_prob`, never recomputes `coverage_two_pass`, and never populates `nucleus_cell_status`. This
number is not incidental: it drives *"exclude cells with no nucleus"*, which removes cells from **all**
downstream analysis, and it underpins the paired nuclear-vs-cytoplasm Raman test. What genuinely guards it
is `src/test_nucleus_seg.py::test_coverage_two_pass_auto_relaxed_none` and `…_empty_cellids`, which pin a
fixed synthetic probability map and label image at the same `hi=0.5, lo=0.3` thresholds the handler passes.
Those tests predate this refactor; this increment added no new guard, and saying otherwise overstated the
net.

Second, I justified skipping the before/after as "inherent to a nondeterministic model." That is too strong.
`nucleus_seg.segment_nuclei_prob` runs the network in `.eval()` mode under `torch.no_grad()`, so there is no
dropout and no sampling in the forward pass; on **CPU the forward is already bit-deterministic**, and the
GPU's cuDNN kernel-selection nondeterminism is controllable with the standard flags (`manual_seed`,
`use_deterministic_algorithms`, `cudnn.deterministic`), none of which this module currently sets. So a
reproducible before/after **is** achievable by forcing `device="cpu"`. The decision to skip it still stands,
but for the right reason: re-running a 158 MB checkpoint over a 191-megapixel tiled inference buys almost
nothing over AST body-identity for a rewrite that touches no numerics. **Feasible but low-value and costly**
— not impossible.

What remains genuinely unguarded, stated plainly: nothing pins that `_on_segment_nuclei` passes the correct
labels, cell ids and thresholds *into* `coverage_two_pass` (body-identity covers it for this mechanical
rewrite, but would not cover a future edit), and the no-cells fallback `_mask = _prob >= 0.5` has no test.
Both are recorded on the roadmap. Thresholds are fixed constants, not data-dependent, and this cluster
introduces no RNG.

---

## 2026-07-10 — Per-cell fluorescence readouts promoted to a method, proved byte-identical, and now permanently guarded

**What.** Converted `_on_compute_readouts` — the handler behind *Compute per-cell readouts* — into a
`TargetingWindow` method. It measures, for every segmented cell, the mean fluorescence intensity inside
that cell's outline, optionally applies a per-image flat-field correction, and stores the result keyed by
the stable channel id (the plane index) rather than the mutable channel name. `open()` 4,842 → 4,781.

**Why this one needed a real proof.** These readouts are not decoration. The FL gate thresholds on them,
and the gate decides which cells enter the WITec point list — so a silent change here changes *which cells
get measured on the microscope*. Both widgets it reads (`chk_flatfield`, `ff_method_combo`) were already
instance attributes from the save-session work, so the conversion needed only an in-method
`import fl_channels as _flc`. But the risk is not in the code text; it is in whether `self._chk_flatfield`
is genuinely the flat-field checkbox. An AST proof cannot see that.

**Verification.** The computation is pure NumPy/SciPy (polygon means, a flat-field fit) with no RNG, so it
is deterministically re-runnable and a genuine before/after proof was possible — unlike the segmentation
paths, where I will not fake one. I checked out a `git worktree` at the pre-change commit, booted the real
application offscreen against the real session on each tree, cleared the session's stored readouts so that
what was measured was what the click *computed* rather than what the bundle carried, drove the actual
button, and hashed the full `(cell_id, channel, value)` table.

The result is byte-identical: **6,422 per-cell readouts** (7 NaN, range 7,563.87 – 66,565.79 intensity
units), SHA-256 `f3f26af7…` before and after.

That fingerprint is now a permanent `compute_readouts` golden scenario, and its committed hash is the same
`f3f26af7…` the worktree comparison produced — so the guard pins exactly the value the proof established.
Blessed, then re-run unblessed to confirm it guards. Mutation-tested by binding `self._chk_flatfield` to a
different checkbox, which silently skips the flat-field correction: the dangling-globals guard and the
`self._x` existence guard **both stay green** — the attribute exists, it is simply the wrong widget — and
only the readouts golden fails. It also carries a guard-the-guard test asserting the click produced more
than a thousand readouts, so a no-op (no FL stack, no intensity channel configured) cannot quietly pin an
empty table.

Full suite 673 passed / 10 skipped; golden 21 → 23 passed.

*Verification calibration.* What is proved is that this refactor changed no readout value, on the real
session, through the real button, for the one FL channel that session carries (`Live&Dead`, plane 0) with
flat-field on and method `local`. The other flat-field method (`global`) and the multi-channel case are
exercised by neither the proof nor the golden — the session has a single intensity channel. The underlying
math in `fl_channels` was not touched and has its own unit tests.

---

## 2026-07-10 — Zoom level-of-detail promoted to methods, and the crop it performs is now guarded (internal refactor; data unchanged)

**What.** Converted the `_lod_update` cluster — `_lod_update_single` and `_lod_update` — into methods.
These implement the bright-field level-of-detail compositing: when you zoom past a threshold on a
gigapixel mosaic, the visible region is cropped out of the full-resolution array and drawn over the
downsampled overview, so native pixels show through. Three locals were promoted: the two pyqtgraph image
items and `_lod_detail_region`, a small dict that caches the currently-loaded crop box and is only ever
mutated in place, never rebound, so the identity seam holds. `open()` 5,019 → 4,901 lines.

**No scientific data is touched.** This is display only: it changes which pixels are drawn on screen at a
given zoom, never what is measured, exported, or saved. Both method bodies were proved AST-identical to
the closures they replaced.

**A gap found while verifying, and closed.** `_lod_update_single` only crops when the view is zoomed in
past a threshold. Every existing golden renders at the default full view, where the function takes its
*zoomed-out* branch and simply clears the detail layer — so the crop, which is the entire substance of
the function, was never exercised by any test. Rather than note this and move on, I added a `zoom_lod`
golden scenario that zooms the real viewport to a fixed 1/40th-width window and pins what lands on the
canvas: every image item's z-order, visibility, bounding rectangle, array shape and a SHA-256 of its
pixels. It confirms the crop genuinely runs (the detail item carries a 722 × 675 array against the
4432 × 4792 overview).

**Methodological point carried over from the previous entry.** The scenario finds the image items by
walking the pyqtgraph ViewBox, *not* by reading `self._bf_detail`. That is deliberate. An AST proof cannot
show that `self._bf_detail` is the item the builder created, so a guard that reached for the attribute
would be testing itself. Walking the scene tests the binding as well as the arithmetic. Verified by
mutation: binding `self._bf_detail = _bf_item` (so the crop is drawn into the overview item) leaves the
dangling-globals guard and the `self._x` existence guard **both green** — the attribute exists, it is
merely wrong — and fails only the new golden.

**Verification.** AST body-identity for both methods; syntax; dangling-globals guard; `self._x` guard;
zero bare call sites; the `zoom_lod` golden blessed, then re-run unblessed to confirm it guards, and
mutation-tested as above. Full suite 673 passed / 10 skipped; golden 19 → 21 passed.

*Verification calibration.* The crop's *pixel content* is now pinned by hash, but only at one zoom level
and one viewport size. The pan-margin optimisation (a re-crop is skipped while the viewport stays inside
the already-loaded box) is exercised implicitly, not asserted. Nothing here affects measured data, so the
bar is deliberately lower than for the acquisition and save paths.

---

## 2026-07-10 — Session save promoted to a method, proved output-identical; and PCA turns out not to be bit-reproducible

**What.** Converted `_save_session` — a 274-line closure, the largest remaining in
`TargetingWindow.open()` — into a method. It is the function that assembles the session manifest, i.e.
every acquisition parameter the app records: pixel size, points per cell, blank count, laser power,
integration time, accumulations, objective, focal tile size, and the artifact list bundled into the zip.
Eleven locals were promoted to instance attributes and `_SESSION_SCHEMA_VERSION` was lifted to module
scope. `open()` 5,283 → 5,019 lines (7,279 → 5,019 since the audit).

**Methodological decision — why a byte-identity proof was required here.** Unlike the leaf conversions,
this function *produces scientific metadata*. An AST comparison can prove the code is unchanged, but it
cannot prove that `self._pxsz_spin` is the same object as the `pxsz_spin` it replaced. A promotion that
bound the wrong widget would compile, pass every structural guard, and silently write a wrong laser power
or a wrong accumulation count into every session saved thereafter — a fault that would surface only in a
methods section, months later.

So the save path was proved end-to-end. A driver boots the real application offscreen, loads the real
session, answers the file dialog non-interactively, and drives the **real** Save Session entry point,
intercepting the write to capture the `data` dictionary that `_save_session` hands to
`session_io.write_session_zip`. That dictionary *is* the output of the function under refactor; the zip
is a deterministic function of it and of `session_io`, which was not touched. (The zip itself can never
be byte-compared: it embeds file mtimes and a `created` timestamp.) The driver was run against a
`git worktree` checked out at the pre-change commit, then against the converted tree, and the two
fingerprints compared.

**An unexpected finding: PCA is not bit-reproducible.** The before/after fingerprints did **not** match —
`results_snapshot` and `results_csv` differed. Rather than assume the refactor was at fault, I ran the
*unchanged* pre-change tree a second time as a control. It produced exactly the same set of differing
fields. Nothing was attributable to the conversion.

The differing fields are `pca` and `pca_var` only. Running identical code on identical input, PC1/PC2 move
by up to **6.2 × 10⁻¹⁵ absolute** (worst relative deviation 2.4 × 10⁻¹⁰, inflated because some scores sit
near zero) — the signature of a threaded or randomized SVD, not of a logic difference. Everything else in
the snapshot is bit-identical across runs: `band_a`, `band_b`, `area`, `ids`, `group`, and
`cluster_kmeans3`.

**Corrected after review (same day).** My first draft of this entry said "no statistical test consumes
them," and stopped there. That is true but understates the exposure, and the reviewer was right to push on
it. `cluster_kmeans3` is not merely a display artifact: it is a **per-cell label exported to `results.csv`
and stored in the session**, and it is computed by `KMeans.fit_predict` on the PCA coordinates
(`results_snapshot.py:64`). K-means itself is seeded (`random_state=42`), and the labels came out
bit-identical across every run I measured — but they are stable *because measured on this dataset*, not
stable *by construction*. A cell sitting near a cluster boundary could flip on a 1e-15 coordinate change.
The root cause is narrower than I first wrote: **`PCA` is instantiated without `random_state`**
(`results_snapshot.py:57`, `napari_explorer.py:1011`), and at 2,051 cells × 1,024 wavenumbers with 10
components scikit-learn selects the *randomized* SVD solver, which consumes that seed. The residual ~1e-15
after seeding is BLAS reduction order, so an exact fix needs both the seed and a pinned thread count.

**The practical consequence, stated accurately:** the PC1/PC2 coordinates stored in `results.csv` /
`results.npz` are reproducible only to ~1e-15, and the k-means labels derived from them are reproducible in
practice but not guaranteed. No permutation test, no per-wavenumber statistic, and no WITec export consumes
either. A paper should not claim exact reproducibility of the PCA scatter or of the cluster labels until
`random_state` is pinned. That is now an explicit roadmap item (P3), not a change made here — it alters
numeric output and belongs in its own verified increment.

**Verification.** With the PCA-bearing caches excluded (they are recomputable, and their nondeterminism is
now measured rather than assumed), the before/after fingerprints are **identical**: 27 data keys, the full
manifest, `band_results` with 2,051 cell ids and a (2051, 1024) spectra matrix hashed byte-for-byte,
labels, both nucleus masks, gates, polygons, blanks. The conversion is also AST body-identical against the
pre-change file. A permanent `save_session` golden scenario now guards this path: it drives the real Save
button and pins the assembled `data`. Blessed, then re-run twice without blessing to confirm it both
guards and does not flake on the PCA noise. I then mutation-tested it by binding `self._accum_spin` to the
wrong widget: the dangling-globals guard and the `self._x` existence guard **both still pass** — the
attribute exists, it is merely wrong — and only the new golden fails. That is exactly the class of error
this proof was built to catch. Full suite 673 passed / 10 skipped; golden 17 passed.

*Verification calibration.* What is proved is that the `data` dict handed to the writer is unchanged, on
the real session, through the real UI entry point. What is *not* re-proved is `session_io`'s writer itself
(untouched, and separately tested for a byte-exact save→load round-trip). The `save_session` golden
intercepts the write rather than producing a 1.65 GB zip, so it guards what `_save_session` assembles, not
the final archive bytes.

---

## 2026-07-10 — Targeting window: the three `_save_session` leaves promoted to methods (internal refactor; data unchanged)

**What.** Continued the Phase-B decomposition of `TargetingWindow.open()` by converting the three leaf
closures the session-save cluster depends on: `_sessions_dir` (the folder session bundles are written to and
read from), `_write_session_zip` (a three-line delegator to `session_io.write_session_zip`), and
`_show_loading` (the modal busy dialog shown while a long save/load runs on a worker thread). `open()`
5,335 → 5,283 lines.

**Why these three first.** `_save_session` itself is a 274-line closure over 29 locals and it assembles the
session manifest — that is, scientific metadata. It therefore needs a genuine before/after byte-identity
proof, which is expensive. Its three dependencies carry no scientific logic at all, so they can be landed
cheaply and independently, shrinking the remaining conversion. `_show_loading` is shared with the *load*
path too, and its counterpart `_hide_loading` was already a method — converting it restores the pair.

**Methodological decision — nothing about the saved data changes.** No science logic moved. Every widget
these closures read (`root`, `central`, `viewer`, `_state`) was **already** an instance attribute from
earlier increments, so the conversion was a pure name rewrite plus two in-method imports. The one
substantive edit was moving `from qtpy.QtCore import Qt` *inside* `_show_loading`'s `try` block: the
converter places injected imports after the docstring, which would have let an import failure escape a
function whose entire contract is that a missing progress indicator never blocks the load.

**Verification.** All three were proved **body-identical at the AST level** against the pre-conversion file:
each converted method was parsed, its `self._x` accesses mapped back to the original bare names, the injected
imports removed, `self` dropped from the signature, and the resulting tree compared to the original closure's
via `ast.dump`. The only residual differences were docstring continuation-line indentation, which necessarily
changes when a closure at 8 spaces becomes a method at 4. Also: syntax parses; the dangling-globals guard is
clean; the new `self._x` existence guard passes (its first real exercise — it confirms `self._root`,
`self._central`, `self._viewer` all exist, which is exactly the class of mistake it was built to catch); grep
proves zero bare call sites remain, the only surviving mentions of these names being inside comments. Full
suite 673 passed / 10 skipped; golden 16 passed.

*Verification calibration.* This increment does **not** carry a before/after byte-identity proof of a written
session zip, and does not need one: the only converted function on the save path is `_write_session_zip`,
whose entire body is `return _sio.write_session_zip(data)` — it contains no logic, and `session_io` was not
touched. The real save logic (manifest assembly, artifact list, incremental writer) is untouched. The
byte-identity proof belongs to the **next** increment, which converts `_save_session` itself; that one does
assemble the manifest and will be proved against a session zip written before the change, comparing
per-entry SHA-256 and the manifest with its `created` timestamp excluded.

---

## 2026-07-10 — The embedding cache could serve a UMAP computed from different spectra (fixed)

**Motivation.** Auditing whether a saved session is self-contained, I found that `read_session` writes the
session's bundled `results_embeddings.npz` into a single **project-wide** file,
`processed_dir/results_embeddings_cache.npz` — not a per-session one. Open a session that carries no cache
and the *previous* session's file simply stays there. Whether that matters is decided entirely by the cache
key, so I read it. It was not sound.

**The defect.** A cached embedding was keyed by `f"{method}__{params}__{data_fingerprint(spec)}"`, and
`data_fingerprint` was `md5(shape + spec.tobytes()[:512])`. Five hundred and twelve bytes of a float32
matrix is **128 values — the leading wavenumbers of the first cell, and nothing else.** On a real session
(5,277 cells × 1,600 wavenumbers, 33.8 MB) the fingerprint inspected 0.0015% of the data. Any change
confined to cells after the first therefore left the shape *and* the leading bytes identical, so the key
matched and the Results tab returned the **stored coordinates of a different spectra matrix**. I confirmed
this rather than inferring it: two matrices differing in every cell but the first produce byte-identical
keys (`umap__n_neighbors=15_min_dist=0.1__2f7711d9ab1554e6`).

This is not a contrived input. Re-merging a banded acquisition in which band 1 was unchanged and later
bands were re-acquired produces exactly that pattern — same cell count, same first cell, different spectra.
And because the cache file is shared across sessions rather than scoped to one, the stale hit could cross
from one session into another. The same fingerprint doubles as the background precompute's staleness token
(`napari_explorer.py:772`), so a genuinely new dataset could also be mistaken for the run already in
flight, suppressing the recompute. One weak hash, two ways to display coordinates that do not belong to
the spectra on screen.

The old fingerprint's docstring said hashing the whole matrix was too slow and that it "MUST stay stable —
existing on-disk caches are keyed by it." Both halves of that reasoning were wrong. Stability is the wrong
invariant to protect: what must hold is that *different spectra produce different keys*. And the cost is
not real — I measured SHA-256 over the full 33.8 MB matrix at **7.7 ms**, against the 5–30 s UMAP fit the
cache exists to avoid.

**What was implemented.** `data_fingerprint` now hashes the full array — dtype (so float32 and float64 do
not collide), shape, and every byte, via a zero-copy `memoryview`. It carries a scheme tag (`v2-…`) so keys
written under the old definition are structurally unmatchable rather than silently colliding, and
`save_embedding` evicts them on the next write. **Existing on-disk caches are invalidated by design.** The
practical consequence for the first session opened after this change is one recomputation of UMAP/t-SNE,
which is the correct trade: cached coordinates are recomputable, silently wrong ones are not detectable.

**Methodological consequence — worth stating plainly.** Any UMAP or t-SNE figure produced from a session
that was re-merged (or opened after a different session) *could* have displayed coordinates computed from
other spectra. The cluster structure would look plausible, because it *is* a real embedding — of the wrong
matrix. Nothing about the underlying spectra, gating, statistics or exports was ever affected; the fault
was confined to the cached 2-D coordinates shown in the Results/Clustering tab. **Any UMAP/t-SNE figure
already exported from this app should be regenerated once, now that the cache invalidates correctly.** The
permutation tests, per-wavenumber statistics and WITec exports never consulted this cache and are unchanged.

**Verification.** `src/test_embedding_cache.py` gains a regression guard,
`test_fingerprint_sees_a_change_beyond_the_first_512_bytes`, which constructs the exact collision above and
asserts the keys now differ. I mutation-tested it: restoring the v1 hashing body (keeping the scheme tag,
so only the hashing weakness is under test) turns that one test red and leaves the other 13 green — the
guard isolates the defect rather than merely detecting change. Also pinned: dtype sensitivity, shape
sensitivity under identical bytes, contiguity invariance (a non-contiguous view must key as its own copy),
the scheme tag, that a legacy v1 entry can never be served, and that saving evicts legacy entries while
preserving other methods' current ones. Full suite 666 → 673 passed / 10 skipped; golden 16 passed.

*Verification calibration.* The old fixtures could not have caught this: the test asserting the fingerprint
was "stable and sensitive" used a 3×4 array of 96 bytes, which sits entirely inside the 512-byte window, so
it looked sensitive only because the window happened to cover the whole array. The new fixtures are
realistically shaped for that reason. What is proven is the key-level property (different spectra ⇒
different keys) at the `embedding_cache` API. What is *not* directly asserted is the end-to-end GUI path —
no golden scenario renders the Results/Clustering tab, so the fix is verified at the unit boundary plus the
one caller (`napari_explorer.py:772`) that consumes the fingerprint only for equality. Session-scoping the
cache file remains open and is now a P0 item in `docs/CODEBASE_HEALTH.md`; with a full-array fingerprint
the sharing is no longer a *correctness* problem, only a hygiene one.

---

## 2026-07-10 — Session loads leaked 337 GB of temp images; the extracts now have a managed lifetime

**Motivation.** A routine test run died with `OSError: [Errno 28] No space left on device`. The system
drive had 115 MB free of 952 GB. The cause was not the test: `%TEMP%` held **476 orphaned `tmp*.tif`
files totalling 337 GB**, the oldest dating to 3 July. Every one had been written by this application.
This belongs in the notebook rather than in a housekeeping note, because a full disk does not announce
itself as a disk problem — it surfaces as an unrelated component failing to write, and any acquisition or
export running when the drive filled would have failed the same way.

**What was wrong.** `session_io.read_session()` extracts five artifacts out of the session `.zip` to real
files on disk — the bright-field mosaic, the fluorescence stack, `point_list.csv`, `scan.csv`, and the
banded-Raman `.npz` — because the image decoders and the apply half read them from a path. All five were
created with `tempfile.NamedTemporaryFile(delete=False)` and **never removed**. A full-resolution BF
mosaic is ~700 MB, so each session opened cost roughly a gigabyte, permanently. A file census confirmed
the mechanism exactly: 401 orphaned `.png` (bright fields stored as PNG), 223 `.csv` (the point list and
the scan, two per load), 196 `.npz` (band results), plus the `.tif` mosaics — every extract site, leaking.

**The decision that shaped the fix.** The obvious repair — unlink the temps when `read_session` returns —
is wrong, and quietly so. `write_session_zip()` re-opens `bf_path` and `fl_path` to re-embed the
*original* bytes when a session is saved. It must, because the in-memory bright field is a float32
**grayscale collapse** of the source image (`img.mean(axis=-1)`), which cannot reproduce a colour mosaic.
The extracts therefore have to survive for as long as the session is open; that is *why* they were created
with `delete=False`. The leak is a **lifetime** bug, not a missing `unlink`. This is not a theoretical
distinction: I applied the naive fix and ran the suite, and it passed all 18 pre-existing session tests —
it would have shipped a silent regression in which any *loaded* session could no longer be *saved*.

**What was implemented.** Each load now extracts into its own directory beneath a dedicated scratch root
(`%TEMP%/raman_explorer_sessions/pid<N>_<rand>/`), and four rules bound the lifetime:

- the previous session's directory is dropped by `commit_session_scratch()`, which the apply half calls
  *after* the new bundle has replaced application state — never at the end of the read, which runs on a
  worker thread while the old session is still on screen and still saveable;
- a load that **fails** therefore leaves the still-open session's files intact;
- this process's directories are removed at interpreter exit;
- directories owned by processes that are **no longer running** are swept at the next load, which is what
  reclaims files left behind by a crash or a kill (the 476 orphans were exactly this).

The dedicated root is what makes the sweep safe. Deleting bare `tmp*` files out of the shared system temp
directory could destroy another application's data; a `pid<N>_` directory we created is provably ours. The
liveness predicate `_pid_alive()` deliberately **errs toward "alive"** on every ambiguity — access denied,
an unexpected API failure, a process that exits with code 259 — so a wrong guess can only defer a cleanup,
never delete a running instance's open session.

**Verification.** A new `src/test_session_scratch.py` (16 tests) pins both directions of the bug, which
pull against each other: extracts must not accumulate (commit reclaims the superseded directory, the sweep
reclaims a dead owner's, `atexit` reclaims this process's, and N loads leave at most one session behind),
and extracts must not be dropped early (`test_load_then_save_round_trips_the_extracted_bright_field`).
I mutation-tested that last guard by applying the naive fix in place: the pre-existing suite stayed green
and the new guard went red, which is the evidence that it guards something real. The sweep's blast radius
is pinned too — it must leave foreign filenames untouched. End-to-end, the `atexit` path was confirmed by
observing the scratch root left empty after a full suite run, and by the golden harness (six real app
boots, each loading the real session) completing without growing `%TEMP%`.

*Verification calibration.* What is proven is the lifetime contract and the round-trip of the extracted
bright field, at the `session_io` API. What is exercised but not asserted is the interactive Save-after-
Load path through the GUI: `_apply_session` calls `commit_session_scratch()` and the golden confirms the
load still renders identically, but no test drives Save on a session that was itself loaded. The narrow
window between `read_session` returning on the worker thread and `_apply_session` running on the GUI
thread is *why* the commit lives in the apply half rather than at the end of the read; it is reasoned, not
measured.

**No scientific data is affected.** Nothing about the images, spectra, gating or exports changes: the same
bytes are extracted, decoded, and re-embedded. What changes is that they stop accumulating on disk. The
23 GB of pre-existing orphans from earlier runs were removed by hand; the sweep would have reclaimed them
on the next load in any case.

---

## 2026-07-10 — Targeting window: the band-list cluster promoted to methods, incl. a closure CYCLE (internal refactor; data unchanged)

**What.** Converted the `_refresh_band_list` cluster (5 closures, 141 lines) to `TargetingWindow` methods:
`_update_band_sel_edge` (draws the selected band's outline), `_refresh_band_overlay` (shows/hides the
band-fill image), `_refresh_band_list` (rebuilds the per-band rows: index, set-Z, cell count, status, and a
per-row Export button), `_export_band_from_button` (that button's handler), and `_refresh_band_list_soon`
(a deferred rebuild). Four widgets promoted to instance attributes (`_band_sel_edge_item`,
`_band_overlay_item`, `chk_show_bands`, `band_list`); Qt classes import in-method. `open()` 5,472 → 5,330.

**The interesting part — a dependency CYCLE.** These closures are not a DAG:
`_refresh_band_list_soon → _refresh_band_list → _export_band_from_button → _refresh_band_list_soon`. The
leaf-first converter cannot handle that: whichever you convert first, its method body still calls a sibling
that is a bare closure, which a method cannot see. The cycle was broken by converting
`_refresh_band_list_soon` with an explicit *forward* rewrite of its body call to `self._refresh_band_list` —
safe because Python resolves attributes at call time, and nothing executes between conversions. The
remaining two then converted in ordinary dependency order.

**Methodological decision — no acquisition or science change.** Bodies are identical bar the mechanical
`self.` rebinds. The only acquisition touch is `_export_band_from_button`, which simply delegates to the
unchanged `self._export_one_band(band_idx)` (the per-band WITec CSV writer, already pinned by the
`export_bands` golden) and then refreshes the UI. No band assignment, coordinate, or exported file changed.

**Verification — including a check the dangling guard cannot do.** A missing method reference after this
kind of conversion raises `AttributeError`, not `NameError`, so `test_no_dangling_globals.py` is blind to it
(flagged in the dual review). I therefore ran an explicit audit: every `self._x` referenced outside nested
classes must be either a `TargetingWindow` method or an assigned attribute — **43 methods, 39 attributes,
80 references, zero missing**. (One initial "miss", `_bar_len`, was a false positive: it belongs to the
nested `_ScaleBarROI` class, whose `self` is a different object.) Plus: `symtable` dangling guard clean;
zero bare closure refs; CI ceiling ratcheted 5,472 → 5,330 (value + comment), subscripts unchanged (437);
full suite + GUI golden green — and the `compute_bands` golden scenario *does* render this band list and
overlay after Compute Bands, so these paths are exercised on the real session, not merely built.

## 2026-07-10 — Targeting window: the FL gate-config dialog promoted to a method (internal refactor; data unchanged)

**What.** Converted `_open_gate_dialog` (90 lines, single closure) — the modal dialog that shows a channel's
per-cell readout histogram with a draggable threshold, splitting cells into two named groups (each
exclude/target) and writing `_state['fl']['gates'][cid]` keyed by the stable channel id. Became a
`TargetingWindow` method; Qt classes / `fl_channels` / `numpy` / `pyqtgraph` import in-method, `central` →
`self._central` (already promoted in B2.11). `open()` 5,563 → 5,472.

**Methodological decision — no data change.** Body-identical bar the mechanical `self.` rebinds. This dialog
only *records* the user's gate choice (threshold + group names + exclude/target flags) into `fl.gates`; it
computes no statistic and — as the docstring notes — never modifies the continuous readout `cell['fl'][cid]`
(gating derives labels from it, keyed by the stable plane-index `cid` so a rename can't corrupt it). The
downstream gated-cell selection and export (which consume `fl.gates`) are unchanged and already guarded
(`export_gated`/`export_bands` goldens).

**Verification.** `symtable` dangling-globals guard clean; CI ceiling ratcheted 5,563 → 5,472 (value AND
comment — the B2.13 lesson), subscripts unchanged (437); full suite + GUI golden green. The dialog itself is
modal, so no golden scenario drives it; correctness rests on the eyeballed body-identity + guards.

## 2026-07-10 — Hardened the acquisition-output fingerprints (dual-review findings #2 + #3)

**What + why (verification methodology, no data change).** Two remaining dual-review findings about the
permanent goldens that pin the acquisition/band outputs: (#2) the export fingerprints hashed only the
*sorted* point list, so a future change that kept the same coordinates but reordered them — and a WITec
list's row order IS the stage-visit sequence and blank interleave, which affects background-subtraction
timing — would have gone unnoticed; (#3) the band-plan fingerprint inlined the full per-cell dicts
(`band_cells`, `cell_band`, ~5,000 cell ids), making `band_compute_fingerprint.json` ~600 KB / 16k lines and
un-scalable to the 52k–527k cells this project targets. Fixed both: `_export_fingerprint` now records BOTH a
sorted-rows SHA (catches any coordinate change) and an order-sensitive SHA (catches a reordering);
`_band_plan_fingerprint` now HASHES the per-cell dicts (keeping the scalars, per-band counts, and a small
sample human-readable) — the golden dropped to ~1.9 KB and scales O(1) in cell count.

**Methodological decision.** This is a *guard-quality* change only — no acquisition coordinate, band
assignment, or gated-cell selection changed; the underlying app output is identical (the band/export
equivalence was already proven byte-for-byte earlier). The re-blessed goldens capture the same scientific
content in a scalable, order-sensitive form. This strengthens the reproducibility guarantee for the paper's
acquisition-targeting pipeline (the exported point list is now pinned including its acquisition order).

**Verification.** Re-blessed the compute_bands / export_gated / run_pipeline goldens, then re-ran the full
GUI golden WITHOUT bless to confirm they still guard; full suite green. Test-infrastructure change only —
no `open()` or subscript delta.

## 2026-07-10 — Guarded the per-band WITec export (`_export_one_band`) — dual-review follow-up

**Motivation.** A two-persona review of the B2.7–B2.13 decomposition (senior dev + data scientist; logged in
`docs/planning/refactor/SESSION_LOG.md`) confirmed every converted method is body-identical to its pre-refactor
closure (the data scientist re-derived this by extracting each closure at the pre-change commit and diffing
— only mechanical `self.` rebinds + injected imports). The one substantive gap it surfaced: `_export_one_band`
(B2.10) — which writes each focal band's cells+blanks to a per-band WITec CSV (`<out>_band_NN_z±d.csv`, a
real acquisition file, driven by the "Export all remaining bands" batch loop and the per-band Export button)
— had **no forward regression golden**, unlike the gated/run-pipeline exports.

**What was implemented.** A new `export_bands` GUI-golden scenario: load the real session → Compute Bands →
export **every** band via `_export_one_band` → pin, per written file, its point count + a hash of the point
list. Following the same review's finding #2 (a WITec list's *order* is the stage-visit sequence and blank
interleave, which the earlier sorted-only hashes discarded), the new `_csv_hash` pins **both** a
sorted-rows SHA (catches any coordinate change) **and** an order-sensitive SHA (catches a reordering) — and
indeed band 01's two hashes differ, so the ordering is now genuinely guarded. The scenario reaches the
`TargetingWindow` instance via the already-registered `export_targets` bound method and calls
`_export_one_band` directly, so it avoids the batch button's `_reveal_folder` Explorer side-effect in the
headless run.

**Methodological decision — verification calibration (honest).** `_export_one_band` writes acquisition
coordinates, so equivalence matters. Rather than a fresh before/after worktree run, the equivalence for the
B2.10 conversion was already established — the data-scientist review statically extracted the pre-B2.10
closure and diffed it against the committed method line-by-line and found it body-identical (the strongest
form of the before/after argument). This new golden adds the *forward* net that B2.10 lacked. No acquisition
coordinate changed; the export still calls the same tested pure functions (`_sample_points_for_cell`,
`registration.apply_similarity`, `pointlist_export.write_point_list_csv`) and the same `_live_band_blanks`
re-binning. Also fixed a stale comment the senior-dev review flagged (`_update_dot_sizes()` "defined below"
→ it's a method).

**Verification.** Blessed the `export_bands_fingerprint.json` golden (20 bands, 20 files, compact hashes),
then re-ran WITHOUT bless to confirm it guards; full suite + full GUI golden green; dangling guard clean;
metrics unchanged (test-only change, no `open()` or subscript delta).

## 2026-07-10 — Resolved the `_overlay_pointlist_from_path` dead-code question (deleted); fixed a stale CI ceiling

**The investigation (from the entry below).** B2.12 found `_overlay_pointlist_from_path` uncalled, despite a
NOTE claiming session-load used it. Git history showed the initial commit *did* call it on session load
("6. Point list overlay") and that call vanished in `533aeef` (a blank-targets feature commit). The stale
NOTE plus the preserved data plumbing (sessions still bundle `point_list.csv` and restore `point_list_path`)
initially looked like an accidental regression. **But reading the actual restore code settled it:**
`_restore_point_list` is explicit — `# 6. Point list (path only; no stale overlay — gate workflow draws its
own)` and it deliberately *clears* the target overlay (`_cells_item.setData([], [])`). So dropping the
overlay-on-load was an **intentional design change** (a loaded session no longer re-draws a possibly-stale
exported point list; the current gate/banding workflow draws its own targets), and the helper is genuinely
dead — not a regression. Verdict: **deleted** `_overlay_pointlist_from_path` (78 lines) + the stale NOTE.
This is the right call precisely because I checked the real restore logic before "restoring" an overlay the
design had deliberately removed.

**Methodological note — no scientific/data effect.** The deleted function only *drew* a saved point list on
the bright-field for display; it computed nothing and had no callers, so removing it changes no data and no
current behavior (the overlay was already not shown on load). Sessions still save/restore the point-list
path and bundle the CSV unchanged.

**A correctness fix to the CI guard itself (honest).** While ratcheting, I found the `MAX_FN_LINES` ceiling
in `test_codebase_metrics.py` had been inadvertently left at **6946** from B2.5 through B2.12 — across those
steps I updated the ratchet *history comment* but not the actual ceiling *value*. The test stayed green the
whole time (open() was always well under 6946, so no false pass on real regressions), but the guard was
looser than those commits stated: it would not have caught `open()` regrowing up to 6946. Corrected the
value to the true current length (**5563**), and `MAX_SUBSCRIPTS` 441→**437** (the deleted function held 4
`_state[...]` subscripts). The guard is now actually tight. Net Phase-B decomposition this session:
`open()` **7,279 → 5,563** (23.6% below the audit baseline).

**Verification.** `symtable` dangling-globals guard clean (no reference to the deleted function anywhere);
the tightened metrics guard passes with ceiling == actual; full suite + GUI golden green. The spawned
investigation task was resolved here and dismissed.

## 2026-07-09 — Targeting window: `_overlay_pointlist_from_path` promoted to a method; found to be uncalled (flagged)

**What + finding.** `depgraph.py`'s next target was `_overlay_pointlist_from_path` (75 lines), which projects
a saved `point_list.csv` (stage µm) onto the bright-field overlay via the current landmark calibration. It
became a `TargetingWindow` method (its 2 plot-item deps were already promoted in B2.9; `numpy` imports
in-method, `cfg` → `self._cfg`). `open()` 5,639 → 5,566. **In converting it I found it has no call site
anywhere in `src/` — it is dead code.** A nearby NOTE comment claimed "session-load uses it to draw the
bundled point list," but that is stale: session-load does not call it, and the standalone "Load existing
CSV" button that used to was removed.

**Methodological decision.** This is potentially significant, so it was flagged rather than silently
resolved: either loaded sessions are *supposed* to re-draw their bundled point-list overlay and that call
was dropped by mistake (a silent display regression on acquisition data), or the overlay-on-load is
intentionally gone and this is dead code to delete. I did **not** guess between those — the conversion is
behavior-preserving (dead→dead), the false NOTE was corrected to state the function is currently uncalled,
and a separate investigation task was spawned to decide restore-vs-delete (checking git history for when the
call site disappeared and whether session-load draws the point list another way now).

**Verification.** Body-identical conversion of an uncalled function; `symtable` dangling-globals guard clean;
CI ceiling ratcheted 5,639 → 5,566, subscripts unchanged (441); full suite + GUI golden green. (Being
uncalled, the function itself isn't exercised by any test — which is exactly the finding.)

## 2026-07-09 — Targeting window: the "Segment cells" mosaic cluster promoted to methods (internal refactor; data unchanged)

**Motivation + what.** Continuing the decomposition; `depgraph.py`'s top target was the `_on_segment_mosaic`
cluster (the "Segment cells" button handler + its 2 display helpers, 287 lines). Converted leaf-first to
`TargetingWindow` methods: `_refresh_readouts_indicator` (9 L), `_show_mosaic_cells` (66 L, draws the cell
outlines / exclusion dots / region polygons overlay), and `_on_segment_mosaic` (212 L, runs Cellpose on the
mosaic and rebuilds the cell list + overlay). Twelve widgets/plot-items they read were promoted to instance
attributes (the 7 `_mosaic_*_item` overlay layers, `_sample_pts_item`, `central`, `seg_mosaic_diam`,
`lbl_seg_count`, `lbl_readouts`); `numpy` imports in-method. `open()` 5,915 → 5,639.

**Methodological decisions — segmentation unchanged.** `_on_segment_mosaic` is where the cell set is
produced (Cellpose → mask → per-cell records), which drives everything downstream, so body-preservation
matters. The conversion is body-identical except the mechanical `self._state` / `self._<widget>` rebinds to
the identical objects; the actual segmentation is an unchanged call into the Cellpose model + the same pure
mask→cells conversion, and the overlay drawing calls the same pyqtgraph items (now reached via `self.`).

**Verification — and an honest note on why NO before/after here.** Unlike the export paths (B2.8–B2.10),
this cluster is verified by body-identity + the `symtable` dangling-globals guard + the GUI golden (which
loads the real session and **renders its already-segmented mosaic** through `_show_mosaic_cells`, so the
overlay-drawing path IS exercised on real data) + the full suite — but **not** a before/after re-run of
`_on_segment_mosaic` itself. That is deliberate: re-running Cellpose is slow and not bit-deterministic
(GPU/threading), so a before/after fingerprint of a fresh segmentation would compare two noisy samples and
tell us nothing about the refactor. The refactor does not touch the segmentation computation (same Cellpose
call), only where the surrounding widgets live, and the overlay render is golden-pinned. CI ceiling
ratcheted 5,915 → 5,639, subscripts unchanged (441); full suite + GUI golden green.

## 2026-07-09 — Targeting window: the per-band export helper promoted to a method (internal refactor; data unchanged)

**Motivation + what.** Continuing the decomposition; `depgraph.py`'s top target was `_export_one_band`
(75 lines, standalone). It writes ONE focal band's cells (+ that band's blanks) to a WITec point-list CSV,
named `<out>_band_NN_z±d.csv`, and marks the band exported. It became a `TargetingWindow` method with no
new promotions needed — both widgets it reads (`out_csv_edit`, `pts_per_cell_spin`) were already promoted in
B2.8. `open()` 5,991 → 5,915.

**Methodological decisions — output unchanged.** Body-identical except the mechanical `self._state` /
`self._out_csv_edit` / `self._pts_per_cell_spin` rebinds (same objects) and `self._live_band_blanks(bp)` /
`self._log(...)` (already-converted methods). Every scientific step is an unchanged call to the same tested
pure functions the other export paths use — `_sample_points_for_cell` for point placement,
`registration.apply_similarity` for the pixel→stage map, `pointlist_export.write_point_list_csv` for the
file — and the live-blank re-binning + band-exported bookkeeping are preserved verbatim.

**Verification.** `symtable` dangling-globals guard clean; CI ceiling ratcheted 5,991 → 5,915, subscripts
unchanged (441); full suite + GUI golden green. **Verification calibration (honest):** unlike the
whole-population and gated exports (B2.8/B2.9), this small helper did not get its own before/after driver —
its two widgets are the same ones already proven-promoted in B2.8, and its output machinery
(`write_point_list_csv` / `apply_similarity` / `_sample_points_for_cell` / `_live_band_blanks`) is the same,
separately-verified code the guarded export paths exercise. The conversion is a body-identical rebind over
that already-covered machinery, so the guards above are proportionate; a dedicated per-band-export driver is
noted as available (compute bands → click a band's Export) if this helper is later changed non-mechanically.

## 2026-07-09 — Targeting window: the "Run pipeline" whole-population export promoted to methods + proven output-identical

**Motivation.** Continuing the high-yield decomposition. `depgraph.py` ranked the `_on_run` cluster (the
"Run pipeline" button handler and its 3 helpers, 395 lines) as the next best target. `_on_run` is the
whole-population acquisition path — landmark fit → build a WITec target list from every segmented cell →
write the point-list CSV the microscope acquires — so it got the same before/after proof + permanent guard
as the gated export.

**What was implemented.** Four closures became `TargetingWindow` methods, converted leaf-first:
`_default_cell_diam_px` (default cell diameter from the pixel-size field), `_run_cellpose_setup` (the
segmentation entry point, called only when no segmentation exists), `_update_dot_sizes` (rescales the target
dots on zoom), and `_on_run` itself (368 lines). Five widgets/plot-items it reads were promoted to instance
attributes (`plot`, `_cells_item`, `_blanks_item`, `pxsz_spin`, `blank_spin`); two pure numeric
dot-sizing constants (`_DOT_TARGET_SCREEN_PX`, `_DOT_CELL_FRACTION_CAP`, used only by `_update_dot_sizes`)
were lifted to module scope; `landmarks`/`numpy` import in-method; `cfg` → `self._cfg`. `open()` fell 6,388
→ **5,991** lines — the first time it is under 6,000, and 1,288 lines (17.7%) below the audit baseline.

**Methodological decisions — the exported acquisition coordinates are unchanged.** As with the gated
export, `_on_run` writes the physical point list the instrument drives to, so byte-preservation matters.
On a session that already has a segmentation (the common case), `_on_run` takes its "full-mosaic" branch:
it drops manual + FL-gate-excluded cells, applies the same per-gate `cap_gate_targets` cap as
`_export_gated_targets` (the two paths deliberately emit the same capped set), maps each cell centroid
through the landmark-fit calibration (`landmark_fit.fit_pixel_to_stage` → `registration.apply_similarity`),
and writes via `pointlist_export.write_point_list_csv`. Every one of those is an unchanged call to a tested
pure function; the conversion only rebinds `self._state` / `self._cfg` / `self._<widget>` to the identical
objects.

**Verification — proved output-identical, then guarded.** A headless driver pointed the Output CSV at a
temp file and clicked the real "Run pipeline" button; the written point list was fingerprinted (SHA-256 over
all rows). Run on a **pre-B2.9 worktree** (closures) vs current `HEAD` (methods), the results are
**byte-identical**: same 5,324-point list (cell centroids + blanks), **same SHA-256**. That proves the
refactor changed nothing the instrument would acquire from the whole-population path. Made permanent as a
`run_pipeline` GUI scenario + `run_pipeline_fingerprint.json` golden (JSON-only, as it uses a per-run temp
path). Dangling guard clean; CI ceiling ratcheted 6,388 → 5,991, subscripts unchanged (441); full suite +
GUI golden green; the worktree was removed after the comparison.

## 2026-07-09 — Targeting window: the WITec point-list export promoted to a method + proven output-identical

**Motivation.** Continuing the high-yield decomposition of `targeting_window.open()`. A cost-ranked
dependency analysis (line-yield ÷ conversion-cost) picked `_export_gated_targets` — the function that writes
the **WITec point-list CSV the microscope acquires from** — as the best next target: 199 lines, and (because
its geometry/FL helpers were already converted in B2.7) it now depends on *no* other closures, so it moves
alone. This is the most acquisition-critical path in the file, so it got the same before/after proof + a
permanent guard as the focal-band paths.

**What was implemented.** `_export_gated_targets` became a `TargetingWindow` method; three widgets it reads
(`pts_per_cell_spin`, `focal_tile_spin`, `out_csv_edit`) were promoted to instance attributes at their
creation sites (local kept for the other closures that use them); `landmarks`/`numpy` import in-method;
`cfg` → `self._cfg`. Its nested export helpers (`_exp`, `_exp_combined`, `_write_targets`, `_tnote`) stay
nested, closing over the method's locals. `open()` fell 6,584 → 6,388 lines. The conversion was done with
the `tokenize`/`ast` converter, which for this one had to be hardened: the export is registered in an
ops-dict by *value* (`targeting_shared['export_targets'] = _export_gated_targets`, so the Explore FL-gate
panel can trigger it), not called there — so the converter now rewrites **every** non-attribute reference to
the closure name to `self.…`, not just `NAME(` call sites. A call-only rewrite would have left that
registration pointing at a deleted local (a dangling global that silently breaks the Explore-panel export).

**Methodological decisions — the exported acquisition coordinates are unchanged.** This method produces the
physical point list the Raman instrument drives to, so byte-for-byte preservation matters. The body is
unchanged except the mechanical `self._state` / `self._cfg` / `self._<widget>` rebinds (all to the identical
objects); every scientific step still calls the same tested pure functions — `landmark_fit.fit_pixel_to_stage`
for the pixel→stage calibration, `landmarks.convex_hull_polygon` / `cells_inside_hull` for the trust-region
clip, `fl_channels.resolve_gates` / `cap_gate_targets` for FL gating, `_sample_points_for_cell` for
per-cell point placement, and `pointlist_export.write_point_list_csv` for the file.

**Verification — proved output-identical, then guarded.** A headless driver loaded `Save_Session_21`,
pointed the Output CSV at a temp file, invoked the registered export, and fingerprinted it (the summary
string + a SHA-256 over the full written point list). Run against a **pre-B2.8 worktree** (closure) and
current `HEAD` (method), the results are **byte-identical**: same summary ("exported 23,428 points from
5,277 gated-in cells; 40 blanks; dropped 7 outside the landmark hull; 5 pts/cell"), same 23,467-row point
list, **same SHA-256**. That proves the refactor changed nothing the instrument would acquire. The check was
then made permanent as an `export_gated` GUI scenario + `export_gated_fingerprint.json` golden (parallel to
the `compute_bands` guard), so any future edit that changes the exported coordinates fails a test. Dangling
guard clean; CI ceiling ratcheted 6,584 → 6,388, subscripts unchanged (441); full suite + GUI golden green;
the pre-B2.8 worktree was removed after the comparison.

## 2026-07-09 — Behavioral proof + permanent guard for the focal-band acquisition paths

**Motivation.** The previous entry (B2.7) converted `_compute_band_plan` and `_gated_cells_for_banding`
— the two closures that decide **which cells become acquisition targets** and **how they are assigned to
focal-Z bands for export** — from closures to methods. That entry honestly flagged a gap: the GUI golden
loads a session (which *restores* a stored plan) but never drives the "Compute Bands" click that
*recomputes* it, so those paths weren't behaviorally re-verified. Leaving a science-affecting path
unverified is exactly the failure mode this project guards against, so it was closed rather than documented
as a caveat.

**What was implemented — a before/after equivalence proof, then a permanent regression test.** A headless
driver boots the real app on `Save_Session_21` (which carries 40 focus-Z landmarks, so the full path runs),
switches to Targeting Setup, clicks **Compute bands** (auto-confirming the recompute dialog), and captures
a deterministic fingerprint of the resulting band plan: number of bands, the exact per-band cell-id lists,
the cell→band map, the calibration transform (fingerprinted by applying it to fixed points), and the blank
band-binning. The identical driver was run against a **git worktree checked out at the pre-B2.7 commit**
(where these are still closures) and against current `HEAD` (methods). **The two fingerprints are
byte-identical** — 20 bands, 5,277 cells assigned, same tolerance (2.0 µm), same z₀ (0.45 µm), same
`band_cells`/`cell_band`/`transform`/`band_blanks`. This proves the closure→method refactor changed none of
the acquisition-relevant output on real data.

That check was then made permanent: a `compute_bands` interaction scenario in the GUI harness
(`gui_capture.py`) writes the fingerprint, and a new golden test (`band_compute_fingerprint.json`) pins it.
Unlike the image/tree goldens (which pass as long as a panel *renders*), this pins the **numeric scientific
output**, so any future edit that silently changes band assignment or gated-cell selection fails the test.

**Methodological decisions.** The fingerprint sorts every list/dict and rounds floats, because the band
math is pure (no RNG); it is therefore stable run-to-run, which is what makes the before/after diff a valid
equivalence test rather than a comparison of two noisy samples. The recompute-confirmation dialog is
auto-answered "Yes" in the harness only (never in the app path). No acquisition value was changed; this
entry adds *verification*, not behavior.

**Verification.** Both fingerprint runs completed and returned identical JSON (diffed field-by-field). The
new golden was blessed and then re-run WITHOUT bless to confirm it genuinely passes as a regression guard
(3/3 compute-bands golden tests pass), and the full GUI golden suite stays green. The pre-refactor worktree
was removed after the comparison.

## 2026-07-09 — Targeting window: the focal-band-planning closure cluster promoted to methods (internal refactor; data unchanged)

**Motivation.** With the trivial closure tiers cleared, the remaining `open()` bulk sits in a few large,
entangled closures. A dependency-graph analysis (each closure can become a method only once every closure
it *calls* is a method and every non-closure local it reads is an instance attribute) showed the focal-band
planner `_compute_band_plan` (122 lines) sits atop a small, self-contained cluster of 8 closures — the
highest line-yield target reachable without disturbing the rest of the file.

**What was implemented.** All 8 closures in that cluster became `TargetingWindow` methods, converted
leaf-first: the landmark-geometry helpers `_corner_pts` / `_corner_count` / `_read_stage_pairs`, the
focus-surface fitter `_focus_surface_or_none`, the FL-name helpers `_fl_cid_to_name` / `_fl_label_to_name`,
the gated-cell selector `_gated_cells_for_banding` (61 lines), and `_compute_band_plan` itself. One widget
was promoted to an instance attribute (`band_tol_spin` → `self._band_tol_spin`, the focus-tolerance
spinner). Module dependencies (`landmarks`, `fl_channels`, `numpy`) are imported *inside* each method rather
than hoisted to module scope — this preserves the app's lazy-import startup behavior and matches the
existing method pattern. `open()` fell 6,827 → 6,584 lines (−243), the largest single-step reduction so far.

To do this safely at scale, the conversions were driven by a small **tokenize/ast-based converter** (not
hand-editing): it dedents a closure to a top-level function, inserts `self`, rewrites only the exact
`_state`/widget *name tokens* (so comments and string literals — e.g. a docstring that mentions
`_corner_pts()` — are never corrupted, which a blind text-replace would do), injects the needed imports
after the docstring, and rewires call sites token-by-token. Leaf-first ordering means each dependency was
already a method by the time its callers were converted, so the call rewiring cascaded automatically.

**Methodological decisions — acquisition-affecting code preserved verbatim.** Two of these methods drive
acquisition, so this matters: `_gated_cells_for_banding` selects *which cells become acquisition targets*
(excluded cells dropped, FL target-gates applied and capped, clipped to the landmark hull, mapped to stage
µm), and `_compute_band_plan` assigns those cells (and the placed blank spots) to focal-Z bands and writes
the band plan the WITec export consumes. Both bodies are unchanged except the mechanical `_state` →
`self._state`, `cfg` → `self._cfg`, and `band_tol_spin` → `self._band_tol_spin` rebinds — all pointing at
the identical objects. Every scientific step still calls the same already-unit-tested pure functions
(`landmark_fit.fit_pixel_to_stage`, `registration.apply_similarity`, `fl_channels.resolve_gates` /
`cap_gate_targets`, `landmarks.cells_inside_hull`, `focal_bands.assign_bands` / `band_index_field` /
`bin_blanks_to_bands`) with identical inputs. The band-renumber audit trail (which records to the session
when a tolerance/gate/exclusion change clears per-band export tracking) is preserved exactly. No target
cell, band assignment, blank position, or exported coordinate changed.

**Verification.** Each generated method was eyeballed against its original (confirming body-identity) before
being applied; the converter asserts every token position it edits. The `symtable` dangling-globals guard
stayed clean — so every dependency provably resolves and no call site was missed (a miss becomes an
unresolved global and fails the guard). CI ceiling ratcheted 6,827 → 6,584, subscript count unchanged
(441). Full suite green (**638 passed, 10 skipped**); the offscreen GUI golden matched all 10 on the real
`Save_Session_21`. **Honest boundary:** the golden confirms the app builds and loads the real session
(load restores a stored band plan; it does not *recompute* it), but it does not drive the "Compute Bands"
or gated-export interactions that execute these two methods end-to-end — so their correctness rests on the
verified body-identity plus the fact that the actual computation lives in the separately-tested pure
modules, not on a behavioral golden of those clicks.

## 2026-07-09 — Targeting window: the 2 closures unblocked by the `_log` promotion (internal refactor; data unchanged)

**Motivation.** The previous entry promoted the `_log` status-writer to a method, which removed `_log`
from ~63 closures' free-variable sets. Two of those closures — `_live_band_blanks` and `_ensure_band_fill`
— then read *only* `_state` and `self` (the latter because they call `self._log` / the already-promoted
`self._ensure_band_field`), i.e. everything a method can satisfy. This entry converts them, realizing the
first payoff of the `_log` promotion.

**What was implemented.** Both became `TargetingWindow` methods. `_live_band_blanks(bp)` re-bins the
currently-placed blank spots into the stored focal-band plan at export time (so blanks added after "Compute
Bands" still export, with stable per-blank ids and an out-of-hull flag; on error it falls back to the
compute-time snapshot). `_ensure_band_fill()` builds and caches the two-blue band-fill overlay. Bodies are
unchanged except the mechanical `_state` → `self._state` rebind and the added `self` parameter; the nested
`_from_snapshot()` helper inside `_live_band_blanks` stays nested (it closes over `bp`, not the instance).
The 2 call sites were rewired to `self.…`. `open()` fell 6,940 → 6,828 lines.

**Methodological decisions — the one acquisition-adjacent piece is preserved verbatim.** `_ensure_band_fill`
is pure visualization (overlay colors) — no scientific effect. `_live_band_blanks` *is* acquisition-adjacent:
it decides which blank background spots are written to each band's WITec point list (used later for
background subtraction). Its computation is untouched — the same `registration.apply_similarity` →
`focal_bands.band_index_field` → `bin_blanks_to_bands` pipeline with the same inputs, the same stable-id
`blank_ids.synced` bookkeeping, and the same snapshot fallback on error. `self._state` is the identical
`AppState` object, so the blank ids/sequence it writes back are stored exactly as before. No blank
coordinate, band assignment, or export target changed.

**Verification.** The closure deletion + call-site rewire were done by a script that removes each closure by
its exact signature + indentation span and asserts each call site is rewired exactly once (no hand-retyped
body to introduce a typo). `symtable` then confirmed the `{_state, self}`-reducible tier is empty (both
converted) and the dangling-globals guard stayed clean. CI ceiling ratcheted 6,940 → 6,828, subscripts
unchanged (441). Full suite green (**638 passed, 10 skipped**); the offscreen GUI golden matched all 10 on
the real `Save_Session_21`.

## 2026-07-09 — Targeting window: the status-line writer `_log` promoted to a method (internal refactor; data unchanged)

**Motivation.** After the `_state`-only closures were all converted (entries below), the next tier of
`targeting_window.open()` closures could not move because they read `open()` locals beyond `_state`. A
`symtable` frequency scan of the 197 remaining closures showed the single most-shared local is the GUI
status-line writer **`_log`** (read by 63 closures, called 188 times) — the critical blocker. It is *not*
a Python logger (that is the module-level `_logger`, `raman.targeting`); it is the closure that appends
messages to the Targeting Setup "Status / log" box.

**What was implemented.** `_log` was promoted to a real `TargetingWindow` method, with its one captured
widget promoted alongside it: the status box is now published as `self._status_box` at creation time (before
any deferred handler can fire), and `_log(msg, color=)` became `self._log(msg, color=)` reading
`self._status_box`. All **188 call sites** were rewired from `_log(...)` to `self._log(...)`. Because the
literal substring `_log(` also occurs inside unrelated names (`_ensure_exclusion_log(`,
`_append_region_log(`) and in prose comments, a blind text replace would have corrupted them — so the
rewrite was driven by Python's `tokenize`, editing only the exact `NAME` tokens equal to `_log` used in
call position (never an attribute access, never the `def`, never a comment/string). `open()` fell 6,946 →
6,940 lines; the change's real value is removing `_log` from ~63 closures' free-variable sets (it becomes a
`self` reference), which is a prerequisite for converting those closures next.

**Methodological decisions — no effect on the quantitative/scientific data.** `_log` only writes UI status
text; it computes nothing. `self._status_box` is bound to the *same* `QPlainTextEdit` object the closure
captured, and the method body is byte-identical except `status_box` → `self._status_box`, so every status
message is written exactly as before. No acquisition, gating, band, or FL value is touched. **Honest scope
note:** promoting `_log` immediately unblocked only 2 further closures (`_live_band_blanks`,
`_ensure_band_fill`), not 63 — the rest are entangled with additional locals too. The tier is genuinely
coupled; it needs several shared locals promoted before a wave of closures becomes convertible. `_log` is
the largest single one.

**Verification.** Python `tokenize` census confirmed 188/188 call sites rewired, the method is the sole
`_log` definition, and zero bare `_log(` call tokens remain. The `symtable` dangling-globals guard stayed
clean — critically, a *missed* call site would have become an unresolved global and failed this guard, so
completeness is machine-checked. Full headless suite green (**638 passed, 10 skipped**); CI ceiling
ratcheted 6,946 → 6,940 with the `_state`/`art` subscript count unchanged (441). The offscreen GUI golden
matched all 10 goldens — and this is a *behavioral* check here, not just a static render: the golden loads
the real `Save_Session_21`, whose restore path (`_restore_scan`) calls `self._log` about ten times ("restored
N cells / gates / blanks"), so a pass exercises `self._log`/`self._status_box` on real data. The one thing
the golden does not pin is the exact status *text* (it captures the widget tree, not the log box contents,
which carry non-deterministic paths/counts) — but the write path is body-identical and provably reaches the
same widget object.

## 2026-07-09 — Targeting window: 8 more closures promoted to methods (internal refactor; data unchanged)

**Motivation.** Continuing the same Phase-B decomposition described in the entry just below (converting
`targeting_window.open()`'s nested closures into `TargetingWindow` methods so the acquisition/targeting
code becomes testable and safe to extend). This increment (B2.3) handles the remaining *substantive*
closures whose only free variable is `_state`.

**What was implemented.** Eight more `_state`-only closures — proven by the same `symtable`
free-variable analysis — were lifted out of `open()` into methods, all via the `self._state` identity
seam: `_confirm_band_recompute` (the "recompute will renumber your bands" warning dialog),
`_acq_cells_and_bands` (the per-band cell tally driving the acquisition-time estimate),
`_fl_name_for_index` (the display name for a fluorescence channel plane), `_ensure_band_field` (caches the
coarse band-index field so band re-colouring stays interactive), `_hide_loading` (dismisses/destroys the
progress dialog), `_recompute_spatial_gates` (re-derives each cell's exclusion from the saved
include/exclude gate polygons), `_ensure_blank_labels` (reconstructs the label mask from cell outlines for
the blank-placement safety check), and `_build_blank_targets` (converts placed blank pixels to
stage-coordinate export targets). Every call site inside `open()` — including the higher-fan-in ones
(`_hide_loading` × 9, `_recompute_spatial_gates` × 8) — was rewired to `self.…`. `open()` fell from 7,140
to 6,968 lines (7,197 → 6,968 across both increments today).

**Methodological decisions — no effect on the quantitative/scientific data.** As with B2.2, this is a pure
code-structure change: each body is unchanged except the mechanical `_state` → `self._state` rebind and
the added `self` parameter. The two functions that touch calibrated science —
`_recompute_spatial_gates` (which decides, and therefore which cells' Raman ultimately reaches the
analysis) and `_build_blank_targets` (which places the WITec export targets) — still call the identical
pure helpers (`fl_channels.cells_in_polygon`, `targeting.build_blank_targets`) with identical inputs, and
the exclusion-precedence rule (manual / no-nucleus excludes win and persist over gate-derived ones) is
preserved verbatim. `_recompute_spatial_gates` remains idempotent. No gate math, band-index math,
blank-target coordinate, or FL name changed.

**Verification.** `symtable` dangling-globals guard clean; the CI structural-metrics guard confirmed
`open()` shrank (ceiling ratcheted 7,140 → 6,968) with the `_state`/`art` subscript count unchanged
(441, net-zero — each moved subscript kept its `_state[` form). Full headless suite green (**638 passed,
10 skipped**); the offscreen GUI golden harness re-rendered the real `Save_Session_21` across all four
modes and matched every image + widget-tree golden (10/10), confirming the acquisition UI — including the
band overlay, the blank-placement path, and the progress-dialog lifecycle — behaves identically through
the new methods on real data.

## 2026-07-09 — Targeting window: 3 more closures promoted to methods (internal refactor; data unchanged)

**Motivation.** Continuing the Phase-B decomposition of `targeting_window.open()` — a ~7,200-line
"god-method" holding ~230 nested closures that all share its one mutable scope. Any edit to that scope can
silently affect the 200+ siblings, which makes the acquisition/targeting code untestable and unsafe to
extend. The work shrinks `open()` by converting closures into thin `TargetingWindow` methods, cluster by
cluster, behind the offscreen GUI regression harness.

**What was implemented.** A one-line decomposition *seam* now exposes the runtime `AppState` on the
controller instance (`self._state = _state`, published by identity right after the existing shared-state
publish). Three closures whose only free variable — proven by a `symtable` analysis of `open()` — is
`_state` were then lifted out of `open()` into real methods: `_invalidate_sample_pts_cache` (drops the
sample-point preview cache on a cell-set swap), `_band_index_at_pixel` (maps a bright-field pixel to its
focal-band index via the registration transform), and `_acquired_points_disp` (reconstructs the
per-cell acquired Raman point positions from the band results, optionally labeled nuclear/cytoplasm). Each
now reads `self._state` — the *same* `AppState` object the remaining closures read as `_state`, so the two
styles stay perfectly consistent during the transition. `open()` fell from 7,197 to 7,140 lines.

**Methodological decisions — no effect on the quantitative/scientific data.** This is a pure
code-structure change: the three functions' bodies are unchanged except for the mechanical `_state` →
`self._state` rebinding and the `def foo():` → `def foo(self):` signature. Nothing about how band indices,
acquired-point positions, or the nuclear/cytoplasm labeling are computed is touched — the same inputs
flow through the same registration/reconstruction math. In particular `_band_index_at_pixel` still applies
the identical `apply_similarity` transform and `focal_bands.band_index_field` gate, and
`_acquired_points_disp` still excludes excluded cells (consistent with the ingest choke-point that drops
them from all analysis). The `symtable` free-variable proof is what makes this safe: a closure that reads
only `_state` resolves an instance method's `self._state` identically, so behavior cannot change.

**Verification.** The `symtable` dangling-globals guard stayed clean (no name became unresolvable); the
CI structural-metrics guard confirmed `open()` shrank (ceiling ratcheted 7,197 → 7,140) with the
`_state`/`art` string-subscript count unchanged (net-zero: each moved subscript kept its `_state[` form).
The full headless suite stayed green (**638 passed, 10 skipped**), and — most importantly — the offscreen
GUI golden harness, which boots the real app on a **real saved session** (`Save_Session_21`) and renders
the Targeting / Explore / Results / Help modes, matched every image and widget-tree golden (10/10),
confirming the acquisition UI renders and behaves identically through the new methods on real data.

## 2026-07-09 — Fixed a latent regression that broke multi-point acquisition export

**Motivation.** While preparing the `targeting_window` decomposition (Phase B), a scope analysis
(`symtable`) plus a runtime check found that `_sample_points_for_cell` — the function that expands each
segmented cell into its *N* per-cell acquisition points — was **referenced but never defined** in
`targeting_window`. The E13 refactor (which carved `TargetingWindow` out of `napari_explorer.main()`)
left the function's *definition* behind in `napari_explorer` (where it became dead, unused code) while the
four closures that *call* it moved into `targeting_window`. The result was a dangling global that raises
`NameError` the moment any of those paths runs.

**What was implemented.** Moved `_sample_points_for_cell` from `napari_explorer` (deleted the dead copy)
to `targeting_window` as a module-level function, restoring name resolution for all four call sites. Added
regression tests (`test_targeting_window_helpers.py::TestSamplePointsForCell`) that assert it is defined in
the module and behaves (centre-first ordering; single-centroid fallback for `n≤1` or no outline).

**Methodological decision / effect on the data.** This function is on the **acquisition-export** path, not
just display. Three call sites were affected: the sample-points **preview overlay** (cosmetic), the
**per-band WITec point-list export** `_export_one_band` (the active focal-Z-banding flow — `npts =
pts_per_cell_spin.value()` points per cell), and the legacy **whole-population export** `_exp`. Because the
preview/`_exp` calls sit inside `try/except` the failure was *silent*; the band-export call would surface
as an error. **Consequence to be aware of:** during the window between the E13 extraction and this fix, a
freshly generated multi-point point-list could not be produced by these paths. Raman data acquired *before*
the extraction (which supplied the current band results) is unaffected — those point lists predate the
break. If any point list was generated in the interim, re-verify it has the expected `_p{k}` per-cell
points. This class of bug is exactly what the same-day "loud failure" work (routing every silent
`except: pass` through `app_logging`) is designed to surface going forward.

**Verification.** `symtable` classified the name as an unresolved module global; a runtime
`hasattr(targeting_window, "_sample_points_for_cell")` returned `False` before the fix and `True` after,
with `napari_explorer` correctly no longer exposing it. Unit tests (15 passed), the full suite, and all 10
GUI goldens pass.

**Follow-on — a systematic scan found two more (one FL-gating-affecting).** Because this was clearly a
*class* of bug (extraction/rename leftovers), I wrote a static resolver (`symtable`: a name used as a
global that the module never defines and isn't a builtin is unresolvable) and ran it over all four
window controllers. It found two more silent `NameError`s: **`ch_names`** in `explore_window._build_cells`
(the BF+FL cells-mode builder — the "are there FL readouts?" test referenced an undefined name, so
entering FL-gating mode would raise; fixed to test the built `art["fl"]` dict) and a dead
`_build_from_band_results()` call in `targeting_window` (an ExploreWindow closure; removed — exclusions
still propagate to analysis via the `analysis_ingest` `excluded_ids` choke-point on the next build). The
same scan also caught a *same-day* regression I introduced while delegating the FL-threshold split to
`gating.py` (P0-3): the threshold-*release* branch still referenced the removed `ids`/`finite`/`pos`
locals, which would have `NameError`ed when a user released the stain-threshold line — so `threshold_split`
now returns the negative id-set too and the branch uses it. **Data relevance:** the `ch_names` and
threshold-release paths are both on the FL-gating flow that assigns live/dead groups, so a latent failure
there would silently prevent grouping. All are now fixed, and a permanent guard
(`test_no_dangling_globals.py`) fails the suite if any unresolvable global reference is ever reintroduced.

---

## 2026-07-09 — Data-integrity guard at the analysis choke-point

**Motivation.** Every statistic (the per-wavenumber permutation tests, PCA, gating) is computed from an
in-memory table (`art`) that aligns, row by row, a cell's mean spectrum with its area, fluorescence, and
group label. If that alignment were ever off — spectra rows not matching the cell count, a fluorescence
array of the wrong length, a per-point layer referencing a cell that is not in the table — the analysis
would run without error and report *confidently wrong* significant wavenumbers. Nothing previously
checked it.

**What was implemented.** The single point where the analysis table is built now validates its own
integrity before returning it, and refuses to build a misaligned table (raising a typed error that the
UI surfaces as an explanatory message rather than rendering possibly-wrong results). The check is a set
of cheap alignment assertions (equal lengths across the aligned arrays; per-channel fluorescence arrays
one-per-cell; the per-point layers referencing only cells that exist).

**Methodological decision.** One tempting invariant was deliberately *not* enforced: that a cell's mean
spectrum equals the mean of its individual point spectra. That holds for the raw spectra but not after
preprocessing, because normalization is applied per spectrum (the mean of normalized spectra is not the
normalization of the mean). Enforcing it would raise false alarms, so only the alignment invariants —
which must hold for any valid dataset — are checked.

**Verification.** The guard was confirmed against real data: the offscreen GUI regression suite loads a
real saved session, builds the analysis, and renders every mode; all goldens pass, so the guard is
active and does not trip on valid data. Unit tests confirm it raises on a deliberately misaligned table.

## 2026-07-09 — How a Raman point's position within a cell is quantified (spatial provenance)

**Motivation.** We are enriching the data model so that, for every Raman measurement, we record *where
inside the cell* it was taken — for later machine-learning use. The measured stage coordinates are not
themselves suitable model features (they vary batch to batch), so we need a description of position that
is expressed in each cell's own frame and is invariant to the cell's absolute position, size, and shape.
A short literature review (committed as `docs/research/literature-review-spatial-single-cell-raman-ml.md`,
`.docx`) established the conventions the field uses.

**What was implemented.** A pure, unit-tested geometry module (`src/cell_geometry.py`) that, given a
point and the cell/nucleus masks + fluorescence images, computes: a normalized radial coordinate, a
medial-axis coordinate, the nucleus/cytoplasm region, the fluorescence intensity at the point, and
per-cell shape descriptors. Nothing here changes any existing analysis — it is new, self-contained
infrastructure that will feed the enriched per-point provenance record (design spec:
`docs/superpowers/specs/2026-07-09-per-cell-data-model-design.md`).

**Methodological decisions (these define scientific quantities, so are recorded explicitly).**
- **Radial position** uses the ELLA normalized radius *d′₁ = d₁ / (d₁ + d₂)*, where *d₁* is the distance
  from the point to the nuclear centre and *d₂* the distance from the point to the cell boundary
  continuing away from the nucleus; the value runs 0 at the nuclear centre to 1 at the membrane and is
  intrinsically size- and shape-invariant (Nature Communications, 2025). Nucleus-interior points fall
  below the nuclear-edge value automatically.
- Because a radius alone cannot distinguish two points on opposite sides of a cell, we also compute a
  **medial-axis (skeleton) coordinate** — an along-axis arc-length position and a signed lateral offset —
  which carries direction. This frame is meaningful for elongated cells (e.g. primary fibroblasts) and
  degenerate for round cells (e.g. Huh7); the design is therefore **morphology-adaptive** — both
  coordinates are computed for every cell and the per-cell elongation is recorded as a trust weight, so
  the same representation serves both cell geometries.
- **Nucleus membership** reuses the existing brightfield nucleus mask; we additionally store a signed
  distance to the nuclear boundary (negative inside, positive outside) so a continuous nucleus-relative
  position is recoverable.
- **Fluorescence at a point** is the median over a small (≈3×3 px) neighborhood on the registered FL
  image, per channel — recording where in the intra-cell staining gradient each measurement sits.
- **Cell morphology** is stored as separate engineered descriptors (area, elongation, solidity,
  circularity), following the standard practice of keeping shape features apart from position.

**Verification.** Eight planted-geometry unit tests check each quantity against a hand-computed value on
synthetic disks and ellipses (e.g. a point halfway to the edge of a disk yields *d′₁ ≈ 0.5*; an ellipse
with axis ratio 60:14 yields elongation ≈ 4; symmetric points about an elongated cell's centre give
along-axis positions symmetric about 0.5). All pass; the full test suite remains green.

## 2026-07-09 — Removed the obsolete "Setup/Analysis" viewer and the legacy per-map data model

**Motivation.** The application had grown a second, older user interface — the "Setup" and "Analysis"
modes — that operated on a *pre-processed, per-map* dataset loaded from disk at every launch. That
workflow was superseded some time ago by the current session-based flow (Targeting Setup → Explore →
Results), and the old modes had already been hidden from the menu bar. They were kept only behind a
"Show Hidden Menus" escape hatch. Carrying ~2,200 lines of unreachable UI made the main module hard to
navigate and forced every launch to read a processed-data directory that the live app no longer uses.

**What was implemented.** The hidden Setup/Analysis modes and the entire legacy data model behind them
were deleted: the old bright-field/cell-overlay canvas, its interactive re-segmentation panel, the
docked spectra/scatter/grouping tools, and the `load_cell_artifacts(...)`/`map_id` load that fed them.
`napari_explorer.py` shrank from 5,612 to 3,401 lines. The shared analysis-plot builders that the *live*
Results mode reuses were preserved unchanged (their now-dead "no-context" fallback branches — the only
part that touched the old data — were removed).

**Methodological decisions — no effect on the quantitative/scientific data.** This removes a code path,
not a computation. The live analysis (Explore/Results) has always sourced its spectra from the
acquisition session via the internal data bridge, **not** from the deleted `artifacts` object; nothing
about how spectra are preprocessed, how per-cell means or band intensities are computed, how
fluorescence is read, or how clustering/statistics run was touched. One scientifically-relevant
observation surfaced during the dependency analysis and is worth recording: the deleted re-segmentation
panel could re-segment an *already-acquired* dataset and rewrite its per-cell spectra — behavior that
contradicts the project's current data-integrity rule (re-segmentation after acquisition is blocked, so
a measured cell's Raman is never silently reassigned). Removing that panel makes the codebase consistent
with that rule. Interactive cell segmentation itself is unaffected — it remains available in Targeting
Setup (Cellpose on the bright-field image).

**Verification.** Done as four staged deletions, each checked before proceeding. The offscreen GUI
regression suite — which launches the real application against a saved session and renders every mode —
passed identically at every stage (the four live modes are pixel-for-pixel unchanged), and it caught two
genuine dependencies that had to be preserved (a scroll-area and a spin-box widget the deleted code had
imported but the surviving Help and clustering panels still use). The full unit-test suite stayed green
(580 passed) throughout, and a text search confirmed no remaining reference to any removed symbol. The
in-app Help text still describes some of the removed tools and is flagged for a separate rewrite; it is
inert descriptive text, not executable code.

## 2026-07-09 — Removed a UI busy-wait when building the analysis from band results (no data change)

**Motivation.** When the Explore/Results view builds its analysis table (`art`) from loaded banded
scan results, the heavy spectral preprocessing runs on a background thread so the UI stays responsive.
A few callers (saving a Results snapshot, entering Results mode) need that table *fully built* on the
next line, so they requested a "synchronous" build. The old implementation, if a background build was
already running, waited for it by spinning the Qt event loop (`processEvents()` + a 5 ms sleep) up to
~20 seconds. That is a known-fragile pattern: it re-enters arbitrary event handlers while the table is
half-populated, and could return with a stale table if the worker never finished.

**What was implemented.** A small build-generation counter. Every build takes the next generation
number when it starts; the step that publishes the result checks "am I still the newest build?" and
does nothing if a newer one has superseded it. A synchronous request that arrives while a background
build is running now simply supersedes that build and recomputes inline — no event-loop spinning.

**Methodological decisions — no effect on the quantitative/scientific data.** The computation that
produces the analysis table is byte-for-byte the same (same preprocessing, same per-cell means, same
FL join); only *when/how* the result is delivered changed. There is no path where a partially-computed
or superseded result reaches a statistic or plot: the background worker only runs the Qt-free numeric
half on its own snapshot, and only the main-thread publish step writes the shared table, guarded by the
generation check — so a stale build can never overwrite a newer one. Nothing about how Raman spectra,
cell areas, or fluorescence intensities are computed is touched.

**Verification.** Full test suite green; the offscreen GUI regression suite (which loads a real saved
session and enters Results, exercising the synchronous build path) rendered identically across all image
and text goldens; the bridge tests covering the synchronous-build entry point still pass. The one case
not covered by an automated test — a synchronous request landing *while* a background build is genuinely
mid-flight — is a timing race that the deeply-nested build code can't be isolated to test; it is instead
argued safe by construction (the generation guard removes the old nested-event-loop entirely).

## 2026-07-09 — Image + segmentation state given typed holders (internal refactor; data unchanged)

**Motivation.** Ongoing incremental typing of the app's central `_state` dict (roadmap E11). The
bright-field mosaic (`bf_img`) and the segmentation (`mosaic_cells`, `labels`, nucleus masks) were the
last and highest-fan-in concerns still living as bare dict keys (~40 and ~50 read sites), which makes
the code that owns "which cells were segmented and where" hard to follow and easy to desynchronize.

**What was implemented.** Two runtime dataclasses — `ImageState` (the BF mosaic + its path/name/contrast
levels/µm-per-pixel) and `SegmentationState` (the label mask, the per-cell records, and the nucleus
masks) — now back those keys through the existing `AppState` mapping shim. Every legacy
`_state["bf_img"]`/`_state["mosaic_cells"]` access reads and writes the typed field unchanged.

**Methodological decisions — no effect on the quantitative/scientific data.** This is a pure
internal-structure change: it moves *where* the same objects are stored, not *what* they contain. The BF
image, the cell outlines/areas, and the label mask are byte-for-byte identical before and after; nothing
in how fluorescence intensity, cell area, or the Raman-per-cell association is computed is touched. The
segmentation arrays are **not** serialized through this typed layer — they continue to round-trip as raw
binaries in the session `.zip`, exactly as before — so a saved session is unaffected. One deliberate
choice: an empty cell list is now represented as `[]` rather than an absent key, because the manual
cell-draw path asks the state for a list to append to; no code path distinguishes "never segmented" from
"segmented, zero cells", so this is behavior-preserving.

**Verification.** Unit tests for the routing (read/write both directions, plus the in-place-append
identity contract the manual-draw path relies on); the full suite stayed green (580 passed). Most
importantly, the offscreen GUI regression suite was re-run: it loads a **real saved session**
(`Save_Session_21`) and renders the bright-field mosaic with its segmented cells, and all image + text
goldens matched pixel/character-for-character — confirming the same cells render in the same places
through the new typed path, on real data.

## 2026-07-09 — Saved analysis results now record their preprocessing provenance

**Motivation.** A correctness audit (roadmap §3.3) flagged the one *confirmed live* reproducibility
gap: every saved statistical result — Group Stats and all three Ask templates (compare groups,
correlate, nuclear-vs-cytoplasm) — stamped the grouping, correction, `n_perm`, `alpha`, and git commit,
but **not** the preprocessing configuration that produced the spectra. Since baseline method/λ, crop
range, Savitzky–Golay window, and normalization directly determine *which wavenumbers come out
significant*, a saved result was **not reproducible from its own stamp** — a real problem because these
stamps feed the methods section of the paper.

**What was implemented.** A small, tested `provenance.py` builds the preprocessing provenance from the
app config (`preprocessing_params(cfg)` = `preprocessor_from_config(cfg).get_params()`), and all four
save stamps now record it under `params["preprocessing"]`. The stored config is the full preprocessing
parameter set (despike, crop, baseline method/λ/poly-order/asls-p, SG window/polyorder, normalization),
i.e. everything that fixes the significant-band result.

**Methodological decisions (this touches the quantitative provenance).** The analysis is run under the
**RAW + PREPROCESSED co-primary** methodology, and Group Stats additionally runs a *preprocessing
sensitivity analysis* across variants. To make each arm reproducible, the stamp records all three:
- the **base-cfg preprocessing** for the PREPROCESSED (primary) arm — recorded on every stamp;
- a **`RAW_ARM_NOTE`** ("none — raw intensities") on each co-primary `raw` block, since that arm uses no
  preprocessing;
- the **per-variant preprocessing** behind Group Stats' sensitivity agreement
  (`sensitivity_variants`), one entry per variant that actually constructs.
This is the maximal-provenance choice: recording more is strictly safer for reproducibility, and every
value is read from the real config (nothing fabricated). The saved-result JSON shape gains these
additive fields; nothing existing changed.

*Incidental finding — now fixed (affects the quantitative sensitivity analysis).* The Group Stats
sensitivity variant list included a `"poly+L2"` entry built with `baseline_method="poly"`, which is
**not** a supported method (valid: airpls/arpls/asls/aspls/imodpoly/modpoly). `_variant_factories` wraps
construction in try/except, so that variant was **silently dropped** — the preprocessing sensitivity
analysis had been running on only 2 variants (arpls+L2, arpls no-L2), not the 3 it appeared to. Per
Herb's decision the third variant was changed to **`imodpoly`** (Improved Modified Polynomial,
`"imodpoly+L2"`), chosen for robustness; verified to construct **and** fit/transform cleanly on a
synthetic spectrum (finite output), so it is not dropped and the sensitivity now runs a genuine third
polynomial-baseline arm. The provenance change above also makes the actual variant set visible in every
saved stamp, so a silent drop like this would be caught in future.

**Verification.** `src/test_provenance.py` (7 tests) pins the helpers: params reflect the cfg, the full
param set is recorded, JSON-serializable, defaults for empty cfg, per-variant capture, and best-effort
tolerance of a failing variant. Wiring confirmed at all four stamps (grep: 4× `preprocessing_params`,
3× `RAW_ARM_NOTE` — nuclear/cytoplasm has no raw block —, 1× `sensitivity_variants`). Ran against the
real `configs/config.yaml` to confirm the stamp now carries meaningful values (arpls, λ=1e6, crop
370–3100, SG window 9, L2). Full suite 548→555 passed.

---

## 2026-07-08 — Two FL/analysis data-integrity fixes (channel name-collision + stale cache token)

**Motivation.** Mapping the analysis `art` dict (for the RamanDataset work) surfaced two real
correctness bugs that could silently affect the data a user analyzes. Both are fixed here; both
change behaviour (for the better).

**Fix 1 — a fluorescence channel could be silently dropped from the analysis.** The per-channel FL
readouts exposed to the Explore/Ask analysis (`art["fl"]`) were stored in a dictionary keyed by the
channel's **display name**. If two channels happened to share a display name (e.g. both left at a
default, or both named the same thing), the second silently overwrote the first — one whole
channel's per-cell fluorescence readouts vanished from every downstream analysis (scatter FL axis,
Ask FL variable, % stained), with no warning. The stable channel-**id** (`cid`) machinery introduced
earlier already protected the *gates*, but not this name-keyed display/analysis layer.

**What was implemented.** A pure, tested `fl_channels.unique_channel_names(cids, cid_to_name)` that
guarantees a unique display key per channel — duplicates get a ` (2)`, ` (3)`… suffix (in cid order;
the first keeps the raw name), bumping past any already-taken name. Both `art["fl"]` build paths
(cells-mode and band-results) now route their channel names through it, so **no channel is ever
dropped** — colliding channels appear as distinct entries instead. The stable `cid` remains the gate
identity; only the *display* keys are made distinct. When names are already unique (the normal case)
behaviour is unchanged.

**Fix 2 — the Explore/Results panel could show a stale build.** The cells-mode cache-invalidation
token was `cells:<count>:<channel-cids>` — it captured only the cell **count** and the channel set,
not **which** cells or their readout values. So swapping one cell for another (same count/channels),
re-excluding a cell, or recomputing FL readouts left the token unchanged and the panel served a
**stale** build silently.

**What was implemented.** A pure, tested `fl_channels.cells_content_token(cells)` that hashes each
cell's id + its FL readouts (`cid→value`, sorted) in list order, plus the channel set — so any real
change re-triggers a rebuild. Both the token **setter** (`_build_cells`) and the **comparer**
(`_maybe_autobuild`) now call it, and both derive their `cells` list identically
(`[c for c in mosaic_cells if not excluded]`, same order), so the token is symmetric — it matches
exactly when nothing changed (no spurious rebuild) and differs on any real change. The band-results
and scan-path tokens are unchanged.

**Methodological note (affects the data).** Fix 1 restores fluorescence data that could previously be
missing from analyses when channel names collided — a scientist gating/plotting a duplicate-named
channel now sees both. Fix 2 ensures the Explore/Results view reflects the current cells rather than
a stale cache. Neither changes how any *value* is computed; they change which channels/cells are
present and current.

**Verification.** New unit tests in `test_fl_channels.py` (unique-naming incl. the suffix-collision
edge; content-token detects swap/readout/count/channel changes and is deterministic + symmetric); a
dedicated adversarial review confirmed the no-collision guarantee and the setter/comparer symmetry
(no infinite-rebuild / never-rebuild). Full suite green (472 → 478 passed, 10 skipped). GUI behaviour
(the disambiguated names appearing, the rebuild firing) was not launch-verified this session.

---

## 2026-07-08 — Single tested inverse for the stage-µm↔pixel overlay transform

**Motivation.** After a targeting export, the app overlays each exported point back onto the
brightfield image by mapping its stage coordinate (µm) to a BF pixel — the visual check that the
calibration and target placement are correct. That inverse map was **reimplemented by hand at two
separate places** (the export "Run" path and the point-list load/preview path) with identical
algebra. Two hand-maintained copies of a scientifically load-bearing transform are a latent
drift hazard: a future edit to one and not the other would silently misplace the overlay for one
workflow only.

**What was implemented.** A single pure function `registration.apply_inverse_similarity(t, pts)` —
the exact inverse of the existing forward calibration `apply_similarity` — and both overlay sites
now call it. The forward map is `stage = a·mirror(pixel) + b` (a complex scale+rotation, with an
optional source-side mirror flip for opposite-handedness instruments); the inverse is
`mirror(pixel) = (stage − b)/a` followed by un-mirroring. Because a mirror is its own inverse, the
un-mirror reuses the *same* `_apply_flip` helper the forward fit uses, so there is now exactly one
flip convention (`source_size` interpreted as numpy `(H, W)`) instead of two independent inline
copies.

**Methodological decisions (transform correctness / reproducibility).**
- **Behaviour-preserving:** the two old closures already used this exact algebra and the same
  `(H, W)` flip convention, so exported-overlay dot positions are unchanged — this is a
  de-duplication that hardens the code, not a change to any computed coordinate.
- **Now provably exact:** golden tests pin `apply_inverse_similarity` as the exact inverse of
  `apply_similarity` — round-tripping stage→pixel→stage (and pixel→stage→pixel) to numerical
  identity across every flip case (none / mirror-x / mirror-y) and a spread of rotation, scale, and
  translation — plus a behaviour-lock reproducing the old closures' per-point formula and a guard
  that a mirror flip without `source_size` raises rather than mis-transforming.
- **Left untouched — investigated, and confirmed NOT a live bug:** the *image*-warp routine
  `warp_image_into_target_frame` unpacks `source_size` as `(W, H)`, the opposite order from
  `_apply_flip` / this inverse (`(H, W)`). Tracing its callers showed this is a self-consistent
  convention, not a defect: warp's only callers are the standalone CLIs `overlay.py` and
  `register_landmarks.py`, and the latter *builds* the transform with `source_size=(W, H)` to match.
  The live desktop app never calls warp (its overlay uses `apply_similarity` /
  `apply_inverse_similarity` with `(H, W)`), so no quantitative result is affected. "Fixing" warp in
  isolation would break those two CLIs, so it is deliberately left as-is; the convention should be
  normalized across the whole legacy-CLI ecosystem together if/when those CLIs are refactored
  (roadmap Phase 9). The point-overlay dedup above is independent of this.

**Verification.** New golden tests in `src/test_registration.py` (exact-inverse both directions ×
all flips; behaviour-lock vs the old closure; flip-requires-size guard); full suite green
(443 → 446 passed, 10 skipped). GUI overlay rendering is exercised only by the offscreen-skipped
dock tests, so the transform math itself is the golden-covered contract; a visual pass on a real
export remains a nice-to-have.

---

## 2026-07-07 — Excluding a cell removes its Raman from all analysis (post-acquisition, traceable)

**Motivation.** A segmented artifact that had already been measured on the instrument could be
click-excluded, but only its outline turned purple: the status fill stayed green, its acquired
Raman dots stayed on the canvas, and — most importantly — its spectra still entered every
analysis. For scientific validity a scientist must be able to remove such a cell *after*
acquisition and have its data disappear from every viewer and statistic, with the removal
recorded for audit.

**What was implemented.** A single analysis choke-point: `analysis_ingest.build_art_from_merged`
gained an `excluded_ids` argument and drops those ids from the `keep` mask, so an excluded cell
vanishes from `ids/spectra/point_spectra/gate_group` at once — clearing it from Group Stats, the
Ask tab (compare/correlate/nuclear-vs-cytoplasm), Explore scatter + FL gating + named groups,
Results clustering, and the heatmap simultaneously. The Explore build passes the excluded set
(read from the same `mosaic_cells` list the exclude toggle mutates). The exclude/restore toggle
now does a full canvas resync (status fill → purple, acquired dots dropped — nulling *both* point
caches) and rebuilds the analysis dataset so the change takes effect immediately; the coverage
tally subtracts excluded cells too. The audit log gained `excl_reason`, `was_measured` (whether
the cell had acquired Raman at removal time — i.e. a post-acquisition removal), and the OS `user`,
with timezone-aware timestamps; it is append-only and bundled in the session, and older logs
auto-migrate. Schema + migration live in a pure, tested `exclusion_log.py`.

**Methodological decisions (affect the data).** Exclusion is reason-agnostic for *dropping*: any
cell flagged excluded (manual click, region/include polygon, or auto no-nucleus) is removed from
analysis; `excl_reason` is retained only for the audit trail and to govern which cells a manual
"restore" may re-admit. Restore is symmetric — un-excluding re-admits the cell's spectra via the
same rebuild — and if a restore leaves the cell still gated out by a region/include polygon the
audit row is written as `restored_but_gated` rather than falsely claiming `restored`. Exclusion
does **not** delete any raw data; it filters at ingest, so the underlying spectra remain in the
band results and a restore fully recovers them. Re-segmentation caveat: the exclude flag (and the
whole acquired-Raman↔cell join) is keyed by segmentation label id, so re-running segmentation
renumbers cells and would invalidate both. Rather than build speculative id reconciliation (which
is ambiguous under cell split/merge and would not make post-acquisition re-segmentation valid
anyway), re-segmentation is now guarded: if Raman has already been collected (band results or
measured cells present) the "Segment cells" action raises a **blocking confirmation** spelling
out that renumbering breaks the spectra↔cell mapping and discards exclusions, defaulting to
Cancel. Durable, re-segmentation-proof exclusions remain available via the region-exclude
**polygon** gates, which `_recompute_spatial_gates` re-applies spatially to any new segmentation.

**Verification.** New pure tests: `test_analysis_ingest.py` (+4: an excluded id is absent from
every array; `excluded_ids=None` is byte-identical to before; exclude-all → clean empty art;
excluding an id absent from the mask is a no-op) and `test_exclusion_log.py` (+5: schema,
old→new migration pads rows without data loss, idempotence, empty/header-only, over-wide
truncation). Full suite green (341 passed, 10 skipped). The GUI wiring was checked by
`py_compile` + a static scope check, and hardened by an adversarial multi-agent review of the
diff whose three confirmed findings were all fixed: a second point-cache (`nucleus_point_disp`,
the Ask nuc-vs-cyt overlay) that shadowed the filtered dots is now also nulled on exclude; the
`restored_but_gated` audit-truth fix above; and the coverage tally now recomputes against
currently-excluded ids. The review confirmed no excluded cell's spectra reach any analysis path.

## 2026-07-07 — Vector cell status fills + a movable/rotatable scale bar

**Motivation.** Two figure-quality issues on the Targeting canvas. (1) The per-cell
coverage-status fill (green = measured, red = remaining, gray = not targeted, purple =
manually excluded, grey = otherwise excluded) was visibly pixelated. (2) The physical
scale bar could not be moved or rotated and its label font size was fixed.

**What was implemented.** (1) The status fill is now drawn as vectors: each cell's stored
outline polygon is filled into one of five `QGraphicsPathItem`s (one per status colour),
mirroring how the nucleus fill hugs its outline. This replaces the previous overview-RGBA
`ImageItem` overlay. (2) The scale bar became a `pg.ROI` subclass with a grabbable hit
area and a rotate handle at fixed physical length; the label font size is user-settable,
and position + angle + font size persist in the session.

**Methodological decisions (affect the figure, not the measured data).** The old fill was
built at "overview" resolution — the label mask was strided down to ≤5000 px and stretched
back over the full-resolution image (nearest-neighbour), which is what produced the blocky
edges. The vector fill instead rasterises nothing: it fills the exact segmentation outline
polygons, so the coloured region now coincides with the drawn cell outline at any zoom.
The status decision (precedence: excluded → measured → remaining → not-targeted; manual
exclusion = purple, any other reason = grey) is unchanged and now lives in a pure,
unit-tested `cell_fill.py`; the colour palette and per-status alpha are byte-for-byte the
same as before, so only sharpness changed, not which cell reads as which status. The
scale bar's length stays locked to `length_um / pixel_size_um` (the ROI has no scale
handles and `resizable=False`), so dragging/rotating can never change the encoded physical
length; the label rotates with the bar so their orientations always match — implemented via
`TextItem.rotateAxis` (aligns the label to the bar's on-screen direction vector) rather than a
bare `setAngle`, which was verified to counter-rotate under the canvas's `invertY` (and optional
`invertX`) view and to skew under a non-square aspect ratio.

**Verification.** New pure tests: `src/test_cell_fill.py` (status precedence + exclusion
override + colour-table coverage) and extended `src/test_scale_bar.py` (angle/font_size
defaults, sanitisation, JSON round-trip). Full suite green (332 passed, 10 skipped, only
the known headless-OpenGL dock skips). GUI paths checked by `py_compile`, a static
free-variable scope check on the new/changed handlers, and a headless pyqtgraph smoke test
of the scale-bar ROI (rotate-only handle set, padded bounding rect, correct rotated-
midpoint geometry). An adversarial multi-agent review of the diff raised three items;
after independent verification the "length can be dragged out of calibration" concern was
found unreachable (no scale handles) but hardened anyway with `resizable=False`, a
redundant coverage rebuild on the excluded-cells toggle was removed, and the bar's
bounding rect was made device-pixel-aware to avoid a repaint fringe when zoomed far out.

## 2026-07-06 — Per-nucleus manual editing (mask-editing sub-project C, part 2)

**Motivation.** Some nuclei are still wrong (bad blobs) or missing after the relaxed retry; the
user needs to delete, draw, and redraw individual nuclei, with a record of which were hand-drawn.

**What was implemented.** A pure `src/nucleus_edit.py` (`rasterize_polygon`, `component_at`). An
"Edit nuclei" click mode in the Nuclei section (mirroring cell editing, reusing the polygon-draw
flow): click selects the connected component under the cursor (single click never deletes),
Delete removes it from the mask, Draw new rasterizes a polygon into the mask, Redraw removes the
selected blob then draws a replacement. Hand-drawn pixels are recorded in a companion
`nucleus_manual_mask`, rendered as a cyan outline on top of the magenta nuclei and persisted as
`nucleus_manual_mask.npz`. After every edit the overlay rebuilds and the Raman points relabel
nuclear/cytoplasm against the edited mask.

**Methodological decisions (affect the data).** Nuclei keep a single boolean mask; "which
nucleus" is resolved on demand by connected component (no persistent instance array), so the
representation can't desync. Manual edits change the mask, overlay, and point labels but do NOT
recompute the auto/relaxed/none coverage status — that remains the record of the segmentation
pass. Hand-drawn nuclei are colored + persisted distinctly for accountability.

**Verification.** `src/test_nucleus_edit.py` (polygon rasterization incl. <3-vert / off-image
guards; connected-component pick incl. background/out-of-bounds → empty) — 3 tests pass; full
suite green (329 passed) apart from the pre-existing headless-OpenGL dock errors. GUI checked by
`py_compile` + a static free-variable scope check on the edit handlers.

## 2026-07-06 — Movable physical scale bar

**Motivation.** Distances in the brightfield are known (the pixel size is calibrated), so a
scale bar communicates physical scale directly on the image and in exported figures.

**What was implemented.** A "Scale bar" toggle + a length control (in µm) in the Display panel.
When on, a draggable horizontal bar and a "N µm" label appear on the brightfield; the user drags
it anywhere. The bar's pixel length is `length_µm / pixel_size_um`, so it is always physically
accurate and recomputes if either the length or the pixel size changes. Position, length, and
on/off persist in the session (`scale_bar.json`). Pure `src/scale_bar.py` holds the µm↔px
conversion + settings model (`src/test_scale_bar.py`).

**Methodological decisions.** The bar is a true physical length tied to the calibrated pixel
size — not a fixed screen size — so it scales with the image and reads as the stated µm at any
zoom. No quantitative Raman/analysis output is affected (display only).

**Verification.** `src/test_scale_bar.py` (µm→px conversion incl. unknown-scale → 0; settings
sanitize; JSON round-trip) passes; full suite green apart from the pre-existing headless-OpenGL
dock errors. GUI checked by py_compile + a static scope check, plus a manual smoke test
(toggle on, set a length, drag the bar, save/reopen).

---

## 2026-07-06 — Manual cell editing + provenance (mask-editing sub-project B)

**Motivation.** Cellpose makes mistakes — missed cells, wrong boundaries, spurious blobs. The
user needs to draw, redraw, and delete cell outlines by hand, with a saved record of which cells
were hand-edited vs auto-detected.

**What was implemented.** A pure `src/cell_edit.py` (polygon area/centroid, next id, and a
manual-cell dict). An "Edit cells" click mode in the Targeting canvas (reusing the region-polygon
draw flow and the outline/centroid click-picker): Draw new (polygon, double-click to close),
click-to-select (single click never deletes — the accidental-delete safeguard), Redraw selected,
Delete selected — as buttons in the Display panel's Cells section. Every edit rebuilds
`_state["labels"]` from the outlines (via `fl_channels.outlines_to_labels`) so coverage, the
nucleus in-cell filter, and the per-cell analysis stay in sync. Provenance (`auto`/`manual`) is a
new `mosaic_cells.csv` column, and hand-edited cells' outlines render in cyan.

**Methodological decisions (affect the data).** Manually drawn/redrawn cells are tagged `manual`
and colored distinctly for accountability; the label mask (which feeds area, coverage, and the
nuclear-vs-cytoplasm analysis) is rebuilt from the edited outlines so downstream results reflect
the correction. A new cell gets `max(id)+1` so ids never collide; nothing is renumbered.

**Verification.** `src/test_cell_edit.py` (shoelace area incl. <3-pt guard; polygon centroid incl.
degenerate → vertex mean; next id; manual-cell shape/provenance) — 4 tests pass; full suite green
apart from the pre-existing headless-OpenGL dock errors. GUI checked by py_compile + a static
scope check on the edit handlers, plus a manual smoke test (draw/select/redraw/delete +
save/reopen provenance).

---

## 2026-07-06 — Nucleus coverage via relaxed retry (mask-editing sub-project C, part 1)

**Motivation.** aiSEGcell misses a nucleus in a large fraction of cells. Rather than fabricate
nuclei, give the model a second, more sensitive look inside cells it missed, and honestly flag
cells that still have none so they can be excluded before imaging.

**What was implemented.** The model wrapper now exposes the probability map
(`segment_nuclei_prob`; `segment_nuclei_bf` thresholds it). A pure `coverage_two_pass` thresholds
at 0.5, then for each cell with no nucleus adds the model's own `prob ≥ 0.3` pixels *within that
cell only*, returning the combined mask plus a per-cell status (auto / relaxed / none). The
Segment-nuclei worker runs this (worker returns the probability map; the two-pass runs on the
main thread with the cell-footprint labels), reports "A of M cells found (R via relaxed retry);
N have none," and an "Exclude cells with no nucleus" button marks the empties excluded
(`excl_reason=no_nucleus`, preserved across gate recomputes). Per-cell status persists as
`nucleus_cell_status.json`.

**Methodological decisions (affect the data).** The relaxed pass is the model's own lower-
confidence output at a fixed 0.3 threshold (vs 0.5 primary), restricted to the footprint of a
cell that had no nucleus — no synthetic/invented boundaries. Cells with no nucleus even at 0.3
are recorded as "none" and are candidates for exclusion, not filled. The auto/relaxed/none tag
is the accountability record. Relaxed retry applies on a fresh Segment-nuclei run (a saved bool
mask discarded its probabilities).

**Verification.** `src/test_nucleus_seg.py` (`stitch_prob` max-on-overlap; `coverage_two_pass`
auto/relaxed/none classification, relaxed pixels confined to the missed cell, empty cell-ids) —
15 tests pass; full suite green apart from the pre-existing headless-OpenGL dock errors. GUI
checked by py_compile + a static scope check on the exclude handler, plus a manual smoke test
(segment → coverage report → exclude no-nucleus → save/reopen).

---

## 2026-07-06 — Display-layer controls (mask-editing sub-project A)

**Motivation.** Segmentation needs manual review/correction; the first step is letting the
user control how each highlight layer draws and persist those choices. This is sub-project A
of a three-part effort (A display controls → B manual cell editing → C manual nucleus editing).

**What was implemented.** A "Display layers" panel (Cells / Nuclei sections) giving per-layer
toggle + opacity + color/thickness/size over the five Targeting-canvas highlight layers (cell
fills, outlines, centroids, nucleus overlay, Raman points), backed by a pure validated settings
model (`src/layer_display.py`) persisted as `layer_display.json`. The coverage overlay was
extended into a unified per-cell status fill (measured=green, remaining=red, manually
excluded=purple, auto-excluded=grey). The nucleus overlay now renders as a contour
(`skimage.measure.find_contours`, adjustable thickness) plus its translucent fill. The three
pre-existing show-checkboxes were consolidated (reparented) into the panel as the single source
of truth, with a panel-resync so restored settings update the controls too.

**Methodological decisions.** These are display-only — no quantitative Raman/statistics output
changes. Opacity is a `setOpacity` dimmer (100% = the prior look), so no scientific rendering
is altered. Excluded-cell fill colors mirror the existing purple(manual)/grey(auto) exclusion
semantics. The nucleus contour is extracted from the same boolean mask that drives the
analysis; it is a visualization only.

**Verification.** `src/test_layer_display.py` (defaults shape, opacity/thickness/size clamps,
color validation, unknown-key drops, JSON round-trip) — 5 tests pass; full suite green apart
from the pre-existing headless-OpenGL dock errors. GUI checked by `py_compile` + static scope
checks on `_show_nucleus_overlay` / `_apply_layer_display` / the session-restore refs, plus a
manual smoke test (toggle/opacity/color/thickness/size on each layer; excluded cells fill
purple/grey; nucleus contour draws; save/reopen round-trip).

---

## 2026-07-06 — Nuclear-vs-cytoplasm Raman (Phase 2)

**Motivation.** Phase 1 produces a brightfield nucleus mask. Phase 2 uses it to label
each acquired Raman point nuclear or cytoplasm by its spatial position and test whether
the nuclear Raman signal differs from the cytoplasmic signal — a within-cell subcellular
comparison over the point-resolved spectra we already collect, retroactively and going
forward.

**What was implemented.** A new pure module `src/nucleus_points.py` reconstructs each
acquired point's full-resolution brightfield position (the deterministic acquisition
sampler, `cell_sampling.points_for_outline`, with N inferred per cell as max(sub_idx)+1),
labels it against the nucleus mask (`nucleus_seg.points_in_mask`), and builds per-cell
nuclear − cytoplasm mean-spectra differences. `group_stats.paired_permutation_test` runs a
within-cell paired sign-flip permutation test. A new "Nuclear vs cytoplasm" template in the
Ask tab runs it and renders the Δ plus the pooled region means; the acquired points are
overlaid on the Targeting Setup brightfield colored by region (magenta = nuclear,
cyan = cytoplasm), toggleable.

**Methodological decisions (affect the data).**
- **Within-cell paired test, one cell = one independent unit.** Points inside a cell are
  correlated, so we do NOT pool all nuclear vs all cytoplasm points (that would
  pseudo-replicate and inflate significance). Instead each cell contributes one paired
  difference `mean(nuclear) − mean(cytoplasm)`, tested by sign-flip permutation. Only cells
  with ≥1 point in BOTH regions contribute; single-region cells are excluded and counted.
- **Sign convention Δ = nuclear − cytoplasm** (green = higher in the nucleus, red = higher
  in the cytoplasm).
- **Same corrections as the per-cell test** — max-stat FWER and permutation-FDR (the
  FWER/FDR finalize step is now a shared `_finalize` helper used by both tests).
- Preprocessed per-point spectra are used (the same preprocessing as the per-cell means);
  a raw co-primary per-point axis is intentionally deferred.
- Positions are reconstructed in the full-resolution brightfield frame — the same frame as
  the nucleus mask — so no overview-factor conversion enters the labeling (only display,
  where points are drawn ÷overview_factor to match the existing preview scatter).

**Verification.** `src/test_nucleus_points.py` (reconstruction reproduces the sampler;
labeling inside/outside/out-of-bounds; paired-delta excludes single-region cells and counts
points; pooled means) and new `src/test_group_stats.py` cases (paired test flags a planted
per-cell bump under FWER, stays quiet on symmetric null Δ, seed-deterministic) pass — 17
pure-logic tests green; the `_finalize` refactor leaves the existing per-cell permutation
tests green. GUI wiring was checked by `py_compile` + a static free-variable scope check on
both new closures (every referenced name resolves on the real closure chain). The interactive
Run → diff/means/counts, the Targeting-Setup point overlay + toggle, and a save/reopen
round-trip are Herb's manual smoke tests.

---

## 2026-07-06 — Brightfield nucleus segmentation (aiSEGcell), Phase 1

**Motivation.** The app segmented whole *cells* (Cellpose) but had no way to find
*nuclei* without a DAPI channel; our data is brightfield-only. A validated test on
Session 20 showed aiSEGcell — a U-Net trained on brightfield→nucleus pairs — recovers
nuclei from label-free brightfield where generalist models (SAM/µSAM, stock Cellpose)
return whole cells. This is the enabling step for later splitting Raman spectra into
nuclear vs cytoplasmic (Phase 2).

**What was implemented.** A new pure module `src/nucleus_seg.py` (percentile
normalization, overlap tiling, mask stitching, point-in-mask) plus an import-guarded
aiSEGcell wrapper `segment_nuclei_bf` and checkpoint download/cache helpers. A "Segment
nuclei (brightfield, aiSEGcell)" section was added to the Targeting Setup panel next to
"Segment cells": it runs segmentation tiled on a background thread, renders the result as
a translucent magenta pyqtgraph overlay (the same overview-RGBA + `setRect` mechanism as
the cell-coverage and focal-band overlays, so pan/zoom never re-downsamples a gigapixel
RGBA), stores the mask in `_state["nucleus_mask"]`, and saves/restores it in the session
zip as `nucleus_mask.npz` (hash-gated copy-forward, exactly like `labels.npz`). aiSEGcell
is an OPTIONAL dependency — when it is absent the button is disabled with an install hint
and the rest of the app is unaffected.

**Methodological decisions (affect the data).**
- **Contrast normalization = p0.5–99.5 percentile stretch to 8-bit.** This scored best in
  a contrast/scale sweep (per-cell recall 52%→63%); it is the fixed default so nucleus
  masks are reproducible across images.
- **Native resolution, no rescaling.** Rescaling the brightfield before the model hurt
  recall in the sweep, so tiles are fed at native pixel scale (1024-px tiles, 128-px
  overlap; each padded to a multiple of 32 for the U-Net and cropped back).
- **Probability threshold 0.5**, aiSEGcell's own `/255` input transform, and logical OR on
  tile overlaps (a nucleus found in either overlapping tile is kept).
- The mask labels *pixels*; per-Raman-point nuclear/cytoplasm assignment is deliberately
  deferred to Phase 2 (the pure `points_in_mask` helper lands now but is not yet wired to
  the acquired point list).

**Verification.** `src/test_nucleus_seg.py` covers the pure logic — normalization rails +
outlier clipping + degenerate (constant-image) guard; full tiling coverage of a
non-multiple-size image with fixed-size interior tiles; stitch round-trip and overlap-OR;
point-in-mask inside/outside/out-of-bounds/boundary — 12 tests pass. The full suite is
302 passed (the 10 `test_targeting_docks.py` errors are a pre-existing headless-OpenGL
context failure, present identically at the pre-feature commit, unrelated to this change).
The GUI free-variable scope was checked statically (every name the new handler/overlay
references resolves on the real closure chain). Model wiring was validated earlier against
the Session-20 tile (aiSEGcell finds nuclei at cell centres); the interactive
segment→overlay→toggle and save/reopen-session round-trip are Herb's manual smoke tests
(the 158 MB checkpoint is already seeded at the default cache path). A pre-feature session
still loads — `nucleus_mask.npz` is simply absent and the mask stays `None`.

---

## 2026-07-06 — Explore two-band scatter: smooth again at ~2000 cells (brush caching)

**Motivation.** With ~2000 cells the Explore two-band scatter (and dragging the FL threshold
line, selecting, gating) had become noticeably less smooth.

**Root cause (measured, not guessed).** An offscreen micro-benchmark of the 2000-point
scatter isolated the cost: rebuilding the per-point colors — `_point_brushes` called
`pg.mkBrush(...)` once per cell — cost **~6.7 ms of pure Python per refresh**, larger than
the ~3.5 ms repaint itself. Every FL-threshold-line drag fires `sigPositionChanged` →
`_recompute_scatter` on *each* pixel (the code comment even called the recolor "cheap"), so
each drag pixel rebuilt 2000 QBrush objects → ~10 ms/pixel → visible lag. The benchmark also
showed per-point brushes cost ~1.2 ms/frame in paint vs a single brush, and that a cached
brush lookup is ~0.08 ms (≈ 80× cheaper than fresh `mkBrush`).

**What changed.** (1) `_point_brushes` now reuses one `QBrush` object per distinct color via
a small cache (`_brush` helper) — colors are stable (base grey/green, per-group colors, red
= selected), so the cache stays tiny and pyqtgraph's symbol atlas dedupes on it. Recolor
cost drops ~6.7 ms → ~0.08 ms per refresh. (2) `antialias=False` on the `_scat` cloud (the
8-px dots look the same; line plots keep the global antialias) trims per-frame paint so
pan/zoom stays smooth. No debounce was needed — the recompute is now light enough to stay
live during a threshold drag.

**Methodological note.** None — rendering performance only; identical data, colors, and
positions. No change to any analysis.

**Verification.** Micro-benchmark quantified each lever (brush build 6.7→0.08 ms; single vs
per-point paint 2.3 vs 3.5 ms). `py_compile` + offscreen import clean; full suite run.
Needs Herb's interactive confirmation (drag the threshold, pan/zoom the scatter with ~2000
cells → smooth).

**Follow-up (same day) — the FL-threshold drag specifically.** A second benchmark isolated
the post-fix costs: pure pan/zoom repaint 1.9 ms (fine), a full `setData` refresh 3.4 ms,
recolor-only 2.9 ms. But `_apply_threshold(False)` also ran on EVERY drag pixel and, beyond
the recolor, rebuilt the FL-gate-config dict (`_write_fl_gate_config`) and refreshed the
export summary (`_refresh_export_summary`) — non-visual work with no per-pixel benefit. Two
changes: (1) those two calls now run only on RELEASE (`finalize`), not per pixel; (2) the
live recolor is THROTTLED to ~60 fps (a 16 ms single-shot timer coalesces the
`sigPositionChanged` burst; the line still follows the cursor natively; the full split — BF
recolor, groups, gate config — applies once on `sigPositionChangeFinished`). So dragging the
threshold on ~2000 cells can no longer pile recolors up behind the cursor.

---

## 2026-07-05 — Blanks vanished on session reload ("No blanks collected") — npz round-trip dropped them

**Motivation.** Herb collected blank points but the Explore panel reported "No blanks
collected yet — acquire blank points to enable background subtraction," with the *Subtract
background* control disabled.

**Root cause.** The blanks WERE collected (a fresh merge parses `blank_NNN` points into
`point_spectra[('blank', id)]`, and the in-memory result is used on a fresh import). But
`pointlist_results.write_merged_npz` — which serializes the banded result for the session
bundle — **explicitly skipped every non-cell point** (`if kind != "cell": continue`), and
`read_merged_npz` reconstructed everything as `('cell', …)`. So blanks never survived the
save→reload round-trip: a *reopened* session had zero blank sub-points, and
`background.mean_blank_spectrum` (which only sums `kind == "blank"` entries) returned None →
"no blanks." The drop was even pinned by a test asserting `# blank dropped`.

**What changed.** `write_merged_npz` now serializes ALL point sub-spectra and stores a
parallel `point_kinds` array (`'cell'`/`'blank'`); `read_merged_npz` rebuilds the
`(kind, id)` keys from it and recomputes `n_blanks`. An old npz without `point_kinds`
reconstructs as all-cell (backward compatible). The two tests that asserted blanks were
dropped now assert they're preserved, plus a new backward-compat test.

**Data-integrity note.** This restores the *background points* to reloaded sessions, so
blank-based background subtraction works after reopening — it affects the quantitative
correction. **Existing sessions saved before this fix already have blank-free npz bundles;
those blanks can't be recovered from the bundle — re-load the per-band WITec result files
(a fresh merge re-parses the `blank_NNN` points) and re-save.** The session content-hash
already iterated `point_spectra` with its kind, so bundle invalidation stays correct.

**Verification.** Updated + new round-trip tests (incl. bundled-in-zip BytesIO path and
old-npz backward compat); `pointlist_results` + `background` suites pass; full suite run.

---

## 2026-07-05 — Ghosted / doubled panels after the app is left idle: broaden the wake-repaint triggers

**Motivation.** Herb reported that coming back to the app after being away for a while shows
the panels **doubled / ghosted** (the whole Explore panel and the BF image drawn twice,
offset). An existing wake-repaint handler already forced a synchronous `repaint()` of the
window + all `QAbstractScrollArea` viewports (so it does reach the pyqtgraph plots), but it
only fired on `WindowActivate` / `WindowStateChange` / `Show`.

**Root cause.** Those three events cover minimize→restore and alt-tab, but NOT the actual
"away for a while" case: when the **monitor sleeps/wakes** or the **session locks/unlocks**,
the window stays active and un-minimized, so none of them fire and the forced repaint never
runs — leaving Windows' stale backing-store pixels on screen. The signals that *do* fire in
those cases are the window's `Expose` (re-exposure) and the app's `ApplicationStateChange`.

**What changed.** Added an application-level event filter that kicks the repaint on
`ApplicationStateChange` and on `Expose` of the main window's `QWindow`, in addition to the
existing window-level filter. All triggers now feed a single **debounced** (~60 ms) repaint
so a burst of wake/expose/resize events coalesces into one repaint *after* the window
settles (repainting mid-resize would just leave a fresh stale frame). The repaint also now
sweeps every `QAbstractScrollArea` viewport under the whole window (including docks) and
nudges napari's vispy canvas.

**Methodological note.** None — display refresh only; no data touched.

**Verification.** `py_compile` + offscreen import clean; the `Expose` /
`ApplicationStateChange` enums exist in this Qt build. This is a Windows/Qt backing-store
timing issue that can't be reproduced headlessly, so it needs Herb's real-world
confirmation (leave the app idle until the monitor sleeps, return → panels should repaint
clean). If any ghosting survives, a manual "refresh display" action is the fallback.

**Follow-up (2026-07-06) — it recurred, so strengthened + added a guaranteed escape hatch.**
The doubled/ghosted Explore panels came back after an idle period despite the broadened
triggers, so three changes: (1) `_full_repaint` now toggles `setUpdatesEnabled(False/True)`
on the window + central widget BEFORE `repaint()` — a plain repaint can just blit the stale
backing store, whereas the toggle marks the whole tree dirty so it is truly re-rendered;
(2) added `Resize` + `Move` to the window-level triggers (a monitor wake often resizes/moves
the window, leaving the old frame) and a SECOND repaint pass ~300 ms after the trigger (the
window can re-expose in stages); (3) added a **guaranteed manual F5 "refresh display"**
shortcut (`QShortcut`) that force-repaints immediately — so if a ghost ever slips past the
automatic triggers the user clears it with one key. F5 also diagnoses the failure mode: if
it clears the ghost, it is a stale-buffer paint issue (not a leaked duplicate widget).

---

## 2026-07-05 — Second real crash found + fixed: numba/colorama init on the UMAP worker thread

**The crash (second one captured in `logs/crash.log`, session 17:53).** A `Fatal Python
error: Aborted` / Windows access violation on the **`[embed-precompute]`** background
thread, stack: `Garbage-collecting → colorama…win32._winapi_test ← colorama.init ←
numba.core.errors ColorShell.__init__`. Distinct from the earlier band-region-drag scatter
crash (already fixed); this one fires from the background embedding precompute.

**Root cause.** The Clustering embeddings (UMAP, and t-SNE) are fit on a background worker
thread. UMAP pulls in **numba**, which is therefore imported *for the first time on that
worker thread*. numba's error module decides at IMPORT time (numba/core/errors.py:200,
keyed on the `NUMBA_DISABLE_ERROR_MESSAGE_HIGHLIGHTING` env var) whether to use a
colorama-backed highlight scheme — whose `ColorShell.__init__` calls `colorama.init()`,
which makes a ctypes Windows-console API call. That first-time init running on a worker
thread, when a cyclic-GC pass fired mid-winapi-call, produced the access violation and
aborted the whole process. (The pre-warm thread warmed scikit-learn but not numba, so
nothing initialized numba on the main thread first.)

**Fix.** Set `NUMBA_DISABLE_ERROR_MESSAGE_HIGHLIGHTING=1` at the very top of
`napari_explorer.py` (via `os.environ.setdefault`, before anything can import numba). With
it set, numba uses `NOPColorScheme` and **never imports or initializes colorama** — the
crashing code path is removed outright, not merely moved to the main thread. Verified: with
the app imported, `type(numba.core.errors.termcolor())` is `NOPColorScheme` and `ColorShell`
is never defined. The only thing lost is colorized numba *tracebacks* in the dev console — a
nicety we don't rely on.

**Verification.** New subprocess regression test `test_numba_no_colorama.py` (fresh
interpreter, env var explicitly unset) asserts that importing the app forces numba's
NOPColorScheme and no `ColorShell` — guarding against a future import-reorder reintroducing
the colorama path. `py_compile` + offscreen import clean. Needs Herb's confirmation over
time (open Results/Clustering repeatedly so the UMAP precompute runs → no crash).

**Methodological note.** None — display/console behavior only; no data touched.

---

## 2026-07-05 — Stable blank identifiers (so per-band exports never collide on a blank number) + Heatmap sort trimmed

**Motivation.** Two requests. (1) Herb asked whether blank (background-point) naming needs
to stay fixed. It does: the collected results re-identify blanks by the number in their
name — `pointlist_results` parses `blank_(\d+)` and the per-band merge dedups on
`(kind, id)` **first-wins**. Blank names were derived from the blank's *list position*, so
removing a blank between per-band exports renumbered the later blanks; two physically-
different blanks could then collide on one number and one blank's background spectrum would
be silently dropped at merge — a data-integrity risk in exactly the "adjust blanks between
bands" workflow. (2) He asked to trim the Heatmap "Sort rows by" menu to just fluorescence.

**What changed.**
- New pure, unit-tested module `src/blank_ids.py` (5 tests) manages a monotonic id per
  blank: `assign_fresh`, `add_one`, `remove_at` (survivors keep their id), `synced`
  (self-healing pad/truncate). Ids are never reused (a retired id — possibly already
  exported/acquired — never comes back).
- The app keeps `_state["blank_ids"]` **parallel** to the placed blanks plus a monotonic
  `_state["blank_seq"]`, updated at every mutation (place / remove / auto-pick / clear).
  Both WITec export paths (`_export_one_band` per-band, and `_build_blank_targets` for the
  whole-list export) now name each blank `blank_{stable_id:03d}`, and the ids **persist in
  the session** (`blank_ids.json` / `blank_seq.json`; old sessions synthesize 1..N on
  restore). `_live_band_blanks` now returns `{band_idx: [(id, x_um, y_um, in_hull)]}`.
- Heatmap "Sort rows by" now offers only *Acquisition order* + *Fluorescence: …*
  (Cell Area / Band A/B mean removed from the menu; `_var_values` still supports them if
  re-added later).

**Methodological / data-integrity note.** This does not change any coordinate, spectrum, or
which blanks are exported — only the **name** each blank carries, making it stable and
unique per physical blank across per-band exports so the downstream merge never conflates
two blanks. It removes a silent background-spectrum-loss failure mode.

**Verification.** 5 new `blank_ids` unit tests (incl. the remove-then-add no-reuse
invariant) + full suite 288 passed (10 pre-existing headless-OpenGL errors unrelated);
compile + offscreen import clean. A 4-lens adversarial review (sync invariant / naming
collision / session round-trip / regression) found one nit — a session saved with the
blanks *cleared* persisted `blank_seq` but never re-applied it (the restore was gated on
`blank_px`), so after a fresh restart the counter could restart at 1 — now **fixed** by
restoring the counter independently (kept monotonic via `max`).

---

## 2026-07-05 — Heatmap: label the two colorbars (Raman intensity vs the sort variable)

**Motivation.** The Heatmap tab shows two colorbars and it wasn't clear they describe
different things: the magma bar is the big heatmap's Raman intensity, and the viridis bar
is the thin left strip = the per-cell variable the rows are sorted by. The viridis bar was
unlabeled, so the two looked redundant/confusing.

**What changed.** The magma bar's label is now **"Raman intensity (a.u.)"** (was
"Intensity (a.u.)"), and the viridis strip bar is labeled **live with the current sort
variable** (e.g. "Fluorescence: Live/Dead", "Cell Area", "Band A mean") — updated whenever
the sort changes; the strip + its bar are hidden in unsorted/acquisition order. Display
labeling only; no data or scaling changed.

**Verification.** `py_compile` + offscreen import clean; confirmed via a pyqtgraph probe
that `ColorBarItem.setLabel` updates the axis label the constructor's `label=` sets. Needs
Herb's visual confirmation in the Heatmap tab.

---

## 2026-07-05 — Blanks added after "Compute Bands" were dropped from the export (data-integrity fix)

**Motivation.** Herb reported that after placing **new** blank (background) spots into a
focal band and exporting that band's WITec point-list, only the blank(s) that had already
been in the band at compute time were written — the newly-placed blanks were silently
missing. Blanks are the background points that make per-band background subtraction
possible, so dropping them directly degrades the quantitative pipeline.

**Root cause.** The blank→band assignment (`band_blanks`, mapping band index → the blank
indices that fall in it) and the blank stage coordinates (`blank_stg`) were computed
**once**, at "Compute Bands", from a snapshot of the placed-blank list, and stored in the
band plan. `_export_one_band` read that frozen snapshot. Blanks placed *after* Compute
Bands were never re-binned, so they never reached the export. (The same routine already
used the *live* points-per-cell value rather than the compute-time snapshot — blanks
simply never got the same live treatment.)

**What changed.** Export now re-bins the **current** placed blanks at write time:
- New pure, unit-tested helper `focal_bands.bin_blanks_to_bands(band_idx, in_hull,
  band_cells)` encodes the "which blanks go to which band" rule — only blanks landing in a
  cell-bearing band are exported, and out-of-hull blanks are kept (binned by their
  extrapolated Z, matching the cells' `include_extrapolated=True`), returning the count of
  extrapolated blanks for the log. (4 new tests.)
- New `_live_band_blanks(bp)` re-projects `_state["blank_px"]` through the stored plan
  geometry (transform, focus surface, tolerance, z0, raw-bin count, cell-bearing bands) —
  none of which depends on the blank set — so the blank band indices stay consistent with
  the cells'. `_export_one_band` uses this instead of the stored snapshot.
- Band-compute's inline binning was refactored onto the same helper (its snapshot is now
  only used for the compute-time log message and as a fallback).

**Methodological decision / data-integrity note.** This changes **which background points
are written to the acquisition list**, so it affects the data actually collected and hence
background subtraction. The rule is unchanged (blank binned to the fixed-Z band its
predicted focus Z falls in); only the *timing* moved from compute-time to export-time so
the current blank set is always what gets exported. On any error in the live re-bin, export
**falls back to the compute-time snapshot** rather than returning zero blanks — so the fix
can never export *fewer* blanks than before for a user who did not add any. Blank naming is
`blank_NNN` by live blank index and `kind="blank"`; the downstream collection / background
pipeline keys on `kind`, not on the exact index, so re-indexing is safe.

**Verification.** 4 new `bin_blanks_to_bands` unit tests + full suite 283 passed (10
pre-existing headless-OpenGL errors unrelated); compile + offscreen import clean. A 3-lens
adversarial review (correctness / regression / edge-cases) confirmed the drop-all-blanks-
on-error worry was already handled (snapshot fallback + restored sessions rebuild the band
plan with a live surface/transform) and surfaced two nits: (1) the export path discarded
the out-of-hull warning that band-compute emits — **fixed** by returning the per-blank
in-hull flags from `_live_band_blanks` and logging a per-band "N blank(s) outside the
focus-surface hull" notice at export, restoring parity; (2) blank *names* are position-
based, so removing a middle blank between exports renumbers later blanks — noted as a
label/traceability quirk only (collection + background subtraction key on `kind="blank"`,
not the name), left as-is. Needs Herb's interactive confirmation: place a new blank in an
already-computed band, export it, and confirm the new blank now appears in the CSV.

---

## 2026-07-05 — Results BF rotates on tab/mode switch (same sig-guard bug, now fixed)

**Motivation.** Herb reported that switching among the Results sub-tabs (Ask / Clustering
/ Heatmap / Group Stats) or between modes and back to Results left the left-hand
brightfield image looking rotated.

**Root cause.** The Results BF has its own orientation routine, `_apply_results_orient`,
which re-applies the Targeting-Setup flip/rotate to the BF. It carried the *same*
skip-if-unchanged guard I had just removed from the Explore BF: it re-applied the
`rotate()` transform only when the flip/rotate *signature* changed. But `rotate()` is
anchored on the viewport **centre**, so when the viewport is resized — which is exactly
what a tab-switch, a mode re-show, or a settling splitter does — the existing transform
is left anchored about the *old* centre and the image appears rotated. The guard skipped
the re-anchor a genuine resize needs.

**What changed.** `_apply_results_orient` now **always** re-applies `resetTransform() +
rotate()` (re-anchoring on the current viewport centre), and the `sigResized` trigger is
**debounced** (~30 ms, single-shot) so a settle burst coalesces into one apply (no shake)
while a real resize still re-anchors. The paint hold/reveal machinery (which suppresses
the BF until the analysis panel is built, so BF + tabs appear together with no
wrong-orientation flash) is unchanged. This mirrors the Explore BF fix exactly, so the
two BF views now behave identically.

**Methodological note.** None — this is display geometry only; no pixel data, intensity,
or spectra are altered.

**Verification.** `py_compile` + offscreen import pass. Needs Herb's interactive
confirmation (switch Results tabs / modes repeatedly → BF stays correctly oriented).

---

## 2026-07-05 — Directional significance coloring on the difference/correlation plots

**Motivation.** On the Group Stats and Ask (Compare / Correlate) plots the significant
wavenumbers were all marked in a single red, which said *whether* a wavenumber differed
but not *which way*. Herb asked for the direction to be encoded by color.

**What was implemented.** Every tested wavenumber now gets a dot colored by
direction × significance: **green** = significant increase (effect > 0), **red** =
significant decrease (effect < 0), **blue** = not significant either way. "Effect" is the
signed statistic already on the plot — Δ = mean_B − mean_A for Compare, Spearman ρ for
Correlate — so green means "higher in B" / "positively correlated" and red the reverse.
A small colored-dot **legend** sits under the plots in both the Ask tab and Group Stats.
The classification lives in a new pure module `src/diff_display.py`
(`sig_point_classes(effect, sig)` → up/down/ns boolean masks that partition every index
exactly once; shared `COLOR_*` constants and `legend_html()` so the dots and the legend
can never drift), unit-tested in `src/test_diff_display.py` (8 tests). The renderer
`_draw_diff_on` draws the non-significant blue dots smaller + semi-transparent so the
green/red significant dots stay legible across the ~600-point window.

**Methodological decision.** This is a **display-only** change — significance is still the
same permutation test under the currently-selected correction (Max-stat FWER /
Permutation-FDR / raw p); only the *coloring* of the already-computed points changed. No
statistic, threshold, or p-value was altered. The color follows the sign of the effect,
which is consistent for both the two-tailed Compare test and the (optionally one-tailed)
Correlate test — for a one-tailed Correlate direction the significant points are already
sign-constrained, so they render uniformly green or red as expected.

**Verification.** 8 new unit tests pass (partition correctness, sign handling, NaN/zero →
ns, length-mismatch guard, legend/color consistency); full suite 279 passed (10
pre-existing headless-OpenGL errors unrelated). A 3-lens adversarial review (semantics /
Qt-pyqtgraph / regression) with per-finding verification raised 3 nits, **0 confirmed**
after verification.

---

## 2026-07-05 — The random crash: ROOT CAUSE found + fixed (band-region drag) + Explore-rotate fix

**The crash (Task #14 — resolved).** The crash logging (added earlier) captured the first
real crash: a `Fatal Python error: Aborted` / Windows access violation with this stack —
`_recompute_scatter → ScatterPlotItem.setData → updateSpots → [Garbage-collecting] → access
violation`, triggered from `_region_to_spins` in a `LinearRegionItem.mouseDragEvent`. So the
"random closes" were **dragging a band-window region in the spectral viewer**:
`_regA`/`_regB` were wired to `sigRegionChanged`, which fires on *every* drag pixel, and each
fire re-ran `_recompute_scatter` (a full ~1400-point `ScatterPlotItem.setData`) — and, when
the heatmap was on, also `_redraw_bf_fills` (a gigapixel LUT redraw). That rapid re-setData,
crossing a Python cyclic-GC pass, hit a pyqtgraph/PySide refcounting use-after-free in the
C++ scatter and aborted the process. (This is why it felt random — it only happened while
dragging a band region, more readily with the heatmap on.)

**Fix.** Coalesce the drag (mirrors the scatter-gate throttle already in the app): the drag
(`sigRegionChanged`) now only updates the band spin values live + **debounces** a light
`_recompute_scatter` (40 ms), and the heavy recompute **and** the BF-fill redraw run once on
release (`sigRegionChangeFinished`). This collapses dozens of `setData` calls per drag to
~one, removing the rapid-fire-during-GC window.

**Explore BF rotate-on-heatmap fix.** Turning the heatmap on shows its colorbar, which
resizes the BF plot. The earlier "skip if orientation unchanged" guard (added to stop an
entry shake) *also* skipped the re-apply a genuine resize needs — so the rotation stayed
anchored about the old viewport centre and the image looked rotated. Replaced the skip-guard
with a **debounce**: the orientation re-applies once ~30 ms after the last resize, which
coalesces the settle burst (no shake) **and** re-anchors on a real resize (heatmap colorbar,
window resize) — fixing both the shake and the rotate-on-heatmap bug.

**Verification.** `py_compile` + offscreen import pass; full suite 271 passed (10 pre-existing
OpenGL errors). The crash + rotation need Herb's interactive confirmation (drag a band region
with the heatmap on → no crash; toggle the heatmap → no rotation).

---

## 2026-07-05 — Results: "What this means" box (raw-vs-preprocessed + sensitivity interpretation)

**Motivation.** A user couldn't read the co-primary result: a smooth, broadly-significant
*raw* ρ next to a band-specific *preprocessed* ρ, and no interpretation of the sensitivity
test. This adds a plain-language, neutral explanation of both.

**What was implemented (`_build_ask_widget` + `_build_group_stats_widget`; helpers in
`src/ask_summary.py`).** A collapsible **"What this means"** box (a checkable `QGroupBox`,
default expanded) under the plots, filled on Run:
- **Raw vs preprocessed** (`raw_vs_preprocessed(n_pre, n_raw, n_agree, n_total)`): states that
  *preprocessed* = baseline-removed + L2-normalized → **shape/composition** independent of
  overall brightness, and *raw* = **amplitude + shape**; reports the significant counts and
  how many agree. When raw is significant across ≥50 % of the window AND broader than
  preprocessed (`raw_broad`), it notes the raw difference is an **overall-amplitude** pattern
  (total signal), not band-specific, and that preprocessed isolates the composition bands.
- **Sensitivity robustness** (Group Stats, when the sensitivity test was run):
  `robustness(n_agree, n_pre, n_variants)` → "robust" (≥50 % of significant bands survive all
  variants), "partly robust", or "not robust", with the survivor count and a one-line cue
  ("stable regardless of preprocessing" / "depends on the preprocessing choice; interpret
  cautiously").
- Plus the single largest significant band (from the earlier `compare_highlights` /
  `correlate_highlights`).

**Methodological stance (Herb's choice: facts + neutral guidance).** The box names what raw
and preprocessed each capture (amplitude vs composition) and which to trust for composition,
but does NOT label the raw pattern an "artifact" or "confound" — whether an overall-amplitude
difference is biology (e.g. denser material) or technical (focus / thickness / background) is
a case-by-case judgment left to the operator. No molecular band naming. No change to any
statistic — the box only reads the existing permutation / Spearman / sensitivity results.

**Verification.** `ask_summary`: 11 pure tests (the two new helpers pin `raw_broad` at the
≥0.5-fraction-and-wider boundary and the robustness labels, no divide-by-zero at n_pre==0).
`py_compile` + offscreen import pass. GUI confirmation pending.

---

## 2026-07-05 — Ask tab: self-explanatory results (indicator, plain-language header, window note)

**Motivation.** The Compare/Correlate result was three plots + a terse "N sig" status —
hard to read for a non-statistician, with no cue that Run was working and no explanation of
why the x-axis stops near 3100 cm⁻¹.

**What was implemented (`_build_ask_widget`, new pure `src/ask_summary.py`).**
- **Loading indicator:** a wait cursor + the Run button reading "Running…" while the
  (main-thread) permutation/Spearman test runs, restored on every exit path (the UI is
  restored *before* the header is formatted, so a formatting hiccup can't leave a stuck
  cursor).
- **Plain-language header** auto-filled from the result via `ask_summary` (6 unit tests):
  `compare_highlights`/`correlate_highlights` return the largest **significant** effect
  (location, magnitude, direction, p; None if nothing significant). Compare is phrased as an
  **A→B transition** (Herb's choice): *"From <A> to <B>: <n> wavenumbers change significantly
  (<correction>, α); largest change at ~<wn> cm⁻¹ — the signal rises/falls there (Δ, p)."*
- **Group-named axes:** the difference plots now read `Δ = <B> − <A>` instead of a fixed
  "B − A".
- **Wavenumber-window note:** *"Analysis: <min>–<max> cm⁻¹ (<N> points). Preprocessing crops
  to the informative Raman window — the region near the laser line and beyond ~3100 cm⁻¹
  carries little cell signal and is dropped."* — answers "why ~600 and not all?".

**Methodological note.** The header is worded as a transition for readability, but the
statistic is a **between-group difference of the mean spectra** (a permutation test), not an
observed time course — a tooltip on the header states this so a methods write-up isn't
misled. No molecular/band-name assignment is auto-generated (that would fabricate domain
knowledge); only wavenumber, direction, magnitude, and p are reported. The `p` shows as
`p<1/(N_perm+1)` when it hits the permutation floor.

**Verification.** `ask_summary`: 6 pure tests (picks the largest *significant* effect, right
direction/p, None when none). `py_compile` + offscreen import pass; an offscreen check
confirmed the generated sentences. GUI confirmation pending (Run → wait cursor + header +
window note; flip A/B → direction word flips).

---

## 2026-07-05 — Focal-band exports now include blanks (distributed by Z)

**Motivation / bug.** A user acquired focal bands and was told "no blanks collected" when
enabling background subtraction. Investigation confirmed the warning was *correct*: the
per-band export (`_export_one_band`) built its point list only from `band_cells` — every
target was `kind="cell"`. Blanks were only ever written into the full "Export WITec
targets…" list, so band-by-band acquisition never collected any blank spectra, and
background subtraction had nothing to work with.

**Fix + methodological decision (Herb: distribute blanks by Z).** At band-compute time the
placed blanks (`_state["blank_px"]` → stage µm via the calibration transform) are now
binned into the **same** focal bands as the cells, by their predicted focus depth. Crucially
this uses `focal_bands.band_index_field(blank_xy, surface, tol, plan.z0, plan.n_raw_bins)`
— the cell plan's z0 + raw bins — NOT a fresh `assign_bands`, so a blank's band index
matches the cells' at that Z (verified: a blank near a cell lands in that cell's bin).
Blanks are assigned only to bins that actually contain cells (a blank in a cell-less Z-gap
is never exported, since that band is never acquired). `_export_one_band` appends its band's
blanks as `blank_NNN` (`kind="blank"`) targets, so the collected WITec result contains blank
spectra, which flow through `merge_band_results` → `point_spectra` → `mean_blank_spectrum`
and enable the background-subtraction toggle.

Consequence: each blank is measured once, at the Z of the band it falls in; a band that
contains no blanks still collects none, so background subtraction only becomes available
once at least one *acquired* band contained a blank. (Bands already acquired under the old
cells-only export must be re-exported after a band recompute to pick up their blanks.)

**Verification.** `focal_bands` suite (12 tests) passes; an offscreen check confirmed
`band_index_field` puts blanks in the same bins as neighboring cells; `py_compile` +
offscreen import pass. GUI confirmation pending (place blanks → compute bands → export a
band → its summary shows "+ N blanks", and a reloaded band result enables the toggle).

---

## 2026-07-05 — Blank-based background subtraction (whole-analysis) + session counters

**Motivation.** The acquisition collects *blank* points (bare substrate / media /
instrument background) alongside the cells. The preprocessor applies a *mathematical*
baseline, but subtracting the *measured* blank removes the real background directly. Herb
wanted a one-click Explore toggle to apply that across the whole analysis, plus a running
count of how much has been measured this session.

**Methodological decision (affects the quantitative spectra).**
- **What is subtracted:** the **mean of every collected blank sub-point spectrum**
  (`background.mean_blank_spectrum`), in raw CCD counts, subtracted per-wavenumber from
  each cell's raw spectrum (and each retained per-point spectrum) **before** the existing
  preprocessing (baseline → Savitzky-Golay → L2). It is a *measured-background removal*,
  complementary to — not a replacement for — the mathematical baseline fit.
- **Scope:** the whole analysis. When the Explore toggle *"Subtract background (blanks)"*
  is on, `build_art_from_merged` receives the mean-blank vector and every downstream
  output — the selected-cell viewer, the heatmap, Group Stats, Ask, and the (auto-
  recomputed) embeddings — is computed on background-subtracted spectra.
- **Co-primary "raw" also subtracted** (Herb's call): Group Stats / Ask crop the truly-raw
  `band_results.spectra`; when the toggle is on they subtract the identical mean blank from
  that raw crop (and the sensitivity analysis's full raw), so the "raw" and "preprocessed"
  reports stay consistent rather than differing by the background.
- **Off by default;** the flag is saved in the session (the mean blank is recomputed
  deterministically from the restored band results, so it is not itself stored). A figure's
  provenance is therefore unambiguous: the session records whether it was applied.
- **No blanks → no-op with a message.** Turning the toggle on with no blanks collected
  reverts it and tells the user to acquire blank points; a rebuild with the flag on but no
  blanks present computes `background = None` (unchanged spectra).

**What was implemented.**
- `src/background.py` (pure, 7 tests): `mean_blank_spectrum(point_spectra)` (mean over all
  `("blank", i)` sub-points; None if none) and `subtract_background(spectra, background)`
  (broadcast subtract; passthrough on None; raises on a wavenumber-length mismatch so a
  wrong background can never silently mis-subtract).
- `analysis_ingest.build_art_from_merged(..., background=None)` subtracts it before
  preprocessing (2 tests; `background=None` is byte-identical to the prior behavior).
- Explore: the toggle + a live **"Cells imaged: N · Cell spectra: M"** readout (cell
  spectra only — blanks excluded — per Herb) beside "Show spectral viewer". Toggling forces
  the (threaded) rebuild.
- **Cache-consistency (important):** background subtraction changes the spectra but not the
  `band_results_token`, so the build signature folds in a `bg=0/1` flag
  (`art["built_from"] = "<token>|bg=<0/1>"`); `_maybe_autobuild` and the Results-reuse
  token compare the composite, and the embedding fingerprint is content-based — so no cache
  (autobuild / Results reuse / embeddings) serves stale, un-subtracted data.
- The mean-blank vector is stashed in `_state["background_spectrum"]` for the co-primary
  raw path; the flag persists in the session display manifest and is restored before the
  autobuild applies it.

**Verification.** 16 pure tests (`test_background`, `test_analysis_ingest`) pass;
`py_compile` + offscreen import pass. GUI confirmation pending: toggle on with blanks →
spectra shift and every tab updates; no blanks → message; counters track band loads;
reload session → flag restored.

---

## 2026-07-05 — "Refresh from current scan" keeps the Raman viewer (band-results aware)

**Symptom (Herb).** Clicking Explore's "Refresh from current scan" while working with
Raman band data dropped the view to the cells dot plot ("no Raman yet") — the Raman
spectral viewer disappeared and all 5285 segmented cells replaced the ~1060 measured ones.

**Root cause.** The button is wired to `_build()`, the legacy pilot area-scan handler,
which only knows the old `scan_path` source: `if not st.get("scan_path"): _build_cells()`.
Herb's workflow uses **band results** (no `scan_path`), so the refresh fell straight into
`_build_cells()` → cells mode. `_build()` predates band results and never learned that they
are the active source, even though `_maybe_autobuild` already prefers them.

**Fix.** `_build()` now checks `band_results` first and, when present, refreshes via
`_build_from_band_results()` (staying in Raman mode, preserving the chosen scatter axis),
mirroring `_maybe_autobuild`'s "band results win over scan" preference. Falls back to the
legacy scan path, then the cells dot plot, only when there are no band results.

**No data change** — routing only; the refresh now rebuilds from the active Raman source
instead of discarding it. `py_compile` + offscreen import pass; GUI confirmation pending.

---

## 2026-07-05 — Window paint polish: Results BF+tabs appear together; Explore BF no longer shakes

Two follow-on paint-timing fixes after the Results-reuse change.

**Issue A — Results tabs lag the BF on a rebuild.** On a genuine rebuild the central
(BF) was shown first and the heavy analysis panel was populated a beat later, so the BF
flashed in ahead of the charts. Root cause: `_populate_results_panel` is deliberately
deferred to after the central is shown (building it earlier flashes the widgets as stray
top-level windows on Windows), so the two sides revealed at different times. Fix: keep the
deferred build but **reveal both sides together** — the BF's paints are held (a `hold`
flag on `_res_orient`, released only by `_reveal_results`) and the panel holder's updates
are disabled for the duration of the build (so the clustering build's `processEvents`
can't paint half a panel either); after the panel is built, the holder is re-enabled and
the BF revealed in the same step. A 700 ms backstop force-reveals the BF so it can never
stay hidden if the build stalls. (Repeat switches already reuse the window and are
unaffected.)

**Issue B — Explore BF shakes on entry.** `_apply_explore_orient` ran
`resetTransform()`+`rotate()` on *every* `sigResized`; re-entering Explore fires that
several times while the layout settles, re-rotating around a moving viewport center → a
visible shake. The Results BF already guards this with an orientation **signature** check;
ported the same guard to Explore (`_ex_orient["sig"]`) so a re-entry with unchanged
Mirror/Flip/Rotate skips the redundant transform entirely (the transform already persists
on the reused view). Re-applied only when the orientation actually changes.

**No data change** — paint/lifecycle timing only. `py_compile` + offscreen import pass;
the visual result (both Results sides appearing together; no Explore shake) is a GUI check.

---

## 2026-07-05 — Results: reuse the built window on switch (fix the per-entry delay)

**Symptom (Herb).** Switching *into* Results was noticeably slow every time — not just the
first — while Explore/Targeting switched instantly.

**Root cause (traced, not guessed).** `_switch_to_explore` calls `_open_explore_window()`,
which builds once and **reuses** the window on later switches. `_switch_to_results`, by
contrast, always called `_open_results_window(rebuild=True)` (the `rebuild` flag bypasses
the `if _results_windows and not rebuild: return` cache) and then rebuilt a **fresh**
`_make_analysis_panel` via `_populate_results_panel` on *every* entry — re-rendering the BF
overview + per-cell fills and all four tabs (Ask plots, Clustering's eager PCA compute, the
full Heatmap image + two colorbars, Group Stats plots). That full rebuild was the delay;
`autobuild(sync=True)` and `_show_central_override` are shared no-ops on both paths.

**Fix.** `_switch_to_results` now reuses the already-built Results window when nothing it
depends on changed, mirroring Explore's reuse + the `autobuild` token pattern. A
`_results_token()` = `(art["built_from"], current named-groups map)` is stored at build; on
switch, if a window exists, is fully built, and the token matches, the existing central
widget is re-shown (instant) and the heavy `_populate_results_panel` is skipped. Only a
changed token — new band / re-segmentation / re-gating — triggers a rebuild (unchanged
path). Orientation reapply runs on both paths.

**No data change** — lifecycle/caching only; a rebuild still happens whenever the data or
gating actually change, so the view can never show stale results. `py_compile` + offscreen
import pass; confirmation that repeat switches are now instant is a GUI check.

---

## 2026-07-05 — Embedding precompute: review fixes (token-scoped bookkeeping + read lock)

**Motivation.** Adversarial review of the auto-embedding feature found a reachable race
(no crash, but a regression of the feature's whole point — a UI freeze).

**Fixes (`src/napari_explorer.py`).**
- **Token-scoped completion writes.** `_embed_precompute["status"]`/`["in_flight"]` were
  keyed only by method, not by the run that produced them. With two overlapping band loads,
  a *stale* worker finishing could set `in_flight=False` / `status["tsne"]="ready"` while the
  *current* worker was still fitting — defeating the "Computing…" guard so that opening the
  sub-tab fell through to a **blocking main-thread re-fit**. Every bookkeeping write in the
  worker (and the `_on_embed_done` rebuild) is now guarded by the launch-time `my_token`, so
  a stale worker's finish is a no-op for state; only the current run is authoritative.
- **Cache read under the lock.** `_cache_load_embedding` now reads the npz under the same
  `_embed_cache_lock` the writer uses, so a read can't catch a half-written cache (which
  would miss → force the same blocking recompute).

**No data change** — concurrency/bookkeeping only. `py_compile` + offscreen import pass; the
7 `embed_precompute` tests still pass.

---

## 2026-07-05 — Results: tab memory + auto-computed, saved UMAP/t-SNE embeddings

**Motivation.** Two friction points in the Results panel: every Explore→Results switch
reset the open tab (top-level and Clustering sub-tab) to the defaults, and UMAP/t-SNE only
computed when their sub-tab was clicked — a 5–30 s main-thread freeze each. Herb wanted the
panel to remember where he was and the embeddings to be ready without clicking.

**What was implemented (`src/napari_explorer.py` + new `src/embed_precompute.py`).**
- **Tab memory.** `_results_tab_state` (session-run scope) holds the last top-level Results
  tab index and the last Clustering sub-tab index; the panel restores both when it rebuilds,
  so switching away and back returns to the same view.
- **Background precompute.** As soon as band data finishes loading
  (`_build_from_band_results._apply`), `_precompute_embeddings` fits **UMAP then t-SNE** on
  a single background worker thread (sequential, so the shared `results_embeddings_cache.npz`
  has one writer) and caches each. The Clustering sub-tabs are unchanged in spirit — they
  read the cache first, so once a fit lands the tab opens instantly; while a fit is still
  running the tab shows "Computing … in the background…" and a persistent Qt signal (emitted
  from the worker, delivered on the main thread) swaps in the scatter when it lands. No fit
  ever runs on the UI thread from merely opening a tab.
- **Single source of truth for params + fit.** `_embedding_params_str` / `_embedding_fit`
  are now used by BOTH the on-demand `_build_umap`/`_build_tsne` and the precompute, so their
  cache keys (`method__params__spectra-fingerprint`) and fits are byte-identical — the
  precomputed coords are guaranteed found by the sub-tab that later opens (verified: a
  save-under-precompute-key / load-under-build-key round-trip hits).
- **Persistence.** No new mechanism — PCA already rides in the session `results_snapshot`
  and UMAP/t-SNE in the bundled `results_embeddings_cache.npz`; auto-computing simply
  guarantees all three are present (hence saved) without a click.

**Methodological decisions (no change to the science).** The embeddings, their fixed
parameters (UMAP `random_state=42`; t-SNE `random_state=42`, `perplexity=min(30,n−1)`), and
the spectra they run on are unchanged — this only moves *when/where* they compute (background
vs click, off the UI thread) and remembers UI state. Concurrency safety: the worker touches
only numpy fits + the npz cache (never a Qt object); every cache write goes through a lock
(single writer); a spectra-fingerprint token means new data recomputes while unchanged data
no-ops; and the refresh signal is connected once to a dispatcher that forwards to the current
Clustering widget (rebuilt widgets can't accumulate stale connections into deleted objects).

**Verification.** New pure module `embed_precompute.py` with 7 tests pinning the
compute/no-op decision (`embed_needs_compute`). `py_compile` + offscreen import pass; both
`umap-learn` and `scikit-learn` present; cache-key round-trip confirmed. Full `pytest src/`
= 251 passed (the 10 `test_targeting_docks` errors are the pre-existing headless-OpenGL
ones). Interactive confirmation (embeddings appear without clicking; tab returns to last
position; reload shows all three) still to be done in the GUI.

---

## 2026-07-05 — Heatmap layout overhaul: strip flush to heatmap, static bars, Reset, contrast

**Motivation.** Second interactive pass (Herb): the heatmap had gone dark, the colorbar
level handles were confusing ("I don't get the sliders"), the strip was stranded far to
the left of the heatmap, and there was no way to reset.

**What changed (`_build_heatmap_widget`, Results path).**
- **Contrast.** Intensity levels are now the **1st–99th percentile** of the data (held
  fixed across reorders) instead of raw min–max. Raw min–max let a single bright peak set
  the top of the scale and pushed the whole map to black; the percentile range restores
  the vivid magma contrast.
- **Static colorbars.** Both colorbars are now `interactive=False` — plain labeled scales
  with **no draggable handles**. The handles were pyqtgraph level controls (drag to change
  which value maps to darkest/brightest); they read as mysterious sliders, so they're gone.
- **Layout.** Rebuilt on a single `GraphicsLayoutWidget` so the color strip sits **flush
  against the heatmap's left edge** sharing the cell (Y) axis: `[Cell axis + strip] |
  [heatmap] | [Intensity bar] | [variable bar]`. The long "sorted by …" text moved to a
  status label in the control row (`N cells · sorted by <var> ▲ · M missing`), keeping the
  strip narrow.
- **Reset button** — returns to acquisition order, most-at-top, and refits the view.

**No data change** — contrast, layout, and controls only; spectra and ordering math
unchanged.

**Verification.** `py_compile` + offscreen import pass; an offscreen replica of the full
build→sort→acquisition→reset cycle runs clean (max cell lands at top, acquisition order is
identity, percentile levels held). GUI confirmation of the rendered result pending.

---

## 2026-07-05 — Heatmap follow-up: strip made visible + colorbars added

**Motivation.** Interactive check (Herb) of the sortable heatmap: the sort-variable
strip did not appear, and neither the strip nor the heatmap showed a numeric scale.

**Root cause + fix.** The strip was a narrow plot that still drew its own cell-numbered
Y axis, which consumed the full ~34 px width and left no room for the color column. Fix:
hide the strip's own axes (the heatmap's Y axis already carries the cell scale) and set an
explicit X range so the color fills the strip. The strip is now a **scalar** viridis image
(not hand-built RGBA) so a pyqtgraph `ColorBarItem` can attach to it, giving the sort
variable a labeled numeric scale; a second **magma `ColorBarItem`** on the heatmap gives
the spectra a fixed **Intensity (a.u.)** scale. Heatmap levels are computed once from the
data (min–max) and held fixed, so reordering rows never rescales the colors. NaN/missing
readouts now render as the lowest color (they already sort to the low end); the earlier
gray-for-missing shade was dropped in exchange for the attachable colorbar.

**No data change** — still a pure view control; only the strip rendering and two color
scales were added.

**Verification.** `py_compile` + offscreen import pass; an offscreen replica of the full
build+redraw sequence (both colorbars, scalar strip, hidden axes, most-at-top/bottom)
runs with no errors and correct levels. Pending Herb's confirmation in the GUI that the
strip and both scales now render.

---

## 2026-07-05 — Results: sortable Heatmap rows + a sort-variable strip

**Motivation.** The Heatmap (cells × wavenumbers) drew one row per measured cell in
fixed acquisition order, which carries no biological meaning. Ordering the rows by a
per-cell variable — e.g. fluorescence (Live/Dead), most-stained at the top — turns a
Raman trend that co-varies with staining into a visible top-to-bottom gradient, and lets
one check whether Raman-defined groups fall into more- or less-stained cells.

**What was implemented.**
- New pure module `src/heatmap_sort.py` (`heatmap_sort_order`, 8 unit tests): returns the
  integer row permutation that sorts a per-cell value array. NaN (missing readout) is
  treated as the lowest value so those rows group at the least-valued end and are never
  dropped. Because pyqtgraph draws image row 0 at the **bottom**, an ascending sort places
  the largest value in the top row — so "most at top" needs no reversal; the permutation
  is reversed only for "most at bottom".
- `_build_heatmap_widget` (Results/`ctx` path) is now an interactive widget: a **Sort rows
  by** dropdown (Acquisition order · each Fluorescence channel · Cell Area · Band A/B mean),
  a **direction toggle** (default most-at-top), and a thin **value strip** beside the
  heatmap — a viridis-colored column encoding the sort variable per row (gray = missing),
  Y-linked so it scrolls with the heatmap. The legacy Analysis (`ctx is None`) heatmap is
  unchanged (bare, fixed order).

**Methodological decision — no data change.** This is a pure view control: the spectra
values, preprocessing, and every downstream statistic are untouched — only the row order
and an added color encoding change. **Alignment safety:** the sort variable is joined to
the heatmap rows **by cell id** (not positional), and the single `order` permutation is
applied identically to the image rows, the variable, and the strip, so spectra can never
be mis-mapped to cells. No persistence (transient view state).

**Verification.** `heatmap_sort.py`: 8 pure tests pass (ascending/descending, NaN-as-
lowest at the correct end, permutation invariance, tie stability, round-trip). Widget:
`py_compile` + offscreen import pass; an offscreen check confirmed the viridis LUT
(256×3), the RGBA strip construction, and that the max value lands in the top row with NaN
gray at the bottom. Full `pytest src/` = 244 passed (the 10 `test_targeting_docks` errors
are the pre-existing headless-OpenGL ones). Interactive confirmation of the rendered strip
+ live re-sort still to be done in the GUI.

---

## 2026-07-05 — Explore: band-results build runs off the UI thread (responsiveness)

**Motivation.** Loading a newly acquired focal band froze the window for several
seconds. The cost was the per-cell preprocessing in `analysis_ingest.build_art_from_merged`
(baseline / smoothing / L2 over every cell's spectra), which runs on *every* band load
(a band load calls `_set_band_results` → the Explore `autobuild` → `_build_from_band_results`)
and again on entering Explore. It all ran synchronously on the Qt main thread, so the
whole app stalled.

**What was implemented (`src/napari_explorer.py`, `_build_from_band_results`).** The
function was split into a **Qt-free compute half** (`_compute`: `build_art_from_merged`,
the brightfield overview + contrast percentiles, and the per-cell fluorescence join —
all pure numpy) and a **Qt apply half** (`_apply`: mode switch, image/scatter/label
updates, status text). The compute now runs on a `threading.Thread` behind a small
app-modal "Processing Raman spectra…" busy dialog; the result is marshalled back to the
main thread via a `QObject`/`Signal` with a `QueuedConnection`, and `_apply` does all
widget work there. Numpy/scipy release the GIL during the heavy math, so the window
stays responsive. Rapid successive band loads are coalesced (a re-entrant load sets a
`pending` flag and the build repeats once when the current one finishes).

**Methodological decision — no data change.** The threading is purely about *where* the
computation runs; the spectra, preprocessing, per-cell means, FL join, and everything
downstream are byte-for-byte identical to the previous synchronous path. Only the
worker touches pure arrays; no widget or pyqtgraph object is accessed off the main
thread (the usual cause of Qt crashes). Two callers that read `art` on the very next
line — the Results snapshot (`_compute_results_snapshot`) and Results-mode entry — pass
`sync=True`, which runs the same compute inline (still behind the busy dialog) so they
never observe a half-built `art`; if an async build is already in flight, the sync path
pumps the event loop until it delivers.

**Verification.** `py_compile` + offscreen import pass; the pure suites
(`test_analysis_ingest`, `test_pointlist_results`, `test_correlation`,
`test_group_stats`, 44 tests) pass unchanged. Interactive confirmation still needed:
load a band and check the busy dialog appears and the window stays draggable/responsive
during processing, and that Results/snapshot still see the data.

---

## 2026-07-05 — Explore: a Raman refresh keeps the chosen scatter axis (UX)

**Motivation.** When Raman data was already loaded and the user loaded *more* spectra
(a newly acquired focal band), the Explore panel rebuilt and snapped the scatter back
to the default two-band axes — discarding a scatter axis the user had deliberately set
(e.g. Y = Fluorescence, to read the live/dead split against the Raman groups). The
intent is that a refresh should *update the data in place* and stay on the current view.

**What was implemented (`src/napari_explorer.py`).** Added a small `_view_mode` state
(`"raman"` / `"cells"` / `None`). `_set_mode_raman()` now applies the two-band default
axis **only when entering Raman mode** (from cells mode or first load); when it is
already in Raman mode and merely refreshing on new spectra, it preserves the user's
current `_axis_state`. `_set_mode_cells()` records the mode symmetrically. No change to
any computed quantity — this only governs which axes are displayed after a rebuild.

**Note.** The fluorescence *channel* selector is still rebuilt on refresh; with the
single live/dead stain in use this is a no-op (one channel). If multiple FL channels
are ever present, preserving the selected channel across the clear/repopulate is a
follow-up.

**Verification.** `py_compile` + offscreen import pass. Behaviour to be confirmed
interactively (load band → set Y=Fluorescence → load another band → axis stays).

---

## 2026-07-05 — Ask tab: final review fix — Compare re-fetches spectra each run (data-integrity)

**Motivation.** A final adversarial review of the guided-analysis feature found a
latent data-integrity bug in the Ask tab's **Compare** template. The Results panel is
built once per app session and cached, but the per-cell spectra/ids it analyses
(`art['spectra']`, `art['ids']`) are *reassigned to new arrays* whenever the dataset
changes underneath it — a session reload, a re-run segmentation, or newly loaded band
results. `_ask_run_compare` had captured `spec`/`ids`/`wavenumbers` once at build time
and reused that stale snapshot on every run, while reading the group membership fresh.
Because segmentation cell-ids are typically sequential `1..N`, a stale id array could
still *match* a current group's ids by numeric coincidence — silently comparing the
wrong spectra to the named groups, with no error, and feeding a wrong difference
spectrum straight toward a methods section. (The Correlate template already re-fetched
correctly, as did Group Stats via `_spec_ids_wn`; only Compare was affected.)

**What was implemented (`src/napari_explorer.py`, `_build_ask_widget`).**
- `_ask_run_compare` now re-fetches `spec`/`ids` from `ctx.get_data()` and the
  wavenumber axis from `ctx.wavenumbers` **at the top of each run**, exactly as
  Correlate and Group Stats do, so a comparison is always over the currently loaded
  cells. The build-time snapshot is retained only to seed the pickers.
- Added `_ask_refresh()` (wired to the Results tab-changed signal): when the user
  switches back to the Ask tab it repopulates the group dropdowns and the Correlate
  variable dropdown from the *live* named groups / fluorescence channels, preserving
  the current selection when it is still valid. Previously a group gated or renamed in
  Explore after Results was first opened would not appear as a selectable option.
- **Correlate co-primary transparency.** `spearman_perm` drops non-finite rows
  independently for the preprocessed vs. raw spectra, so in principle the two tests
  could run over different cell counts. The Correlate status line now reports the cell
  count `n` for each and prints an explicit warning if the raw and preprocessed counts
  differ, rather than presenting side-by-side "N sig" numbers that were silently over
  different cells.

**Methodological decision.** No statistic changed — the permutation tests, the
co-primary raw+preprocessed design, and the corrections are all untouched. This is
purely a data-plumbing correctness fix: the guarantee is now that a *Compare* result
always reflects the cells currently loaded, never a stale snapshot from a previous
dataset.

**Verification.** `python -m py_compile` + offscreen import of `napari_explorer`
both pass. The pure suites (`test_correlation`, `test_group_stats`, `test_group_fl`,
25 tests) pass unchanged; the full `pytest src/` run is 236 passed with the 10
pre-existing OpenGL/GL-context errors in `test_targeting_docks.py` (headless-only,
unrelated). GUI paths remain to be exercised interactively.

---

## 2026-07-05 — Results: Ask-tab **Correlate** template (Spearman ρ + permutation, co-primary)

**Motivation.** The Ask tab could only *compare two named groups*. Many biological
questions are instead about a *continuous* covariate — "as fluorescence rises, which
Raman bands move?" — where dichotomising cells into groups throws away information.
This adds the second Ask template, **Correlate with a variable**, so a user can ask
that question directly against any per-cell continuous variable and read the answer as
a per-wavenumber correlation spectrum.

**What was implemented (`src/napari_explorer.py`, `_build_ask_widget`).**
- A new **Correlate row** (shown/hidden by the template selector, sharing the same
  `N=` / `α=` / correction / Run / Save / status controls as Compare): a **variable**
  picker populated from the *current* data — one item per fluorescence channel
  (`Fluorescence: <ch>`) plus `Cell Area`, `Band A mean`, `Band B mean` — and a
  **direction** picker (`increases` / `decreases` / `changes either way`).
- `_ask_variable_values(label)` returns that variable's per-cell values aligned to
  `art['ids']` (fluorescence from `art['fl'][ch]`, area from `art['area']`, band means
  from the live `_explore_ops["band_means"]` callable). Because `ctx.get_data()` returns
  `art['spectra'], art['ids']` in the same order, the variable vector `x` aligns row-for-row
  with the spectra.
- `_ask_run_correlate` calls `correlation.spearman_perm(spectra, x, direction, n_perm,
  alpha, seed=0)` and renders the observed Spearman ρ spectrum (with the chosen
  correction's significant wavenumbers marked) via the shared `_draw_diff_on` helper.
- The single **Run** button now dispatches by template (`_run` → `_ask_run_correlate`
  when the selector is `correlate`, else `_ask_run_compare`).
- **Save** was made template-aware: a correlate result is persisted to
  `_state["ask_results"]` with `template="correlate"`, the variable + direction, and
  per-wavenumber `rho` / `p_raw` / `fwer_sig` / `fdr_sig` for both the preprocessed and
  the co-primary raw test (plus the same git-commit + timestamp provenance stamp as
  Compare).

**Methodological decisions (affect the quantitative result).**
- **Statistic = Spearman ρ** (Pearson on ranks) per wavenumber; **inference is
  permutation-only** (the x-rank vector is shuffled without replacement and all
  per-wavenumber ρ recomputed), with empirical p = (count+1)/(N+1) and the tail chosen
  by the direction. Multiple-comparison control uses the *same* permutation null
  (max-statistic FWER and permutation-FDR), so it stays valid under the L2-normalisation
  induced negative dependence — the exact analog of the Compare/Group-Stats null. This is
  all in the untouched pure module `correlation.py`.
- **Co-primary raw crop matches Compare exactly.** The raw test re-pulls truly-raw
  `band_results` spectra for the same cells and crops them to the identical preprocessed
  wavenumber window using `np.searchsorted(raw_wn, wn.min())` … `searchsorted(..., wn.max(),
  side="right")` — the same crop logic already used by `_ask_run_compare` and Group Stats
  `_run`, so preprocessed and raw results are directly comparable.
- Non-finite cells (missing fluorescence, all-NaN spectra) are dropped *inside*
  `spearman_perm`; the getter simply passes the full aligned vector.

**Verification.** `python -m py_compile src/napari_explorer.py` → OK; offscreen import
(`QT_QPA_PLATFORM=offscreen python -c "import napari_explorer"`) → OK; the untouched
`correlation.py` unit tests (`pytest src/test_correlation.py`) → 7 passed. UI wiring
reviewed by reading the diff (row present, combos populated from live data, dispatcher
routes by template, save branch guarded).

---

## 2026-07-05 — Results: persist Ask-tab Compare results in the session (Phase 1 complete)

**Motivation.** The Ask tab's Compare template could run a comparison but its
**Save → session** button was a no-op — a result vanished when the app closed. This
change wires the button up and threads the saved records through the session
save/restore path, completing **Phase 1** of the Ask feature: name any number of
groups (from an FL-intensity threshold plus a Raman two-band scatter gate in Explore),
ask a plain-language "Compare two groups" question, and keep the answer with the
session so it is traceable and reproducible when writing up methods.

**What was implemented (`src/napari_explorer.py`).**
- `_ask_save` in `_build_ask_widget` replaces the `lambda: None`. It reads the last
  Compare payload (`_last["payload"]`), stamps it with the short git commit
  (`git rev-parse --short HEAD`, guarded → `"unknown"`) and an ISO timestamp, and
  appends a JSON-friendly record to `_state["ask_results"]` (via the shared
  `_targeting_shared["state"]` dict, `setdefault`-ed so the first save creates the
  list). The status line gains a `✓ saved to session (commit <hash>)` confirmation.
- The record mirrors the Group Stats `_save` payload exactly: `template="compare"`,
  the two group names, per-wavenumber `delta` / `p_raw` / `fwer_sig` / `fdr_sig` for the
  PREPROCESSED test, a `params` block (`correction`, `n_perm`, `alpha`, `n_a`, `n_b`,
  `fwer_threshold`, a prose `test` description, `git_commit`, `saved_at`), and — when the
  co-primary raw test ran — a parallel `raw` sub-block with the same per-wavenumber arrays
  restricted to the identical wavenumber window.
- Session save: the display manifest now carries
  `"ask_results": list(_state.get("ask_results") or [])`, next to `group_stats_result`.
- Session restore: `_apply_session` reads `_disp.get("ask_results")` and, if present,
  restores it into `_state["ask_results"]` — the same guarded pattern used for
  `group_stats_result`.

**Methodological decisions (these touch the quantitative record).**
- **No new statistics were introduced in Phase 1.** Compare reuses the Group Stats
  co-primary permutation test verbatim (see the prior entry); this task only serializes
  the already-computed result. The saved arrays are the exact `PermResult` fields
  (`.delta`, `.p_raw`, `.fwer_sig`, `.fdr_sig`, `.fwer_threshold`, `.n_a`, `.n_b`) cast to
  plain lists/ints, so a reopened session reproduces the same numbers that were on screen.
- The provenance stamp (git commit + timestamp + a prose `test` string naming the
  two-tailed permutation test, the `mean_B − mean_A` delta, the empirical
  `(count+1)/(N+1)` p-value, and the max-stat-FWER / permutation-FDR corrections) is what
  makes each saved comparison auditable back to the exact code that produced it.
- `ask_results` is a **list** (append-only per Save press), so multiple named-group
  comparisons from one session are all retained rather than overwriting one another —
  unlike the single `group_stats_result` slot.

**Verification.** `python -m py_compile src/napari_explorer.py` → COMPILE_OK; offscreen
import (`QT_QPA_PLATFORM=offscreen python -c "import napari_explorer"`) → `import ok`.
Reviewed the diff: `_ask_save` builds the compare payload (+ optional raw block) and
appends to `ask_results`; the display manifest serializes `ask_results`; `_apply_session`
restores it. The save target (`_targeting_shared["state"]`) is confirmed to be the same
`_state` dict the manifest reads and `_apply_session` writes.

## 2026-07-05 — Results: new "Ask" tab with a Compare-two-groups template

**Motivation.** The Group Stats tab is powerful but front-loads statistical choices
(grouping mode, reference/other, correction, permutation count) before the user has
framed a *question*. The new **Ask** tab — placed first in the Results analysis panel —
lets the user pick a plain-language template ("Compare two groups") and auto-runs the
appropriate test, lowering the barrier to a first result. This task ships only the
Compare template; a Correlate template follows and is shown as a disabled placeholder.

**What was implemented (`_build_ask_widget` in `src/napari_explorer.py`).**
- A new first tab, "Ask", added to `_make_analysis_panel` ahead of Clustering.
- A "Your groups" summary label (`live (131) · dead (340)`, or a hint to gate + name
  cells in Explore), a template `QComboBox` (Compare enabled; Correlate a disabled
  placeholder label), and a Compare control row: group-A / group-B name combos, `N=`
  permutation count, `α=`, a correction combo (Max-stat FWER / Permutation-FDR / Raw p),
  a **Run** button, and a **Save → session** button (enabled after a run; its wiring is
  a later task, so it currently stores the result payload and is otherwise a no-op).
- Three stacked, X-linked pyqtgraph plots: group mean ± std, Δ preprocessed, Δ raw.

**Methodological decisions (these touch the quantitative result).**
- **The Compare template reuses the exact co-primary permutation test that Group Stats
  runs — no new statistics were written.** It calls the same
  `group_stats.permutation_test(X, mask_b, n_perm, alpha, seed=0)` on the PREPROCESSED
  spectra, and independently on the truly-RAW `band_results` spectra for the *same*
  cells, then reports both as co-primary. Significance masks come from the shared
  `_gs_sig_mask` helper and both difference curves are drawn by the shared
  `_draw_diff_on` helper, so correction semantics (FWER / FDR / raw-p) are identical to
  Group Stats by construction.
- **The raw co-primary spectra are cropped to the identical wavenumber window** used by
  the preprocessed test, via `np.searchsorted(raw_wn, wn.min())` … `searchsorted(…,
  wn.max(), side="right")`. This crop is copied verbatim from
  `_build_group_stats_widget._run` so the two tabs cover exactly the same wavenumbers and
  the "agree on N" count is well-defined. As before, raw carries no 532 nm
  stain-fluorescence artifact (the Fixable Blue stain is UV-excited), so it is a valid
  headline result.
- Groups are the user's **named** groups (`_explore_ops["get_groups"]()`), re-read fresh
  on every Run so the latest Explore gating is used; A ≠ B and each group non-empty are
  required before a test runs.
- `seed=0` is fixed (identical to Group Stats) so a given group pair + N + α is
  reproducible.

**Verification.** `python -m py_compile src/napari_explorer.py` → COMPILE_OK; offscreen
import (`QT_QPA_PLATFORM=offscreen python -c "import napari_explorer"`) → `import ok`.
Reviewed the diff: the Ask tab is first, Compare re-uses the shared permutation test /
significance / diff-plot helpers and the verbatim raw-window crop, and Correlate is a
disabled placeholder. `_build_group_stats_widget` was not modified.

## 2026-07-05 — Explore: name Raman-scatter groups instead of fixed A/B

**Motivation.** The Two-Band Scatter gating in the Explore panel previously froze a
polygon selection into one of exactly two groups, "A" or "B", via dedicated *Set Group
A* / *Set Group B* buttons. Two groups is too restrictive for the biology — a scan can
contain more than two populations worth separating (e.g. live / dead / debris, or
several treatment classes) — so grouping is generalized to an unlimited number of
user-named groups.

**What was implemented (Explore panel in `src/napari_explorer.py`).**
- Replaced the two fixed buttons with a **name field + one button**: a `QLineEdit`
  (placeholder "group name e.g. live") and a *Name this group* button. *Reset Groups*
  and *Clear Selection* are unchanged.
- `_set_group(name)` now takes the typed name (trimmed): it refuses an empty name or an
  empty gate with a status hint, otherwise assigns every gated cell id to that name in
  the `_groups` dict (`cid -> name`). The existing exploratory Live/Dead readout
  (`_group_fl_summary()`) and status styling are preserved verbatim.
- Colors are now assigned per **distinct group name** by a single shared helper,
  `_group_color(name)`, which ranks the name among the sorted set of current group names
  and indexes the existing 8-entry `_cluster_palette` (cycling if there are ever more
  than 8 groups). Both the BF fills (`_redraw_bf_fills`) and the scatter points
  (`_point_brushes`) call this helper, so the two views always agree on a group's color.
- `_redraw_bf_fills` was converted from a fixed 4-row status→color table (background /
  green / A-red / B-blue) to a per-cell-id RGBA LUT: background transparent, measured
  cells green, each grouped cell its `_group_color`. The rendering mechanism is
  unchanged (overview-resolution striding of the label mask before the LUT lookup, then
  `setImage` + `setRect` onto the full-res box) — only the color-selection logic
  changed, preserving the earlier gigapixel-safe downsampling fix.

**Methodological decisions / data impact.** This change is presentational and affects
only how gated populations are labelled and colored; it does **not** touch how any
quantitative value (fluorescence intensity, band means, cell area) is computed. Group
membership is still an exact set of cell ids per name. The cell-mode FL-gate split
(positives → red when there is no Raman) is preserved unchanged.

**Verification.** `python -m py_compile src/napari_explorer.py` → COMPILE_OK. Reviewed
the full diff: the two A/B buttons and their `clicked.connect("A")/("B")` wiring are
gone, replaced by the name field + single button wired to `_set_group(edit.text())`; the
old `_GRP = {"A":…, "B":…}` map is removed and all group coloring routes through
`_group_color`; `_reset_groups`, `_recompute_scatter`, and the FL-summary path are
untouched.

**Known follow-up (not in this change).** The Results tab seeds its own `_grp_a`/`_grp_b`
sets from Explore's `_groups` with `_grp_a if g == "A" else _grp_b`, which still assumes
the two fixed labels; with arbitrary names every non-"A" group collapses into "B" there.
That downstream consumer should be generalized in a separate change.

## 2026-07-05 — Results: fix blank panel (QComboBox NameError) + BF orientation catch-up

**Blank Results — root cause.** With the earlier no-Raman/ctx crash fixed, the analysis
panel build got far enough to reach its third tab and hit a **latent** bug:
`_build_group_stats_widget` used `QComboBox` / `QSpinBox` / `QDoubleSpinBox` / `QCheckBox`
/ `QPushButton` / `QApplication` without importing them in its nested scope (sibling
builders import their Qt widgets locally). `NameError: name 'QComboBox' is not defined`
threw inside `_make_analysis_panel`, taking the whole Results panel down → blank.
Clustering + Heatmap build before it, so they were fine; only Group Stats threw. Fix: a
local `from qtpy.QtWidgets import (...)` in that builder (`Qt`/`np`/`pg` were already in
scope). Also surfaced any *future* build error IN the panel (selectable red text +
traceback) instead of a silent blank, and `_populate_results_panel` now builds-then-flags
so a failure is recoverable on reopen.

**BF orientation "catch-up" — root cause.** The Results BF visibly rotated/flipped into
place on load. `_apply_results_orient` uses `bf_plot.rotate()`, anchored on the viewport
CENTER — which isn't sized until the widget is shown. Results rebuilds the BF fresh each
entry (unlike Explore, which reuses an already-sized panel), so the pre-show orient was
computed against an unsized viewport and the deferred post-resize re-apply visibly
corrected it. Fix: the BF's paints are suppressed (`setUpdatesEnabled(False)`) at build
and revealed only after the first POST-resize orient, so the wrong-orientation frame is
never painted; a `revealed` flag forces exactly one post-resize re-apply and then stops
the sibling deferred calls from re-flickering, with a `singleShot` safety-net reveal.

**Verification.** `py_compile` passes; stats suites pass. The orientation reveal is
guaranteed (sigResized + reapply + an unconditional safety `singleShot`), so the BF can't
stay hidden. Interactive confirmation (Results builds all three tabs; BF is correctly
oriented on the first frame) pending with Herb.

---

## 2026-07-05 — Fix: Results panel rendered empty (silent build crash)

**Motivation.** The Results view showed the bright-field on the left but a blank right
panel — no Clustering / Heatmap / Group Stats tabs at all.

**Root cause (parallel trace).** When the Explore analysis has no Raman spectra loaded
(cells-mode, or a session with no band results), `ctx.wavenumbers` is `None`. The
analysis-panel builders assume a wavenumber axis and crash at construction —
`_build_pca` → `_make_loadings_widget` calls `plot.plot(None, …)`, and
`_build_heatmap_widget` calls `wn.min()` on `None`. That exception was raised inside the
deferred `QTimer.singleShot(0, _populate_results_panel)` callback, so it was **silently
swallowed**; worse, `_results_state["built"]` was set to `True` *before* the build, so the
holder was left permanently blank with no retry.

**What.**
- `_make_analysis_panel` now has a **no-Raman guard**: when a ctx is supplied but
  `get_data()`/`wavenumbers` are empty, it returns a placeholder ("No Raman spectra loaded
  yet — load band results, then reopen Results") instead of building the crash-prone tabs.
- `_populate_results_panel` now **builds first and flags `built` only on success**, wrapped
  in try/except that prints the traceback — so a genuine builder error is visible in the
  console and a later reopen retries instead of staying blank.

**Verification.** `py_compile` passes; the stats suites pass (18/18). The guard makes
Results always render something (placeholder when no Raman, the real tabs when spectra are
present); the resilient populate turns any remaining builder failure into a visible,
recoverable error rather than a silent blank. Interactive confirmation pending with Herb.

---

## 2026-07-05 — Group Stats: report RAW and PREPROCESSED as co-primary

**Motivation.** Following the stain-photophysics correction (Fixable Blue is UV-excited,
so it does not confound the 532 nm Raman), the main argument for privileging preprocessed
over raw spectra in the live/dead permutation test was void. Herb's decision: report the
two as **co-primary** — run and display the test on both, letting the sensitivity
analysis be the point rather than picking one.

**What.** In the Group Stats tab (`_build_group_stats_widget`):
- The permutation test now runs on the **raw** per-cell spectra (`band_results.spectra`
  for the exact same cells, via an id→row map, so the raw matrix, the preprocessed
  matrix, and the A/B `mask_b` are all in the same cell order) **in addition to** the
  preprocessed test — always, whenever raw spectra are loaded (not gated behind the
  sensitivity checkbox).
- A second, stacked, X-linked **Δ raw** difference plot shows the raw result with its own
  significant wavenumbers; the preprocessed plot is relabelled **Δ preprocessed**. The
  group mean±std plot stays on the preprocessed (interpretable) spectra.
- The status reports both counts and, when the raw and preprocessed wavenumber axes match
  (same length + values), how many wavenumbers agree — e.g. `Preprocessed: 12 sig · Raw:
  9 sig · agree on 7`; if the axes differ it says so instead of comparing mismatched
  wavenumbers. The sensitivity-across-preprocessing line is appended when enabled.
- `_save` persists a `raw` block (delta, p, FWER/FDR masks, n_a/n_b, threshold) alongside
  the preprocessed result, and the provenance string is updated to say co-primary.

**Methodological decisions (quantitative).**
- Both tests use the **same** `mask_b`, `n_perm`, `alpha`, and `seed` (seed 0), so the raw
  and preprocessed results are computed over the identical set of label permutations —
  differences between them are due to the representation (raw vs baseline+normalized)
  alone, not the RNG. The permutation test is exact on either representation because
  per-spectrum preprocessing is blind to the group labels (labels stay exchangeable).
- The raw–preprocessed agreement count is only computed when the two wavenumber axes are
  identical; preprocessing that crops/reorders the axis would make a naive per-wavenumber
  intersection meaningless, so that case is reported honestly instead.
- Neither representation is privileged: both difference spectra are shown with equal
  weight; the mean±std picture uses the preprocessed spectra only because the raw baseline
  is not interpretable as a group difference.

**Verification.** `py_compile` passes; the pure `group_stats` (permutation_test /
sensitivity) suite passes (9/9) — the change reuses the already-tested primitives. The
co-primary wiring was adversarially reviewed (raw/label alignment confirmed correct: the
band-results `cell_ids` are unique and `art["ids"]` is an order-preserving mask of them,
so `_id2row` pairs `raw_X` with `mask_b` exactly). Two review refinements applied: (1)
the raw join is now gated to the band-results Results path (`ctx is not None`) so the
legacy area-scan Analysis tab can't mispair ids across pipelines; (2) the raw test is
restricted to the SAME wavenumber window the preprocessed test uses (preprocessing crops
370–3100, not resamples) so the two are directly comparable and the "agree on N" count is
actually reachable (the full raw still feeds the sensitivity variants). Interactive
confirmation pending with Herb.

---

## 2026-07-05 — Correction: the Live/Dead stain does NOT confound the 532 nm Raman

**What was wrong.** Earlier entries and the Group Stats methodology justified testing
the live/dead spectral statistics on preprocessed (not raw) data partly by claiming the
Live/Dead stain "fluoresces at 532 nm" and so imposes a fluorescence baseline on dead
cells' Raman spectra. Herb clarified the actual reagent: **Thermo Fisher LIVE/DEAD
Fixable Blue** — a UV-excited dye (~350 nm excitation, ~450 nm emission). The 532 nm
Raman laser does not excite it, and its ~450 nm emission sits below the 532 nm Raman
collection window, so **the stain is spectrally separated from the Raman and does not
contaminate the 532 nm spectra.** The "dye fluoresces at 532 nm" premise was incorrect.

**Implications.**
1. *Strengthens the FL↔Raman correlation view.* Because the stain is independent of the
   532 nm Raman, the Live/Dead fluorescence is a clean, independent viability label.
   Correlating Raman-defined groups against it (the new Raman-mode FL axis + per-group
   summary) is a legitimate cross-check, not circular. The "confound" caveat attached to
   that feature was based on the wrong premise and has been corrected in place.
2. *Weakens the main argument for preprocessed-over-raw stats.* The stain-fluorescence
   confound was the headline reason given; it is void. What remains is standard Raman
   preprocessing (broadband autofluorescence / substrate background, per-spectrum
   baseline + normalization) and the banded-Z intensity variation — real but weaker,
   and cellular autofluorescence differences are arguably signal, not confound. So a
   truly-raw test is more defensible than first argued. The raw-vs-preprocessed default
   is to be reconfirmed with Herb; the already-built **sensitivity analysis** across
   preprocessing variants is the arbiter and makes the choice empirically checkable.

**Action.** Corrected the two inline claims below (the FL-summary caveat and the Group
Stats "run on preprocessed" rationale) and the spectral-stats methodology memory; no app
code asserted the wrong fact, so no code change was needed.

---

## 2026-07-05 — Fluorescence axis in Raman mode + per-group Live/Dead summary

**Motivation.** In the Explore "targeted Raman" scatter, cells visibly cluster under
the Band A / Band B axes; the operator polygon-gated those clusters into Group A/B to
track them, then switched an axis to Fluorescence to ask whether the Raman-defined
groups fall into more- vs less-stained (Live/Dead) cells — but all points vanished.
Cause: `_set_mode_raman` clears `art["fl"] = {}` ("stale FL must not leak in") and the
band-results build never repopulates it, so the fluorescence axis had no values (the
group assignments, keyed by cell id, survived — they just had nothing to plot).

**What.**
- **FL join.** `_build_from_band_results` now joins the per-cell fluorescence
  readouts (computed in Targeting Setup, stored on `mosaic_cells` as `c["fl"][channel]`
  keyed by `c["id"]`) onto the Raman cells BY CELL ID, populating `art["fl"]` and
  syncing the channel combo. A Raman cell with no readout becomes NaN and drops out of
  the plot. The join runs after `_set_mode_raman` cleared `art["fl"]`, so it wins. This
  mirrors how cells-mode builds `art["fl"]`, but joins by id (the Raman cells are a
  subset) rather than by position.
- **Per-group summary.** A new pure module `group_fl.py` (`group_fl_summary` +
  `format_group_fl_summary`, 9 unit tests) computes, per Raman group, the count, the
  median fluorescence, and the % above the saved stain threshold. `_set_group` now
  appends this one-liner to the status bar when a group is assigned, e.g.
  `[Live/Dead] A: n=42, median 28000, 61% stained · B: n=157, median 18000, 4% stained`.

**Methodological decisions.**
- The summary is computed on the **raw fluorescence readouts** and compared against
  the **raw** saved stain threshold (`_state['fl']['gates'][ch]['thresholds'][0]`), so
  it is unaffected by the display-only "Log fluorescence axis" toggle. If no stain
  threshold was ever set on the FL gate, the % is omitted and only the medians show —
  which still answers "more vs less stained" by comparison.
- This is explicitly an **exploratory** readout to eyeball a trend, NOT a rigorous
  statistic. [Corrected 2026-07-05 — see the stain-photophysics entry above: the
  Live/Dead stain is Thermo **Fixable Blue** (UV-excited, ~350 nm ex / ~450 nm em), so
  it is NOT excited by the 532 nm Raman and IS an independent viability label;
  correlating Raman-defined groups against it is a legitimate cross-check, not
  circular.] It stays "exploratory" only because it is a median/visual summary; the
  rigorous group comparison is the permutation test in the Group Stats tab. The status
  line and the
  docstrings say so.

**Verification.** `group_fl.py`: 9 unit tests (medians, % above threshold, NaN drop,
absent-id skip, all-NaN group, length-mismatch guard, string formatting). `py_compile`
passes. Adversarial review confirmed the highest-risk points are correct: the join's
id space matches (segmentation assigns `cell["id"]=i+1`, the label mask, the WITec
`c{id}_p{k}` point names, and `build_art_from_merged`'s cell_ids are all that same id),
the join runs after `_set_mode_raman` cleared `art["fl"]`, NaN is handled, and the
saved threshold is stored in raw units (the log-axis toggle is display-only) so the
`% stained` comparison is unit-consistent.

Two review findings, one fixed and one deferred:
- **Fixed — stale summary.** The `% stained` figure was computed only when a group was
  assigned, so moving the FL threshold left it stale. `_apply_threshold(finalize=True)`
  now recomputes and re-shows the group summary when Raman groups exist.
- **Deferred — multi-channel.** In Raman mode the FL channel combo is hidden, so with
  more than one FL channel the summary/axis silently use the alphabetically-first
  channel. Not a problem for the current single-stain (Live/Dead) workflow, and the
  channel name is shown in both the summary and the axis label; a Raman-mode channel
  picker is a small follow-up if multi-stain is needed.

Interactive confirmation (FL axis plots the Raman groups; summary numbers appear on
grouping and refresh on threshold drag) pending with Herb.

---

## 2026-07-05 — Auto-open the Raman spectral viewer when data is present

**Motivation.** The Explore spectral viewer only appeared after a separate manual
"Load band results…" merge step; collecting bands during acquisition did not feed it,
so a reopened mid-acquisition session sat in "cells (no Raman yet)" mode with the
viewer hidden even though Raman had been collected. Requested behaviour: the viewer
should turn on automatically as soon as there is Raman data to work with, with a
toggle to hide it (default open).

**What.**
- **Pure core.** `pointlist_results.merge_band_results` gained a `seed` parameter.
  Given a prior `MergedResult`, it seeds the accumulator with that result's per-point
  spectra, gate groups, and wavenumber axis, then merges the new band(s) on top under
  the same first-wins dedup — so bands can be fed into the *running* analysis
  incrementally without re-reading files or losing earlier bands. Unit-tested:
  accumulates new bands, dedups a re-loaded band, preserves groups, and rejects a
  wavenumber-axis mismatch.
- **Auto-feed.** A shared `_set_band_results()` makes a result the active analysis
  source and refreshes Explore. The per-band "Load band result…" used during
  acquisition now merges each collected band into `band_results` (reusing the spectra
  it already read, `seed`=current) — this is the additive path that accumulates as you
  collect. The bulk "Load band results…" instead REPLACES the analysis with exactly
  the selected files (seed=None). Explore's existing `_maybe_autobuild` switches to
  Raman mode whenever `band_results` exists, so the viewer opens as soon as the first
  band is collected and updates as more arrive. A merge failure (e.g. a wavenumber-axis
  mismatch across bands) is caught and logged and never disturbs the coverage /
  completion tracking; the `_set_band_results` autobuild refresh also logs on failure
  (it fires on every band load, so a silent failure would strand the viewer).
- **Toggle.** A "Show spectral viewer" checkbox (default on) collapses/expands just
  the spectrum plot within Raman mode; it is hidden in cells mode. Default-open each
  session (state not persisted).

**Methodological note.** No change to any spectral value or to how the per-cell mean
is computed — the mean is still the average over a cell's sub-points, now recomputed
over the full accumulated set as bands are added. The token that gates the Explore
rebuild uses a monotonic per-session generation counter so an update always forces a
rebuild and cannot collide with a restored session's token.

**Reset path.** Only the per-band loader is additive; the bulk "Load band results…"
replaces the analysis with exactly the files selected, so it doubles as the reset/redo
after a wrong per-band add (re-pick the correct full set) — no separate reset control
needed. (This resolves the review's data-integrity concern about first-wins dedup
permanently keeping a wrongly-added band.)

**Auto-open on session load.** A saved session that already contains Raman data opens
the viewer automatically: entering Explore calls `_maybe_autobuild`, which sees the
restored `band_results` and builds Raman mode (`_set_mode_raman` → viewer visible,
toggle default on). One gap found by an adversarial trace: if the Explore panel was
already open (from a prior session in the same run) when a new session is loaded,
`_apply_session` did not re-trigger the rebuild, so it showed stale data until the
user left and re-entered Explore. Closed by calling the Explore autobuild at the end
of `_apply_session` (cheap no-op when nothing changed; skipped until Explore is first
built), so the panel — and the auto-opened viewer — reflects the loaded session
immediately regardless of the active view.

**Verification.** 4 new `merge_band_results(seed=…)` tests + full pure-module suites
pass (67/67 in the core set); `py_compile` passes; the wiring and the load→viewer
auto-open path were adversarially reviewed. Interactive confirmation (viewer opens on
band collection and on loading a Raman session; toggle works; survives reopen) pending
with Herb.

---

## 2026-07-05 — Fix: per-band Export buttons pushed off-screen by a long label

**Motivation.** The per-row "Export" buttons in the focal-band list disappeared. They
returned as soon as a band was marked "✓ complete" with a full ISO timestamp.

**Root cause (reproduced headlessly).** The band list has its horizontal scrollbar
off, and each row's list item used the row widget's full `sizeHint()` as its size
hint. A completed band's label ("✓ complete · N pts/cell 2026-07-05T06:59:23") is
wider than the panel, so the `QListWidget` sized *every* row to that widest content
(~976 px vs a ~498 px viewport) and the right-pinned Export button landed far past
the visible edge — clipped off-screen for all rows, with no scrollbar to reach it. A
minimal offscreen `QListWidget` repro confirmed buttons at x≈912 (clipped) with the
old hint and x≈428 (visible) with the fix.

**What.** The item size hint now uses width 0 (`QSize(0, rowHeight)`) instead of the
row's full width, so rows stretch to the viewport and the Export button stays in
view; an over-long label clips instead of widening the whole list. Verification:
offscreen repro (above) + `py_compile`. Non-scientific UI fix; recorded for
traceability since it blocked access to per-band export.

---

## 2026-07-05 — Repaint the green measured-cell coverage on session reopen

**Motivation.** After the band-results bundling fix, a reopened session correctly
held the acquired Raman data, but the measured cells no longer rendered with their
green footprint fill — the visual cue that a cell has real Raman data. This read as
"the data didn't persist," which (reassuringly) it did.

**Root cause (confirmed by tracing + parallel review).** The green fill is the
coverage overlay (`_coverage_item`, status 1 = measured = green), drawn only by
`_show_coverage_image`. That call happens live in `_load_band_result` (per-band
collection) and `_apply_scan_from_path` (scan load). On session reopen,
`_apply_session` restores `_state["measured_ids"]` and refreshes the *band* overlay
(`_refresh_band_overlay`), but never calls `_show_coverage_image` — so the measured
state was present but never repainted. Purely a rendering gap: the data
(`measured_ids` and the bundled `band_results`) round-tripped intact.

**What.** After the focal-band restore in `_apply_session`, if `labels` and a
non-empty restored `measured_ids` exist, repaint the coverage overlay
(`_show_coverage_image(labels, measured_ids, target, present)` + `setVisible(True)`),
using the recomputed band plan's cells as the targeted set (empty when no plan).
Mirrors the live draw in `_load_band_result`, guarded so a failure only skips the
repaint.

**Verification.** `python -m py_compile src/napari_explorer.py` passes. The parallel
review independently confirmed (a) `band_results` restores correctly from the bundle,
(b) `measured_ids` is saved + restored, and (c) the missing `_show_coverage_image`
call in `_apply_session` was the sole cause of the non-green cells. Interactive
reopen to be confirmed by Herb.

---

## 2026-07-05 — Bundle acquired Raman data INTO the session (data-loss fix)

**Motivation.** Reopening a saved session showed no acquired Raman data: the
spectral viewer was empty because the band results had not actually been stored in
the session. Root cause (found by tracing the save/restore path): the banded Raman
result — the `MergedResult` with each cell's mean spectrum plus its per-point spectra
— was persisted only as an **external file-path reference** to the
`merged_per_cell_spectra.npz` written next to the source CSVs. The manifest comment
even said "the npz lives in the output dir, *not the bundle*; None if it moved away."
So the "self-contained" session `.zip` was not self-contained for the one artifact
that is genuinely irreplaceable acquired data: if that external file moved, was
deleted, or did not exist at save time, reopening silently lost the Raman data.
(`labels.npz` and `results.npz` were already bundled; band results were the
exception.) This is a data-integrity defect — precisely the failure mode a scientist
cannot tolerate.

**What.** The merged band-results npz is now **bundled into the session zip** as
`band_results.npz`, across four coordinated, additive sites in the save/restore path:
- Save-prep passes the in-memory `MergedResult` into the save `data` dict, so the
  data can be bundled **even if the external npz was moved or deleted**.
- `_write_session_zip` serializes it (`write_merged_npz` → `BytesIO`) inside a
  deferred `produce()` and adds it as a `stored=True, copyforward=True` entry, keyed
  on a SHA-256 of the spectra + wavenumbers + cell-id bytes — so an unchanged result
  copies forward from the prior zip instead of re-serializing, exactly like
  `labels.npz`.
- `_read_session` extracts the bundled `band_results.npz` to a temp file.
- `_apply_session` rehydrates from that bundled copy first and only falls back to the
  external path for **old** sessions saved before this change.

**Methodological / data-integrity decisions.**
- The bundle is serialized from the **in-memory result**, not by copying the external
  file, so a session captures the acquired data regardless of the external file's
  fate.
- Backward compatible: old sessions (external path only) still load via the fallback;
  sessions with no Raman data are unaffected. Existing saved sessions and backups are
  not touched or rewritten by this change.
- Self-contained across repeated cycles: a session reopened from its bundle re-bundles
  on the next save (the in-memory result is restored), so it never silently degrades
  back to an external reference.
- This does not alter any spectral value — it changes only *where* the identical
  serialized bytes live (inside the zip vs. beside the CSVs).

**Verification.** `python -m py_compile src/napari_explorer.py` passes. Added
`test_write_merged_npz_to_bytesio_roundtrips` (in `src/test_pointlist_results.py`)
exercising the exact save→restore core: serialize the `MergedResult` to a `BytesIO`,
write those bytes to a file, read back with `read_merged_npz`, and assert the per-cell
means, wavenumbers, groups, and per-point spectra all round-trip (pointlist +
session_incremental suites: 26/26 pass).

An adversarial review of the four GUI edit sites found three silent-stale-data risks,
all now fixed and worth recording because they are subtle:
1. **Incomplete copy-forward hash.** The first cut hashed only the per-cell means +
   axis + ids. But `write_merged_npz` also serializes the gate-group labels and the
   per-point sub-spectra, so a re-merge that changed only those (same per-cell mean)
   would have let the incremental-save engine copy the *stale* bundle forward. The
   hash now covers every serialized array (means, axis, ids, groups, and all
   per-point spectra) — mirroring how `labels.npz` hashes its full array.
2. **Colliding restore token.** The restored `band_results_token` was
   `restored:{n_cells}`, which collides across two sessions with the same cell count;
   `_maybe_autobuild` would then skip the Explore rebuild and show the previous
   session's spectra. The token is now session-unique — bundle path + the bundle's
   content hash (from the manifest `entry_hashes`), or the external path + mtime —
   matching the collision-avoidance rationale of the live-load token.
3. **Stale carryover.** `_state["band_results"]` was never cleared on load, so opening
   a session with no Raman left a prior session's data in state. The restore now
   resets `band_results` / `band_results_npz` / `band_results_token` to `None` before
   rehydrating, so absence-of-data reads as absence.

Interactive save→reopen round-trip to be confirmed by Herb.

---

## 2026-07-05 — Fix BF overlay zoom/pan lag after loading acquired data

**Motivation.** Once acquired Raman data was loaded, zooming and panning the
bright-field (BF) canvas in Targeting Setup became sluggish. The intuitive guess was
a slow load needing a progress bar / worker thread, but profiling the wiring showed
the cost is not one-time: it is paid on *every* camera frame.

**Root cause.** The collection-coverage overlay (`_coverage_item`, which tints each
cell footprint measured/remaining/not-targeted and therefore populates exactly when
acquired data is provided) was a **full-resolution** RGBA — `colors[status[labels]]`
over the full-res label mask — attached to a pyqtgraph `ImageItem` created with
`autoDownsample=True` and no `setRect`. With `autoDownsample=True`, pyqtgraph
re-downsamples that full (up to gigapixel) RGBA to the current viewport on every
zoom/pan event, so interaction stayed smooth until the fills populated and then
dragged. The focal-band overlay (`_band_overlay_item`) had the same
`autoDownsample=True` flag. The Explore canvas had already hit and fixed this exact
problem (`_redraw_bf_fills` / `_ex_cov`): draw the overlay at overview resolution,
map it onto the full-res box with `setRect`, and keep `autoDownsample=False`.

**What.** Brought the Targeting canvas in line with the Explore fix:
- `_build_coverage_rgba` now strides the label mask down to overview resolution
  (`ds = ceil(max(H,W)/5000)`, `lab = labels[::ds, ::ds]`) *before* the LUT lookup,
  so both the allocation and the resulting texture are overview-sized. The status
  table is still sized from the full-resolution `labels.max()`, so cell-id → colour
  mapping is unchanged.
- A single `_show_coverage_image` helper sets the overview RGBA and calls
  `setRect(0, 0, W, H)` with the full-resolution dimensions, mapping the small
  texture onto the same full-res box the BF overview uses. Both coverage call sites
  (band-completion refresh; `_apply_scan_from_path`) route through it.
- `_coverage_item` and `_band_overlay_item` are now created with
  `autoDownsample=False`, so the texture uploads once and the GPU blits it on
  zoom/pan instead of re-downsampling per frame.

**Methodological note.** This is display-only and does not touch any quantitative
value: `_state["bf_img"]`, `_state["labels"]`, and the spectra all remain full
resolution and continue to drive segmentation/analysis. The only visible change is
that the coverage fill is now rendered at overview resolution (edges slightly
blockier at extreme zoom) — identical to how the Explore canvas already renders it.

**Verification.** `python -m py_compile src/napari_explorer.py` passes; grep confirms
both coverage call sites go through `_show_coverage_image` and the only remaining
`_coverage_item.setImage` is inside that helper. The striding + `setRect` + overview
logic is a direct copy of the already-shipping `_redraw_bf_fills` path. Interactive
zoom/pan smoothness after loading acquired data to be confirmed by Herb (GUI/GL
rendering can't be exercised headlessly in this environment).

---

## 2026-07-05 — Band-recompute guard + audit trail (traceability)

**Motivation.** Focal bands are numbered by predicted-Z from the smallest band
upward, so anything that shifts the Z range (changing the tolerance, re-running
"Compute bands", or a gate/exclusion edit that moves cells) can *renumber* the
bands. If that happens mid-acquisition — after some bands are already exported and
being measured on the instrument — the per-band export / collection /
points-per-cell tracking no longer maps to the same physical bands, so the app
clears it. Previously this clear was silent (a single log line), which is unsafe
for a record that feeds a paper's methods: an operator could recompute without
realising they had just discarded the acquisition bookkeeping for the run.

**What.**
- **Warning before the fact.** `_on_compute_bands` now calls a new
  `_confirm_band_recompute()` guard first. If any export/collection/points-per-cell
  tracking exists, it shows a modal dialog naming how many bands are exported and
  collected and stating that recomputing can renumber them and clear that tracking
  (recorded either way). On Cancel it reverts the tolerance spinner to the active
  plan's value (`band_plan["tolerance_um"]`, signals blocked) so the spinner and the
  unchanged plan stay consistent, and returns without recomputing. A first/fresh
  compute (nothing tracked yet) shows no dialog.
- **Trace after the fact.** When the layout-signature check inside
  `_compute_band_plan` detects a genuine renumber and is about to clear the tracking,
  it first appends a timestamped record to `_state["band_audit"]` capturing exactly
  what is being lost — the exported band indices, the collected indices, the
  per-band points/cell map, and the per-band timestamps — plus the reason. The log
  line is now explicit about how many exported/collected bands were cleared.

**Methodological decision.** The audit trail is persisted with the session (written
to the display manifest as `band_audit`, restored on load), so the acquisition
history of a run survives save/reopen and is reconstructable when writing methods —
if bands were renumbered partway through, the record shows when and what the
tracking was at that moment. This does not alter any spectral/quantitative value; it
only records the state of the acquisition bookkeeping.

**Verification.** `python -m py_compile src/napari_explorer.py` passes. Traced the
scopes: `_confirm_band_recompute`/`_on_compute_bands` see `_state`, `band_tol_spin`
(defined earlier in the same builder) and the `band_plan` dict (which carries
`tolerance_um`). Confirmed the dialog cannot fire during session restore: restore
calls `_compute_band_plan()` directly (never `_on_compute_bands`) after setting
`_band_plan_sig = None`, which also skips the clear branch — so restored
export/collection state is preserved and no spurious audit record is written.

---

## 2026-07-05 — Incremental hash-based session save (safety-first)

**Motivation.** Saving a session re-serialized and re-compressed every artifact each
time, including big data (BF/FL images, labels, tiles) that rarely changes — wasteful,
especially the `np.savez_compressed` of the label mask. Speed it up *without* risking
the one thing that must never break: an existing saved session.

**What.** `_write_session_zip` now assembles an artifact list and writes through a new
pure, tested engine `session_incremental.write_zip_incremental`. Two wins, both CPU
(the bytes of a self-contained zip are inherently rewritten each save): big
already-compressed binaries are stored `ZIP_STORED` (no wasteful re-DEFLATE), and an
unchanged big artifact is **copied forward** from the prior zip — skipping its
re-serialization — keyed by a content hash of its *logical source* (e.g. the label
array), recorded in the manifest as `entry_hashes`.

**Safety decisions (this is the point).**
- **Fail safe toward re-saving.** Copy-forward happens ONLY when the source hash
  exactly matches the prior manifest's recorded hash AND the entry exists in the prior
  zip; no prior / old-format (no `entry_hashes`) / corrupt-prior / mismatch → full
  serialize. Self-verifying — it compares freshly-computed hashes, never a remembered
  "dirty" flag.
- **Verify-before-commit.** After writing to `<file>.zip.tmp`, the engine reopens it,
  CRC-checks every member (`testzip`), confirms the entry set matches, and parses the
  manifest — and only then `os.replace`s. A silent bad write is caught here; the
  previous session is never overwritten by a corrupt one.
- **Atomic.** `.tmp` + `os.replace`; a crash or any exception during save leaves the
  prior session fully intact.
- **Backward compatible.** Sessions saved by older code (no `entry_hashes`) load
  normally and take the full-save path.
- **Results caches stay best-effort.** The recomputable results snapshot/embeddings are
  pre-read in `try/except`, so a results glitch skips them rather than failing the
  whole save.

**Verification.** `src/test_session_incremental.py` (pytest, 9 tests): the equality
matrix (unchanged→copied, changed→reproduced, added, old-format-no-hashes,
non-copy-forward), `produce()` call-counts, atomic-on-failure (prior intact),
corrupt-prior fallback, and verify-before-commit catching a bad zip while keeping the
prior. The integration into `_write_session_zip` was adversarially reviewed for
artifact parity, load compatibility, and copy-forward staleness — clean, zero
confirmed findings. A live save→reload round-trip on the real path is left for manual
confirmation (Save-As to a new file, reopen, compare) before overwriting a real
session.

---

## 2026-07-05 — Exclusion audit trail moved into the session bundle

**Motivation / traceability.** The append-only exclusions/gating audit log
(timestamped record of every cell exclude/restore and region-gate event — the
provenance of which cells were dropped and when) was written into the WITec **output
folder**, decoupled from the session it describes. It belongs *with* the session.

**What.** The working log is now a neutral, per-process temp file (not the output
folder); on **session save** it is bundled into the session zip as
`exclusions_log.csv`, and on **session load** it is restored to the working path so
the trail continues and stays complete. So the exclusion provenance now travels
inside the self-contained session bundle. No change to what is logged.

**Verification.** `py_compile`; manual round-trip (exclude cells → save session →
reopen → the log is present and continues). The old per-run temp file is
process-scoped so concurrent app instances don't clash.

---

## 2026-07-05 — Group Stats: permutation testing of live-vs-dead spectra

**Motivation.** Identify which Raman bands differ between the acquisition FL-gate
groups (e.g. live vs dead) with an assumption-free test, honest multiple-comparison
control, and a demonstration the result isn't a preprocessing artifact.

**What.** New pure module `src/group_stats.py` (unit-tested) + a **Group Stats** tab
in Results (`_build_group_stats_widget`, wired through the shared
`_make_analysis_panel(ctx)` seam; handles `ctx=None`). The test: at each wavenumber,
`delta = mean(B) − mean(A)`; empirical null by shuffling the A/B labels **without
replacement** (relabeling, preserving group sizes), N permutations; two-tailed p =
`(#{|perm|≥|obs|}+1)/(N+1)` — no distributional assumption (Cohen, *Modern
Statistics* 2024, Ch. 16). Grouping is user-selectable (acquisition FL gate
`art["gate_group"]`, exposed via `_explore_ops`/`ctx.gate_group`; or manual A/B).
The tab shows the group mean±std spectra and the difference spectrum with significant
wavenumbers highlighted.

**Methodological decisions (quantitative).**
- **Run on the PREPROCESSED spectra that are displayed, not raw.** [Rationale
  corrected 2026-07-05 — see the stain-photophysics entry: the Live/Dead stain is
  Thermo **Fixable Blue**, UV-excited (~350 ex / ~450 em), which the 532 nm Raman does
  NOT excite, so it is NOT a Raman fluorescence confound. The original
  "dead dye fluoresces at 532 nm" justification was wrong.] The remaining reasons to
  preprocess are (a) standard Raman practice — broadband autofluorescence / substrate
  background removal by per-spectrum baseline + normalization — and (b) the banded
  acquisition varying absolute intensity by focal Z; but with the stain confound gone,
  a truly-raw test is more defensible than first argued. The raw-vs-preprocessed
  default is being reconfirmed with Herb; either way the **sensitivity analysis** across
  preprocessing variants is the arbiter. Preprocessing is per-spectrum (blind to group)
  → labels stay exchangeable → the permutation p-values are exact regardless of
  normalization.
- **Dependence-safe multiple-comparison correction.** L2 normalization's `∑x²=1`
  constraint induces negative dependence, breaking Benjamini-Hochberg's PRDS
  assumption; so corrections are computed from the SAME permutation null and are
  dependence-agnostic: **max-statistic FWER** (extreme-value) and **permutation-FDR**.
  Plain BH is deliberately not offered.
- **Sensitivity analysis.** `group_stats.sensitivity` re-runs the whole test under
  several preprocessing variants (baseline arpls±L2, poly baseline) and reports the
  wavenumbers significant under EVERY variant — the guard against preprocessing-driven
  artifacts, using the *same* label permutations across variants so only preprocessing
  differs.
- **Traceability.** A run's full result (per-wavenumber delta, p, FWER/FDR
  significance, all parameters, git commit, timestamp) is savable into the session
  bundle (`display.group_stats_result`) and restored on reopen, so any reported
  statistic is reproducible from the saved session.

**Verification.** `src/test_group_stats.py` (pytest, 9 tests): planted-difference
detection (significant only where planted), `delta = mean_B − mean_A`, two-tailed
(negative differences), determinism by seed, `(count+1)/(N+1)` bounds, FWER ⊆ raw,
null-data no FWER rejections, per-group-size guard, sensitivity agreement =
intersection across variants. The napari widget `py_compile`-checked and its full
compute→plot path (permutation_test → FillBetween/difference/significance overlay)
exercised offscreen; the GUI itself is left for manual confirmation.

**Motivation.** The app had two disconnected spectral pipelines: the analysis
engine (`art` → Explore/Results scatter, gating, clustering, heatmap, per-cell
viewer) was driven only by a single **WITec area-scan file** (`_parse_scan`, used
for the *pilot* study), while the **banded multi-point acquisition** (`Load band
results` → `merge_band_results`) dead-ended in an unread `_state["targeted"]` and
dropped the per-point spectra. So the current multi-point-per-cell data could not be
explored or analyzed in the app at all. This connects it — the first foundation
piece for the planned live/dead statistics, intracellular maps, and ML.

**What.** A pure, unit-tested adapter `analysis_ingest.build_art_from_merged` maps a
`MergedResult` (+ segmentation label mask + µm/px + the configured preprocessor)
into the analysis `art` arrays. Loading band results now stashes the result in
shared state and makes it the **active analysis source** (precedence over the legacy
pilot scan in `_maybe_autobuild`); `_build_from_band_results` populates `art` from
the adapter. Per-point spectra are retained in a **new** `art["point_spectra"]` key
(+ `art["gate_group"]` for the acquisition FL-gate label), exposed via
`_explore_ops["get_point_spectra"]`; `art["spectra"]` keeps its one-row-per-cell
shape so every existing consumer is untouched. Proof-of-life: the per-cell spectrum
viewer overlays the selected cell's individual point spectra (faint) behind the bold
per-cell mean. The merged result (per-cell + per-point + gate groups) round-trips
through `merged_per_cell_spectra.npz` (`pointlist_results.write_merged_npz` /
`read_merged_npz`), and the session records that npz path so **reopening a session
rehydrates the banded analysis** rather than silently reverting to the empty
cell/FL plot. The pilot area-scan path is left intact but tagged `REMOVE-LATER`.

**Methodological decisions (affect the quantitative spectra).**
- **Preprocessing consistency.** Per-cell means and per-point spectra pass through
  the *same* configured pipeline (despike→crop→baseline→denoise→normalize): the
  preprocessor is fit on the per-cell means (which sets the wavenumber crop /
  kept-indices), and the per-point spectra are `transform`-ed on that same fitted
  instance, so both share identical axis + parameters.
- **Per-cell = preprocessed mean; per-point = preprocessed individuals.** The
  per-cell spectrum is `preprocess(mean(raw points))` (the merge means the raw
  points), whereas `point_spectra` is `preprocess(each raw point)`. Because
  preprocessing is non-linear (baseline/normalization), the mean of the per-point
  curves need not equal the per-cell curve; both are legitimate, from one pipeline,
  and downstream statistics must treat them as such.
- **Cell-id join validity.** The export named points `c{mosaic_id}`, so merged
  `cell_ids` are the segmentation label ids — valid only for the *same segmentation
  run*. Any id absent from the current label mask is dropped and reported
  (`n_unmatched`), never silently mismatched.

**Verification.** `src/test_analysis_ingest.py` (pytest, 7 tests): id/spectra/wn
alignment, unmatched-id drop + count, all-unmatched clean-empty, centroid + area
(px² vs µm²), per-point retention (cells only, transformed), a real-preprocessor
crop test (per-cell + per-point cropped to the same axis), gate-group passthrough;
plus a `write_merged_npz`/`read_merged_npz` round-trip test. napari wiring
`py_compile`-checked, the pyqtgraph overlay verified offscreen, and the whole change
adversarially reviewed — the review's six confirmed findings (all minor/nit) were
fixed here: per-point overlay now cleared on every spectrum-blank path (no lingering
traces), a collision-resistant rebuild token (paths + mtimes), session
rehydration of the analysis, clean empty-state on all-unmatched, and the legacy
build paths null the per-point keys. GUI behaviour left for manual confirmation
(load band results → Explore shows the cells + spectra; click a cell → per-point
overlay; reopen the session → analysis restored).

---

## 2026-07-05 — Pinned dependencies for reproducibility (`requirements.txt`)

**Motivation.** The repository backs up source only; until now the exact library
versions that produce the quantitative spectra (band integrals, baselines,
segmentation, clustering) were unrecorded, so a routine `pip` upgrade could
silently change a result and a figure could not be rebuilt in its original
environment. Ahead of the spectral-analysis / ML work this is a reproducibility
hazard worth closing.

**What.** Added a curated, pinned `requirements.txt`. It lists the app's **direct**
third-party imports (found by AST-scanning `src/`) pinned to the versions in the
environment that runs the app, under **Python 3.14.3** (recorded 2026-07-05). Key
pins: napari 0.7.0, PySide6 6.11.0, numpy 2.4.4, scipy 1.17.1, scikit-image 0.26.0,
scikit-learn 1.8.0, pandas 2.3.3, cellpose 4.1.1 (torch 2.11.0 backend),
pybaselines 1.2.1, umap-learn 0.5.12, hdbscan 0.8.43.

**Methodological decisions.**
- **Curated, not a raw `pip freeze`.** A full freeze of this machine also captured
  ~230 unrelated global-env packages plus a non-portable local editable install
  (`-e c:\code\raman_senescence`, a sibling project only *mentioned* in a comment,
  never imported) — neither is a dependency of this app, and the editable path
  would not install elsewhere. Pinning the actual direct imports is portable and
  honestly scoped, while still fixing the versions that matter to the numbers.
- **Instrument-side and stitching deps are marked optional** (`pywinauto`,
  `WITecSDK` for the WITEC driver; git-pinned `constitch` for stitch refinement) —
  the analysis pipeline runs without them, and `WITecSDK` is a vendor package not
  on PyPI.
- **torch** was the CUDA build `2.11.0+cu128`; the file pins `2.11.0` and notes to
  install the CUDA wheel matching the local GPU for GPU segmentation.

**Verification.** Versions read directly from the running environment's
`pip freeze`; import set derived by `ast`-parsing every `src/*.py` and excluding
local modules + stdlib. No code change.

**Motivation.** A focal-band composite is acquired one band at a time, and the
operator may want a different number of Raman sample points per cell in different
bands (e.g. denser sampling in a band of interest). The per-band export previously
used a **snapshot** of the Points/cell spinner taken when "Compute bands" was
pressed, so changing the spinner between band exports had no effect — every band
came out at the compute-time value.

**What.** `_export_one_band` now reads the **live** Points/cell spinner at export
time and records the value it used in `_state["band_npts"][band_index]`. That map is
persisted in the session bundle (`display.band_npts`), restored on reopen, shown
per band in the band-status list (`exported · N pts/cell`), and fed into the
acquisition time estimate: `acquisition_time.estimate` gained an optional
`npts_by_band` override so already-exported bands are costed at their actual point
count and not-yet-exported bands at the current spinner.

**Band-renumbering safeguard (data integrity).** A band's *index* names a fixed-Z
slice `[z0 + i·width, …]` where `z0` is the minimum predicted focus-Z of the gated
set — so any change that shifts `z0` (an FL-gate edit, a cell exclusion that drops
the lowest cell, a landmark-Z edit) or changes the band width / bin count
**renumbers** the bands. All per-band state (`band_npts`, `bands_exported`,
`bands_collected`, `band_timestamps`) is keyed by index, so it would silently
mis-attach to a different physical band after such a recompute — and with
`band_npts` now feeding the time estimate, that would be a *quantitatively wrong*
planning number, not just a mislabel. Guard: `_compute_band_plan` records a layout
signature `(z0, band_width, n_bins)` and clears all per-band state (with a log)
whenever the signature changes; an identical recompute (same layout) preserves it,
so ordinary re-banding after a no-op change is not destructive. Session restore sets
the signature to `None` before its recompute so the just-restored state is not
wiped. This replaces the previous narrower "clear only on tolerance change".

**Methodological decisions.**
- **Per-band point counts are safe by construction.** Band membership is assigned
  purely from each cell's predicted focus-Z (independent of points/cell), and each
  gated cell belongs to exactly one band, so two bands exported at different
  densities never place conflicting points on the same cell. The exported point
  names remain `{gate}_c{id}_p{k}` with `k` running to that band's count.
- **The count is provenance and is recorded at the moment of export**, not inferred
  later — so the dataset carries, per band, how many points/cell were actually
  written, which the methods section can report faithfully even for a mixed-density
  run. Bands collected without having been exported through the app simply carry no
  recorded count (shown without the `· N pts/cell` suffix).
- **"Exported" status already persisted** (`bands_exported`), independent of whether
  the data has been collected (`bands_collected`); confirmed it round-trips through
  save/restore and survives the on-restore band-plan recompute. `band_npts` now
  rides alongside it.

**Verification.** `src/test_acquisition_time.py` gains tests for the `npts_by_band`
override (per-band spot/time totals + rejection of a bad override value); full pure
suite green (42 tests). The napari wiring (`_export_one_band`, save/restore of
`band_npts`, tolerance-change clear, band-list display, estimate call) was
`py_compile`-checked and adversarially reviewed. GUI behaviour is left for manual
confirmation.

---

## 2026-07-04 — Sample-point preview cache (memoized + session-persisted)

**Motivation.** The "Preview sample points" overlay recomputed every cell's
in-cell Raman sample points from scratch on every toggle (show/hide, gate-colour,
band-scope, Points/cell change), which is slow over thousands of cells and forced a
loading spinner each time. The per-cell points are a deterministic pure function of
the cell outline, centroid, and Points/cell, so they can be cached and even
persisted — but only if the cache can never show points belonging to a *different*
segmentation.

**What.** New pure module `src/sample_pts_cache.py` (15 unit tests): memoizes the
per-cell points keyed by `(N, cell_id)`, stores them **full-res** (so the display's
÷overview-factor is irrelevant to the cache), evicts the least-recently-used N-layer
beyond a small cap, and serializes/deserializes the current-N layer for the session
bundle. `napari_explorer.py` routes the preview through the cache and persists it in
the session manifest; first preview at a given Points/cell computes, every later
toggle is a pure cache hit.

**Methodological decisions (data-integrity relevant).**
- **The cache must never display points from a stale segmentation.** Cell ids are
  re-numbered 1..N on every segmentation, so a reused id could otherwise map to a
  different cell's geometry. Guard: the in-memory cache is cleared **wholesale and
  unconditionally** at the two — and only two — places the cell list is replaced
  (re-segmentation and session load), independent of any display state. The preview
  geometry itself is scope/colour/exclusion/zoom independent, so those never
  invalidate (that is what makes the cache worthwhile).
- **Persistence is validated by a segmentation signature.** The saved cache carries
  a signature over each cell's id, centroid, area, exclusion, and full outline; on
  restore it is reused only if the signature still matches the loaded segmentation,
  else it is discarded and recomputed lazily. The signature rounds geometry to the
  **same precision the session CSV persists** (centroid 1 dp, outline 2 dp) so the
  save-time signature (over raw floats) equals the restore-time signature (over
  CSV-truncated floats) — a coarser digest double-rounds and would reject ~every
  reopened cache. It fails **safe** in every ambiguous case: a mismatch, a missing
  blob, or malformed data all yield an empty cache (recompute), never wrong points.

**Verification.** `src/test_sample_pts_cache.py` (pytest, 15 tests): signature
determinism/order-independence, sensitivity to every geometry/exclusion edit,
stability across the 2-decimal outline CSV round-trip, full-outline (not just
endpoint) coverage, memoization (compute-once), N-keying, id-less bypass, LRU
eviction, and serialize/deserialize round-trip + signature-guard rejection. The
design and the napari wiring were each adversarially reviewed by agent workflows;
the wiring review caught the outline-rounding mismatch above (persisted cache
almost always rejected) and an LRU/FIFO eviction nit, both fixed here. GUI
behaviour (OpenGL) is left for manual confirmation.

---

## 2026-07-04 — Acquisition metadata + integration-time budget estimate

**Motivation.** Before committing to a multi-band Raman run the operator needs to
know how long acquisition will take — for the whole sample, for each focal band
(run one at a time), and how that scales with the number of sample points placed
per cell. Previously this had to be guessed. The same panel also needed to capture
the acquisition parameters (laser power, objective) required for the paper's
methods section.

**What.** A new right-panel section in Targeting Setup ("Acquisition & time
estimate", between Focal Z-banding and Collection coverage) records **laser power
(mW)** and **objective** as provenance, takes **integration time (s)** and
**accumulations per spot** as inputs, and reads the existing **Points/cell**
spinner. It shows, updating live: the whole-sample time, a per-band breakdown
(set-Z · cells · spots · time) from the current band plan, and a Points/cell
sensitivity table (1/2/3/5/10). The excitation wavelength is fixed at 532 nm and
shown as a static label. All arithmetic is in a new pure module
`src/acquisition_time.py`; the napari section is thin wiring. The four fields
persist in the session bundle.

**Methodological decisions (affect the reported number).**
- **The estimate is spectrometer integration time only:**
  `time = spots × integration × accumulations`. It deliberately **excludes**
  stage-move, CCD-readout, and manual per-band refocus overhead — these are
  instrument/operator dependent and were not measured, so inventing a constant
  would fabricate a domain value. The number is therefore an **honest lower bound
  on wall-clock**, labeled as such in the UI, not a wall-clock prediction.
- **Spot count is the nominal `cells × points-per-cell`.** Because the sampling
  geometry (`cell_sampling`) may place fewer than N points in a very small cell,
  the true spot count can be marginally lower, so the estimate is an **upper bound
  on integration time** for a given N. This is noted in the UI (`≈`).
- **The whole-sample denominator is the banded cell set once bands exist.** Before
  banding the total counts all non-excluded ("included") cells; after "Compute
  bands" it counts only gated, in-hull cells (extrapolated / out-of-hull cells are
  excluded by design, since they are not acquired). The two states are labeled
  distinctly ("all N included cells" vs "gated, in-hull") so the expected drop is
  not mistaken for a miscount. Laser power and objective are provenance only and do
  not enter the time math.

**Verification.** `src/test_acquisition_time.py` (pytest, 13 tests) covers the
time-per-spot, per-band + total estimate (incl. ascending-Z ordering), the
whole-sample total, the sensitivity table, duration formatting (second/minute/hour
boundaries and round-half-to-even `.5` cases pinned), and the validation paths
(negative inputs and non-integral counts rejected rather than silently truncated).
The napari wiring was `py_compile`-checked and adversarially reviewed by a
multi-lens agent workflow (runtime/closure-scope, integration/persistence, and
pure-math lenses, each finding independently verified); the six confirmed findings
(all minor/nit) were addressed — notably refreshing the estimate when cells are
excluded/restored, and the denominator-label clarification above. The live GUI
behaviour (OpenGL, not headless-testable) is left for manual confirmation.

---

## 2026-07-04 — App-side focal Z-banding: calibrate a height map, export per-band point-lists, merge results

**Motivation.** The Python/COM automation path is blocked (WITec COM parameter
server returns `GUID_NULL`; a UI-automation bridge can read stage position but has
no verified absolute go-to). More fundamentally, WITec's Topography Correction runs
as a continuous Z-tracking *loop that holds the sequencer*, so it is mutually
exclusive with the native point-list raster scan, and the point list itself is 2-D
(no per-point Z). The sample is tilted/warped (measured: ~9.12 µm/mm, near-pure +Y,
73.7 µm raw Z spread), so a single scan cannot hold focus across it. The working
approach is therefore **app-side, operator-in-the-loop focal Z-banding**: cover the
Z range with the fewest fixed-Z bands that keep every cell within a focus tolerance,
export one native point-list per band, and let the operator set that one Z and run
each band manually — then merge the results.

**What.** (1) Each calibration landmark now carries a **focus Z** alongside its
pixel↔stage-µm pair (`src/landmarks.py`; a Z field per row in Targeting Setup). (2)
From the Z-complete landmarks the app fits a **focus height map** — the existing
robust thin-plate-spline surface (`src/focus_surface.py`, LOOCV RMS) — in the same
stage frame the export uses. (3) `src/focal_bands.py` predicts every gated cell's Z
from that surface and bins the cells into fixed-width **focal bands** (`assign_bands`,
width = 2×tolerance). (4) `src/pointlist_export.py: write_band_pointlists` writes one
WITec-import CSV per band plus a `band_manifest.csv` of per-band set-Z values. (5)
After the operator runs each band, `src/pointlist_results.py` reads the per-band WITec
exports and **merges them into one per-cell spectral dataset** (`merge_band_results`),
saved as `merged_per_cell_spectra.npz`. UI hooks in `src/napari_explorer.py` add the
landmark-Z field, an "Export as focal Z-bands" toggle with a tolerance spinner, and a
"Load band results…" button.

**Methodological decisions (affect the data).**
- **Focus is measured on the cell focal plane, not the bare substrate.** Blank
  substrate sits at a different Z than cells; the calibration instruction is "focus on
  a cell at this landmark," because mixing the two planes would corrupt the height map.
- **A fitted surface, not a plane.** After removing the best-fit tilt plane the
  measured residual is still ±2.9 µm (a saddle/twist), which exceeds a ±1 µm tolerance;
  a planar model is therefore quantitatively inadequate. We fit the non-parametric TPS
  surface and report its LOOCV RMS as the reliability metric (warn / refuse to band if
  it exceeds tolerance).
- **Band set-Z = the bin centre.** Choosing the centre (not the mean of the band's
  cells) guarantees, by construction, that every in-band cell is within ±tolerance of
  the acquired focus, independent of how the cells are distributed in Z.
- **Bands are acquired in ascending Z with Topography Correction OFF**, so the
  objective travels monotonically (minimising focus-drive backlash) and no Z-tracking
  loop blocks the native scan.
- **Wavenumber axis / no silent resampling.** A real point-list export was inspected
  and its X-axis came out in **nm** (raw wavelength), whereas the rest of the pipeline
  uses Raman shift (rel. 1/cm). The reader detects the unit and converts
  nm → shift = 1e7·(1/λ_laser − 1/λ) with the 532 nm laser line, so merged band data
  lands on the same axis as the area-scan pipeline; a rel. 1/cm export passes through
  unchanged. On merge, all bands must share one wavenumber axis (asserted) — a mismatch
  is an error, never a silent interpolation that would alter the spectra.
- **Blanks** (negative controls, on substrate) are assigned to the band of their
  (x,y) cell-surface prediction — they ride along focused to the cell plane, which is
  acceptable for background references. Cells outside the landmark convex hull get an
  unreliable extrapolated Z; their count is reported.

**Verification.** Pure logic is unit-tested (46 tests across `test_landmarks`,
`test_focal_bands`, `test_pointlist_export`, `test_pointlist_results`), including the
±tolerance guarantee, ascending/complete band coverage, extrapolation flagging, the
merge's shared-axis assertion, duplicate handling, and blank/cell id non-collision.
The point-list export **format was pinned to a real instrument file** (a 469-point
scan), a slice of which is committed as `src/testdata/pointlist_sample.csv`; the
reader + merge were verified end-to-end on it (names parse, nm→shift gives the
expected anti-Stokes first point, 2 cells + 1 blank recovered). The napari wiring was
verified by `py_compile` + module import + a headless pure-path smoke
(`src/_smoke_focal_bands_ui.py`); the full suite is 150 passed with 10 pre-existing
headless-OpenGL errors in `test_targeting_docks.py` (unrelated). Actual GUI behaviour
(the Z field, band export, load button) is pending manual verification on a display.
Design + plan: `docs/superpowers/specs/2026-07-04-focal-z-banding-design.md`,
`docs/superpowers/plans/2026-07-04-focal-z-banding.md`.

---

## 2026-07-04 — Python COM-driven targeted acquisition with a self-built focus surface

**Motivation.** Over the full tilted/warped sample the exported point-list X/Y are
accurate but focus (Z) drifts, so spectra go out of focus across a run. The WITec
point list carries no Z column, and TrueSurface only corrects area/image scans, not
point lists (both confirmed from official WITec/Oxford documentation and
independently verified). COM Automation is licensed on the instrument, so instead of
fighting the point list we drive the acquisition ourselves in Python.

**What.** A standalone instrument-PC CLI (`src/acquire_cli.py`) that reads the
exported point-list CSV, spectral-autofocuses a regular grid over the whole sample
(`src/focus_surface.py: make_focus_grid`), fits a robust thin-plate-spline surface
with MAD-based outlier rejection (`fit_focus_surface`), then for every target sets
the surface-predicted Z and acquires a single spectrum through the WITec SDK
(`src/witec_driver.py`, a thin synchronous wrapper over `WITecSDK`). A build step
(`deploy/build_standalone.py`) merges the three modules into a single
`deploy/witec_acquire.py` so the operator copies one file to the instrument PC.

**Methodological decisions (affect the data).** Focus Z per target is interpolated
from a surface built by *spectral autofocus on background grid points*, never on the
cells we measure — so no target is pre-bleached, and the surface tracks the
support/glass topography rather than each cell's individual thickness (a deliberate
trade to avoid per-cell autofocus). The reliability of the surface is quantified by a
**leave-one-out cross-validation RMS**, not the training residual: a low-smoothing
spline near-interpolates its own samples, so the training residual would be ~0 even
for noisy autofocus and would mask an untrustworthy map; LOOCV predicts each grid
point from the others and exposes noisy/inconsistent focus. The run aborts if that
RMS exceeds a threshold (default 5 µm). Autofocus grid points whose Z lands outside a
±50 µm safety window around the start-up Z are dropped as failures, and every
per-target Z is clamped to that window. Acquisition uses the confirmed protocol —
532 nm, 5 accumulations × 1 s per point. Targets are driven in the calibrated WITec
Software/Sample coordinate frame (unchanged from export; the sample stays loaded),
and an `acquisition_log.csv` records the (name, x, y, z, extrapolated) actually used
for each spectrum so results re-link to cells.

**Verification.** Pure logic is unit-tested off-instrument (`src/test_focus_surface.py`,
`src/test_acquire_cli.py`, 15 tests): grid coverage/inset, exact recovery of a tilted
plane and a curved surface, outlier rejection, the LOOCV reliability gate aborting on
noisy autofocus, Z-safety clamping, dry-run, first-point-abort, and CSV parsing. The
instrument wrapper imports without the SDK (lazy import) and is validated on the WITec
PC by a connection smoke test, then a dry-run, then a small grid + few points with a
visual focus check before a full run.

## 2026-07-04 — Split the WITec export into focal-plane tiles

**Motivation.** Keeping the sample in focus across the full (large, tilted) area during a
point-list acquisition proved impractical on the instrument: WITec's live TrueSurface regulation
can't co-run with the point-list script (only one controller may own the Z axis), and the
learned-surface path could not be configured in the time available. Rather than autofocus at
every point (slow, and it bleaches — the process script also has no way to autofocus only
periodically), we split the export **spatially** so each file covers an area small enough to
share **one focal plane** — the operator focuses once per file and runs it.

**What was implemented.**
- A **"Focal tile (µm)"** control in Targeting Setup (config `targeting.focal_tile_um`, default 0
  = one file for the whole sample; session-persisted). When > 0, the export writes one point-list
  file per square tile of that side length, named `…_tile_cCC_rRR.csv`.
- A pure, unit-tested `assign_focal_tiles(coords, tile_um)` in `pointlist_export.py`: partitions
  points by stage-µm position into 0-based `(col,row)` tiles and returns them in **serpentine
  (boustrophedon) order** to minimise stage travel between tiles.
- The exporter groups cells and blanks on the **same absolute grid**; a tile with no cells is
  skipped (its blanks dropped). Works with both the combined and per-gate export modes.

**Methodological note.** This does **not** change any data — the target cells, their sample
points, WITec stage coordinates, gate labels, and hull clipping are all identical; the points are
merely *partitioned by stage position* into separate files. Choose the tile side so that
(surface tilt) × (tile side) stays within the objective's depth of field, so one focus setting
holds across the tile. Because it's a feed-forward, per-tile manual focus, it doesn't correct
drift *within* a tile, but tiles are small enough that that's negligible.

**Verification.** 6 new tests in `src/test_pointlist_export.py` (partition, zero-based indexing,
serpentine order, single tile, bad size, empty) and an end-to-end write check (cells+blanks share
the grid, cell-less tiles skipped, correct `…_tile_cCC_rRR.csv` filenames). `py_compile` clean;
full pure-logic suite passes.

---

## 2026-07-03 — Multi-point sampling within each cell (WITec export, Phase 1)

**Motivation.** A single Raman spot (~1.2 µm) samples <0.5 % of a tens-of-µm cell, so one
point-per-cell captures a single, possibly unrepresentative, molecular location. To (1) resolve
within-cell spatial variation (e.g. body/nucleus vs periphery/cytoplasm) and (2) build a
representative per-cell spectrum, the export can now place **several deliberately-positioned
points inside each cell**, all retained individually (the average is always recomputable; nothing
is discarded).

**What was implemented.**
- **`src/cell_sampling.py`** (new, pure, unit-tested — no Qt): given a cell mask (or its outline
  polygon), returns N points, centre first, in a *shape-adaptive* pattern.
- A **"Points/cell" control** (default 5, config `targeting.points_per_cell`) in Targeting Setup,
  persisted in the session manifest.
- Integration into the **Explore fluorescence-gate export** (`_export_gated_targets`): each cell
  now expands to N WITec targets named `c<id>_p0 … c<id>_p<k>` (p0 = centre), blanks interleaved
  once, both gate populations still labelled by prefix.

**Methodological decisions (affect the acquired data).**
- **Positions are deliberate, not random**, to make within-cell gradients estimable. Shape-adaptive:
  *compact* cells get the centre plus radial spokes (centre→edge, aligned to the principal axis);
  *elongated/spindly* cells (the primary-fibroblast morphology here) get points strung along the
  **medial axis (skeleton)**, arc-length spaced, which follows a bent cell and samples the
  meaningful body→process direction. The split is by the mask's major/minor axis ratio (threshold 2).
- **Centre anchor = the distance-transform peak** (interior-most / thickest point ≈ the cell body,
  a reasonable nucleus *location* proxy). It is **not** a nucleus detector.
- **Nucleus vs cytoplasm labelling is deferred to fluorescent staining**, not inferred from
  brightfield. We evaluated brightfield nucleus prediction on the real fibroblast image —
  Cellpose-SAM (whole-image and per-isolated-cell), a texture detector, and the CZ-Biohub VSCyto
  virtual-staining model — and found none reliable for this single-plane label-free data
  (Cellpose-SAM segments *cells* not nuclei; texture tracks edges/cytoplasm; VSCyto's public weights
  are version-incompatible and expect a phase z-stack). So the plan keeps points geometric now and
  re-classifies them nucleus/cytoplasm from a later Hoechst image.
- **Single-cell purity + independence:** points stay an edge-margin inside the boundary (so a finite
  spot stays within one cell) and ≥ a min-spacing apart (so points aren't re-measuring the same
  optical spot). Both are **cell-relative** (a fraction of the cell's equivalent radius), so they
  are correct regardless of the pixel scale. Cells too small to fit N spaced points get fewer, and
  it's reported — never a silent truncation.
- **Coordinate correctness:** points are generated in the cell's *outline* frame — the SAME frame as
  the stored centroid — then fed through the identical `/overview_factor → apply_similarity` pixel→
  stage conversion the centroid used, so they are guaranteed consistent with the existing calibration.

**Scope.** Applied to the Explore fluorescence-gate export (the day-to-day path). The older cellpose
"Run pipeline" export still emits one centroid per cell — a follow-up for consistency.

**Verification.** 13 new unit tests in `src/test_cell_sampling.py` (points land inside the mask/
outline; centre near the body; elongated cells span their length; curved bars stay inside; small
cells return fewer + a flag; min-spacing and edge-margin respected; n=1 and missing-outline fall
back to the centroid). A distance-transform bug — a mask touching the array border produced a false
"interior-most" corner — was found via a failing test and fixed by padding a false border before the
transform. Visual check on the real fibroblast segmentation via the exact production path: all 143
cells placed 5 points, centre in the body, spread along the spindle. `py_compile` clean; full pure-
logic suite (63 tests) passes.

---

## 2026-07-03 — WITec export: default to one combined labeled file + reveal it after writing

**Motivation.** When two fluorescence gates are targeted (e.g. `ch0_negative` and
`ch0_positive`), the exporter defaulted to writing one point-list file per group, and the
output landed in the repo's `output/` folder, which is easy to lose track of.

**What was implemented.**
- The Explore *Combine gates into one file (labeled)* option now **defaults to on**, so the two
  targeted populations are written to a single WITec point list with each point name-prefixed by
  its group (e.g. `ch0_negative_cell42`, `ch0_positive_cell17`); unchecking it restores one file
  per group. (The exporter's fallback default was also flipped to combined so the behaviour
  matches the checkbox even before it is toggled.)
- After a successful export the app now opens the output folder in the OS file browser (selecting
  the file on Windows) and appends the full folder path to the status line, so the freshly
  written list is easy to find.

**Methodological note.** These are output-organization/convenience changes only — the set of
targeted cells, their WITec stage coordinates, the per-gate top-N caps, and the convex-hull
clipping are all unchanged. "Combined" simply places both gated populations in one labeled file
rather than two; the labels preserve which population each point belongs to.

**Verification.** `py_compile` clean; traced that `point_list_path` is set on all three export
branches (combined / per-group / no-target) so the reveal fires in each case. The folder-open
itself is a Windows shell action to confirm manually.

---

## 2026-07-03 — Display-only BF/FL view mirroring + rotation to match the Raman objective

**Motivation.** The Keyence acquires the BF/FL images with an inverted objective (imaging the
slide from below), whereas the Raman instrument uses an upright objective (imaging from above).
The two views are therefore mirror images of each other (and the two cameras may differ by a
90° mount rotation), which makes it hard to orient against the BF image while driving the Raman
stage to find the fiducial/landmark features.

**What was implemented.** Three orientation controls in the Targeting Setup *Display* panel —
**⇋ Mirror H** (left–right) and **⇅ Flip V** (top–bottom) toggles, plus a **⟳ Rotate 90°** step
button (cycles 0→90→180→270). Together they reach all eight orientations, so the on-screen view
can be made to match what the operator sees through the Raman objective. All three persist in
the session manifest (`display.view_flip_h/_v`, `display.view_rot`).

The flips invert the pyqtgraph **ViewBox** axes; the rotation is applied to the pyqtgraph
**viewport** (`QGraphicsView` transform). pyqtgraph resets the viewport transform on every
resize, so the current rotation is re-applied one event-loop turn after each `sigResized`. A
minor, accepted side effect of the viewport rotation: mouse pan/zoom directions rotate with the
view; clicks (the part that matters for landmarks) are unaffected.

**Methodological decision (important).** Both the flips and the rotation are applied to the
**view** (`ViewBox.invertX/invertY` axes and the `QGraphicsView` viewport transform),
**not** to the image pixel data. Because the image, the segmented cells, the landmarks, the
calibration hull, and the laser-spot marker all render in the same data coordinate system, they
transform together, and pyqtgraph's `mapSceneToView` maps clicks back to the true (unflipped,
unrotated) pixel — verified headlessly that `mapSceneToView` is bit-stable across all rotations
and that a flip's inversion is inverted on read. Consequently the recorded landmark pixels, the
pixel→stage fiducial fit, and the exported WITec point-list coordinates are **completely
unchanged** by any orientation setting — it is purely a visual aid. (The physical Keyence↔Raman
frame mirror is a separate matter already absorbed by the similarity fit's `auto_flip`.) The
plot's baseline is `invertY=True` (image origin top-left); a vertical flip toggles that.

**Verification.** `py_compile` clean; confirmed `pyqtgraph.ViewBox` exposes `invertX`/`invertY`;
headless checks confirmed the viewport rotation resets on resize (hence the `sigResized`
re-apply) and that `mapSceneToView` is stable at 0/90/180/270°. The visual result and the eight
orientation combinations need a quick manual check at the instrument; correctness of coordinates
is guaranteed by construction (data untouched).

---

## 2026-07-03 — Fix: ghosted / doubled window after the app is occluded and re-exposed

**Motivation.** Users reported that leaving the app open, switching to another window, and
returning sometimes left the whole window rendered as doubled/tiled ghosts — the control
panels and the central cell image overlaid as several stale copies at different positions —
until the next interaction. Purely a display defect (no data affected) but disorienting.

**Root cause.** The four full-window modes (Targeting Setup / Explore / Results / Help) swap
the main window's central area with `QMainWindow.takeCentralWidget()` + `setCentralWidget()`.
Per the Qt docs, `takeCentralWidget()` transfers ownership to the caller but does **not**
reparent — so each swapped-out widget (and napari's stashed canvas) was left *parentless*, and
"a widget without a parent is always an independent window." On Windows those hidden top-level
windows keep their own backing store and can composite stale pixels over the real window on
re-expose. A pre-existing mitigation only called the asynchronous `update()`, which Qt can
coalesce away and which never reaches the child `QGraphicsView`/`QScrollArea` viewports
(pyqtgraph is `useOpenGL=False`, so each viewport holds its own raster backing store).

**What was implemented.**
- **Root cause removed.** Added a persistent, permanently-hidden holder `QWidget` (a child of
  the main window). Swapping now reparents the outgoing central widget into that holder instead
  of leaving it parentless, so it can never be a stray top-level window and can never ghost.
  napari's canvas swap is otherwise untouched (chosen over a `QStackedWidget` rewrite, which
  would have required re-homing napari's OpenGL canvas as a stacked page).
- **Defense in depth.** The wake handler now defers one event-loop turn (`QTimer.singleShot(0)`)
  and then does a *synchronous* `repaint()` of the main window, its central widget, and every
  child scroll-area/plot viewport — forcing real pixels over any stale backing store.

**Methodological note.** Pure rendering/UX fix; it does not touch any coordinate, intensity, or
gating computation. Diagnosis was cross-checked by two independent review agents against the Qt
documentation (`takeCentralWidget` ownership; `update()` vs `repaint()` semantics).

**Verification.** `py_compile` clean; imports (`QWidget`, `QAbstractScrollArea`, `QTimer`)
resolve. The bug is an intermittent Windows compositor/backing-store effect that cannot be
reproduced headlessly, so this needs a manual smoke test on the workstation: cycle all mode
transitions (Targeting Setup ↔ Explore ↔ Results ↔ Help), then minimize→restore and
alt-tab-away→return, confirming no ghosting and that every mode still renders.

---

## 2026-07-03 — Fix: loading an old session with a missing corner restored only the bright-field

**Motivation.** Immediately after shipping the N-landmark calibration (entry below), a
saved session that previously held segmented cells, manual exclusions, flat-field
correction, and FL gates came back with *only* the bright-field image on load —
everything else was silently gone. The session in question was the very case that
motivated the feature: a mosaic missing its top-right corner fiducial.

**Root cause.** The legacy session format stores each corner's stage coordinate as a
two-element list, using `None` for an empty spin box — so a *blank* corner reads back as
`[None, None]`, not as a bare `None`. The new back-compat loader `corners_to_landmarks`
guarded only against a bare `None` (`... if st is not None else None`), so `[None, None]`
slipped through and `float(None)` raised `TypeError`. That call sat in the one session-
restore step (the new landmark block) that lacked its own `try/except`, so the exception
propagated to the top-level handler and aborted the whole restore *after* the bright-field
step but *before* the cells, gates, exclusions, and flat-field steps. The visible "four
empty corners" were just the fresh-load default left over from step 1. (Two independent
review agents reproduced the exact throw and confirmed the save/read workers and the
manual-exclusion round-trip were otherwise intact — the loss was entirely this abort.)

**What was implemented.**
- **Robust coordinate coercion.** Added `_coerce_pt` in `landmarks.py`: a pair coerces to
  `[float, float]` only if both components are numeric; anything missing, `None`, or
  non-numeric (`[None, None]`, `[x, None]`, junk) becomes an unset `None`. Both
  `corners_to_landmarks` and `sanitize_landmarks` now use it, so a blank or half-filled
  legacy corner loads as an incomplete landmark instead of crashing.
- **Defense in depth.** Wrapped the landmark restore step in `try/except` (mirroring every
  other restore step) so no future landmark-data defect can ever again abort restoration of
  the scientifically important state (cells, exclusions, gates, flat-field). A failure now
  prints `[session] landmark restore skipped: …` and continues.
- **UI:** widened the landmark-table "name" column (50→68 px, with small offsets on the
  pixel/resid columns) so the default corner labels (`TOP-RIGHT`/`BOT-RIGHT`) no longer
  clip to `-RIGHT`.

**Methodological note.** This is a data-*recovery* fix, not a data-*semantics* change:
nothing about how coordinates, intensities, or gates are computed is altered. Its effect is
that an old session with a missing/blank corner now restores its cells, exclusions, and
flat-field state faithfully (the missing corner simply loads as an incomplete landmark, and
the fit proceeds over the remaining ≥3 complete ones, exactly as the new model intends).

**Verification.** Reproduced the original `TypeError` against the committed helper, then
confirmed it is gone after the fix. Added regression test
`test_corners_to_landmarks_handles_legacy_none_pair` (covers `[None, None]` and half-filled
pairs); 11/11 landmark tests + 50/50 pure-logic tests pass. `py_compile` clean. The full
GUI restore path (Qt-side) still warrants a real load of the affected `.zip` on the
workstation, since it can't be exercised headless.

---

## 2026-07-03 — Generalized fiducial calibration: N arbitrary landmarks + convex-hull trust region

**Motivation.** The pixel→stage calibration was hard-wired to exactly four grid
corners (BL, TL, TR, BR). A real bright-field mosaic came in with the top-right
corner off-frame, so a fiducial was simply missing and the four-corner fit could
not be built. More generally, restricting the correspondence set to four points
throws away accuracy: any well-identifiable feature whose WITec stage position the
user can read off the microscope (the tip of a distinctive cell, a scratch, a
debris fleck) is a valid calibration point, and more well-spread correspondences
make the least-squares similarity fit better-conditioned, reducing coordinate
error.

**What was implemented.**
- **Landmark data model (`src/landmarks.py`, new, unit-tested).** A landmark is a
  plain dict `{"label", "pixel":[x,y]|None, "stage":[x,y]|None}`; it is *complete*
  (usable in the fit) only when both are filled. Helpers: defaults (the four
  corner labels, now just a convenient starting set rather than a requirement),
  complete-landmark filtering, `landmark_arrays` (dense pixel/stage arrays ready
  for the fit), `corners_to_landmarks` (back-compat from the legacy 4-corner
  session format), `convex_hull_polygon` / `landmark_hull` (scipy ConvexHull), and
  `sanitize_landmarks` (coerce a restored list to canonical shape).
- **Targeting Setup UI.** Section 2 is now a dynamic landmark table (name, a
  "click →" place button, stage-X/stage-Y fields, a per-landmark residual cell,
  and a delete button) with **+ Add landmark**, **Quick corners** (seed the four
  corner slots), and **Clear all**. Placement is **freehand**: an armed landmark
  takes the exact pixel the user clicks — deliberately *not* snapped to a segmented
  cell centroid, because the user often locates a stage coordinate against a sharp
  feature (a cell tip) that isn't a centroid.
- **Fit + accuracy readout.** The fit now runs over all complete landmarks (≥3
  required, vs the old fixed 8 coordinates). Section 3 reports RMS and per-landmark
  residuals mapped back to their table rows, worst highlighted, so a mistyped
  coordinate is easy to spot.
- **Convex-hull trust region (the key scientific guard).** Estimated stage
  coordinates are only trustworthy *inside* the region spanned by the
  correspondences; outside it the similarity fit is extrapolating. Both export
  paths now clip to the **convex hull of the complete landmarks**: the cellpose
  "Run pipeline" rasterizes the hull as its ROI, and the FL-gate export in Explore
  (the day-to-day path) drops any cell whose pixel falls outside the hull and
  reports the dropped count. Concave good-tissue/debris avoidance is unchanged and
  still handled by the separate include/exclude-region gates — the exported set is
  the intersection of the two.
- **Session persistence.** The manifest now stores a `landmarks` list. Restore
  prefers it and falls back to the legacy `corner_pixel_pts` + `stage_coords_um`
  fields so old sessions still load.

**Methodological decisions affecting the data.**
- **No extrapolation.** Targets outside the landmark convex hull are never emitted.
  This is a deliberate accuracy guard: a coordinate beyond the outer fiducials
  would rely on the fit holding outside the calibrated span, which we don't assume.
  Users who need a corner covered should place a landmark there rather than let the
  fit extrapolate.
- **Freehand pixels, not centroids.** The clicked pixel is used verbatim; there is
  no snap-to-centroid, so the pixel↔stage correspondence reflects exactly the
  feature the user matched on the microscope.
- **≥3 complete landmarks** are required for a similarity fit (2 DOF rotation+scale
  + 2 translation, over-determined at N≥3). Collinear landmarks yield no hull area;
  in that (rare, ill-posed) case the hull clip is skipped and the fit-accuracy
  readout is the user's warning.
- The fit itself (`registration.fit_similarity` / `landmark_fit.fit_pixel_to_stage`,
  complex least squares with optional axis flip) is **unchanged** — only its input
  set grew from four fixed corners to N landmarks. Existing calibrations reproduce
  bit-for-bit when the same four corners are supplied.

**Verification.** New `src/test_landmarks.py` (10 tests) covers the data model,
back-compat conversion with a missing corner, sanitization, and convex-hull
geometry (square + interior point → 4 hull vertices; collinear/degenerate → None),
plus an integration test that an exact synthetic similarity is recovered with ~0
residual and stays bounded under 2 µm click/read noise as points are added. A
headless end-to-end check confirmed the full path: fit four square landmarks
(RMS 0 µm), then a cell at the centre exports with the correct interpolated stage
coordinate while a cell outside the square is dropped by the hull clip. Full suite:
92 logic tests pass (the 10 `test_targeting_docks` errors are the pre-existing
headless-OpenGL `import napari` setup failures, unrelated to this change).
`py_compile` clean.

---

## 2026-07-03 — FL viability tools: local flat-field, log axis, and an honest limit

**Motivation.** Continuing the LIVE/DEAD Fixable Blue work: the first flat-field
(a global quadratic surface) removed the smooth illumination gradient but left a
~15% patchy residual, and the live/dead populations still didn't separate on the
scatter. This entry adds a better field estimator and a flow-style log view, and
records the scientific conclusion.

**What was implemented.**
- **Local flat-field method (now the default).** `fl_channels.estimate_flatfield`
  gained `method="local"`: instead of a low-order polynomial it builds a smoothed
  **background map** — clean background pixels (cells, saturation and darkest
  debris excluded) filled outward to the nearest clean value and Gaussian-smoothed
  — which follows *patchy / multi-directional* non-uniformity a global surface
  can't. Measured on the real image, local flattens the background CV from 32.6%
  (raw) / 15.6% (polynomial) to ~4%, and the bright-signal CV to ~12%. The
  polynomial (`method="polynomial"`) is retained as a "smooth" option. A method
  dropdown sits under the Flat-field checkbox in Targeting Setup. Still purely
  multiplicative (divide), off by default.
- **Log fluorescence axis (Explore).** A "Log fluorescence axis" toggle shows the
  FL axis on a log scale, like a flow-cytometry viability plot. pyqtgraph's
  `ScatterPlotItem` / `BarGraphItem` don't self-log, so the data is log10'd in
  code and `setLogMode` is used only to relabel the axis as 10^x; non-positive /
  NaN readouts (e.g. cells over black debris) are masked so they can't send the
  range to ±infinity; the gate line and gating convert between linear and log.
- **Loading indicator + persistence.** Computing readouts shows a busy dialog. (A
  background-threaded version was tried and reverted — numpy + matplotlib.path +
  scipy on a Qt worker thread segfaulted the process; the compute now runs on the
  main thread behind the dialog, which is stable.) The flat-field on/off + method
  are saved in the session manifest and restored (signals blocked so restore
  doesn't recompute).
- **UI fixes.** Per-gate export "max" caps became empty-by-default editable text
  fields (a spinbox can't render blank); the Targeting flat-field row was split
  onto two lines so it no longer overflows the narrow left panel.

**Methodological conclusion (the scientifically important part).** With local
flat-field + the log view, the illumination gradient is essentially removed and
the distribution is readable — but the dead population remains a **continuous
bright tail, not a bimodal shoulder**. This is consistent with the biology and
acquisition: LIVE/DEAD Fixable Blue on a mostly-live pHDF culture, with modest
live-vs-background contrast (~1.2×) and **no dead-cell control**, genuinely gives
one population with a tail. Flat-field correction and log scaling improve QC and
cross-field comparability; they do **not** manufacture a clean live/dead split
that the data doesn't contain. A defensible threshold needs a dead control (heat-
or ethanol-killed coverslip imaged identically); absent that, the gate is a
judgment call anchored on cell morphology in the bright-field overlay. None of
this changes any computed value unless the user turns the correction on.

**Verification.** `py_compile` clean; `src/test_fl_channels.py` 39/39 (adds tests
for the local method and that per-tile medians recover the field even without a
cell mask). Log-axis ranges and the edge-case (0-valued cells) were checked
headlessly to confirm no ±infinity blowup. Build confirmed stable in the app
(flat-field compute no longer crashes).

---

## 2026-07-02 — Optional per-image flat-field correction of per-cell fluorescence

**Motivation.** A LIVE/DEAD Fixable Blue experiment on fibroblasts wasn't
separating live/dead cleanly on the fluorescence readout. Measuring the actual FL
images (`HDF7_2D_26_*`) revealed a strong, smooth ~5–7× illumination gradient
across the field (brightest top-left, dimmest bottom-right) that shifts the whole
distribution by region, so a single gate threshold misclassifies cells depending
on where they sit. The Keyence BZ-X does have a Shading Correction function, but
it generally needs a blank-field reference the user can't currently produce — so
we correct per-image instead.

**Methodological decisions (this changes which cells are classified when enabled).**
- **Multiplicative, not additive.** A direct test on the data was decisive:
  *dividing* each region by its background flattened the bright/dead signal
  (cross-field CV 27% → 23%) while *subtracting* a background made it worse (→
  31%). The effect is an excitation/illumination gain field, so the correction
  divides by a smooth field. We deliberately do **not** subtract an image-estimated
  additive offset: the camera/dark offset is confounded with the dim-corner
  background and cannot be separated from the multiplicative gain using a single
  image without a dark reference — subtracting an estimated offset over-subtracts
  and distorts the result (verified: it roughly tripled the residual on a synthetic
  gradient). Pure division is the correct, non-degenerate choice here.
- **Field estimation is robust + spatially stratified, not dense.** The field is a
  low-order (quadratic, 6-coefficient) 2-D polynomial fit to the **median of clean
  background pixels per tile** over a grid, weighted by each tile's clean-pixel
  count. Cells (via the segmentation mask), saturated pixels, and the darkest
  debris are excluded from the background. A per-tile median rejects faint
  cell/ECM/debris contamination, and the grid guarantees corner-to-corner coverage.
  This matters because the accuracy of a 6-parameter fit is limited by
  contamination *bias* and model order — not sample count (coefficient variance
  falls only as 1/√N) — so robust stratified sampling beats dense sampling. A
  quadratic is intentionally too low-order to absorb real biology.
- **Applied per cell as a scalar.** The field is ~constant across one cell, so each
  cell's mean readout is divided by the normalized field value at its centroid —
  identical to the mean of the per-pixel correction, but with no full-resolution
  corrected image to materialize. The divisor is clamped to a floor (≥0.2× mean) so
  the dim corner can't amplify noise.
- **User-toggleable.** A "Flat-field correct (per image)" checkbox next to *Compute
  per-cell readouts* turns it on/off (off = raw pixel means, the previous
  behaviour); toggling recomputes. Because the corrected values are in different
  units, a gate threshold set on raw values won't match corrected values — the
  threshold must be re-set after toggling.

**Scope / honest limits.** Per-image estimation removes the *within-image*
gradient; it does not make absolute intensities comparable *across* coverslips
(that still needs standardized acquisition or per-sample controls). It corrects
only a smooth gradient, not non-smooth artifacts, and residual variation remains
from uneven dead-cell density and saturation. Two data-quality issues surfaced and
were flagged to the user: the brightest cells **saturate** at 65535 (lower
exposure/gain), and the live-vs-background contrast is low (~1.2×), which caps
separation regardless of correction.

**Verification.** Pure logic lives in `fl_channels.py`
(`estimate_flatfield` / `flatfield_divisor` / `correct_readouts`), unit-tested in
`src/test_fl_channels.py` (38/38 pass): a synthetic multiplicative gradient with
cells of one true intensity is flattened (per-cell CV 0.18 → 0.016), the per-tile
median still recovers the field with cells left unmasked (robustness), and a
not-fittable image passes readouts through unchanged. On the real Live/Dead image
the correction halved the background variation (CV 32.6% → 15.6%) and reduced the
bright/dead variation by ~29% (27.3% → 19.4%).

---

## 2026-07-02 — Targeting Setup pan: keep full-res detail sharp during short drags

**Motivation.** In the Targeting Setup window, panning a large mosaic while zoomed
in showed a blurry frame for a fraction of a second before the sharp
full-resolution detail resolved. (The Explore/Results windows don't do this — they
render a single fixed image with no full-res detail tier, so there's no
transition.)

**What / why.** Targeting Setup uses a two-tier level-of-detail renderer: an
instant downsampled overview plus a debounced full-resolution crop of the visible
area (`_lod_update_single`). Previously it cropped *exactly* the viewport after a
150 ms debounce, so any drag immediately exposed overview pixels (blurry) until the
new crop loaded. Two changes remove that for the common case: (1) the crop now
covers the viewport **plus a 40% margin** (capped at 6000 px/side and clamped to
the image), and (2) the updater **skips re-cropping while the viewport stays inside
the already-loaded crop** — tracked in `_lod_detail_region`. So short pans and
zoom-ins reuse the native pixels already on screen and never flash the overview;
only a drag past the margin triggers a refresh, and the debounce was shortened
(150 → 80 ms) so that refresh lands sooner. The crop is an in-memory array slice,
so the margin is cheap. The tracked region is reset on every BF load so a new image
can't reuse a stale crop.

**Scope / data.** Display only — the single pre-stitched-TIFF detail path
(`_lod_update_single`); the tile-based path and every other window are unchanged.
No scientific value is affected. Verified: `py_compile` clean, and a headless
simulation of the crop geometry over a pan sequence confirmed skip-inside-box,
margin loading, the CROP_MAX fallback near the detail-zoom threshold, and
edge-clamping all behave as intended.

---

## 2026-07-01 — FL-gate export: top-N per gate + single combined labeled file

**Motivation.** For building the ML dataset, the user wants to set a fluorescence
threshold and then export a *bounded, balanced* target list — e.g. the top 100
positives and the top 150 negatives — in a single WITec file, so both populations
are captured and labelled in one measurement run rather than as two separate
exports.

**What was implemented.**
- A per-gate **"max"** field on each row of the Explore Fluorescence-gate panel
  (`≤ line` / `> line`); 0 = export all (shown as "all"). A **"Combine gates into
  one file (labeled)"** checkbox writes both targeted gates to a single WITec
  point list, each point name-prefixed by its group (e.g. `ch0_positive_cell42`,
  `ch0_negative_cell17`) so the two classes are distinguishable in one file;
  unchecked keeps the previous one-file-per-group behaviour. Both modes honour the
  caps.
- A pure, unit-tested helper `fl_channels.cap_gate_targets(cells, gates, targets)`
  does the ranking/capping, shared by the export and the on-screen "Will export…"
  preview.
- The per-gate caps are persisted in the gate config (`groups[i]["limit"]`)
  alongside the existing name/exclude/target, so they survive rebuilds, tab
  switches, and session reloads. (The Combine checkbox is an export-time
  preference held on the shared state and is not persisted to the session.)

**Methodological decision — this determines which cells enter the dataset.**
"Top N" uses an **extremes-of-fluorescence** rule, ranking by the *gated* FL
channel (the one the threshold splits on): the gate **above** the line keeps its
**highest-FL** cells (the strongest positives) and the gate **below** the line
keeps its **lowest-FL** cells (the most confident negatives). This maximises class
separation for labelling. Ties are broken by the sort's stability; cells missing
that channel's readout sort to the end and are never preferentially kept. Only
*which* cells are exported changes — the continuous per-cell FL readouts, the
threshold, and the gating math are untouched. Excluded cells (manual / region /
include gates) are dropped before ranking, exactly as before. If a gate holds
fewer cells than its cap, all of them are exported and the status line reports the
real counts.

**Scope.** This applies to the **Explore panel's** "Export WITec targets…" path.
The separate "Run pipeline" export path is intentionally left unchanged (it does
not cap); the two are therefore different by design for now, and mirroring the cap
into Run pipeline is a possible follow-up.

**Verification.** `py_compile` clean on both modules. Five new unit tests in
`src/test_fl_channels.py` cover the ranking: positives keep the highest-FL cells,
negatives keep the lowest-FL cells, `0`/absent limit exports all, a cap larger
than the group exports all, and a missing-FL cell is never preferentially kept
(34/34 pass). The design was agreed with the user before implementation
(extremes-of-FL ranking; caps folded into the existing Export button; caps
persisted in the gate config).

*Follow-up (same day):* the export-preview wording said "top N", which is
ambiguous when the two gates rank in opposite directions. It now spells out the
direction the cap actually uses — e.g. "negative (lowest 100 of 2121), positive
(highest 100 of 320)" — via a shared `fl_channels.gate_rank_direction` helper so
the label can't drift from `cap_gate_targets`. Wording only.

---

## 2026-07-01 — Explore scatter: Cell Count histogram now scales its count axis to the data

**Motivation.** With a Cell Count axis selected, the histogram's count axis was
over-scaled — e.g. ~2.4k cells (tallest bar ≈ 700–900) but a count axis running to
~20,000, so the bars were a thin strip at the bottom of the plot.

**What / why.** On an axis change, the view was refit with pyqtgraph's generic
`autoRange()`, but that call ran *before* the fluorescence threshold line was
hidden. When switching into a histogram, the leftover horizontal threshold line
still sat at a large fluorescence value, so autoRange stretched the count axis to
include it. Two changes: (1) reorder `_set_axis` so the threshold line's
visibility is updated *before* the view is refit; (2) replace the generic
autoRange with an explicit fit for histograms — `_recompute_scatter` now records
which axis holds the count and the tallest bar height, and the new
`_fit_view_to_axes` scales the count axis to `1.08 × max_bar` (small headroom,
based at 0) and the metric axis to the histogram's data span. Normal scatters
still use generic autoRange. The fit is one-shot on axis change, so it doesn't
fight the user while they later drag the threshold or zoom.

**Methodological note.** View scaling only — no data, gating, or exported values
change. Verified: `py_compile` clean; a numeric check on a 2,443-cell distribution
put the count-axis max at ~780 for a tallest bar of 722 (was effectively ~20,000),
i.e. the bars now fill the plot.

---

## 2026-07-01 — Explore scatter: "Cell Count" on the X axis now works (horizontal histogram)

**Motivation.** Setting the Explore dot-plot's X axis to *Cell Count* while
keeping Y as *Fluorescence* misbehaved: the plot came out with fluorescence on the
X axis and the count on Y — the opposite of what was selected — and the orange
fluorescence gate line (a horizontal line at a fluorescence value) was left
floating on what had become a "Cell Count" Y axis, so it was meaningless.

**What / why.** A "Cell Count" axis turns the scatter into a histogram of the
*other* axis's metric. The Explore tab had only a single, vertical
`BarGraphItem`, so it could only ever draw the count upward on Y — forcing the
metric onto X regardless of which axis the user assigned Cell Count to. (The
napari-canvas scatter had already solved this with a dedicated horizontal bar
item; the Explore tab simply hadn't adopted the same pattern.) Added a second,
horizontal bar item and made `_recompute_scatter` pick the orientation from which
axis holds Cell Count: **y = Cell Count → vertical** bars (metric on X, count on
Y); **x = Cell Count → horizontal** bars (count on X, the metric *kept* on Y). The
axis titles now follow suit. Because the horizontal case keeps fluorescence on the
Y axis, the existing horizontal threshold line lands at the right place and still
splits the histogram correctly. Also added a one-shot auto-range on axis change so
the new plot (whose ranges differ wildly from the previous view — e.g. a small
count axis vs a large area axis) is actually visible; it is deliberately one-shot,
not continuous, so it doesn't re-range while the threshold line is dragged.

**Methodological note.** Display/interaction only — the fluorescence gating math is
unchanged. Positive/negative membership is still computed as `fluor > line`
(`_apply_threshold`), independent of plot orientation, and polygon gating remains
disabled whenever either axis is Cell Count. No exported value changes.

**Verification.** `py_compile` clean. A numeric check confirmed the horizontal
case places cell count on X and keeps fluorescence on Y (bar centers span the
fluorescence range), the vertical case is the mirror image, and the median-seeded
threshold value falls inside the histogram's fluorescence span (so the gate line
is correctly positioned). Threshold-drag wiring was re-checked: a drag rebuilds the
histogram with the same bars and does not auto-range, so the view does not jump.

---

## 2026-07-01 — Results-tab overlay: same overview-resolution fix as Explore (fast zoom)

**Motivation.** After the Explore-tab overlay was fixed to zoom smoothly on big
mosaics, the Results-tab overlay image was found to have the identical problem.

**What / why.** The Results tab (`_open_results_window`) builds its *own* spatial
BF plot, separate from Explore's. Its bright-field base (`_bf_img`) had already
been converted to a downsampled overview, but the two overlays on top — the
cluster/selection-aware cell **fills** (`_cov`) and the selected-cell **membrane
outline** (`_sel_cov`) — were still full-resolution `ImageItem`s with
`autoDownsample=True`, so `_redraw_bf` pushed a full-res `lut[labels]` / outline
RGBA and pyqtgraph re-downsampled the whole gigapixel array on every zoom frame
(the same root cause documented in the Explore-overlay entry below). Both overlays
now render at the same overview resolution as the base image: the label mask is
strided by the same `ds = ceil(max(H, W) / 5000)`, the color LUT / selection
outline is built on that small array, and the result is mapped onto the full-res
box via `setRect` with `autoDownsample=False`. Cell-click hit-testing is unchanged
— it reads the full-resolution label mask against the same full-res coordinate box
the base image already used, so selections stay pixel-accurate.

Display-only; no scientific data affected (per-cell values, clustering, groups,
and exports are all computed from full-resolution data). Verified: `py_compile`
clean; downsample factor and coordinate box match the base image's, so the strided
overlay maps 1:1 onto it (same numerics as the Explore fix).

---

## 2026-07-01 — Save/load busy dialog: consistent placement regardless of active tab

**Motivation.** The "Saving …" busy dialog appeared in a different position
depending on whether the save was triggered from the Targeting Setup tab or the
Explore tab. Non-scientific, but logged for consistency with the earlier busy-
dialog fix.

**What / why.** The Targeting Setup and Explore panels are swapped in and out of
the main window's central area (`_show_central_override` → `takeCentralWidget`,
which reparents the *inactive* panel to `None`, leaving it a hidden top-level
widget with stale geometry). The busy `QProgressDialog` was parented to the
Targeting Setup `central`, so when a save was launched from Explore that parent
was hidden/detached and Qt centered the dialog over its stale geometry — a
different place than when Targeting Setup was visible. The dialog is now parented
to the always-visible main window (`viewer.window._qt_window`), so it centers
identically no matter which tab triggered the save/load. Verified: `py_compile`
clean, and a static scope check confirmed `viewer` resolves via closure in the
`_show_loading` helper (so the main-window parent is used, not the fallback).
Display-only; no data affected.

---

## 2026-07-01 — Explore-tab overlay: render cell fills/selection at overview resolution (fast zoom on big mosaics)

**Motivation.** On a large pre-stitched mosaic (~830 Mpx), zooming the Explore-tab
overlay image became sluggish, but only *after* per-cell fluorescence had been
computed. Before that the tab zoomed smoothly. The bright-field base layer had
already been converted to a fast downsampled overview in the 2026-06-28 work, but
two overlays that sit on top of it — the measured-cell colored **fills** and the
selected-cell **membrane outline** — had been left as full-resolution images.

**What was implemented.** The two overlay `ImageItem`s (`_ex_cov`, `_ex_sel_cov`)
are now drawn at the same overview resolution as the bright-field layer: the
Cellpose label mask is strided by the same downsample factor the BF overview uses
(`ds = ceil(max(H, W) / 5000)`), the color LUT / status colors are applied to that
small strided array, and the resulting small RGBA is mapped onto the full-
resolution coordinate box with `setRect`. Both items now have
`autoDownsample=False`. The selection outline is likewise built on the strided
mask (dilate/erode on the small array) so it stays cheap and still shows a visible
halo. On the 10×10 stitch this turns each overlay from an ~831 Mpx RGBA into an
~23 Mpx one (ds = 6).

**Why it was slow (root cause).** With `autoDownsample=True`, pyqtgraph (0.14.0)
re-computes a downsampled copy of the *entire* source array on every view-scale
change — `render()` runs `functions.downsample()` over the full image twice (x and
y) per zoom step, with no cached intermediate. For a full-resolution RGBA overlay
that is a multi-hundred-megapixel reduction on every wheel tick. The fills/outline
are only populated once cells are measured, which is exactly why the slowdown
appeared "after fluorescence was computed." Striding the label mask *before* the
LUT lookup also avoids allocating any full-resolution RGBA intermediate.

**Methodological note — this does NOT change any scientific data.** This is a
display-only change. Per-cell fluorescence intensities, the area×FL scatter, the
gating/threshold decisions, and every exported value are computed from the full-
resolution data and are untouched. The only change is the on-screen resolution of
the translucent cell-shading overlay and the selection highlight, which are now
drawn at the overview grid (visibly blocky only at extreme zoom, like the BF
overview already is). Cell identity, membership, and measured values are unchanged.

**Verification.** `python -m py_compile` clean. The downsample factor is derived
from the same formula and the same mask shape the BF overview uses, so the strided
overlay maps 1:1 onto the BF box (checked numerically: the 831 Mpx mask reduces to
a 4810×4800 ≈ 23 Mpx overlay at ds = 6; the small-image path keeps ds = 1 and a
`setRect` identity, i.e. no behavioural change; and the strided selection mask
still yields a non-empty outward halo with the cell interior left clear). An
adversarial two-agent review confirmed the mechanism against both the app code and
the installed pyqtgraph source before the change was made.

---

## 2026-07-01 — Include-region ("keep only these areas") gate that composes with exclusions

**Motivation.** Real coverslips are not uniformly good. A slide will often have a
few regions that imaged cleanly and many that did not (folds, debris, dried
edges, out-of-focus patches). The app already let the user *subtract* bad areas —
click individual cells to drop them, or draw exclusion polygons — but there was no
way to say the inverse: "of the whole slide, **only these** patches are usable."
Doing that by exclusion alone would mean drawing exclusion polygons around every
bad region, which is impractical when the good area is the minority. The user
asked for a whitelist, with two hard requirements: it must **compose** with the
existing exclusion tools (you still need to drop debris *inside* a good region),
and **every gate must be saved and auditable** for scientific record-keeping.

**What was implemented.**
- A new **Include region** draw mode in Targeting Setup (green polygons), mirroring
  the existing exclude-region tool, plus a "Clear include polygons" button. Drawing
  is mutually exclusive with the exclude/region/blank draw modes.
- **Whitelist semantics:** as soon as one or more include polygons exist, only cells
  inside them remain targetable; every cell outside is gated out
  (`excl_reason = "outside_include"`). With no include polygon drawn, behaviour is
  unchanged (nothing is whitelisted).
- **Composition** is handled by a single `_recompute_spatial_gates()` that re-derives
  each cell's `excluded` flag from three *independent* saved sources — manual
  click-excludes, exclusion polygons, and include polygons — every time any gate
  changes (and after re-segmentation and on session restore). Precedence: a
  manually-excluded cell stays excluded; otherwise a cell inside any exclusion
  polygon is excluded (`"region"`); otherwise, if include polygons exist, a cell
  outside all of them is excluded (`"outside_include"`); else it is included. This
  is what lets a user draw a big include region and *still* exclude debris within it.
- **Auditability:** include polygons are persisted in the saved session bundle
  (`include_polys.json`, alongside the existing `region_polys.json`), and every
  polygon add/clear event — include *and* exclude — is appended to the timestamped
  `exclusions_log.csv` audit trail already used for manual excludes.

**Methodological decisions (this affects which cells enter the dataset).**
- The three gate sources are stored separately rather than collapsed into one
  per-cell flag, so the final inclusion decision is always *re-derived*, never
  accumulated. This guarantees the gates compose correctly and that clearing one
  gate (e.g. removing an exclusion polygon) cannot resurrect a cell that another
  gate still removes. Cells gated out for any reason are dropped from the WITec
  point-list export and from the Explore-tab lists, so they never reach the ML
  dataset — the same filter (`not c.get("excluded")`) that already governed manual
  and region excludes.
- **Reset-on-load is the linchpin.** Gate polygons are image-specific, so a fresh
  bright-field load (and therefore every session restore, which begins by applying
  a BF image) now clears `region_polys`/`include_polys` before the restore
  re-populates only what that session actually saved. Without this reset, opening a
  session that has no include polygons *after* one that did would leave the previous
  polygons in `_state`; because the recompute runs unconditionally, it would then
  silently gate the new session's cells against the wrong (stale) polygons and drop
  them from the export. This is a data-integrity fix, not a cosmetic one.

**Verification.** `python -m py_compile` clean. A standalone composition test
covered five scenarios (include-only; include + exclusion; + manual; clearing the
exclusion keeps `outside_include` and manual cells excluded; clearing the include
keeps manual excluded) — all pass. An adversarial multi-agent review of the diff
surfaced exactly the stale-polygon leak described above; a focused reproduction
confirmed a cell was wrongly excluded before the reset and correctly included
after it. Confirmed that the export/Explore filters drop every `excluded` cell, so
`outside_include` cells cannot leak into the target list.

---

## 2026-06-28 — Large pre-stitched mosaic support and a fully non-blocking UI

**Motivation.** The imaging workflow moved to large **pre-stitched Keyence
mosaics** (e.g. a 10×10 stitch at 10× ≈ 28,700 × 28,860 px, ~830 megapixels, a
~1 GB TIFF). At that scale the app was unusable: displaying the image tried to
build a multi-GB display buffer, panning/zooming was sluggish, and every heavy
file operation froze the whole window ("Not Responding") for many seconds. This
entry covers the engineering changes that made the app handle data at this scale.
None of it changes the scientific computation (see the methodological note).

**What was implemented.**
- **Overview-based display of big mosaics.** The bright-field and fluorescence
  layers now show a small strided *overview* (max side ≈ 5000 px) mapped onto the
  full-resolution coordinate box, and composite native full-resolution pixels for
  the visible region only when the user zooms in. Pan/zoom is now a fast image
  blit instead of re-rendering hundreds of megapixels per frame. The same overview
  treatment was applied to the Bright-Field input (Targeting Setup), the Explore
  tab, and the Results tab (whose left image had been rebuilt from the full-
  resolution array on every entry — the cause of slow Results-tab loading).
- **Every heavy operation moved off the GUI thread**, each behind a small busy
  dialog so the window stays responsive: bright-field load, fluorescence load,
  session save, session open/restore, the Cellpose model load, and the 90°
  fluorescence rotate. Reads/decodes run on a worker thread and only the quick
  Qt update happens on the main thread (delivered via a queued signal).
- **Faster session open:** the bright-field and fluorescence images are now
  decoded **in parallel** on two threads (they release the GIL during decode),
  with the smaller sub-datasets parsed concurrently.
- **Robustness:** forced stdout/stderr to UTF-8 so debug prints containing
  non-ASCII characters (e.g. "→", "µ") can no longer crash on Windows' cp1252
  console — this had been aborting a cell click in the legacy Analysis panel.
- **Busy-dialog lifecycle fix.** The shared "loading" dialog is now fully
  dismissed (`reset()` + `close()` + `deleteLater()`) and recreated per
  operation, instead of being reused and merely hidden. A reused, hidden
  QProgressDialog kept its internal force-show timer alive and could briefly
  re-appear when the window was re-activated after the app had been in the
  background (the wake-repaint handler was enough to flash it); destroying it
  after each use removes that stale window.

**Methodological decisions (important — these do NOT affect the data).**
- *Display downsampling is display-only.* The overview and any per-frame
  downsampling affect **only what is drawn on screen**. The full-resolution image
  array is retained in memory and is what continues to drive **cell segmentation,
  per-cell fluorescence readouts, landmark (pixel→stage) calibration, and target
  export**. No quantitative output is computed from a downsampled image.
- Display contrast uses a 2nd/98th-percentile stretch computed on the overview;
  this is purely cosmetic (it sets only the display levels), and the levels are
  reused across tabs rather than recomputed.
- The RGB→grayscale conversion of a colour bright-field accumulates the channel
  mean directly in float32 (instead of numpy's default float64); for these data
  the precision difference is negligible and it halves a multi-GB transient.

**Verification.** `py_compile` clean and the 29 `test_fl_channels` unit tests
pass throughout. Headless (offscreen-Qt) checks confirmed: the overview keeps a
fixed small display buffer across zoom (blit, not rebuilt) and `setRect` maps it
onto full-resolution coordinates so clicks/overlays stay aligned; cross-thread
result signals are delivered on the main thread with payloads intact. The
session-restore split into a worker-thread reader + main-thread applier passed a
2-lens adversarial multi-agent review (behavioural parity vs. the original +
thread-safety) with zero findings, and faithful stand-alone reproductions
confirmed the session writer and the parallel reader round-trip a real
bright-field + fluorescence session correctly.

---

## 2026-06-23 — Fit-accuracy readout, on-image reference circles, and per-corner re-clicking

**Motivation.** The landmark calibration (4 grid corners ↔ 4 stage coordinates)
silently produced a transform with no feedback on how good it was, and a single
mistyped corner or coordinate forced a full **Reset corners** and re-click of all
four. The user also wanted to *see*, on the brightfield, how far off targeting
might land and how big the Raman laser spot is relative to a cell.

**What was implemented.**
- **Fit-accuracy readout** under the stage-coordinate box: as soon as all 4
  corners and 8 coordinates are in, it shows the landmark fit's **RMS residual**
  (µm and px, and as a fraction of a cell diameter) plus the **worst single
  corner**, green when within `landmark_max_rms_residual_um`, red otherwise. The
  tooltip lists the per-corner residual — so a bad corner/coordinate is caught
  *before* running. This also publishes `µm/px` early to calibrate the Explore
  Cell-Area axis.
- **Error circle** (red, draggable, hidden behind a "Show error circle" button):
  radius = the worst-corner residual in pixels. Drag it over a cell to judge the
  positioning wobble against the cell size. Placed at the **current view centre**
  (not the image centre) so it's visible when zoomed in.
- **Laser-spot circle** (green, draggable, "Show laser spot" button): radius =
  half the diffraction-limited spot diameter **d = 1.22·λ/NA** (λ = 532 nm from
  config; NA editable, default 0.50 for the 20× Zeiss EC Epiplan-Neofluar). An
  objective selector is in place but currently lists only the characterised 20×;
  5×/60× can be added once their NA values are known. Live label shows
  "… nm spot Ø … µm (… px)". The objective + NA sit on one compact spanning row
  so the long objective label does not widen the form's shared label column and
  push the stage-coordinate fields off the right edge of the panel (a regression
  caught and fixed: panel min-width 508 px → 352 px, under the 420 px cap).
- **Per-corner re-clicking.** The 4 corners are now stored as **four fixed slots**
  (BL, TL, TR, BR) instead of a growing list. Each corner checkbox is clickable:
  **untick one corner** to clear just that slot and arm it; the next image-click
  re-places only that corner, leaving the other three untouched. An
  `active_corner` pointer routes the next click to the chosen slot.
- **Grid-outline fix.** The drawn 4-corner outline walked BL→TL→BR→TR (a
  self-intersecting "bow-tie" that rendered as a red X across the image — a
  stale leftover from a previous click order). It now walks BL→TL→TR→BR→BL, a
  proper non-crossing rectangle. Cosmetic only; the fit/ROI math always used the
  corners in the correct order.

**Key decisions.**
- *Airy-disk diameter (1.22·λ/NA)* chosen as the spot-size convention over FWHM
  (≈0.51·λ/NA) or the Gaussian 1/e² waist: it's the standard, conservative
  diffraction-limited spot and does not under-state the measurement footprint. NA
  is the dominant unknown and is left **editable** so it can be corrected/updated
  per objective; λ is fixed at the lab's 532 nm laser.
- *Fixed-slot corner model* decouples click-order from corner identity: removing
  slot 2 no longer renames slots 3–4. Both reference circles size in **pixels**
  via the live `µm/px` from the fit, so they track recalibration automatically.
- *Backward-compatible session format*: corners now save as a length-4 list with
  `null` for empty slots; older dense saves still restore correctly by index.

**Verification.** `py_compile` clean; the 29 `test_fl_channels` unit tests still
pass; and a standalone reproduction of the corner-slot algorithm exercised five
scenarios — sequential fill, re-click of the last corner, re-click of a middle
corner with the others provably unchanged, simultaneous double-unselect ordering,
and dense BL/TL/TR/BR ordering preserved for the fit.

---

## 2026-06-23 — Background/blank Raman targets (hand-pick + auto, exported & saved)

**Motivation.** Every Raman run needs cell-free **background/blank** points for
background subtraction, but the mosaic/gated export wrote none (only the
single-image path generated them).

**What was implemented.**
- Blanks are now part of the WITec export — **interleaved** with the gated cells
  in each per-group point list — and drawn on the brightfield as **orange squares**
  on both the Targeting Setup and Explore tabs.
- **Default is hand-pick:** a "Place blank points (click empty spots)" click mode
  in Targeting Setup (mutually exclusive with the artifact/region click modes).
  Click background → drop a point; clicking a **cell is rejected**; click a square
  to remove it; it stops at the **Blanks** count, with a live "blanks: X / N"
  counter.
- **"Auto-pick blanks"** button runs the algorithm; **"Clear blanks"** resets.
- The export converts the placed pixel positions to stage µm via the corner+stage
  calibration (the same similarity transform as the cells), so a blank pixel maps
  to the stage position a cell there would.
- Positions persist in the session (`blank_px.json`) and redraw on both tabs.
- Stopped re-overlaying the **old saved point list** (stale yellow/orange dots) on
  session load — confusing in the gate workflow, which draws its own markers.

**Key decisions.**
- *Hand-pick is the default* — placing background spots is safety-relevant
  (a contaminated "background" corrupts subtraction), so the user picks them; the
  algorithm is a convenience, not the default.
- *Even, grid-based auto-placement* (`targeting.pick_blank_pixels`, unit-tested):
  dice the ROI into ~N grid cells and take the most cell-free spot per cell, kept a
  margin off the image/ROI border. This replaced an earlier "farthest-from-any-cell"
  rule that clustered blanks at the corners/edges.
- *Single source of truth* `_state["blank_px"]`: the export uses exactly what was
  placed (hand or auto) — no recompute at export time.

**Verification.** Unit tests (even spread / off-edge / never-on-cell / clamp);
a numerical spread check on a synthetic dense field; and several 3-perspective
adversarial reviews (coordinate/stage parity, click-mode routing, persistence) —
all real findings fixed (e.g. a missing label mask that silently produced zero
blanks; the corner-reorder ROI perimeter).

---

## 2026-06-23 — One-click WITec export from the Explore gate

**Motivation.** Gating happens in the Explore tab, but the export button (Run
pipeline) was in Targeting Setup, and the "target" checkbox didn't obviously mean
"export this group" — the workflow was unclear.

**What was implemented.** An **"Export WITec targets…"** button + a live summary in
the Explore Fluorescence-gate box. Each group's **target** checkbox = "export that
group as its own WITec point list"; **exclude** = "drop those cells." The summary
updates as you drag/toggle: *"Will export: positive (75) — one WITec list per
group."* Clicking the button writes the file(s) and reports the result in-place
(e.g. *"Exported 75 → point_list_Live_Dead_positive.csv"*), or a clear message to
set the corners/stage calibration in Targeting Setup first.

**Design.** A focused `_export_gated_targets()` in Targeting Setup does the
calibration (corner + stage landmark fit) and per-group export, reusing the exact
same logic as Run pipeline (`resolve_gates`, `apply_similarity`, per-group filename
`<out>_<channel>_<group>.csv`). It is exposed via the shared state dict so the
Explore button can trigger it without switching tabs. Files land at the **Output
CSV** path (relative → the project's `output/` folder under the launch directory).

**Verification.** A 2-perspective adversarial review confirmed byte-for-byte parity
with the Run-pipeline export (coordinates, filenames, exclusion order, counts); one
finding (export-failure exceptions could escape the handler) fixed by catching them
into a clean status message. 28 unit tests pass.

---

## 2026-06-23 — FL-debris region exclusion (draw-polygon)

**Motivation.** Bright debris in the fluorescence image carries strong signal that
can bleed into nearby cells and inflate their per-cell intensity readouts. We need
to remove those contaminated cells from analysis.

**What was implemented.** A "Exclude region (draw polygon over FL debris)" mode in
the Targeting Setup viewer: with it on, click to drop polygon vertices around the
debris and double-click to close. Every cell whose outline is **inside or touching**
the polygon is excluded and rendered **grey** — kept visually distinct from the
existing purple manual artifact-clicks, but dropped from analysis through the same
`excluded` flag (so the WITec export and the Explore gate need no change). The
drawn polygons stay visible (you can add several over different debris) and a
"Clear region polygons" button re-includes their cells.

**Key decisions.**
- *Inside-or-touching* hit test (`fl_channels.cells_in_polygon`, unit-tested): a
  cell counts if any outline vertex is in the polygon, any polygon vertex is in the
  cell, or (no outline) the centroid is in the polygon — with a bounding-box
  prefilter. Generous-but-correct: a touched cell is always caught.
- One exclusion flag (`excluded`) as the single source of truth for "dropped from
  analysis"; a cosmetic `excl_reason` ("manual" / "region") only drives colour.
  This keeps all three drop sites unchanged.
- Polygons are captured in the same coordinate space as the existing corner/exclude
  clicks, so no new coordinate handling.

**Persistence.** The `excl_reason` per cell (new CSV column) and the exclusion
polygons (`region_polys.json`) are saved in the session and restored, so the grey
exclusions and the drawn regions survive a reload.

**Verification.** 28 unit tests pass (3 new for `cells_in_polygon`). A
3-perspective adversarial review (runtime, logic/coordinates, persistence) — only
finding was that pyqtgraph fires a single-click before a double-click, which would
add a stray vertex at the close point; fixed so double-click only closes.

---

## 2026-06-23 — FL display layer, per-image brightness/contrast, self-contained sessions, in-Explore gate overlay

**Summary:** Made the fluorescence image *viewable* (not just analysed) in the
Targeting Setup viewer, with independent brightness/contrast per image; made saved
sessions store both images so they are self-contained and auditable; and made the
Explore-tab FL gate color the cells on the brightfield even when no segmentation
mask is present.

### 1. Fluorescence display layer + per-image brightness/contrast
The FL image is now drawn as a colorized overlay on the brightfield (a colour+alpha
LUT: dark → transparent so the BF shows through, bright → the chosen colour;
**default blue**, since the typical stain here is Hoechst/DAPI). The "Display" panel
gained **Bright Field / Fluorescence** visibility toggles (both on = overlay), an
**FL opacity** slider, an **FL colour** picker, and a single Brightness/Contrast
pair with a **BF / Fluorescence selector** — each image keeps its own B/C values
(stored per image, never cross-applied). The FL load path was refactored so the
same loader serves the file dialog and session restore.

### 2. FL filename + readouts-computed indicator
The FL status shows the source filename; a green **"✓ readouts computed (N cells)"**
indicator (derived from the data, `any(cell["fl"])`) makes it explicit when the
per-cell intensities exist, and resets when the FL image or the segmentation
changes.

### 3. Self-contained, auditable sessions (schema v3)
Sessions now bundle the **original FL tiff** (filename + SHA-256 in the manifest;
the analysed channel is the reproducible max-projection of it) alongside the
brightfield, plus the display settings (layer visibility, FL colour/opacity, and
per-image B/C). A loaded session reproduces the full visual + analysis state. A
new/different brightfield clears a stale FL overlay (different field of view).

### 4. Targeting-UI layout
The landmark boxes (corner picking + stage coordinates) moved to the right panel,
shortening the left panel.

### 5. Explore gate colours the brightfield (cell mode)
The in-Explore FL threshold gate now colours the cells on the brightfield —
**positive cells red, negative green** — updating when the threshold line is
released, mirroring the Raman-mode group coloring. For a session that has cell
outlines but no segmentation mask, a label mask is reconstructed from the outlines
(`fl_channels.outlines_to_labels`, unit-tested) so the overlay works and a re-save
then includes the mask.

**Verification.** 25 unit tests pass (`src/test_fl_channels.py`, incl. the new
mask reconstruction). Two 3-perspective adversarial reviews; all real findings
fixed (autobuild-after-readouts, stale-FL guards, single-active-gate, layer
visibility vs BF toggle, stale FL on BF reload).

**Same-day fix.** The Explore FL gate now persists across rebuilds / tab switches /
session reloads: when the dot plot rebuilds (e.g. after excluding cells changes the
count), `_position_threshold` restores the line value + the group name/exclude/
target widgets from the saved gate config, instead of re-centering at the median.
The gate only changes when the user moves it.

---

## 2026-06-23 — Single-stain FL collapse, in-Explore intensity gating, FL persistence, UI fixes

**Summary:** Made the fluorescence (FL) workflow usable end-to-end for a single
stain, added interactive per-cell intensity gating on a dot plot inside the
Explore tab (works with brightfield + FL only, before any Raman is acquired),
persisted the FL data into saved sessions, and fixed two targeting-UI details.

### 1. Single-stain fluorescence collapsed to one intensity channel (max projection)

**Motivation.** A single-stain FL image (e.g. Hoechst) was being exported by the
microscope software as a 3-channel **RGB** TIFF. The app treated it as three
separate channels (Ch 0/1/2), of which only the blue plane carried real signal
(per-plane peaks ≈ `[8, 8, 255]`). This was confusing and not what the single
nuclear stain represents.

**Decision — collapse multi-plane single-stain TIFFs to one channel by per-pixel
MAX across the planes (max projection).** Rationale, which matters because the
result feeds a per-cell **mean intensity** used as machine-learning ground truth:

- **Max** selects the signal plane's value at every pixel with no scaling and no
  overflow, and is **color-agnostic** (blue Hoechst, green FITC, red — all
  collapse identically). It preserves the true single-channel magnitude 1:1.
- **Mean** across planes divides the real signal by the number of (mostly empty)
  planes — an arbitrary attenuation that depends on how the file was exported.
  Rejected.
- **Perceptual luminance** (`0.299R + 0.587G + 0.114B`) is built to model human
  brightness perception, not photon counts. It would weight a **blue** Hoechst
  stain at 0.114 — crushing it to ~11% of its true value — and weight the same
  biological signal differently if it were stained green. Color-dependent and
  quantitatively wrong for fluorescence intensity. Rejected.

**Data-fidelity recommendation (for methods/acquisition).** When the microscope
software allows it, export the **raw single-channel 16-bit grayscale** image
rather than an RGB composite. RGB is 8-bit and color-mapped, which quantizes and
distorts intensities before we ever see them. Max projection of an RGB export is
a correct fallback but inherits that 8-bit/LUT degradation.

**Implementation.** `fl_channels.collapse_single_stain(stack)` →
`stack.max(axis=0, keepdims=True)` preserving dtype and the `(1, H, W)` shape.
Wired into the FL load handler after the channel-axis is normalized and before
rotation/validation. On load the app logs the per-plane peaks, so a genuinely
**multi-stain** image (more than one plane with high signal) is easy to spot —
max would silently merge those, so they should be kept as separate channels.

**Verification.** 6 new unit tests (RGB 3-plane, grayscale-saved-as-RGB with
equal planes, already-single passthrough, dtype preservation, all-zero, 2-plane);
full FL suite 23/23 passing.

### 2. Per-cell FL intensity gating in the Explore tab (interactive dot plot)

**Motivation.** Decide *which cells to target* for Raman acquisition by gating on
fluorescence — using only brightfield + FL, before any Raman scan exists — and do
it visually, the way flow-cytometry gating works.

**Approach.** The Explore tab already had a per-cell scatter ("dot plot") with a
selectable-axis menu (the "Cell Area" and "Fluorescence Intensity" axes were
present but the fluorescence one was a stub) and group coloring. We finished and
extended that rather than building a new view:

- A scan-optional **"cell mode"**: when no Raman scan is loaded but cells are
  segmented, the dot plot is built from segmentation + FL (per-cell area and
  per-cell mean FL intensity), with no spectra.
- Implemented the **fluorescence axis** (per-cell mean intensity inside each
  cell's outline, by channel). Default axes: **X = Cell Area, Y = Fluorescence**.
- A **draggable horizontal threshold line**: cells with intensity **> line** are
  *positive*, **≤ line** are *negative* (binary). Dots and cell outlines recolor
  live as the line is dragged.
- A **Fluorescence-gate panel**: channel picker, and per-group (negative /
  positive) editable name + *exclude* + *target* checkboxes.

**Key decision — one source of truth for the gate.** The Explore threshold writes
**exactly** the same gate configuration the existing Run-pipeline export already
consumes (`thresholds = [t]`, two groups: `≤ t` then `> t`). So gating in Explore
flows straight through to per-group WITec point-list export. Boundary and missing
data semantics are identical to the existing logic: `value ≤ t` → negative,
`value > t` → positive, and cells with no/NaN readout are excluded.

**Performance.** The expensive cell-membrane outline redraw (a full-image
operation over the ~8488×8629 label mask) is deferred to the moment the drag is
released; only the lightweight dot recolor happens during the drag.

**Verification.** A 3-perspective adversarial code review (runtime/closure,
export-correctness, mode/state consistency). Export-correctness passed with no
issues. Three real problems were found and fixed: (a) returning to Explore after
computing readouts now rebuilds the plot (the build token now reflects FL
availability, not just cell count); (b) a stale-FL crash guard when switching back
to Raman mode; (c) only the actively-gated channel is persisted, so browsing
channels can't leave stray gates.

**Same-day fix.** Cell mode initially required the segmentation label *mask*, so a
session saved without it (`labels.npz` absent) made the dot plot unreachable
("segment cells first"). The plot needs only the per-cell data (id / area / FL);
the mask is optional and only shades cells on the BF image. Relaxed the
requirement to BF + cells, and noted in-app when shading is unavailable.

### 3. Fluorescence data persisted into saved sessions

Per-cell FL readouts are written into the session's `mosaic_cells.csv` (a JSON
`fl` column) and the gate configuration into `fl_gates.json` inside the session
bundle; both are restored on open. This preserves the per-cell intensity values
(the ML ground truth) and the gating across save/reload.

### 4. Targeting-UI fixes

- **FL panel moved** directly beneath the brightfield loader (it is an input,
  so it belongs next to the other image input).
- **Reference-corner click order** changed to **Bottom-Left → Top-Left →
  Top-Right → Bottom-Right**. The click order, the stage-coordinate entry fields,
  and the calibration test-defaults were all reordered together so each clicked
  corner still pairs with the correct stage coordinate (the landmark fit pairs by
  index).
- The Targeting Setup per-channel **histogram "Gate…" dialog** (binary threshold)
  remains as a secondary way to set the same gate config.

**Files touched:** `src/fl_channels.py`, `src/test_fl_channels.py`,
`src/napari_explorer.py`.
