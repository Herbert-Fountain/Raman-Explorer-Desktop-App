# Slide-to-stage calibration on a well slide — what already exists, and three measured findings

Herb asked whether one well's calibration can serve all the wells, and whether there is a better approach
than the app's. He also chose his method: click sub-features on cells in the **corner wells** and type the
WITec stage coordinates.

## 0. First, a correction to my own review

I drafted a review recommending four things — fit a similarity rather than an affine, report a
leave-one-out error instead of the fit residual, keep a convex-hull trust region, and cross-check the
scale. **All four are already implemented**, and reading the code before presenting the review is the only
reason this document is not a list of features the app has had for months:

| recommendation I was going to make | where it already lives |
|---|---|
| fit a 4-DOF similarity, not an affine | `raman.imaging.registration.Similarity` — a closed-form complex least-squares fit |
| use the affine only as a diagnostic | `raman.imaging.landmark_fit.affine_gain_um` |
| report leave-one-out, not in-sample residual | `landmark_fit.loo_residuals_um`, gated by `landmark_max_loo_residual_um` |
| keep a convex-hull trust region | `raman.core.landmarks.convex_hull_polygon` / `cells_inside_hull` |
| cross-check the scale | `landmark_fit.verify_inherited_scale` |
| start from four corner landmarks | `landmarks.default_corner_landmarks()` |

So the answer to "is there a better approach" is mostly **no — the approach is already the good one**. What
follows are three things that are genuinely open, two of them measured on the real culture array.

## 1. Can one calibration serve every well? Yes, and the condition is worth stating

The slide is rigid and the bright field is one stitched frame, so a single similarity — isotropic scale,
rotation, translation — maps image pixels to stage coordinates everywhere on it. A well is just a region of
that plane; nothing in the map is per-well. The condition is that the pixels really are **one rigid frame**:
one export rather than two sessions stitched afterwards, the slide not moved between landmark points, and
the stage reporting the axes it actually moves along. State it, because it is the thing that can fail.

Corner wells are the right choice, and the reason is the trust region rather than the fit. Inside the hull
of the landmarks the fit interpolates; outside, an angular error is multiplied by the lever arm. Landmarks
clustered in one well would leave every other well outside the hull, ~20 mm away, where a 0.1° error is
**35 µm** — comparable to a cell. Corner wells put every other well inside.

## 2. 🔴 WHERE in the corner well you click matters more than which wells you use

Measured on the culture array's 3,544 segmented cells, with the app's own hull code:

| landmarks placed at | cells inside the hull |
|---|---|
| the **centres** of the four corner wells | **38.2%** |
| half-way to those wells' outer edges | 66.5% |
| **0.85 of the way to the outer edge** | **79.2%** |
| right at the outer edge | 84.0% |
| four corners **plus both mid-row edge wells**, at 0.85 r | 80.5% |
| six wells along the top and bottom rows, at 0.85 r | 81.5% |

The corner wells are ~3 mm across, and a hull drawn through their *centres* cuts through the wells
themselves — including the corner wells' own cells. **Clicking a cell near the outer edge of each corner
well more than doubles the coverage**, from 38% to 79%, while adding two more landmark wells buys about one
percent. The instruction to the operator is therefore not "use the corner wells" but "use a cell in the
**outer** part of each corner well".

## 3. 🔴 The strict in-or-out hull rule is too strict for a well slide

Even with ideal placement, 21% of cells fall outside the hull and `cells_inside_hull` would discard them.
So the question is how badly those cells are actually extrapolated:

* the hull spans 25,593 px; cells outside it lie a median of **1.14%** and at most **3.67%** of that span
  beyond the boundary;
* extrapolating that far inflates the landmark error by the same fraction, which is **scale-free**: if
  leaving one landmark out misses by 3 µm, the worst cell on the slide gets an extra **0.22 µm**; at 10 µm
  it gets an extra 0.73 µm.

**The rule discards one cell in five to avoid a sub-micron error.** For a well slide it should be replaced
by a predicted-error test — extrapolation distance as a fraction of the hull span, times the leave-one-out
residual, judged against the operator's existing accuracy requirement — rather than a binary in/out. The
app already computes both quantities, so this is a change of decision rule, not new machinery. Keep the
hard rule for genuinely distant targets; nothing here argues for extrapolating across the slide.

(The µm figures above assume ~0.93 µm/px, since this slide carries no pixel size. The **ratios** do not
depend on that, and the ratios are what the argument rests on.)

## 4. A cross-check the app does not yet have: the wells are a ruler

`verify_inherited_scale` compares one transform's scale against another's. Nothing compares the fitted
scale against the **slide's own geometry** — and now that the detector measures a well's radius to within
1.6%, a 6 mm well is an independent ruler that is already on screen.

If the landmark fit's µm/px and the well-diameter µm/px disagree by more than a few percent, one of them is
wrong, and the likeliest cause is a typed stage coordinate — a unit confused between µm and mm, a dropped
sign, or the Unicode-minus and decimal-comma paste hazard this project has already been bitten by. The
check costs nothing because both numbers are in hand, and it catches exactly the class of error that the
leave-one-out residual cannot: a *consistent* mistake across all four landmarks moves the fitted scale
without raising the residual at all.

This is the one genuinely new piece of calibration work, and it should be built.

## 5. Open questions for Herb (defaults chosen, not blocking)

* **Does the WITec stage report µm or mm, and with which sign convention?** Default: accept either, infer
  the unit from the magnitude, and show what was inferred for confirmation rather than assuming.
* **Is Z part of this?** Default: no. Z stays with the existing per-cell focal banding; mixing a focus
  surface into a lateral fit lets focus error masquerade as lateral error.
* **How many landmarks per corner well?** Default: one. Two points in the same well are ~3 mm apart and add
  far less than a point in another corner — and the measurement in §2 says the gain is about one percent.
