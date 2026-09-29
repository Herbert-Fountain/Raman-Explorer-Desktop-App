"""debris_filter.py — tell debris from cells among the detections inside a well. Qt-free.

A Cellpose run inside a PDMS well returns cells, but also dust, PDMS crumbs, fibres, scratches and marks
on the well wall. Three measurements separate them:

* **area** — most junk is small;
* **darkness against a LOCAL QUADRATIC BACKGROUND SURFACE** — dust and crumbs are opaque, cells are not;
* **brightness against that same surface, and saturation** — specular junk reflects, and reads at the
  other extreme. See "THE BRIGHT ARM" below, which is why this module's rule is ``debris/2``.

Why the surface is load-bearing and not a detail. The earlier version of this measurement compared each
object with the MEDIAN of the empty pixels around it. On the ramp of the wall's shadow the background
changes two-fold or more across one cell, so a perfectly ordinary cell sitting there reads as "dark":
that median rule flagged 13 real cells out of 33. Fitting ``z = a + bx + cy + dx^2 + exy + fy^2`` to the
empty pixels of the window and dividing every object pixel by the surface value at ITS OWN position
removes the ramp; the same cell then reads at 0.90 of its own background instead of 0.55.

The rule as validated (2026-09-17, on one slide of 18 wells):

    debris if area < MIN_AREA_PX
            or (p05_d < DARK_P05 and d_wall >= DARK_WALL_MARGIN_PX
                and (area < LARGE_AREA_PX or dark_frac >= LARGE_DARK_FRAC))

TWO SEPARATE CHECKS SUPPORT IT, ON TWO DIFFERENT SEGMENTATION RUNS. They must not be merged into one
sentence: they are different populations of detections, of very different size.

1. **366 objects, blind and double-labelled with an adjudicator** (93% agreement between labellers), all
   of them detections of the DEFAULT run, where Cellpose estimated the diameter itself. This is the check
   reproduced by ``test_debris_filter.py`` from the committed feature table
   (``testdata/debris_labelled_366.csv``, whose ``source_run`` column records that run):

   * of 145 objects labelled debris / wall-or-PDMS / fibre-or-scratch, the rule removes **101**;
   * of 88 objects labelled cell or rounded cell, the **darkness arm removes 0**. The minimum-area arm
     removes 5, all of them between 214 and 499 px^2 — below the cutoff by design, not by mistake;
   * every object the darkness arm flags in that set (14 of them) is labelled debris.

2. **29 objects on the DIAMETER-90 run** — everything the rule flagged there, adjudicated the same way:
   26 debris or wall, 1 cell fragment, 2 unclear, **0 real cells** (design spec 1.1). A smaller check, and
   the only one made on that run. No test reproduces it: its feature table is not committed.

The app now starts a well slide's segmentation at diameter 90 px (``segment_mosaic``'s
``WELL_SLIDE_DIAMETER_PX``, chosen because it captures 59% of otherwise-missed cells against 9%), so the
366-object counts above describe the rule on a DIFFERENT population of detections from the one it will
usually be run on — that run finds fewer, larger objects: 9,104 in-well detections against 9,547, and
objects below MIN_AREA_PX fell from 177 to 16 (all four figures recounted from the two runs' own records).

WHY THE THRESHOLDS ARE IN PIXELS, AND WHERE THE PIXELS COME FROM. A verdict is judged, stored and
re-derived in PIXELS, so a later scale change cannot silently re-label anything: :func:`policy` records
the pixel cutoffs that judged each object and :func:`classify_settings` reads exactly those back. What
the pixels are is a separate question, answered ONCE per run by :func:`thresholds_for_scale`, which
converts the rule as it was stated — below 450 µm^2, and 2,000 µm^2 for the large-object clause — at the
scale of the image in hand. At ``VALIDATED_UM_PER_PX`` (0.933) that conversion returns the shipped
``MIN_AREA_PX`` / ``LARGE_AREA_PX`` exactly, so nothing about the validated slide moves; on a slide
sampled at another density — the 2026-09-20 culture array is roughly half — the physical rule is what
stays put instead of the pixel count. An image with NO scale is refused rather than judged at another
slide's pixel counts.

THE BRIGHT ARM (2026-09-28), what it is NOT, and WHICH HALF OF IT SHIPS.

    bright if remove_bright and (p05_d > BRIGHT_P05
                                 or (remove_saturated and sat_frac >= SAT_FRAC))

**``remove_saturated`` is FALSE by default.** The arm has two halves and they are not equal evidence:
:data:`BRIGHT_P05` is derived and exposure-robust, :data:`SAT_FRAC` is fitted on one non-blind labelling
of one 40x well and costs 4 of Herb's 17 adjudicated real cells at 1.10x of his own exposure.
:data:`REMOVE_SATURATED_DEFAULT` holds the measured sweep and what would put the clause back on. So the
DEFAULT rule below is the p05 half alone; the counts in "What it costs and catches" name both settings.

Herb's observation at the instrument was that in a shadow-cast contrast (DIC, and the phase-like 40x
exports these cells are imaged in) debris reads at BOTH extremes: specular or opaque, while a cell is
mid-grey with texture. Measured, on his own well B5 (1,340 detections at 40x) against the 10x slide the
darkness arm was validated on: the bright field's background sits at 0.35 of the sensor's full scale
instead of 0.48, the median object's 95th-percentile ratio is 1.59 instead of 1.15, and **54% of its
objects hold at least one CLIPPED pixel against 0.7% on the slide**. He is describing a real and
separate regime, not the one the darkness arm was tuned in.

**The feature is p05_d, read the other way, and it is the existing one.** A specular blob is bright ALL
THE WAY THROUGH — its DARKEST 5% is already above its own fitted background — exactly as a black crumb
is dark all the way through. Over the 105 labelled real cells of both images (88 blind + double-labelled
on the 10x slide, 17 adjudicated on the 40x well) the brightest-through reaches p05_d 1.0796;
:data:`BRIGHT_P05` is ``1 / DARK_P05`` = 1.4286, the darkness cutoff MIRRORED, which clears that by
0.349. Nothing new is stored for it: ``p05_d`` is already one of :data:`VERDICT_METRICS`.

**Saturation is a second, separate test, because a blob whose own background ring is bright fits a
surface that rides up with it** — three of the 40x debris objects sit at p05_d 0.88-1.03 while more than
half of each is clipped. :data:`SAT_FRAC` (0.32) is the midpoint of the second run of empty values going
up from the last labelled real cell (0.2498): the first is (0.2498, 0.2560) and the second (0.2560,
0.3869), and the second is chosen because three thousandths of clearance over a real cell is clearance
the next frame's noise decides. Every cutoff in (0.2560, 0.3869) gives identical verdicts on **all 416
labelled objects** — 366 blind and double-labelled on the 10x slide, 50 adjudicated once on the 40x well
— so it is the RUN that is measured rather than the number. (416 is the whole labelled population, and
the number to quote: an earlier draft of this header printed a figure 6.6x larger, three times, which
was not a count of anything labelled.) Over every MEASURED object in hand the run holds two more, both unlabelled and both
off the well circle; :data:`SAT_FRAC` states that exactly. "Any clipped pixel" is emphatically NOT the
rule: on the 10x slide it would be right (0 of 88 cells hold one) and on Herb's 40x well it would remove
720 of 1,340 objects, most of them real cells with a specular highlight inside them.

**And it is the half that does not ship on.** The 88 blind cells constrain :data:`SAT_FRAC` not at all —
their sat_frac is exactly 0.0000, every one of them, because a 10x exposure at 0.48 of full scale clips
nothing — so the only evidence below the cutoff is a single 40x cell at 0.2498 and the only evidence
above it a single 40x debris object at 0.3869, both from the one table that also chose the number, by one
adjudicator who knew the arm being built, with no second labeller and no held-out split. 13 of the 20
removals it is credited with on that table depend on it alone. :data:`REMOVE_SATURATED_DEFAULT` carries
the exposure sweep that settles it.

**What was measured and REFUSED.** A brightness-RATIO arm analogous to the darkness arm's ``p95_b`` /
``bright_frac`` pair does not separate, and is not shipped. On the 366 the real cells are the BRIGHTER
population (p95_b median 1.211 against junk's 1.084), and behind the wall margin no junk object reaches
the real cells' maximum at all; on the 40x well the adjudicated cells reach p95_b 2.866 against the
debris' 2.875. There is no cutoff. The literal multiplicative mirror of the darkness arm's second
clause would also have been wrong: ``p95_b > 1/0.70`` removes real cells on both images.

**No wall margin, and no large-object rider, both on purpose.** The margin exists because the wall's
SHADOW darkens honest cells on its ramp; there is no bright counterpart that the fitted surface does
not already remove, and every one of the five objects the arm flags on the 366 sits INSIDE that margin
(d_wall 5-64 px), so applying it would catch nothing. Dropping it is also what lets the arm work on a
well with no circle recorded — which is Herb's B5, where the darkness arm judged 0 of 1,340 objects.
The large-object rider is not carried over because it is stated in µm² and would put a SCALE dependence
back into an arm that has none: a ratio and a fraction of an object's own pixels carry no µm, so unlike
the area arm — whose 450 µm² floor was applied as 1,821 µm² on well A5 and called 231 real objects
debris — this arm gives the same verdict at 0.189, 0.755, 0.933 and 1.518 µm/px.

**What it costs and catches, at BOTH settings.** Neither setting costs a labelled real cell anywhere.

============================== ================== =====================
population                     DEFAULT (p05 only) with the sat clause on
============================== ================== =====================
366 blind: real cells removed  0 of 88            0 of 88
366 blind: fragments/uncertain 0 of 124 / 0 of 9  0 of 124 / 0 of 9
366 blind: objects flagged     4 (all wall/PDMS)  5 (all wall/PDMS)
50 adjudicated 40x: cells      0 of 17            0 of 17
50 adjudicated 40x: debris     6 of 33            20 of 33
Herb's whole B5 (1,340)        6                  20
well A5 (1,059)                0                  0
18-well slide (10,965)         (unchanged)        16
============================== ================== =====================

So switching the clause on is worth one more object on the 366 and fourteen more on Herb's own well. That
is the loss taken on purpose, and :data:`REMOVE_SATURATED_DEFAULT` says why. A5's 0 is the honest limit of
the arm's reach in the other direction: its 10x exposure sits at 0.79 of full scale and clips almost
nothing.

**WHAT THIS ARM HAS NO LABELLED EVIDENCE ABOUT: rounded cells at 40x.** ``testdata/README.md`` defines
``cell`` as "a spread or spindly fibroblast with textured cytoplasm and visible organelles" and ``debris``
as "a blown-out white patch with no internal structure" — so a rounded, refractile mitotic or apoptotic
fibroblast is DEBRIS *by that definition*, not by evidence, and "0 of 17 cells" cannot speak for one.
There is no ``rounded_cell`` label anywhere in the 40x table. The 366's 28 rounded_cell objects cannot
stand in: they are 10x, unclipped (sat_frac all 0.0000) and top out at p05_d 0.9827, which constrains
nothing in the regime this arm acts in. Measured, the concern is not hypothetical — of the 6 objects the
DEFAULT flags on Herb's 50, two (ids 1044 and 868, equivalent diameter 12.0 and 8.5 µm) sit inside the
adjudicated cells' own 7.3-25.5 µm range; with the saturation clause on it is 8 of 20. Shipping the
clause off cuts that exposure from 8-in-20 to 2-in-6, which is part of why it is off. What closes the gap
properly is adding ``rounded_cell`` to the 40x vocabulary and re-adjudicating BLIND, with the explicit
instruction that a round refractile cell IS a cell.

WHERE THE CLIP LEVEL COMES FROM, and why it is not the dtype. The app converts every bright field to
float32 before the rule sees it (``targeting_display._bf_gray_f32``), so a level read off the array's
dtype would silently never fire where it is needed most. :func:`saturation_level` answers it from the
image itself — see its docstring — and :func:`classify_cells` asks ONCE per run and records the answer.
An image that cannot name a clip level leaves ``sat_frac`` NaN, which is UNMEASURED and not zero: the
saturation test then abstains and the p05 test still votes.

The wall margin exists because darkness is not trustworthy in the wall's shadow — both wall marks and
cells on the shadow ramp live there. The large-object clause exists because a black crumb resting on a
big spread cell darkens only a sliver of that cell's mask (measured 4%), while every large black crumb
found was at least 65% dark.
"""
from __future__ import annotations

import math

import numpy as np

#: This build's rule. ``debris/2`` adds the bright arm to ``debris/1``'s area and darkness arms.
RULE_ID = "debris/2"
#: Every rule this build can RE-DERIVE a stored verdict under. ``debris/1`` is readable because this
#: build knows exactly what it was: this rule with ``remove_bright`` off. Refusing it instead would
#: turn every verdict already on disk into "cannot say" — which keeps the exclusion but loses the
#: reason, for verdicts this build can reproduce exactly. A rule this build does not know is still
#: refused: we cannot say what it did.
READABLE_RULES = ("debris/1", RULE_ID)

#: Below this an object is debris. 517 px^2 = 450 µm^2 at 0.933 µm/px (the validated scale).
MIN_AREA_PX = 517
#: At or above this, darkness alone is not enough — see ``LARGE_DARK_FRAC``. 2298 px^2 = 2000 µm^2.
LARGE_AREA_PX = 2298
#: The two area cutoffs as the rule was STATED, in µm^2 (design spec §5.2). The pixel counts above are
#: these two numbers at ``VALIDATED_UM_PER_PX`` and nothing else, which :func:`thresholds_for_scale`
#: pins; they are what one slide's pixels cost, and a slide sampled at another density has to convert.
MIN_AREA_UM2 = 450.0
LARGE_AREA_UM2 = 2000.0
#: The darkest 5% of an object's pixels, as a fraction of its own fitted background.
DARK_P05 = 0.70
#: Darkness is only trusted this far inside the wall: spec §5.2's 200 px (186.6 µm at 0.933 µm/px).
DARK_WALL_MARGIN_PX = 200.0
#: A large object must ALSO be this dark over this fraction of its mask.
LARGE_DARK_FRAC = 0.20
#: A pixel counts as dark below this fraction of its fitted background.
DARK_PIXEL_RATIO = 0.60
#: Above this, an object's DARKEST 5% is already brighter than its own fitted background and it is
#: specular junk. ``1 / DARK_P05`` and nothing else: as far above the background as the darkness arm
#: asks for below it. The brightest-through of the 105 labelled real cells reaches 1.0796, so this
#: clears the measured cell population by 0.349. Scale-free — it is a ratio.
BRIGHT_P05 = 1.0 / DARK_P05
#: At or above this fraction of an object CLIPPED at the sensor's full scale, the object is not an
#: image of anything — IF :data:`REMOVE_SATURATED_DEFAULT` says this clause votes at all, which by
#: default it does not. See that constant: the cutoff is 28% above the brightest cell ever labelled on
#: a 40x frame, on a quantity that rises with exposure, and 1.10x of Herb's own exposure puts four of
#: his cells over it. Scale-free — a fraction of the object's own pixels — but NOT exposure-free, which
#: is the property that matters here. See the module header for why "any clipped pixel" is not the rule.
#:
#: WHICH RUN THIS IS THE MIDPOINT OF, because the sentence that used to sit here was not the one that
#: produced the number. Going up from the last labelled real cell (0.2498), the occupied values over the
#: 416 labelled objects are 0.2560, 0.3869, 0.3889, … So there are two empty runs to choose from:
#:
#: * the FIRST, (0.2498, 0.2560), midpoint **0.2529** — nearer the cell population by 0.003;
#: * the SECOND, (0.2560, 0.3869), midpoint **0.3214 ≈ 0.32** — the one shipped.
#:
#: The second is chosen deliberately: it is 0.07 from the brightest labelled cell instead of 0.003, at
#: the price of leaving B5 debris object 1253 (0.2560) uncaught. A cutoff three thousandths above a real
#: cell is a cutoff that the next frame's noise decides. Every value in (0.2560, 0.3869) gives all 416
#: identical verdicts, so it is the RUN that is measured and not the number.
#:
#: Stated exactly, because the run is NOT empty over every object in hand: widening the count to all
#: 13,729 measured (not labelled) objects of the three bundles puts two UNLABELLED ones inside it, both
#: on the 18-well slide (well 14 cells 259 and 267), and both sitting OUTSIDE their well circle at
#: d_wall -15 and -61 px — where their labelled neighbours are all wall_or_pdms. One of the two, cell
#: 259, is caught by the p05 test whatever this value is. So exactly ONE object in hand has its verdict
#: decided by where in the run this number sits, it is unlabelled, and it is off the well.
SAT_FRAC = 0.32
#: Whether the saturation clause VOTES. **False, and that is the finding, not a default.**
#:
#: The bright arm has two halves and they are not equal evidence. :data:`BRIGHT_P05` is DERIVED —
#: ``1 / DARK_P05``, never fitted to a brightness observation — so its margin over the labelled cells is
#: an honest out-of-sample check. :data:`SAT_FRAC` is FITTED, on the 50 non-blind objects of one 40x
#: well, by one adjudicator who knew the arm being built, with no second labeller and no held-out split;
#: the 366 blind double-labelled objects constrain it not at all, because a 10x exposure at 0.48 of full
#: scale clips nothing and all 88 of their real cells sit at sat_frac exactly 0.0000.
#:
#: And it is close. Emulating a longer exposure on Herb's own B5 capture as ``min(raw * g, 65535)`` —
#: the linear model, his frame having no pedestal (percentiles 0.01/0.1/1 of the raw uint16 are all 0.0)
#: — and recomputing the features of his 17 adjudicated cells:
#:
#: ===== =============== ==================== ================ ==============
#: gain  clipped, frame  cells at sat ≥ 0.32  max cell sat     p05 half costs
#: ===== =============== ==================== ================ ==============
#: 0.50  0.0000          0                    0.2498           0 of 17
#: 1.00  0.2920          0                    0.2498           0 of 17
#: 1.10  0.3330          **4 REAL CELLS**     0.5864           0 of 17
#: 1.25  0.3731          8                    0.9150           0 of 17
#: 1.60  0.4792          13                   1.0000           0 of 17
#: 3.00  0.8922          0 (abstains)         nan              0 of 17
#: ===== =============== ==================== ================ ==============
#:
#: A 10% longer exposure destroys four of his cells; the p05 half destroys none over a SIXFOLD range and
#: never comes within 0.34 of its cutoff. Worse, the failure is non-monotonic: past ~1.85x the frame's
#: clipped fraction exceeds :data:`MAX_SATURATED_FRAC`, no level can be read, and the clause silently
#: abstains rather than over-removing — so an operator sweeping exposure passes THROUGH the destructive
#: band without the surface changing.
#:
#: So the clause ships OFF and stays available. Turning it on is worth 14 of the 20 removals measured on
#: Herb's 50 adjudicated objects and 1 of 5 on the 366; what it costs is unknown outside one exposure of
#: one well. It goes back on by default when a 40x well has been labelled BLIND by someone who does not
#: know this arm, including objects below the 5%-clipped selection so the cell population's upper tail is
#: sampled and not only its clipped tail.
REMOVE_SATURATED_DEFAULT = False
#: The clipped fraction of the ONE frame the saturation clause's cost was ever measured on (Herb's B5,
#: 9342x10260 at 40x). Recorded in :func:`policy` beside each run's own clipped fraction, because that is
#: the comparison the cost claim rests on: a frame clipped far more than this is outside the range any
#: labelled evidence covers, whatever :data:`MAX_SATURATED_FRAC` allows.
VALIDATED_CLIPPED_FRAC = 0.2920
#: A FLOATING image whose maximum is shared by fewer pixels than this did not CLIP; it merely has a
#: brightest pixel — so :func:`saturation_level` refuses to call that maximum a clip level. Measured on
#: the 20 crops the rule is ACTUALLY HANDED (the 18-well slide's 18 well crops, A5's 3132² crop, and
#: Herb's whole B5 capture), whose plateaus run from 3,395 pixels (slide well 02) to 27,987,185 (B5),
#: while an unclipped field holds exactly one: every value in (1, 3_395] answers identically on all 20.
#: 64 is 8x8, the smallest patch worth calling a plateau, and sits well inside that run.
#:
#: A DELIBERATE PIXEL-COUNT DEPENDENCE, inside an arm the header otherwise calls scale-free, and it is
#: kept rather than expressed as a fraction of the frame. The consequence, measured: a 4000x4000 frame
#: with 400 pixels on its maximum reads a clip level, and the same scene DOWNSAMPLED to 900x900 with 20
#: pixels on its maximum reads none — and the Keyence saver downsamples 4.5x on the way to disk. It is
#: kept because a plateau is a physical thing (a patch of the sensor that ran out of range) whose
#: meaningful size is in pixels, not in fractions of however much field was cropped, and because the
#: failure direction is safe: a downsampled frame ABSTAINS from the saturation test rather than
#: over-removing. What it is not is invisible — a run's own answer is recorded in :func:`policy` as
#: ``saturation_level``, ``saturation_clipped_frac`` and ``saturation_frame_px``, so a reader of a stored
#: verdict can see which frame it was read from and whether it was read at all.
MIN_SATURATED_PX = 64
#: ...and a "clip level" that covers more than this much of the image is the FIELD, not a highlight.
#: The failure it prevents is a FALSE removal — read a flat frame's own background as the sensor's
#: ceiling and every ordinary object on it comes back 100% clipped — which is the one outcome this arm
#: may not produce. Measured over the same 20 crops: plateaus are 0.01%-0.71% of the frame on the 18
#: slide wells, 3.46% on A5 and 29.20% on Herb's B5, whose frame outside the well is largely blown out.
#: The cap has to clear 29.20%, and 0.50 does with the nearest real image 20 points below it.
#:
#: BUT IT IS A BACKSTOP, NOT THE GUARD THAT FIRES, and saying otherwise was wrong: if more than half
#: the pixels sit on the maximum then the MEDIAN is that maximum, so the ``top > median`` test in
#: :func:`saturation_level` has already refused the level before this cap is consulted. Measured on the
#: flat frame that motivated it, the median test is what answers. The cap can only ever decide a case
#: where the SUB-SAMPLED median disagrees with the true one — the stride landing off a plateau that
#: really does cover most of the frame — which is exactly why it is kept: it makes the refusal a
#: property of the whole frame rather than of the sample. `test_the_AREA_CAP_alone_refuses_a_plateau_
#: THE_SUB_SAMPLE_UNDER_COUNTS` constructs that case and is the only test it is load-bearing for.
MAX_SATURATED_FRAC = 0.50
#: About how many pixels :func:`saturation_level` sub-samples for its median. It asks one yes/no
#: question — is this level above the field? — so a sample answers it, and a full sort of the slide's
#: 1.25 Gpx would not.
_MEDIAN_SAMPLE_PX = 1_000_000
#: The scale the thresholds above were validated at (µm per pixel).
VALIDATED_UM_PER_PX = 0.933

#: The share of a run's judged objects the rule may call debris before :func:`removal_refusal` refuses
#: the whole verdict set rather than apply it. NOT a tuning knob on the rule — the cutoffs above are
#: unchanged — but the answer to "what does this rule do when its cutoffs are wrong for the image?",
#: which before 2026-09-28 was "delete most of the run and say it excluded them".
#:
#: WHY A GUARD AND NOT A BETTER FLOOR. :data:`MIN_AREA_UM2` is stated in µm² so a scale change cannot
#: silently re-label anything, and at :data:`VALIDATED_UM_PER_PX` it returns :data:`MIN_AREA_PX`
#: exactly — so the 10x slide it was validated on cannot show the problem. What the µm² statement
#: quietly assumes is that the size distribution of what the SEGMENTER returns is scale-invariant too,
#: and it is not: the validated 10x run's median detection is 2,717 µm² (58.8 µm equivalent diameter)
#: against well B5's 248 µm² (17.8 µm) at 40x — an 11x physical-area gap for the same cell type and the
#: same segmenter. Why is NOT measured. Until it is, a re-tuned floor would be fitted to a symptom, and
#: a run-relative floor proposed on 2026-09-28 was refuted twice under review. So the rule keeps its
#: cutoffs and gains the ability to say so.
#:
#: MEASURED, on four real run/scale combinations (removed / judged):
#:
#:     18-well slide 10x, in-well, floor 517 px²      177 / 9547   0.0185   good
#:     A5 10x at its measured 1.5182 µm/px, floor 196   7 / 1059   0.0066   good
#:     A5 10x at the objective's 0.754884, floor 790  230 / 1059   0.2172   the 2026-09-23 defect
#:     B5 40x at 0.188721, floor 12,635              1199 / 1340   0.8948   the 2026-09-28 defect
#:
#: Any value in (0.0185, 0.2172) separates the two defects from the two good runs; 0.10 is near the
#: geometric middle, 5.4x above the worst good run and 2.2x below the A5 defect. **That is a margin
#: over four runs, not over the space of images** — an image whose objects really are mostly junk is
#: refused here and the operator has to look, which is the intended trade: the cost of refusing a
#: genuinely dirty run is one sentence, and the cost of not refusing is 1,199 real cells.
MAX_REMOVED_FRACTION = 0.10

#: Below this many judged objects :func:`removal_refusal` does not apply the fraction at all.
#:
#: **A JUDGEMENT CALL, NOT A MEASUREMENT**, and it is recorded as one: every run behind
#: :data:`MAX_REMOVED_FRACTION` has between 1,059 and 9,547 objects, so the evidence says nothing about
#: small ones. Two things argue for a floor. A proportion over a handful of objects is counting noise —
#: one debris crumb in a sparse eight-cell well is 12.5% and means nothing. And the harm the guard
#: exists to prevent SCALES WITH THE RUN: nobody can eyeball which 1,199 of 1,340 objects went, while a
#: run small enough to read off the screen defends itself. So the guard is aimed where the operator
#: cannot check by hand, and 50 is where that was judged to begin. Anything in the low tens would serve;
#: this is not a threshold to fit.
MIN_JUDGED_FOR_FRACTION = 50

#: Background ring around an object's bounding box, in pixels.
BACKGROUND_PAD_PX = 40
#: Cap on the background pixels the surface is fitted to (the fit is over-determined long before this).
MAX_BACKGROUND_SAMPLES = 4000
#: Fewer empty pixels than this and no surface is fitted — the object is left unmeasured, not guessed at.
MIN_BACKGROUND_SAMPLES = 60
#: Fixed seed for the sub-sample, so the same crop always yields the same features.
BACKGROUND_SAMPLE_SEED = 0
#: A fitted surface at or below this fraction of the background median anywhere under the object is not
#: believed, and the object is left UNMEASURED. Clamping it here instead is a guess, and it guesses dark:
#: a one-sided ring (a touching neighbour excluded) can extrapolate the surface through zero.
BACKGROUND_FLOOR_FRAC = 0.05

# ---- what ONE detection may cost -------------------------------------------------------------------
# MAX_BACKGROUND_SAMPLES caps the FIT, not the measurement's memory. ``object_features`` allocates two
# int64 index arrays over its window's background (``np.nonzero(~taken)``) and a six-column float64
# design matrix over every pixel of the object, so its peak transient is, measured with tracemalloc on
# the app's float32 bright field, about **17.0 B per window pixel** (a thin ring: 16.3 MB at 1.0 Mpx,
# 64.9 MB at 4.0, 145.9 MB at 9.0) **plus 128 B per object pixel** (a solid object: 95.4 MB at 0.78 Mpx,
# 382.3 MB at 3.13, 860.9 MB at 7.05). A Cellpose detection that follows a scratch or a wall mark across
# a well has a 6600 x 6600 box on this slide — 0.7-4 GB for one object, on top of a bright field that is
# already ~5 GB there. The two ceilings below bound that at roughly 65 MB + 61 MB for one detection.
# Nothing the rule was validated on comes near them: the largest of the 366 labelled objects is
# 10,999 px, and at the validated 0.933 µm/px a 2000 x 2000 window is 1866 µm across.
#: A detection whose CLIPPED box plus its background ring covers more pixels than this is not measured.
MAX_WINDOW_PX = 4_000_000
#: A detection with more pixels of its own than this is not measured.
MAX_OBJECT_PX = 500_000

LABELS = ("kept", "small", "dark", "bright")


def _MEASURED_SOURCES():
    """``image_scale.MEASURED_SCALE_SOURCES``, imported lazily so this module stays import-light."""
    from raman.imaging.image_scale import MEASURED_SCALE_SOURCES
    return MEASURED_SCALE_SOURCES


def thresholds_for_scale(um_per_px) -> dict:
    """The rule's two AREA cutoffs in pixels for an image of this scale, or a refusal naming the fix.

    ``{"min_area_px", "large_area_px"}`` — :data:`MIN_AREA_UM2` and :data:`LARGE_AREA_UM2` divided by
    ``um_per_px²``. The wall margin is NOT converted: 200 px is how far into the well the darkness
    measurement stops being trustworthy, and :data:`DARK_WALL_MARGIN_PX` says it is measured in pixels.

    At :data:`VALIDATED_UM_PER_PX` this returns :data:`MIN_AREA_PX` and :data:`LARGE_AREA_PX` exactly,
    so the slide the 366 labelled objects came from is judged by the very integers it was judged by
    before — this is the same rule in the units it was validated in, not a new one. On a slide sampled at
    another density it is the µm² that is held fixed: the 2026-09-20 culture array samples at roughly
    half the density of the 18-well slide, where 517 px² would be nearly four times the validated
    physical cutoff.

    Rounded UP to a whole number, because the stored record holds these exactly (:func:`_whole_px`
    refuses a fraction) and an area is a pixel count: ``area < 537.92`` and ``area < 538`` remove the
    same detections.

    **No scale is a refusal, not a default.** A cutoff stated in µm² cannot be applied to an image whose
    pixels have no size, and falling back to the pixel counts validated on ANOTHER slide is a cutoff
    nobody chose — on the culture array that would be a ~4x error in the physical area removed. The
    message names the two controls that give a well slide a scale, because on these files the objective
    formula is the one that is measurably wrong."""
    try:
        upp = float(um_per_px)
    except (TypeError, ValueError):
        upp = float("nan")
    if not (math.isfinite(upp) and upp > 0):
        raise ValueError(
            f"the debris rule removes objects below {MIN_AREA_UM2:g} µm² and this image has no pixel "
            f"size, so that cutoff cannot be turned into pixels. On a slide of round PDMS wells, enter "
            f"the well diameter in millimetres under Slide Wells (it is moulded — 6 mm on these "
            f"slides) after finding the wells, and the wells themselves give the scale; otherwise fit "
            f"the calibration landmarks or load an image that carries its own scale.")
    return {"min_area_px": int(math.ceil(MIN_AREA_UM2 / (upp * upp))),
            "large_area_px": int(math.ceil(LARGE_AREA_UM2 / (upp * upp)))}


def scale_provenance(um_per_px, um_per_px_source):
    """What the rule may SAY about the scale it is about to convert its µm² cutoffs at.

    ``{"um_per_px", "source", "recorded", "measured", "refusal", "warning"}``. ``refusal`` is a sentence
    to show the operator INSTEAD of running, ``warning`` one to show while running; either is ``None``
    when there is nothing to say. The caller runs iff ``refusal`` is None.

    THE DECISION, and why it is not the strict one. The rule's cutoffs are stated in µm²
    (:data:`MIN_AREA_UM2`), so what they cost in pixels is whatever scale is in force — and on Herb's
    well A5 that was the objective's 0.754884 µm/px while the operator's own 20-landmark fit said 1.5182,
    so the stated 450 µm² floor was applied as 1821 µm² and 231 real objects were called debris
    (measured 2026-09-23, and none of them was ever measured by Raman). Three answers were possible:

    * **Refuse unless the scale was MEASURED** (``image_scale.MEASURED_SCALE_SOURCES``) — rejected. The
      objective pick is trusted-but-unmeasured and it is what every PDMS slide carries before its
      landmarks are placed; refusing there would have blocked the operator's actual workflow on every
      slide, which is a worse failure than a number that can name its origin.
    * **Refuse when the scale cannot name where it came from** — ADOPTED. A value with no recorded origin
      is indistinguishable from the pixel-size widget's shipped placeholder
      (``image_scale.PIXEL_SIZE_DEFAULT_UM``), and a cutoff converted at a placeholder is a cutoff nobody
      chose. ``measurement_scale`` deliberately returns such a value with a ``None`` source rather than
      guessing at one, so this is the case the refusal is FOR.
    * **Warn, and record it** — for a recorded-but-unmeasured origin. The verdicts stand, the operator is
      told in the log which scale converted the cutoff, and :func:`policy` stores ``um_per_px_measured``
      beside the number so a reader of a stored verdict can tell the two apart without re-deriving.

    Nothing here re-labels anything: a verdict is judged, stored and re-derived in PIXELS (see this
    module's header), so this is about what the operator is told and what the record says.
    """
    from raman.imaging.image_scale import (MEASURED_SCALE_SOURCES, SCALE_SOURCE_WORDS,
                                           _positive, source_words)
    upp = _positive(um_per_px)
    source = um_per_px_source or None
    recorded = source in SCALE_SOURCE_WORDS
    out = {"um_per_px": upp, "source": source, "recorded": recorded,
           "measured": bool(source in MEASURED_SCALE_SOURCES), "refusal": None, "warning": None}
    if upp is None:
        try:
            thresholds_for_scale(upp)
        except ValueError as exc:
            out["refusal"] = str(exc)
        return out
    if not recorded:
        out["refusal"] = (
            f"the debris rule removes objects below {MIN_AREA_UM2:g} µm², and the {upp:g} µm/px it "
            f"would convert that with cannot say where it came from — which is indistinguishable from "
            f"the pixel-size placeholder this app ships. A cutoff converted at a placeholder is a "
            f"cutoff nobody chose. Pick the imaging objective, enter the well diameter in millimetres, "
            f"fit the calibration landmarks, or load an image that carries its own scale, then run it "
            f"again.")
        return out
    if not out["measured"]:
        out["warning"] = (
            f"The debris rule's {MIN_AREA_UM2:g} µm² and {LARGE_AREA_UM2:g} µm² cutoffs are being "
            f"converted at {upp:.4f} µm/px, from {source_words(source)} — a trusted number, but not one "
            f"measured on this image. On these exports the objective formula has been the least "
            f"trustworthy link in the chain (0.755 µm/px on the 18-well slide, whose wells measure "
            f"~0.93). The verdicts are judged and stored in PIXELS at that scale and the record says so, "
            f"so they can be re-derived if a measured scale turns up.")
    return out


def removal_refusal(n_removed, n_judged, *, max_fraction=MAX_REMOVED_FRACTION):
    """A sentence to REFUSE this verdict set with, or ``None`` to apply it.

    The last check before anything is excluded: a rule whose cutoffs are wrong for the image at hand
    does not fail, it succeeds at removing nearly everything, and the difference is only visible in the
    proportion. See :data:`MAX_REMOVED_FRACTION` for the four runs the threshold is set from and for
    why this is a guard rather than a re-tuned floor.

    A FRACTION AND NOT A COUNT, because the failure is proportional: the same wrong floor removes 177
    objects on a 9,547-object slide and 1,199 on a 1,340-object well, so a count that caught the second
    would refuse the first, which is a good run.

    The boundary is inclusive on the safe side — exactly ``max_fraction`` is applied, not refused. 0.10
    is a round number chosen from a wide measured gap, not a cliff anything was fitted to, so the tie
    goes to doing the work the operator asked for. An empty run is never refused: no objects to judge
    is not a defect of the rule, and dividing by zero here would strand the progress bar.

    A run below :data:`MIN_JUDGED_FOR_FRACTION` objects is never refused either — see that constant for
    why, and note that it is a judgement and not one of the four measurements.
    """
    n_removed, n_judged = int(n_removed), int(n_judged)
    if n_judged < MIN_JUDGED_FOR_FRACTION or n_removed <= 0:
        return None
    frac = n_removed / n_judged
    if frac <= float(max_fraction):
        return None
    return (f"it would exclude {n_removed:,} of {n_judged:,} object(s) — {frac:.0%} of this run — and a "
            f"rule that removes more than {float(max_fraction):.0%} is far more likely to be wrong about "
            f"this image than to be right about its cells. Nothing was excluded. The cutoffs are stated "
            f"in µm² ({MIN_AREA_UM2:g} µm² and {LARGE_AREA_UM2:g} µm²) and converted at the pixel size "
            f"in force, so the usual cause is a pixel size that does not match this image: check the "
            f"objective, the well diameter, or the calibration landmarks, then run it again.")


def wall_distance_px(x, y, *, cx, cy, r):
    """Distance from a point INWARD from the well wall: ``r - hypot(x - cx, y - cy)``.

    Negative outside the circle, so a detection outside the well is never treated as far from the wall.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    return float(r) - np.hypot(x - float(cx), y - float(cy))


def saturation_level(image):
    """The grey level at which this image CLIPPED, or ``None`` if it cannot be said. Asked ONCE a run.

    An integer array answers from its dtype: a ``uint16`` camera clips at 65535 and nothing about the
    array can change that — so unlike a float array it needs no plateau to prove a ceiling exists, and a
    frame that never reached 65535 correctly gets the level anyway (every ``sat_frac`` is then 0.0, which
    is a measurement: nothing clipped). But it DOES get the two guards below, which it used to skip: a
    display-stretched or autocontrast 8-bit export whose BACKGROUND sits on the dtype ceiling was handed
    that ceiling unconditionally, so every ordinary object on it read as fully clipped and was removed —
    a false debris removal, which is the one outcome this arm may not produce, and the identical float
    frame had always been refused. The dtype is not a way around the guard.

    A FLOATING array has no such ceiling, and it is the case that matters, because the app converts
    every bright field to float32 before the rule ever sees it (``targeting_display._bf_gray_f32``)
    — a level read off the dtype would be meaningless there and the saturation test would silently
    never fire on exactly the 40x images it was built for. So the level is read off the image itself:
    its maximum, IF at least :data:`MIN_SATURATED_PX` pixels sit exactly on it. A sensor that clipped
    writes a PLATEAU at one value; an image that merely has a brightest pixel does not, and gets
    ``None`` rather than a clip level invented from its brightest speck.

    The float32 cast is exact for what this test reads: 65535 and 255 are whole numbers well inside
    float32's exactly-representable range, and the channel MEAN the app takes of a colour bright field
    returns 65535.0 for a pixel clipped in every channel, which is the pixel this arm is about. A pixel
    clipped in one channel only is not on the plateau and is not counted — correctly: it is not a
    clipped measurement of the object.

    THE PLATEAU IS NOT ENOUGH ON ITS OWN, and the failure it does not catch is the dangerous one. A
    flat or near-flat frame's background IS a plateau at its own maximum, and calling that the clip
    level makes every ordinary object on it read as fully clipped — a false debris removal, which is
    the one outcome this arm may not produce. So the level must also be ABOVE the image's median (a
    ceiling the background already sits on is the background) and must cover no more than
    :data:`MAX_SATURATED_FRAC` of the frame. Both are measured against the 20 crops the rule is
    actually handed: their plateaus are 0.01-29.20% of the frame at 1.27-2.08x the median.

    ``None`` propagates as an UNMEASURED ``sat_frac`` (NaN), never as zero. Zero would assert that the
    object holds no clipped pixel, which is a measurement nobody made.
    """
    arr = np.asarray(image)
    if arr.size == 0:
        return None
    is_int = bool(np.issubdtype(arr.dtype, np.integer))
    if not (is_int or np.issubdtype(arr.dtype, np.floating)):
        return None
    top = float(np.iinfo(arr.dtype).max) if is_int else float(np.nanmax(arr))
    if not (math.isfinite(top) and top > 0):
        return None
    plateau = int(np.count_nonzero(arr == top))
    if plateau > MAX_SATURATED_FRAC * arr.size:
        return None                     # a "ceiling" over half the frame is the FIELD, not a highlight
    if not is_int and plateau < MIN_SATURATED_PX:
        return None       # a float array's plateau is the only evidence a ceiling exists; see above
    if plateau == 0:
        return top        # an integer capture that never reached its own ceiling: nothing clipped, 0.0
    # The median off a strided sub-sample: a full sort of a 1.25 G-pixel slide costs seconds, and this
    # test only asks whether the level is above the field, which every n-th pixel answers as well. The
    # stride is derived from the size, so the cost is bounded and the answer is deterministic.
    flat = arr.reshape(-1)
    return top if top > float(np.median(flat[::max(1, flat.size // _MEDIAN_SAMPLE_PX)])) else None


def _design(yy, xx, sy, sx):
    """Quadratic design matrix ``[1, u, v, u^2, uv, v^2]`` in window coordinates scaled to about +-1."""
    u, v = (xx - sx) / sx, (yy - sy) / sy
    return np.column_stack([np.ones_like(u), u, v, u * u, u * v, v * v])


def object_features(image, object_mask, *, occupied=None, pad_px=BACKGROUND_PAD_PX,
                    saturation_level=None):
    """Darkness features for one detection, measured against its own fitted background.

    Parameters
    ----------
    image : (H, W) — a WINDOW of the well crop around this one detection, at least its bounding box
        +- ``pad_px``, in the RAW grey levels the camera wrote. Never a display-stretched copy: every ratio
        below is a ratio of real intensities. And never the whole well crop: finding this detection's
        pixels is a pass over every pixel of ``object_mask``, which on a 6600 x 6600 well crop is ~60 ms
        per detection — minutes per slide at ~9,100 detections — for features bit-identical to a window's.
        Take every box from one ``scipy.ndimage.find_objects`` over the label image, and slice ``image``,
        ``object_mask`` and ``occupied`` with it.
    object_mask : (H, W) bool — this detection's pixels.
    occupied : (H, W) bool, optional — every OTHER detection's pixels in the same window. They are
        excluded from the background, because a bright neighbour inside the pad ring tilts the fitted
        surface up and makes an ordinary object read as dark (measured: p05 0.75 instead of 1.00, and with
        a brighter neighbour the object is classified "dark" outright).
    pad_px : the background ring around the object's bounding box.
    saturation_level : the RAW grey level at which this IMAGE clipped, from :func:`saturation_level`,
        or None when it cannot be said. It is a property of the whole image, not of this window, so the
        caller asks once and passes the answer down; a window's own maximum is not a clip level.

    Returns
    -------
    dict with ``area_px``, ``mean_d``, ``p05_d``, ``dark_frac_d``, ``sat_frac``, ``grad`` (background
    range across the
    window over its median — how steep the ramp was) and ``n_background``; or **None** when the object is
    empty, has too few empty pixels around it to fit a surface, or the fitted surface falls to
    ``BACKGROUND_FLOOR_FRAC`` of the background median or below anywhere under the object. None means the
    DARKNESS is unmeasured, not the object: its area is its mask's pixel count, fit or no fit. So pass
    :func:`classify` the real area with NaN for ``p05_d``, ``dark_frac`` and ``sat_frac`` only — the
    darkness and bright arms then never remove it and the size arm still does. A NaN area keeps a crumb
    the validated rule removes.

    ``sat_frac`` is the fraction of the object's pixels AT OR ABOVE ``saturation_level``, measured on
    the RAW grey levels and never on the ratio: clipping is a fact about the sensor, not about the
    fitted background. With no level it is NaN — unmeasured, not zero — and the saturation test
    abstains.
    """
    image = np.asarray(image)
    obj = np.asarray(object_mask, dtype=bool)
    if obj.shape != image.shape:
        raise ValueError(f"object_mask shape {obj.shape} does not match image shape {image.shape}")
    if occupied is not None:
        occupied = np.asarray(occupied)
        if occupied.shape != image.shape:
            raise ValueError(f"occupied shape {occupied.shape} does not match image shape {image.shape}")
    rr, cc = np.nonzero(obj)
    if rr.size == 0:
        return None
    h, w = image.shape
    r0, r1 = max(0, int(rr.min()) - pad_px), min(h, int(rr.max()) + pad_px + 1)
    c0, c1 = max(0, int(cc.min()) - pad_px), min(w, int(cc.max()) + pad_px + 1)
    # Everything from here on touches the window only — converting or OR-ing the whole array would cost
    # O(H x W) per detection. Object indices become window-relative.
    img = np.asarray(image[r0:r1, c0:c1], dtype=np.float32)
    taken = obj[r0:r1, c0:c1]
    if occupied is not None:
        taken = np.asarray(occupied[r0:r1, c0:c1], dtype=bool) | taken
    rr, cc = rr - r0, cc - c0
    by, bx = np.nonzero(~taken)
    if by.size < MIN_BACKGROUND_SAMPLES:
        return None
    if by.size > MAX_BACKGROUND_SAMPLES:
        sel = np.random.default_rng(BACKGROUND_SAMPLE_SEED).choice(
            by.size, MAX_BACKGROUND_SAMPLES, replace=False)
        by, bx = by[sel], bx[sel]
    sy, sx = (r1 - r0) / 2.0, (c1 - c0) / 2.0
    background = img[by, bx].astype(np.float64)
    design = _design(by.astype(float), bx.astype(float), sy, sx)
    coef, *_ = np.linalg.lstsq(design, background, rcond=None)
    median = max(float(np.median(background)), 1.0)
    surface = _design(rr.astype(float), cc.astype(float), sy, sx) @ coef
    if np.any(surface <= BACKGROUND_FLOOR_FRAC * median):
        return None
    raw = img[rr, cc].astype(np.float64)
    ratio = raw / surface
    fitted = design @ coef
    return {"area_px": int(rr.size), "mean_d": float(ratio.mean()),
            "p05_d": float(np.percentile(ratio, 5)),
            "dark_frac_d": float((ratio < DARK_PIXEL_RATIO).mean()),
            "sat_frac": (float("nan") if saturation_level is None
                         else float((raw >= float(saturation_level)).mean())),
            "grad": float((fitted.max() - fitted.min()) / median),
            "n_background": int(by.size)}


def classify(area_px, p05_d, d_wall_px, dark_frac, *, sat_frac=None, min_area_px=MIN_AREA_PX,
             dark_p05=DARK_P05, wall_margin_px=DARK_WALL_MARGIN_PX, large_area_px=LARGE_AREA_PX,
             large_dark_frac=LARGE_DARK_FRAC, remove_dark=True, bright_p05=BRIGHT_P05,
             sat_frac_cut=SAT_FRAC, remove_bright=True,
             remove_saturated=REMOVE_SATURATED_DEFAULT):
    """Label each detection ``"kept"``, ``"small"``, ``"dark"`` or ``"bright"``. Same shape throughout.

    ``"small"`` wins over both measurements and ``"dark"`` wins over ``"bright"``, so the interface's
    counters never double-count one object. Every comparison against NaN is False, so an object whose
    background could not be fitted (``object_features`` returned None) is never ``"dark"`` or
    ``"bright"`` — but it is still ``"small"`` below ``min_area_px``, because its area comes from its
    mask, not from the fit. Pass that real area and NaN for the measurements only: a NaN area is never
    small either, and switches the size arm off.

    ``sat_frac`` is the fraction of the object the sensor CLIPPED (:func:`object_features`). It is
    optional and defaults to "unmeasured" for every object, so a caller written against the darkness
    rule keeps its answers: the saturation test simply abstains, while the ``p05_d`` test, whose metric
    that caller already passes, still votes. The bright arm has NO wall margin and NO area rider, so it
    is the one arm that is free of the image's scale; the module header says what was measured to
    decide both.

    ``remove_saturated`` is the saturation clause's own switch and is **off** by default: the clause
    costs 4 of Herb's 17 adjudicated cells at 1.10x his exposure, and :data:`REMOVE_SATURATED_DEFAULT`
    carries the sweep. So ``remove_bright`` on its own means the ``p05_d`` half alone, which is the
    combination with out-of-sample evidence. ``remove_bright=False`` switches BOTH halves off, because it
    is the arm's switch and a caller asking for ``debris/1``'s behaviour must get it whatever this one
    says.
    """
    area = np.asarray(area_px, dtype=float)
    p05 = np.asarray(p05_d, dtype=float)
    d_wall = np.asarray(d_wall_px, dtype=float)
    dark = np.asarray(dark_frac, dtype=float)
    sat = (np.full(area.shape, np.nan) if sat_frac is None else np.asarray(sat_frac, dtype=float))
    if not (area.shape == p05.shape == d_wall.shape == dark.shape == sat.shape):
        raise ValueError(f"classify needs arrays of the same shape, got area {area.shape}, "
                         f"p05_d {p05.shape}, d_wall_px {d_wall.shape}, dark_frac {dark.shape}, "
                         f"sat_frac {sat.shape}")
    out = np.full(area.shape, "kept", dtype=object)
    if remove_bright:
        is_bright = p05 > bright_p05
        if remove_saturated:
            is_bright = is_bright | (sat >= sat_frac_cut)
        out[is_bright] = "bright"
    if remove_dark:
        is_dark = ((p05 < dark_p05) & (d_wall >= wall_margin_px)
                   & ((area < large_area_px) | (dark >= large_dark_frac)))
        out[is_dark] = "dark"
    out[area < min_area_px] = "small"
    return out


#: The four per-cell metrics a stored verdict is re-derived from, and WITHOUT WHICH it cannot be.
#: ``sat_frac`` is deliberately NOT here. It is a fifth metric the bright arm reads, but an absent one
#: is "unmeasured" (NaN) and :func:`classify` already judges that exactly right — the saturation test
#: abstains and every other arm votes. Listing it would turn every verdict written before this build,
#: and every verdict on an image whose clip level could not be said, into "cannot say": the exclusion
#: would stand but the reason would be lost, for verdicts this build can re-derive precisely.
VERDICT_METRICS = ("area_px", "p05_d", "d_wall_px", "dark_frac_d")
#: The metric the bright arm adds. Read when present, unmeasured when not; see above.
OPTIONAL_METRICS = ("sat_frac",)
#: Record key -> :func:`classify` keyword. The ONE place the two name spaces are joined, in either
#: direction: :func:`policy` writes the record and :func:`classify_settings` reads it back, so a threshold
#: whose stored name differs from its keyword (the wall margin) cannot be dropped by one side only.
_POLICY_TO_CLASSIFY = {"min_area_px": "min_area_px", "dark_p05": "dark_p05",
                       "dark_wall_margin_px": "wall_margin_px", "large_area_px": "large_area_px",
                       "large_dark_frac": "large_dark_frac", "remove_dark": "remove_dark",
                       "bright_p05": "bright_p05", "sat_frac": "sat_frac_cut",
                       "remove_bright": "remove_bright", "remove_saturated": "remove_saturated"}
#: The keys above that ``debris/1`` records do not carry, with what that rule DID — the bright arm
#: was off, so its cutoffs and both its switches decided nothing and the rule is reproduced exactly
#: without them. This is not a default filled in behind the record's back: it is what the named rule was.
_DEBRIS_1_CLASSIFY = {"bright_p05": BRIGHT_P05, "sat_frac_cut": SAT_FRAC, "remove_bright": False,
                      "remove_saturated": False}
#: Record key -> :func:`object_features` keyword, for the same reason: the background ring is stored under
#: a different name again, and it decides whether a crowded object is measured at all.
_POLICY_TO_OBJECT_FEATURES = {"background_pad_px": "pad_px"}


def is_debris(metrics, policy):
    """Re-derive ONE stored verdict: ``True`` (debris), ``False`` (not debris), or ``None`` (cannot say).

    This is the rule the gate recompute injects into ``debris_exclusion.redecide``: ``metrics`` is the
    cell's stored ``debris_metrics`` and ``policy`` the :func:`policy` record stored beside it. It is
    :func:`classify` on one-element arrays and nothing else, with every threshold taken from the STORED
    record, because a verdict is re-derived by what judged it.

    ``None`` whenever the record cannot re-derive the verdict — and ``None`` is not ``False``, since
    ``False`` frees the cell and puts its Raman back in every statistic:

    * a metric in :data:`VERDICT_METRICS` is absent or ``None``. A driver that could not MEASURE an
      object's darkness stores NaN for ``p05_d`` and ``dark_frac_d``, which is a measurement ("unmeasured")
      and is judged exactly as :func:`classify` judges it — the size arm still applies. ``sat_frac``
      is in :data:`OPTIONAL_METRICS` instead and an absent one is read as unmeasured, so a verdict
      written before the bright arm existed still re-derives (see that constant for why);
    * the area is not finite: a NaN area switches the validated size arm off, so it is not a record;
    * a threshold is absent. It is never filled from this module: a record that quotes a default the
      verdict did not use is a false record, and re-deriving from it re-labels;
    * the record's ``rule`` is not one of :data:`READABLE_RULES`. ``debris/1`` IS re-derivable, because
      this build knows exactly what that rule was — this one with the bright arm off — and reading it
      that way is naming the rule, not defaulting a threshold. A rule this build does not know is not.

    Those last two are :func:`classify_settings`' refusals, caught here rather than restated: the one
    reader of the record decides what "re-derivable" means, so this function and a caller that re-measures
    an object cannot disagree about it.
    """
    if not metrics or not policy or policy.get("rule") not in READABLE_RULES:
        return None
    if any(metrics.get(k) is None for k in VERDICT_METRICS):
        return None
    area = float(metrics["area_px"])
    if not np.isfinite(area):
        return None
    try:
        settings = classify_settings(policy)
    except ValueError:
        return None          # the record cannot re-derive its own verdict; None, not False — see above
    sat = metrics.get("sat_frac")
    label = classify([area], [float(metrics["p05_d"])], [float(metrics["d_wall_px"])],
                     [float(metrics["dark_frac_d"])],
                     sat_frac=[float("nan") if sat is None else float(sat)], **settings)[0]
    return bool(label != "kept")


def count_reversals(cells, um_per_px):
    """How many STORED debris verdicts the rule would REVERSE if it were re-derived at ``um_per_px``.

    ``{"freed", "become_debris", "not_rederivable", "n_with_a_record"}`` over the cells that carry both a
    stored ``debris_metrics`` and a stored ``debris_policy``, re-judged by :func:`is_debris` against the
    SAME policy record with only the two AREA cutoffs replaced. So it is the rule as it was, at another
    scale, and not a different rule. Nothing is written and no verdict is changed: this function returns
    numbers, so a caller can OFFER the operator the re-run with the count in front of them instead of
    performing it for them.

    It counts only objects with a record because only those carry the darkness metrics a verdict needs,
    and the rule writes a record only for the objects it EXCLUDED — so the population is the exclusions,
    which is exactly what "how many of the stored verdicts would change" asks about. What that leaves
    unknown (the objects with no record, whose SIZE is still re-derivable) is counted by
    ``scale_report.under_scale``, which reports both halves.

    The one counting rule, asked by the reopen warning in ``targeting_session`` and by the reporting CLI,
    because two implementations of "how many would change" is how the app and the report come to tell the
    operator two different numbers before a 1412-verdict decision."""
    from raman.imaging.debris_exclusion import REASON as _DEBRIS
    thr = thresholds_for_scale(um_per_px)
    out = {"freed": 0, "become_debris": 0, "not_rederivable": 0, "n_with_a_record": 0}
    for cell in (cells or []):
        if not isinstance(cell, dict):
            continue
        metrics, pol = cell.get("debris_metrics"), cell.get("debris_policy")
        if not (isinstance(metrics, dict) and isinstance(pol, dict)):
            continue
        out["n_with_a_record"] += 1
        was = str(cell.get("excl_reason") or "").strip() == _DEBRIS
        verdict = is_debris(metrics, dict(pol, min_area_px=thr["min_area_px"],
                                          large_area_px=thr["large_area_px"]))
        if verdict is None:
            out["not_rederivable"] += 1
        elif verdict and not was:
            out["become_debris"] += 1
        elif was and not verdict:
            out["freed"] += 1
    return out


def _whole_px(name, value) -> int:
    """A pixel count for the record, or a refusal that names the offending value.

    WHY REFUSE RATHER THAN ROUND OR STORE THE FLOAT. These fields were stored through ``int()``, which
    made the record LOSSY in a way that re-labels: ``policy(min_area_px=450.5)`` recorded 450, and an
    object of exactly 450 px^2 is "small" under the threshold that judged it and "kept" under the recorded
    one — a verdict that re-derives to the opposite answer, which is what the record exists to prevent.
    Storing the float instead would keep the arithmetic exact but leave a cutoff no operator can act on:
    every one of these fields is counted in whole pixels (an area is a pixel count, a ring is a number of
    rows and columns, a ceiling is a number of pixels), so ``area < 450.5`` and ``area < 451`` remove
    exactly the same detections. A fractional value says nothing a whole number cannot, so it is refused
    with the whole number that means the same thing rather than silently moved a pixel.
    """
    number = float(value)
    if not (np.isfinite(number) and number.is_integer()):
        same = f" Pass {math.ceil(number)}, which selects the same objects." if np.isfinite(number) else ""
        raise ValueError(f"{name} is counted in whole pixels and the debris record stores it exactly, so "
                         f"{value!r} cannot be recorded.{same}")
    return int(number)


def policy(*, min_area_px=MIN_AREA_PX, dark_p05=DARK_P05, wall_margin_px=DARK_WALL_MARGIN_PX,
           large_area_px=LARGE_AREA_PX, large_dark_frac=LARGE_DARK_FRAC, remove_dark=True,
           bright_p05=BRIGHT_P05, sat_frac_cut=SAT_FRAC, remove_bright=True,
           remove_saturated=REMOVE_SATURATED_DEFAULT, saturation_level=None,
           saturation_clipped_frac=None, saturation_frame_px=None,
           pad_px=BACKGROUND_PAD_PX, max_window_px=MAX_WINDOW_PX, max_object_px=MAX_OBJECT_PX,
           um_per_px=None, um_per_px_source=None) -> dict:
    """The record stored beside every debris decision, so a later scale change re-derives rather than
    silently re-labels. ``um_per_px`` is the scale in force when the decision was made, if known, and
    ``um_per_px_source`` is WHERE that scale came from — an ``image_scale.SCALE_SOURCE_*`` tag.

    The source is recorded because the pixel thresholds beside it now depend on it: the same 538 px²
    cutoff is 450 µm² under a scale measured from the slide's own well geometry and some other physical
    area under a landmark fit or an objective pick, and a reader of a stored verdict must be able to tell
    which. It stays ``None`` when nothing recorded an origin, for the reason ``measurement_scale`` gives:
    naming the usual source because it is usual manufactures the provenance this split protects.

    Every override either function takes is an override here too: every threshold :func:`classify`
    accepts, and ``pad_px``, the background ring :func:`object_features` accepts. The caller is meant to
    build ONE settings dict, hand each function the values it uses, and hand this function all of them. A
    record that quotes a module default while the verdict came from an override is a false record, and
    re-deriving from a false record re-labels. The ring is not a detail: it decides whether a crowded
    object is measured at all. ``DARK_PIXEL_RATIO``, ``BACKGROUND_FLOOR_FRAC``, ``MIN_BACKGROUND_SAMPLES``,
    ``MAX_BACKGROUND_SAMPLES`` and ``BACKGROUND_SAMPLE_SEED`` are quoted from the module because
    ``object_features`` reads them from there too; the last two choose which empty pixels the surface is
    fitted to, and a different choice moves the features.

    ``saturation_level`` is the grey level the IMAGE clipped at, and it is recorded for the same reason
    as the ring: without it every ``sat_frac`` was NaN and the saturation test abstained, which is a
    different run from one where nothing happened to be clipped.

    ``saturation_clipped_frac`` / ``saturation_frame_px`` name the FRAME that level was read from, and
    they are recorded because the level is a property of the array handed in, not of any object: the app
    crops a capture per well, and a capture whose whole-frame clipped fraction is over
    :data:`MAX_SATURATED_FRAC` abstains entirely while a crop of it under the cap becomes active, judging
    the very same object differently. They are also the exposure statistic the clause's cost claim rests
    on — ``saturation_validated_clipped_frac`` is the one frame it was ever measured on
    (:data:`VALIDATED_CLIPPED_FRAC`), so a reader of a stored verdict can see whether this run's exposure
    was inside the range any labelled evidence covers. Provenance, never a rule input:
    :data:`_POLICY_TO_CLASSIFY` does not list them, so a record from another frame cannot re-judge.

    ``max_window_px`` / ``max_object_px`` are recorded for the same reason as the ring: they decide
    whether a detection is measured AT ALL (:func:`classify_cells` refuses one above them, so its
    darkness reads NaN and only the size arm can act on it), and two runs that measured different
    objects must not leave the same record.

    A pixel count that is not a whole number is REFUSED (:func:`_whole_px` says why), and
    :func:`classify_settings` reads the record back into the rule's own inputs, which is what makes a
    stored decision re-derivable rather than merely documented.
    """
    return {"rule": RULE_ID, "min_area_px": _whole_px("min_area_px", min_area_px),
            "dark_p05": float(dark_p05),
            "bright_p05": float(bright_p05),
            "sat_frac": float(sat_frac_cut),
            "remove_bright": bool(remove_bright),
            # Whether the saturation CLAUSE voted, separately from the arm: off by default, because its
            # cutoff costs 4 of 17 real cells at 1.10x the one exposure it was fitted on. Without this in
            # the record a stored verdict cannot be told from one made when the clause was on and nothing
            # happened to be clipped. See `REMOVE_SATURATED_DEFAULT` for the sweep.
            "remove_saturated": bool(remove_saturated),
            # The grey level THIS image clipped at, or None when it could not be said. Recorded beside
            # the cutoff because the cutoff means nothing without it: with no level every object's
            # sat_frac was NaN and the saturation test abstained on all of them, which a reader of the
            # verdict cannot tell from "nothing was clipped". See `saturation_level`.
            "saturation_level": None if saturation_level is None else float(saturation_level),
            # ...and WHICH FRAME it was read from. A well crop and its parent capture read different
            # levels, so without these two a stored verdict cannot say what it was judged against.
            "saturation_clipped_frac": (None if saturation_clipped_frac is None
                                        else float(saturation_clipped_frac)),
            "saturation_frame_px": (None if saturation_frame_px is None
                                    else _whole_px("saturation_frame_px", saturation_frame_px)),
            "saturation_validated_clipped_frac": float(VALIDATED_CLIPPED_FRAC),
            "dark_wall_margin_px": float(wall_margin_px),
            "large_area_px": _whole_px("large_area_px", large_area_px),
            "large_dark_frac": float(large_dark_frac),
            "dark_pixel_ratio": float(DARK_PIXEL_RATIO),
            "background_floor_frac": float(BACKGROUND_FLOOR_FRAC),
            "background_pad_px": _whole_px("pad_px", pad_px),
            "max_window_px": _whole_px("max_window_px", max_window_px),
            "max_object_px": _whole_px("max_object_px", max_object_px),
            "min_background_samples": int(MIN_BACKGROUND_SAMPLES),
            "max_background_samples": int(MAX_BACKGROUND_SAMPLES),
            "background_sample_seed": int(BACKGROUND_SAMPLE_SEED), "remove_dark": bool(remove_dark),
            "validated_um_per_px": float(VALIDATED_UM_PER_PX),
            "um_per_px": None if um_per_px is None else float(um_per_px),
            "um_per_px_source": str(um_per_px_source) if um_per_px_source else None,
            # Whether that scale was MEASURED on this image or merely trusted. DERIVED from the source
            # beside it rather than passed in, so the record cannot contradict itself. The distinction is
            # the one that mattered on Herb's well A5: the stored floor of 790 px² is 450 µm² at the
            # objective's 0.754884 and 1821 µm² at the 1.5182 the same well's landmarks fit, so a reader
            # of the verdict has to be able to tell a table value from a measurement without re-deriving.
            # See `scale_provenance` for why an unmeasured-but-recorded scale still runs.
            "um_per_px_measured": bool(um_per_px_source in _MEASURED_SOURCES())}


def _settings_from(record, mapping, callee) -> dict:
    """``record`` read back into ``callee``'s keyword arguments through ``mapping``, or a refusal.

    Refuses instead of returning a partial set, because a partial set is the failure this whole record
    exists to prevent: hand ``classify`` five of its six thresholds and the sixth silently comes from this
    module, so the verdict is re-derived under a value that never judged the object. A refusal names the
    field that is gone and what to do about it; a missing keyword names nothing at all.
    """
    record = record or {}
    if record.get("rule") not in READABLE_RULES:
        raise ValueError(f"a debris record of rule {record.get('rule')!r} cannot be read by this build, "
                         f"which can re-derive {' and '.join(READABLE_RULES)}. Re-run Remove Debris to "
                         f"judge these objects under the rule this build has.")
    if record.get("rule") == "debris/1" and mapping is _POLICY_TO_CLASSIFY:
        # An EARLIER rule this build knows exactly: `debris/1` had no bright arm. Filling the three
        # bright keys from `_DEBRIS_1_CLASSIFY` is not defaulting a threshold the record lost, it is
        # naming what that rule did, which is the one thing `rule` is stored to let us say.
        return dict(_DEBRIS_1_CLASSIFY,
                    **_settings_from(dict(record, rule=RULE_ID),
                                     {k: v for k, v in mapping.items()
                                      if k not in ("bright_p05", "sat_frac", "remove_bright")},
                                     callee))
    missing = [key for key in mapping if record.get(key) is None]
    if missing:
        raise ValueError(f"this debris record does not carry {', '.join(missing)}, so {callee} cannot be "
                         f"re-run as it was: a threshold filled in from this module's defaults would "
                         f"re-label objects that were judged under another value. Re-run Remove Debris "
                         f"to judge them afresh.")
    return {kw: record[key] for key, kw in mapping.items()}


def classify_settings(record) -> dict:
    """The keyword arguments :func:`classify` takes, read out of a stored :func:`policy` record.

    The inverse of :func:`policy`, and the reason a stored decision can be RE-DERIVED at all. The two
    name spaces are not the same: the record calls the wall margin ``dark_wall_margin_px`` while
    ``classify`` calls it ``wall_margin_px``. So a caller that filters the record by ``classify``'s own
    signature drops the margin without a word and re-derives the verdict at :data:`DARK_WALL_MARGIN_PX`
    instead of the override that produced it — precisely the silent re-label the record is stored to
    prevent. ``classify(**classify_settings(policy(**s)))`` answers as ``classify(**s)`` did, which
    ``test_debris_filter.py`` pins with a distinct non-default value and a deciding object per threshold.

    Raises ``ValueError`` when the record is of another rule or has lost a threshold; :func:`is_debris`
    turns that into its ``None`` ("cannot say") answer.
    """
    return _settings_from(record, _POLICY_TO_CLASSIFY, "the debris rule")


def object_features_settings(record) -> dict:
    """The keyword arguments :func:`object_features` takes, read out of a stored :func:`policy` record.

    The same inverse for the measurement rather than the rule, for a caller that re-measures an object
    (a re-segmentation, or a check on one verdict) and must use the ring the verdict was measured with:
    the ring decides whether a crowded object is measured at all, and it too is stored under another
    name. Refuses on the same terms as :func:`classify_settings`.
    """
    return _settings_from(record, _POLICY_TO_OBJECT_FEATURES, "the darkness measurement")


#: Detections are indexed on a square grid this many pixels a side, to find the neighbours in a window.
_NEIGHBOUR_TILE_PX = 512
#: At most this many progress reports per run, besides the final 1.0.
_PROGRESS_REPORTS = 100


def _float_or_nan(value) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return out if np.isfinite(out) else float("nan")


def _outline_box(outline, h, w):
    """``(polygon, box)`` for a usable outline, or ``None``.

    Usable means at least three finite ``[x, y]`` vertices. ``box`` is ``(y0, y1, x0, x1)``, inclusive:
    the whole pixels the vertices span, CLIPPED to the ``h`` x ``w`` image. ``None`` as well when the
    outline lies wholly off it.

    The clip bounds the box in PIXELS, not the measurement in BYTES: measuring one detection costs about
    17 B per window pixel and 128 B per object pixel, so a detection whose clipped box is the whole well
    crop still costs gigabytes. :data:`MAX_WINDOW_PX` / :data:`MAX_OBJECT_PX` are what bound the bytes,
    and :func:`classify_cells` refuses a detection above them.
    """
    if outline is None:
        return None
    try:
        poly = np.asarray(outline, dtype=float)
    except (TypeError, ValueError):
        return None
    if poly.ndim != 2 or poly.shape[0] < 3 or poly.shape[1] != 2 or not np.isfinite(poly).all():
        return None
    x0, y0 = max(0, int(np.floor(poly[:, 0].min()))), max(0, int(np.floor(poly[:, 1].min())))
    x1, y1 = min(w - 1, int(np.ceil(poly[:, 0].max()))), min(h - 1, int(np.ceil(poly[:, 1].max())))
    if x1 < x0 or y1 < y0:
        return None
    return poly, (y0, y1, x0, x1)


def _box_mask(poly, box, raster):
    """The pixels ``poly`` covers, as a boolean array in its ``box``'s frame. ``raster`` is
    ``skimage.draw.polygon`` — the rasterizer the validation script used, so a detection's pixels are the
    ones its darkness was validated on. Shifting the polygon by the box's whole-pixel origin moves every
    pixel by exactly that much, so the pixels are the ones a whole-image raster would give (checked on the
    369 outlines of the real slide's first well: identical)."""
    y0, y1, x0, x1 = box
    shape = (y1 - y0 + 1, x1 - x0 + 1)
    rr, cc = raster(poly[:, 1] - y0, poly[:, 0] - x0, shape)
    mask = np.zeros(shape, dtype=bool)
    mask[rr, cc] = True
    return mask


def _paste(dst, win, mask, box) -> None:
    """OR ``mask`` (in ``box``'s frame) into ``dst`` (in the frame of ``win``, ``(r0, r1, c0, c1)``
    half-open), over the part of the box inside the window."""
    wr0, wr1, wc0, wc1 = win
    y0, y1, x0, x1 = box
    r0, r1, c0, c1 = max(wr0, y0), min(wr1, y1 + 1), max(wc0, x0), min(wc1, x1 + 1)
    if r1 > r0 and c1 > c0:
        dst[r0 - wr0:r1 - wr0, c0 - wc0:c1 - wc0] |= mask[r0 - y0:r1 - y0, c0 - x0:c1 - x0]


def _paste_clipped(dst, win, poly, box, raster) -> None:
    """:func:`_paste` for a box too big to hold whole: rasterize ONLY the part of it ``win`` reaches.

    ``box`` is clipped to the IMAGE, never to the window that reads it, so a detection following a
    scratch or a wall mark across a well has a box the size of the image, and a full-box bool mask of one
    is 5.5 MB at 2400 x 2400 and ~243 MB at the slide's 27583 x 9248. Such a detection is REFUSED as too
    large to measure — but its pixels are still real pixels that have to be kept out of an ordinary
    neighbour's background fit, so it is pasted into that neighbour's window, and pasting it through
    :func:`_paste` meant building (and caching) that whole-box mask after all. Measured before this:
    0.01 MB for one refused scratch alone, 0.61 MB for one ordinary cell alone, 6.07 MB for the two
    together. Rasterizing the intersection keeps the allocation inside the window, which is what
    :data:`MAX_WINDOW_PX` bounds; it costs a raster per window instead of one per detection, which is
    why only an over-ceiling box is pasted this way (measured: 2.43 s against 1.81 s over 2,500 crowded
    detections when EVERY neighbour went through here).

    Restricting the raster to a sub-box gives the same pixels as rasterizing the whole box and slicing
    it: ``skimage.draw.polygon`` tests each pixel centre against the shifted polygon independently, and
    the shift is by whole pixels. That is the assumption the saving rests on, so it is measured rather
    than argued — ``test_a_neighbour_is_rasterized_over_the_WINDOW_only_and_its_pixels_are_unchanged``
    compares this against an independent whole-image raster.
    """
    wr0, wr1, wc0, wc1 = win
    y0, y1, x0, x1 = box
    r0, r1, c0, c1 = max(wr0, y0), min(wr1, y1 + 1), max(wc0, x0), min(wc1, x1 + 1)
    if r1 > r0 and c1 > c0:
        dst[r0 - wr0:r1 - wr0, c0 - wc0:c1 - wc0] |= _box_mask(poly, (r0, r1 - 1, c0, c1 - 1), raster)


def _window(box, h, w, pad_px):
    """The window :func:`object_features` is handed for ``box``: the box plus ``pad_px`` of background
    ring, clipped to the ``h`` x ``w`` image. ``(r0, r1, c0, c1)``, half-open."""
    y0, y1, x0, x1 = box
    return (max(0, y0 - pad_px), min(h, y1 + pad_px + 1), max(0, x0 - pad_px), min(w, x1 + pad_px + 1))


def _wall_distances(xs, ys, circles):
    """Each detection's distance inward from the wall of the circle it is IN — the largest over the
    circles, which is its own well's for a centroid inside one and negative for a centroid outside every
    one. NaN with no circle at all, or no centroid: there is then no wall to measure from."""
    if not circles:
        return np.full(len(xs), np.nan)
    return np.max([wall_distance_px(xs, ys, cx=c["cx"], cy=c["cy"], r=c["r"]) for c in circles], axis=0)


def classify_cells(snapshot, bf, *, shapes=None, progress=None, cancelled=None, min_area_px=MIN_AREA_PX,
                   dark_p05=DARK_P05, wall_margin_px=DARK_WALL_MARGIN_PX, large_area_px=LARGE_AREA_PX,
                   large_dark_frac=LARGE_DARK_FRAC, remove_dark=True, bright_p05=BRIGHT_P05,
                   sat_frac_cut=SAT_FRAC, remove_bright=True,
                   remove_saturated=REMOVE_SATURATED_DEFAULT, pad_px=BACKGROUND_PAD_PX,
                   max_window_px=MAX_WINDOW_PX, max_object_px=MAX_OBJECT_PX, um_per_px=None,
                   um_per_px_source=None) -> dict:
    """Judge every detection on the bright field: ``{"verdicts": {cell_id: metrics}, "policy": record,
    "refused": [...], "cancelled": bool, "unjudged_dark": int, "unjudged_clipping": int}``.

    The driver the Remove Debris button runs, on a worker thread: numpy and skimage only, never
    matplotlib (``_on_compute_readouts`` explains why that matters off the UI thread).

    ``snapshot`` — cell dicts with ``id``, ``x``, ``y`` (the centroid) and ``area_px`` (the segmentation's
        own pixel count), and ``outline`` (``[[x, y], ...]``), all in ``bf``'s pixel frame.
    ``bf`` — the 2-D bright field in raw grey levels. Only a window around each detection is ever read.
    ``shapes`` — ``slide_region_wells``: ``{well_id: {"kind": "circle", cx, cy, r}}`` in the same frame.
    ``progress(fraction)`` — optional, at most ~100 calls, the last one ``1.0``.
    ``cancelled()`` — optional; asked once per detection. True and the pass stops there, ``verdicts`` is
        EMPTY and ``cancelled`` is True. A whole-slide pass is 73 s, and ``run_task(group=)`` cancels a
        superseded one by setting a flag that only the work itself can act on — without this, a second
        press means two full runs competing for the CPU and for memory. The verdicts of a partial pass
        are withheld rather than returned: excluding the objects of the part of the image that was
        reached and none of the rest is a dataset nobody can interpret.

    The remaining keywords are ONE settings set: the thresholds go to :func:`classify`, ``pad_px`` to
    :func:`object_features`, and all of them (with ``um_per_px``, the scale in force if known) to
    :func:`policy`, so the returned record quotes exactly what judged the verdicts.

    ``verdicts`` names the detections the rule calls debris, each with the four
    :data:`VERDICT_METRICS` it was judged on, as plain floats; :func:`is_debris` re-derives True from
    every one of them under ``policy``. Kept detections, and detections without an id, are not named.

    ``refused`` names every detection too large to measure within :data:`MAX_WINDOW_PX` /
    :data:`MAX_OBJECT_PX` — ``{"id", "window_px", "object_px", "over"}`` each, in the order they were
    reached — so the caller can report how many objects went unmeasured instead of quietly judging fewer
    than it was given. ``object_px`` is ``None`` for one refused on its window, whose mask was never
    rasterized.

    ``unjudged_clipping`` counts the detections whose CLIPPED FRACTION could not be measured: their
    background could not be fitted, or — and this is the whole-image case — the bright field could
    not say where it clips (:func:`saturation_level` returned None, recorded in the policy as a
    ``saturation_level`` of None). The p05 half of the bright arm still voted on every one of them; only
    the saturation half abstained. Reported for the same reason as ``unjudged_dark``: with no clip level
    it is EVERY detection at once, and a caller that quoted the saturation cutoff there would be naming
    a test that was not applied.

    ``unjudged_dark`` counts the detections the darkness arm could not act on for want of a measurement:
    a NaN ``p05_d`` (no background could be fitted, no usable outline, or refused as too large) or a NaN
    or negative ``d_wall_px`` (no well circle recorded at all, or a centroid outside every one). That is
    not a fault — the arm is validated only inside fitted wells, behind its wall margin — but it is
    SILENT, and it can be every detection at once: handed no ``shapes``, every ``d_wall >= wall_margin``
    is False and the rule is a pure minimum-area filter while its record still carries ``dark_p05``. The
    caller reports this count instead of quoting a threshold nothing was measured against.

    How each detection is measured, and why:

    * **A window, never the whole image.** ``object_features`` is handed the detection's box +- ``pad_px``,
      cut from the image, its own mask and every OTHER detection's pixels (``occupied``). Handed the whole
      well crop it spends ~62 ms per detection finding the object's pixels, minutes per slide, for features
      bit-identical to the window's. Each outline is rasterized once, in its own box, and pasted into every
      window it reaches; neighbours are found through a grid index, not a pass over every detection.
    * **The area is the segmentation's own pixel count** (``area_px``), which is what the rule was
      validated on; the outline's raster is used for the darkness features and, only when no count was
      recorded, for the area.
    * **An unmeasured detection keeps its real area.** Where ``object_features`` returns None (no
      background left to fit, or a surface through the floor), there is no usable outline, or the
      detection is refused as too large, ``p05_d`` and ``dark_frac_d`` are NaN and the area is still the
      real one. The darkness arm then never removes it and the size arm still does; a NaN area would
      switch the size arm off for exactly the crowded and wall-side crumbs that come back None.
    * **A ceiling on what one detection may cost.** ``_outline_box`` clips the box to the image, which
      bounds the window in pixels but not the measurement in bytes: ~17 B per window pixel and ~128 B per
      object pixel (see :data:`MAX_WINDOW_PX`), so one detection following a scratch across a well is
      gigabytes. Such a detection is refused BEFORE its window is allocated, which is why the window
      check comes first and the object-pixel check as soon as the mask exists. A refusal with no recorded
      ``area_px`` leaves the area NaN and the detection kept — it is named in ``refused`` either way, so
      an operator sees that it was not judged rather than trusting a verdict that was never made.
    * **The wall distance comes from the circle the centroid is in** (:func:`_wall_distances`). With no
      circle recorded it is NaN, so the darkness arm — validated only inside fitted wells, behind its wall
      margin — cannot act and the size arm still can. Outside every circle it is negative, likewise.
    """
    from skimage.draw import polygon as raster

    from raman.session.capture_split import normalize_well_shapes

    rule = {"min_area_px": min_area_px, "dark_p05": dark_p05, "wall_margin_px": wall_margin_px,
            "large_area_px": large_area_px, "large_dark_frac": large_dark_frac,
            "remove_dark": remove_dark, "bright_p05": bright_p05, "sat_frac_cut": sat_frac_cut,
            "remove_bright": remove_bright, "remove_saturated": remove_saturated}
    image = bf if hasattr(bf, "shape") else np.asarray(bf)
    if len(image.shape) != 2:
        raise ValueError(f"classify_cells needs a 2-D grey bright field, got shape {image.shape}")
    # ONCE per run, over the whole image, because clipping is a property of the exposure and not of any
    # one detection's window. One pass over the bright field against a pass that fits a quadratic
    # surface per detection: on the 18-well slide's 6600 x 6600 crop it is milliseconds beside 73 s.
    clip = saturation_level(image)
    # ...and WHICH FRAME answered, recorded with it. The level is a property of the array handed in, so a
    # well crop and its parent capture can disagree about the same object; and the clipped fraction is the
    # exposure statistic the saturation clause's cost claim rests on (see `VALIDATED_CLIPPED_FRAC`).
    record = policy(pad_px=pad_px, max_window_px=max_window_px, max_object_px=max_object_px,
                    um_per_px=um_per_px, um_per_px_source=um_per_px_source,
                    saturation_level=clip, saturation_frame_px=int(image.size),
                    saturation_clipped_frac=(None if clip is None else
                                             float(np.count_nonzero(image == clip)) / image.size),
                    **rule)
    h, w = int(image.shape[0]), int(image.shape[1])
    cells = list(snapshot or [])
    n = len(cells)
    shapes_ = [None] * n
    grid: dict = {}
    for i, cell in enumerate(cells):
        shapes_[i] = _outline_box(cell.get("outline"), h, w)
        if shapes_[i] is not None:
            y0, y1, x0, x1 = shapes_[i][1]
            for ty in range(y0 // _NEIGHBOUR_TILE_PX, y1 // _NEIGHBOUR_TILE_PX + 1):
                for tx in range(x0 // _NEIGHBOUR_TILE_PX, x1 // _NEIGHBOUR_TILE_PX + 1):
                    grid.setdefault((ty, tx), []).append(i)
    area = np.array([_float_or_nan(c.get("area_px")) for c in cells], dtype=float)
    area[~(area > 0)] = np.nan
    p05 = np.full(n, np.nan)
    dark = np.full(n, np.nan)
    sat = np.full(n, np.nan)
    masks: dict = {}
    refused: list = []

    def _window_px(box):
        r0, r1, c0, c1 = _window(box, h, w, pad_px)
        return (r1 - r0) * (c1 - c0)

    # A rasterized outline is cached across the windows that read it — every detection is a neighbour of
    # several — but only while the driver would MEASURE that detection at all. A window over
    # `max_window_px` is refused below, and holding such a box whole is exactly the cost the ceiling
    # exists to refuse: 5.5 MB of bool at 2400 x 2400, ~243 MB at the slide's 27583 x 9248, and the
    # eviction further down can never drop one whose box spans the image's height. So those are pasted
    # through `_paste_clipped`, over the window intersection only, and nothing cached here exceeds what
    # one measured detection may cost.
    _over_ceiling = {j for j in range(n)
                     if shapes_[j] is not None and _window_px(shapes_[j][1]) > max_window_px}

    def _mask_of(j):
        if j not in masks:
            masks[j] = _box_mask(shapes_[j][0], shapes_[j][1], raster)
        return masks[j]

    def _paste_detection(dst, win, j):
        if j in _over_ceiling:
            _paste_clipped(dst, win, shapes_[j][0], shapes_[j][1], raster)
        else:
            _paste(dst, win, _mask_of(j), shapes_[j][1])

    # Top to bottom, so a rasterized outline can be dropped once every later window starts below it.
    order = sorted((i for i in range(n) if shapes_[i] is not None), key=lambda i: shapes_[i][1][0])
    every = max(1, -(-len(order) // _PROGRESS_REPORTS))
    stopped = False
    for k, i in enumerate(order, start=1):
        if cancelled is not None and cancelled():
            stopped = True          # asked once per detection: cheap beside one surface fit, and the
            break                   # granularity a superseded 73 s run needs to give up its CPU
        box = shapes_[i][1]
        win = _window(box, h, w, pad_px)
        size = (win[1] - win[0], win[3] - win[2])
        window_px = int(size[0]) * int(size[1])
        if window_px > max_window_px:
            # Before the window is allocated, which is the only place the cost can be bounded: the box
            # is already clipped to the image, and the image is what is too big. Its darkness stays NaN.
            refused.append({"id": cells[i].get("id"), "window_px": window_px,
                            "object_px": None, "over": "window"})
        else:
            obj, occupied = np.zeros(size, dtype=bool), np.zeros(size, dtype=bool)
            _paste_detection(obj, win, i)
            object_px = int(obj.sum())
            if not np.isfinite(area[i]) and object_px:
                area[i] = float(object_px)          # before the next check: a refusal keeps its real area
            if object_px > max_object_px:
                refused.append({"id": cells[i].get("id"), "window_px": window_px,
                                "object_px": object_px, "over": "object"})
            else:
                near = set()
                for ty in range(win[0] // _NEIGHBOUR_TILE_PX, (win[1] - 1) // _NEIGHBOUR_TILE_PX + 1):
                    for tx in range(win[2] // _NEIGHBOUR_TILE_PX,
                                    (win[3] - 1) // _NEIGHBOUR_TILE_PX + 1):
                        near.update(grid.get((ty, tx), ()))
                for j in sorted(near - {i}):
                    _paste_detection(occupied, win, j)
                feat = object_features(np.asarray(image[win[0]:win[1], win[2]:win[3]]), obj,
                                       occupied=occupied, pad_px=pad_px, saturation_level=clip)
                if feat is not None:
                    p05[i], dark[i] = feat["p05_d"], feat["dark_frac_d"]
                    sat[i] = feat["sat_frac"]
        if k % 256 == 0:
            for j in [j for j in masks if shapes_[j][1][1] < win[0]]:
                del masks[j]
        if progress is not None and k % every == 0 and k < len(order):
            progress(k / len(order))
    if stopped:
        # No verdicts at all, and no final progress report: this pass did not happen. Half the objects
        # of the image excluded and the other half not is worse than none of them.
        return {"verdicts": {}, "policy": record, "refused": refused, "cancelled": True,
                "unjudged_dark": 0, "unjudged_clipping": 0,
                "by_arm": {lab: 0 for lab in LABELS if lab != "kept"}, "kept_sat_max": None}
    circles = list(normalize_well_shapes(shapes).values())
    xs = np.array([_float_or_nan(c.get("x")) for c in cells], dtype=float)
    ys = np.array([_float_or_nan(c.get("y")) for c in cells], dtype=float)
    d_wall = _wall_distances(xs, ys, circles)
    # How many detections the darkness arm could not act on for want of a measurement: no darkness at all
    # (``object_features`` returned None, no usable outline, or refused as too large) or no wall to
    # measure from (no circle recorded, or a centroid outside every one). Every comparison against NaN is
    # False, so such a detection is never "dark" — which is right, and silent. With no circle recorded it
    # is EVERY detection and the rule quietly degrades to a pure minimum-area filter, so the caller has
    # to be able to say so instead of quoting a darkness threshold that was never applied.
    unjudged_dark = int(np.count_nonzero(~np.isfinite(p05) | ~(d_wall >= 0)))
    # The saturation half of the bright arm, counted separately from the darkness arm: it has no wall
    # to measure from, so a detection is blind to it only when its own clipped fraction is unmeasured
    # — which is every detection at once when the image could not say where it clips.
    unjudged_clipping = int(np.count_nonzero(~np.isfinite(sat)))
    labels = classify(area, p05, d_wall, dark, sat_frac=sat, **rule)
    verdicts = {}
    for i, cell in enumerate(cells):
        if labels[i] != "kept" and cell.get("id") is not None:
            verdicts[cell.get("id")] = {"area_px": float(area[i]), "p05_d": float(p05[i]),
                                        "d_wall_px": float(d_wall[i]), "dark_frac_d": float(dark[i]),
                                        "sat_frac": float(sat[i]),
                                        # WHICH ARM. Already computed, and thrown away until 2026-09-28:
                                        # Herb asked for the BRIGHT pattern and could not confirm from
                                        # the app that it, rather than the area floor, caught his specks.
                                        # NOT in VERDICT_METRICS, so it changes no re-derivation.
                                        "label": str(labels[i])}
    if progress is not None:
        progress(1.0)
    # How much room the saturation cutoff has left on THIS image: the most-clipped object the rule KEPT.
    # The clause is off by default because that gap closed to nothing at 1.10x Herb's exposure, so the
    # number is reported rather than assumed — a caller can warn before an operator turns the clause on.
    _kept_sat = sat[np.array([lab == "kept" for lab in labels], dtype=bool)] if len(labels) else sat[:0]
    _kept_sat = _kept_sat[np.isfinite(_kept_sat)]
    return {"verdicts": verdicts, "policy": record, "refused": refused, "cancelled": False,
            "unjudged_dark": unjudged_dark, "unjudged_clipping": unjudged_clipping,
            # {"small": n, "dark": n, "bright": n} over the objects removed, for a result line that says
            # which arm did the work instead of a bare total beside two quoted thresholds.
            "by_arm": {lab: int(np.count_nonzero(labels == lab)) for lab in LABELS if lab != "kept"},
            "kept_sat_max": (None if not _kept_sat.size else float(_kept_sat.max()))}


def area_um2(area_px, um_per_px):
    """``area_px`` in µm^2 at ``um_per_px`` — for DISPLAY only. The rule itself never leaves pixels."""
    return np.asarray(area_px, dtype=float) * float(um_per_px) ** 2
