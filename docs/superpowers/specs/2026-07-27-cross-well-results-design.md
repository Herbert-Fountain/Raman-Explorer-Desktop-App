# Cross-well results: one gate, many wells, one figure

**Status:** design, not built. Written 2026-07-27 after measuring the current state of the data.

## What this is for

Two operator requirements, in their words:

1. *"Compare the pictures of each well side by side and arrange them how I need to make figures."*
2. *"Set the FL intensity threshold across all the wells at the same time so I can be consistent
   about my comparisons — if I say above 5000 FL is SA-B-Gal positive then I will be able to see the
   number/percent of cells per well that fall into each category, then a nice graph to show trends
   across samples."*

The threshold value is an example, not a constant: it is a per-experiment control the operator sets
and changes.

## What already exists

Most of the load-bearing machinery is in place and does not need rebuilding.

**Per-well view records** (`views/<well>.npz`, ~4.5 MB each) already carry a per-cell table —
`cell_id, x, y, area_px, fl, fl_raw, excluded` — plus downsampled `bf` and `fl_image` thumbnails,
`capture_id`, `um_per_px`, `full_shape`, `origin` and `flatfield_scope`. A 24-well plate is therefore
~110 MB of records, and applying a threshold across every well is a query over arrays already on
disk: no image reloading, no re-segmentation, no Cellpose.

**`well_compare.fl_comparability`** already computes an explicit verdict — comparable or not, with a
reason written for the operator and a separate caveat for flat-field scope.

**`fl_channels.compute_readouts_dual`** already keeps `raw` and `active` (corrected) side by side
with a provenance record, and already distinguishes `scope='image'` from `scope='capture'`.

## What does NOT exist, and blocks requirement 2

Measured on the operator's own experiment, 2026-07-27:

| well | cells | per-cell FL values | `capture_id` | `flatfield_scope` |
| --- | ---: | ---: | --- | --- |
| A1 | 4100 | **0** | *(empty)* | *(empty)* |
| A3 | 2474 | **0** | *(empty)* | *(empty)* |
| A5 | 9941 | **0** | *(empty)* | *(empty)* |

No fluorescence has been measured per cell in any well. Computing readouts is an explicit action
(`_on_compute_readouts`) requiring a loaded FL image and segmented cells, and it has not been run.
Until it is, a threshold has nothing to threshold.

## The comparability model

The operator's decision, recorded here because it shapes everything below: **cross-capture comparison
is allowed, with a warning, because it is useful for exploratory analysis.** So there are two tiers,
and the tier is a property of the result rather than a dialog the operator dismisses.

**Tier A — comparable by construction.** Wells cut from one capture: one exposure, one gain, one
instant, and one illumination model spanning them (`flatfield_scope == 'capture'`). A shared
threshold here is a statement about the specimen.

**Tier B — exploratory.** Anything else. The comparison is shown, the numbers are real, and the
interpretation is qualified.

One honest point that must reach the interface, because it is easy to assume otherwise: choosing the
flat-field-corrected value does **not** make separately-imaged wells comparable. A correction fitted
on a single well flattens the gradient *within* that well and normalises it to its own illumination
level; the between-well difference is left exactly as it was — measured as identical to applying no
correction at all. Only a capture-scoped model removes it. So in Tier B the warning must say that the
difference between wells still contains an unknown amount of "how they were photographed", and it
must say so on the table, on the graph, and in every export — not once, in a dialog.

## Where it goes

**`Results` becomes experiment-scoped.** It is already in the menubar and is currently well-bound
(`_WELL_BOUND_MODES`). The split becomes legible:

* **Explore** — this well.
* **Results** — across wells.

`Compare Wells…` stays as the quick two-well look. Results is the N-well analysis. Three tabs:

1. **Gate & counts**
2. **Trends**
3. **Figure board**

## Phase 0 — make the numbers exist and say what they are

Nothing downstream means anything without this.

* Per-well FL readouts computed and stored (they already flow into the view record once computed).
* The plate map gains a **"FL measured"** state, so it is visible at a glance which wells are ready —
  the same way `imaged` was added.
* Wells missing readouts are listed by name when a gate is opened, never silently excluded from a
  denominator.
* `capture_id` and `flatfield_scope` populated on save (they are empty today even for the
  single-image path, which should record `scope='image'` rather than nothing).

**Denominator honesty.** A cell can have no FL value — no outline, or outside the FL frame. Percent
positive is `positive / cells with a valid FL value`, and the count without a value is displayed
beside it. A well where 30% of cells have no reading must not silently report a percentage of the
remaining 70% as though it were the whole well. Excluded cells are dropped, matching every other
statistic in the app.

## Phase 1 — Gate & counts

* Select wells (default: every well with readouts).
* **One threshold control**, adjustable, live. Applies to every selected well at once.
* A histogram of pooled per-cell FL with the threshold drawn on it, so the number is chosen against
  the distribution rather than typed blind.
* Per-well table: `n cells`, `n positive`, `% positive`, `n without a reading`, `median FL`.
* A permanent verdict banner from `fl_comparability`: Tier A green, Tier B amber.
* Export CSV — per-well summary and, optionally, the full per-cell table.

**The gate is data.** `{name, channel, quantity: 'fl'|'fl_raw', threshold, wells, created}` saved with
the experiment, so a figure made in March is reproducible in June and the threshold that produced it
is recoverable. Multiple named gates per experiment; one active at a time.

## Phase 2 — Trends

* % positive per well, plotted against any categorical or numeric metadata field the plate already
  carries — `treatment_agent`, `concentration`, `treatment_role`, `passage`.
* This is where the typed per-well metadata pays off: the x-axis is a field, not a hand-typed list.
* Error representation: for a bar per condition with several wells, show the wells as points on the
  bar rather than a bare mean — n is small and the individual wells are the interesting part.
* The comparability tier is rendered into the plot, not just beside it.

## Phase 3 — Figure board

All four requested capabilities:

* **Arrange a grid the operator controls** — choose rows/columns, drag to reorder, per-panel labels
  drawn from well metadata, scale bar from `um_per_px`.
* **Shared brightness/contrast across all panels.** One display range for every panel. This is the
  visual analogue of the shared threshold: per-panel auto-scaling makes identical wells look
  different and different wells look identical, which is the same class of error as the per-crop
  flat-field. Default shared; deviating from it is possible but labelled.
* **Gate overlay** — outline or fill each cell by positive/negative, so the picture and the number
  agree and it is visible what the threshold actually selected.
* **Export the per-cell table** alongside the image, carrying well id, FL value, gate call and the
  comparability verdict.

**Resolution.** View-record thumbnails are capped at 768 px on the long edge (A5: 711×706 from
3553×3526). That is right for an interactive board and wrong for a figure. The board renders from
thumbnails; **export re-reads full resolution from the well bundle** and re-renders at the requested
DPI. Worth stating because it is the difference between a figure that survives review and one that
does not.

## Risks and open items

* **Memory.** 24 wells × ~4.5 MB is fine; full-resolution export of 24 panels is not, and must stream
  panel by panel rather than holding them all.
* **Threshold portability.** A threshold is only meaningful for one stain, one exposure, one batch.
  The saved gate records what it was defined against; it must never silently apply to an experiment
  it was not made for.
* **Tier B temptation.** The exploratory path is the one that will get used most, precisely because it
  always works. The warning has to be informative rather than nagging, or it will be tuned out —
  which is the failure mode that matters most here.
* Segmentation settings now travel with the cells (`seg_params`); wells gated together should
  probably report whether they were segmented at the same sensitivity, since a well found at
  detection −5 has a different debris population than one found at 0. Not blocking, but a real
  confound for "% positive" and worth surfacing in the table.

## What would be verified, and how

* The gate arithmetic against a hand-computed case on the real per-cell tables.
* That a well missing readouts is named rather than dropped from a denominator.
* That the Tier B warning survives into the CSV and the exported figure's sidecar.
* That shared display range is actually shared — a screenshot comparison with one panel deliberately
  brighter, since this is the kind of defect no assertion on state can see (the truncation and the
  grid-row voids earlier in this project were both caught only by screenshotting the real window).
* Export at full resolution really re-reads the bundle rather than upscaling a 768 px thumbnail.
