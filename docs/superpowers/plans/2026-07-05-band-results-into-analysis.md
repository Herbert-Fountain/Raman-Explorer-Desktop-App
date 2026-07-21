# Wire banded results into the analysis engine — Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: executing-plans / subagent-driven-development. Steps use `- [ ]` tracking.

**Goal:** Make loading band results populate the analysis `art` (active source),
retaining per-point spectra, with a proof-of-life per-point overlay in the per-cell
spectrum viewer.

**Architecture:** Pure, tested ingest helper (`analysis_ingest.build_art_from_merged`)
maps a `MergedResult` (+ label mask + µm/px + preprocessor) → art-ready arrays.
napari is thin glue: `_load_band_results` stashes the result in shared `_state`;
`_maybe_autobuild` builds from it (precedence over the legacy `scan_path`).

**Tech stack:** numpy, scipy.ndimage, `preprocess.Preprocessor`, pyqtgraph, pytest.

Verified anchors (`src/napari_explorer.py`): `art` init 9845; `_build` 10763;
`_maybe_autobuild` 10855; `_explore_ops` 10872; `_select_cell` 10265; `spec_plot`
9638 / `_spec_curve` 9648; `_load_band_results` 4897; `_state`≡`_targeting_shared["state"]`
3742. `preprocess.Preprocessor`: `fit_transform(X,wn)` 245, `transform(X)` 197,
`wavenumbers_` 126. `MergedResult` (pointlist_results.py:50): `spectra, wavenumbers,
cell_ids, groups, point_spectra{(kind,cid):{sub:spec}}`.

---

### Task 1: Pure ingest helper + tests

**Files:** Create `src/analysis_ingest.py`, `src/test_analysis_ingest.py`.

- [ ] **Step 1 — failing tests.** `build_art_from_merged(cell_ids, wavenumbers,
  spectra, point_spectra, groups, labels, um_per_px, preprocessor)` returns a dict
  `{ids, wn, spectra, xs, ys, area, area_label, point_spectra, gate_group,
  n_unmatched}`. Tests (stub preprocessor = identity that sets `wavenumbers_=wn`,
  `fit_transform`/`transform` return X unchanged; tiny 6×6 int label mask with cells
  1,2):
  - ids/spectra/wn aligned; ids restricted to those present in `labels`; a
    `cell_id` absent from `labels` is dropped and counted in `n_unmatched`.
  - `xs/ys` = `center_of_mass` per id; `area` = pixel count, ×`um_per_px²` with
    `area_label="Cell Area (µm²)"` when `um_per_px` given, else px² label.
  - `point_spectra` = `{cid: {sub: transformed_spec}}` only for `kind=="cell"` and
    matched ids; preserved shape.
  - `gate_group` = `dict(groups)`.
- [ ] **Step 2 — run, expect fail** (`pytest src/test_analysis_ingest.py -q`).
- [ ] **Step 3 — implement** `build_art_from_merged`: coerce arrays; `matched =
  ids present in np.unique(labels)`; `pp.fit_transform(spectra_matched, wavenumbers)`
  → `spectra`, `wn=pp.wavenumbers_`; `center_of_mass(ones, labels, matched_ids)` →
  xs/ys; `bincount(labels.ravel())` → area (×umpp² if given); per-point: stack each
  matched cell's sub-point raw spectra, `pp.transform(stack)`, rebuild
  `{cid:{sub:row}}`; `gate_group=dict(groups)`. Pure (numpy/scipy only).
- [ ] **Step 4 — run, expect pass.**
- [ ] **Step 5 — commit** (`feat(analysis): pure band-results→art ingest helper`).

### Task 2: Stash MergedResult on load (rewire the dead `_state["targeted"]`)

**Files:** Modify `src/napari_explorer.py` `_load_band_results` (4897–4931).

- [ ] Replace the `_state["targeted"] = {...}` write with:
  `_state["band_results"] = res` and
  `_state["band_results_token"] = f"bandresults:{os.path.basename(list(paths)[0])}:{res.spectra.shape[0]}"`.
- [ ] Extend the saved `.npz` to also carry the per-point data (flatten
  `point_spectra` to arrays: `pt_cell_ids, pt_sub, pt_spectra`) so it round-trips
  offline. Keep the existing per-cell arrays.
- [ ] After a successful load, if Explore is already built, refresh it:
  call the Explore autobuild via a shared hook (add `_explore_ops["autobuild"]`
  call guarded by presence) OR rely on next Explore entry. (Simplest: call
  `_explore_ops.get("autobuild", lambda: None)()`.)
- [ ] **Commit** (`feat(analysis): load band results into shared state`).

### Task 3: Build `art` from band results (Explore side)

**Files:** Modify `src/napari_explorer.py` — `art` init 9845; new
`_build_from_band_results`; `_maybe_autobuild` 10855.

- [ ] Add to `art` init: `"point_spectra": None, "gate_group": None`.
- [ ] New `_build_from_band_results()` (Explore scope), mirroring `_build`'s tail:
  read `_state["band_results"]` + `labels` + `um_per_px` + `cfg`; call
  `analysis_ingest.build_art_from_merged(...)`; write results into `art` (incl. the
  two new keys); set `art["built_from"]=_state["band_results_token"]`; then the same
  refresh sequence as `_build` (reset `_sel`, clear groups/gates, `_set_mode_raman`,
  draw BF overview like `_build` does, `_redraw_bf_fills`, `_recompute_scatter`,
  status = "N cells from band results — click a cell…"). Log `n_unmatched` if > 0.
- [ ] `_maybe_autobuild`: add FIRST branch — `br = st.get("band_results")`; if `br`
  and `st.get("band_results_token") != art.get("built_from")` → `_build_from_band_results()`.
  Else fall through to the existing `scan` / `cells` branches (band results win).
- [ ] **Commit** (`feat(analysis): build art from band results with precedence`).

### Task 4: Expose per-point via `_explore_ops`

**Files:** Modify `src/napari_explorer.py` near 10883.

- [ ] `_explore_ops["get_point_spectra"] = lambda: art.get("point_spectra")`.
- [ ] **Commit** (`feat(analysis): expose per-point spectra accessor`).

### Task 5: Proof-of-life — per-point overlay in the per-cell viewer

**Files:** Modify `src/napari_explorer.py` — near `_spec_curve` 9648 and
`_select_cell` 10265.

- [ ] Add a curve pool: `_pt_curves = []` (after `_spec_curve` at 9648).
- [ ] In `_select_cell`, after setting `_spec_curve`: clear `_pt_curves`
  (`spec_plot.removeItem` each), then if `art.get("point_spectra")` has `cid`, plot
  each sub-point spectrum as a faint curve (tab10 palette, width 1, alpha ~110) via
  `spec_plot.plot(art["wn"], spec, ...)`, append to `_pt_curves`; keep `_spec_curve`
  (the mean) drawn last/bold on top. No per-point data → pool stays empty (area-scan
  mode unaffected).
- [ ] `py_compile` + offscreen widget smoke (build a PlotWidget, add/remove pooled
  curves) to confirm the API.
- [ ] **Commit** (`feat(analysis): overlay per-point spectra for the selected cell`).

### Task 6: Tag the legacy area-scan path

**Files:** Modify `src/napari_explorer.py` — `_build` scan branch (10771–10844),
`_parse_scan` (9848), scan-load action (9372).

- [ ] Add `# REMOVE-LATER(2026-07-05, pilot area-scan pipeline superseded by band
  results): <what> / unwire: <who references scan_path; safe removal order>` at the
  scan-mode entry in `_build`, `_parse_scan`, and the "Load Raman scan" action.
  **No behaviour change** — tags only.
- [ ] **Commit** (`chore: tag legacy area-scan pipeline REMOVE-LATER`).

### Task 7: Research notebook + final review

- [ ] Add a dated `RESEARCH_NOTEBOOK.md` entry: the connection, preprocessing
  consistency (per-cell = preprocessed mean vs per-point = preprocessed individuals),
  the cell-id join validity guard, and verification.
- [ ] Adversarial review workflow over the whole change (correctness of the ingest
  mapping, `built_from` precedence, no `art["spectra"]` reshape, viewer overlay
  lifecycle, cell-id/label join guard). Fix confirmed findings.
- [ ] **Commit** notebook with the code.

## Self-review

- Spec coverage: adapter (T1–T3), per-point key + accessor (T3–T4), proof-of-life
  (T5), legacy tag (T6), notebook (T7) — all covered.
- Types consistent: `build_art_from_merged` return keys match what `_build_from_band_results`
  writes into `art` and what the viewer reads (`point_spectra`).
- Risks addressed: new `art` key (not reshaping `spectra`); `built_from` token
  precedence; label-join guard with `n_unmatched`; overlay adds curves only.
