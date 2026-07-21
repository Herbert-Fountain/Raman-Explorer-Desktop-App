# Raman Senescence App — UI Revision Checklist

> **⛔ SUPERSEDED — not a source of truth (2026-07-21).** These items describe the old matplotlib UI in
> `src/cell_explorer.py`, **deleted 2026-07-09** (commit `e2b4973`). No box was ever ticked, and the
> autonomous loop that consumed this file (`docs/superpowers/loops/`) was deleted on 2026-07-21. Some items
> were later satisfied independently in the napari app (e.g. the Help mode); the rest name widgets that
> do not exist. **Do not work this list.** Kept for provenance — deletion is the operator's call.

Source of truth. Work top-to-bottom. After each fix, verify via live UI (computer-use) and check the box.

---

## 1. Layout & Labeling — Center/Width Controls

- [ ] **[BUG]** Fix the slider labels being clipped by the left edge of the window — must be fully visible at all window sizes.
- [ ] Rename slider "Center (1/cm)" → **"Wavenumber (1/cm)"**.
- [ ] Rename slider "Width (1/cm)" → **"Summation Filter +/- (1/cm)"**.
- [ ] **[FEATURE]** Add inline numeric input boxes to the right of each slider for exact value entry.
- [ ] Keep all labels short, concise, capitalized.

## 2. Layout & Labeling — Mode/Channel Parameter Boxes

- [ ] Align the three parameter boxes inline with each other.
- [ ] Make all three box outlines the same height.
- [ ] Add horizontal spacing — leftmost box currently too close to slider right-edge.
- [ ] Rename "BF" → **"Bright Field"**.
- [ ] Rename "Dapi" → **"DAPI"** (keeping current stain identity, source TIFFs are `*_DAPI_*.tif`; flip to "Hoechst" only on user confirmation).
- [ ] **[BUG]** "Local BG" and "Scale Bar" toggles do nothing — make them functional.
- [ ] **[DECISION→DONE]** "Local BG" → renamed to **"Subtract Local Baseline"** with tooltip explanation.

## 3. Segmentation

- [ ] **[BUG/FEATURE]** Cell segmentation is under-merging — clumps register as single cells. Add accessible UI control to tune segmentation thresholds.
- [ ] Preserve click-to-select on Bright Field + Raman overlay (do not regress).

## 4. Band Explorer — Selected-Cell Spectra Plot

- [ ] **[FEATURE]** Make the grey window draggable along the spectrum (kept in sync with sliders/input boxes).

## 5. Overlay Image — Color Bar

- [ ] **[BUG]** Add a color bar/scale to the right-hand side of the BF + Raman overlay image.
- [ ] Label color bar with accurate units (arbitrary / normalized / absolute).
- [ ] Adequate spacing between color bar and Selected-Cell Spectra plot.
- [ ] **[FEATURE]** Dropdown to select colorscale theme.

## 6. Scatter Mode — Two-Band Scatter Plot

- [ ] **[FEATURE]** Click axis labels to change Wavenumber/Summation Filter values for that axis.
- [ ] **[FEATURE]** Axis dropdown options: **Cell Count, Cell Area, DAPI Intensity** (plus existing band parameters).
- [ ] **[FEATURE]** Flow-cytometry view options: histogram and density plot.
- [ ] **[FEATURE]** Gate drawing → corresponding cells selected/highlighted on BF + Raman overlay.
- [ ] **[BUG]** Fix "B Center" / "B HW" sliders overlapping the BF + Raman overlay image.
- [ ] **[DECISION→DEFERRED]** Remove "B Center" / "B HW" sliders ONLY after axis dropdown lands and proven redundant.

## 7. Heatmap Mode — Per-Cell Heatmap Plot

- [ ] **[BUG]** Remove blue rectangular artifact (band-window shading bleeding past data).
- [ ] **[DECISION→DONE]** Y-axis label → **"Cells, sorted by total integrated intensity in band window (top = highest)"**.
- [ ] **[FEATURE]** Bidirectional click: row → cell on overlay; cell on overlay → row outline.
- [ ] In-app documentation explaining how to read the heatmap (see §13).

## 8. PCA Mode — PCA + K-means Plot

- [ ] **[FEATURE]** Single-dot selection AND multi-dot gating; both directions of indication (overlay ↔ PCA scatter).
- [ ] **[FEATURE]** Axis selectable as any PC1 / PC2 / … / PCN.
- [ ] **[FEATURE]** User sets K value, clusters update live.
- [ ] **[FEATURE]** Toggle for quantitative clustering quality (silhouette score visible).
- [ ] **[FEATURE]** Auto-suggested defaults (e.g. optimal-K heuristic), still user-overridable.
- [ ] **[FEATURE]** Scree plot in the PCA view.
- [ ] **[FEATURE]** UMAP as additional embedding alongside PCA + K-means.
- [ ] In-app documentation: how PCA + K-means combine (see §13).

## 9. Bottom Histogram

- [ ] **[BUG]** Fix text on the left running into the plot.
- [ ] In-app documentation explaining what the histogram shows (see §13).

## 10. Pre-processing Settings (New Tab/Window)

- [ ] **[FEATURE]** Separate tab/window for pre-processing parameters:
  - [ ] Spectral cropping (user-specified wavenumber range).
  - [ ] Baseline correction algorithm choice.
  - [ ] Normalization method choice.
- [ ] Current values are defaults; user can change, save as new defaults, reset to original.

## 11. Save / Load & Export

- [ ] **[FEATURE]** Save/reload functionality for user state + settings.
- [ ] **[FEATURE]** Per-plot PNG export at high DPI.
- [ ] **[DECISION→DONE]** Export background default **white**, toggle for transparent.

## 12. Plot Aesthetic Customization

- [ ] **[FEATURE]** Plot styling controls:
  - [ ] Legend on/off + inside/outside.
  - [ ] Per-axis title and tick-label font size + padding.
  - [ ] Dot color on Scatter, PCA.

## 13. Help & In-App Documentation

- [ ] **[FEATURE]** Help tab/window explaining parameters, tools, functions.
- [ ] Help content covers at minimum: "Subtract Local Baseline", "Scale Bar", Per-Cell Heatmap (y-axis "intensity" definition), PCA + K-means combination, bottom histogram interpretation.
- [ ] Tooltips on controls in addition to the central Help.

---

## Decisions Made (recorded for traceability)

| Topic | Decision | Reasoning |
|---|---|---|
| "Local BG" | Renamed **"Subtract Local Baseline"** with tooltip explanation | Self-explanatory; matches `bands.band_integral` arg `subtract_bg=True, n_edge=4`. |
| Heatmap y-axis "mean" | Renamed to "total integrated intensity in band window" | Actual operation is `sum`, not `mean`. |
| B sliders keep/remove | Keep, defer removal | Want axis dropdown shipped + verified redundant first. |
| Export background | White default, transparent toggle | White is journal-default; toggle preserves overlay-in-Illustrator workflow. |
| Hoechst vs DAPI | Keep "DAPI" | Source TIFFs named `*_DAPI_*.tif`. Will flip on user confirmation. |
