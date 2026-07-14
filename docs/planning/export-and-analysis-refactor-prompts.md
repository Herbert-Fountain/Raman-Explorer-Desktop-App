# Session prompts — export unification + co-primary de-duplication + acquisition split

Three ready-to-paste session prompts for review findings **D1**, **D2**, **D9** (see
`docs/planning/EXTERNAL_REVIEW_2026-07-13.md`). Each is self-contained. All three are
grounded in current code (verified 2026-07-14), not the review's paraphrase.

**Suggested order & independence**
- **D1 first** — it extracts the pure export planner, which already removes the biggest
  chunk of logic from the `AcquisitionMixin`, so it does part of D9's job.
- **D9 next** — finish splitting the mixin once D1 has carved out the export planner.
- **D2 anytime** — independent (analysis layer, different files); safe to run in parallel.

**Shared guardrails (apply to all three)**
- These are science-behavior-adjacent paths. Any change to *which spectra/cells enter a
  result* needs a dated, prose `RESEARCH_NOTEBOOK.md` entry (motivation / what / the
  methodological decision / how verified), committed **with** the code.
- Prefer pure, Qt-free functions with co-located `test_*.py`; REUSE existing helpers,
  don't reinvent. **Mutation-test** every new guard (prove it goes RED on the bug it
  guards). Probe with **distinct** values (equal values hide wrong bindings).
- Run the fast suite (`pytest src`) **and** the GUI golden
  (`RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py`); then run the dual-lens adversarial
  review on the diff and re-run after fixes.
- Behavior-preserving refactors are verified by static proofs + fast suite + adversarial
  review, not a new golden (keep goldens few).

---

## PROMPT 1 — D1: Unify the WITec coordinate export into one gated planner

### Context (verified against current code, 2026-07-14)
The app has MULTIPLE point-list export paths in
`src/raman/targeting/targeting_acquisition.py`, and they do not agree:

- `_export_gated_targets` (line 504) — the MODERN planner (gate-panel / Explore FL-gate
  "Export targets" button). Applies, in order: landmark-hull trust-region clip
  (`convex_hull_polygon` + `cells_inside_hull`, 553-556) → `resolve_gates` →
  `cap_gate_targets` → N points/cell (`_sample_points_for_cell`, 615) → focal-plane tiling
  (`assign_focal_tiles`, 592) → blank interleave. Point names: `c{id}_p{k}`.
- `_on_run` mosaic branch (820-891) — the LEGACY planner ("Run pipeline" when a mosaic
  segmentation exists). Applies `resolve_gates` + `cap_gate_targets` (833-838) but NO hull
  clip, NO points/cell (centroid only), NO tiling. Point names: `cell{id}`. It `return`s at
  891 — the hull code at 921 is the SEPARATE single-image branch and never runs for mosaic.
- `_export_one_band` (~line 346) — the banded per-focal-band export; DOES clip to hull.
- `_export_remaining` (1565) — re-serializes the not-yet-measured rows of an existing
  point-list file; its parser expects `c{id}_p{k}` names (comment at 1583-1585).

CONSEQUENCE: which button the operator clicks changes which cells the laser visits (the
hull clip drops cells outside the fiducials; the legacy path keeps them and would
extrapolate the fit past the outer landmarks), how many points per cell are collected,
whether files are focal-tiled, AND the point-name scheme — the last of which may already
make Run-pipeline-mosaic exports incompatible with `_export_remaining`/merge. Treat the
modern `_export_gated_targets` behavior as canonical.

### TASK 0 — Characterize before changing anything
Do NOT refactor yet. First PROVE the current behavior with a characterization test on the
real fixture (`data/targeting/fixtures/band_09_result.csv` + `point_list_band_09.csv`, a
real 10-cell subset). For one gating state, drive each export entry point and record: the
exported cell/point set, point names, whether the hull clip fired, points/cell, tiling.
Confirm (or correct) that Run-pipeline-mosaic and the gate-panel path disagree, and write
down EXACTLY how. Report findings before touching production code.

### STAGE 1 — Single source of truth (correctness fix; behavior-preserving where paths should already agree)
1. Extract one PURE, Qt-free function into a new module (e.g.
   `src/raman/targeting/targeting_export.py`) or extend `pointlist_export.py`:
   `plan_gated_targets(cells, hull, gates, transform, *, npts, tile_um, blanks) -> TargetPlan`
   It owns, in the modern order: hull clip → resolve_gates → cap_gate_targets → N
   points/cell → focal tiling → blank interleave. REUSE existing pure helpers —
   `landmarks.convex_hull_polygon`/`cells_inside_hull`, `fl_channels.resolve_gates`/
   `cap_gate_targets`, `registration.apply_similarity`, `_sample_points_for_cell`,
   `pointlist_export.assign_focal_tiles`, the blank-interleave — do NOT reinvent them.
2. Return a structured `TargetPlan` (target list PLUS a summary: matched /
   dropped-outside-hull / gate-excluded / points-per-cell / tiles / blanks / total spectra).
   The file is `TargetPlan` serialized; any preview is `TargetPlan` summarized. Never compute
   the preview independently — that recreates the divergence one layer up.
3. Route `_export_gated_targets` and the `_on_run` mosaic branch through it (and the
   banded/remaining paths where applicable). Standardize point names on `c{id}_p{k}` so
   downstream merge/`_export_remaining` parse them. This chips at the 1,868-line
   `AcquisitionMixin` (finding D9).
4. The ONLY intended behavior CHANGE: Run-pipeline (mosaic) now also clips to the hull,
   emits N points/cell, and tiles — i.e. it measures the same cells as the gate panel. This
   changes which cells get measured → SCIENCE-behavior change (RESEARCH_NOTEBOOK entry; note
   that prior Run-pipeline exports may have targeted extrapolated cells and may need re-export).

### STAGE 2 — Single-button UX with a live preview (AFTER Stage 1 is reviewed)
5. Collapse to one "Export WITec coordinates" button with a live preview rendered from the
   SAME `TargetPlan` (summarized), updating as the user gates. Preview: band/scope; gate name
   + ranking metric + thresholds; top-K/bottom-K cells; points/cell; blank count; a
   trust-region line (matched / dropped-outside-hull / exported); total spectra. State edge
   cases, don't swallow them: gate selects more cells than exist (export available, say so);
   clip drops everything (block export, explain); nothing gated ("all cells in band"); zero blanks.
6. Confirm-on-surprise: if the clip dropped/moved anything, require explicit confirmation
   before writing.
7. Provenance: write the plan summary into the export as a header/sidecar manifest — band,
   gate name + thresholds, ranking metric, fiducial set, counts before/after clip, pts/cell,
   tiles, timestamp + git commit (dirty-aware).

### Answers to the open questions (already resolved from code — do not re-ask)
- WHAT DOES "RUN PIPELINE" DO BESIDES EXPORT? A lot — keep it. `_on_run` (706) does the
  landmark fit (`fit_pixel_to_stage`) with an RMS-residual ABORT threshold, per-landmark
  residual logging, edge-width sanity, axis-flip detection, and publishes `um_per_px` /
  derives `pixel_size_um` from the fit (used for cell-area filtering AND Explore's Cell Area
  axis). With NO mosaic it runs the single-image ROI + Cellpose segmentation path (893+).
  So SPLIT "fit/process" from "export": route only the export through the unified planner;
  preserve the fit, RMS abort, calibration publish, and single-image segmentation path.
- OFF-CELL / BACKGROUND STRATEGY? There is NO off-cell auto-sampling. "Blanks" are
  USER-PLACED points (`_state['blank_px']`/`blank_ids`, hand/auto-picked in Targeting Setup),
  converted by `targeting.build_blank_targets` and interleaved. Preview says "N blanks placed."
- RANKING METRIC FOR TOP/BOTTOM CELLS? `cap_gate_targets`'s "extremes-of-fluorescence" rule:
  the lowest gate band keeps its LOWEST-FL cells, every higher band keeps its HIGHEST-FL
  cells, capped per group's optional integer `limit` (0/absent = no cap); cells missing the
  readout sort last. NOTE: a comment at 834-838 claims the gate cap was ALREADY aligned across
  the two paths — verify that in Task 0.

### Decisions to make (genuine forks — surface, don't guess)
- Combined labeled file vs one file per target group (both exist today; pick the default).
- Default points/cell and focal-tile behavior for the unified Run-pipeline export (recommend
  adopting the gate panel's richer behavior wholesale).
- Whether Stage 2's single button replaces or coexists with "Run pipeline" initially.

### Acceptance criteria
- Exactly one whole-population coordinate-planner (`plan_gated_targets`); all export entry
  points delegate to it; point names unified on `c{id}_p{k}`.
- Characterization + unit + property + equality tests pass; the hull-clip guard mutation goes RED.
- A test asserts preview counts == written-file counts for any gating state; a property test
  asserts NO target in file or preview lies outside the fiducial hull; a test asserts all
  export entry points produce the SAME target set for the same inputs.
- Removing/renaming "Run pipeline" drops NO non-export behavior (fit, RMS abort, calibration
  publish, single-image segmentation preserved).
- `RESEARCH_NOTEBOOK.md` entry committed; fast suite + GUI golden green.

---

## PROMPT 2 — D2: Extract the duplicated co-primary raw-spectra join into one pure function

### Context (verified against current code, 2026-07-14)
The block that builds the truly-RAW arm of the co-primary permutation/correlation test is
duplicated across THREE worker-thread `_compute` closures, and — despite comments claiming
they are "identical" — they have DRIFTED:

- `group_stats_panel.py:216-242` — id→row map over `br.cell_ids` → `br.spectra[_rows]` →
  `background.subtract_background` (if `_bgv`) → `searchsorted` crop of the raw wavenumber
  axis to the preprocessed window. Crop **guarded** by `if _raw_wn_full.size and _wn_a.size:`
  (234); else falls back to the uncropped raw. No try/except.
- `ask_panel.py:180-198` (`_ask_run_compare`) — the SAME block; **guarded** by
  `if raw_wn_full.size and wn_a.size:` (189); else uncropped. No try/except. Comment (178)
  claims "so the two paths are identical."
- `ask_panel.py:361-381` (`_ask_run_correlate`) — the SAME block BUT with **no size guard**
  (the `searchsorted` at 374-375 is unconditional) AND the WHOLE block wrapped in
  `try/except → res_raw=None` (368-381). Comment (359) claims "identical searchsorted crop."

So on an empty/degenerate raw wavenumber axis, compare/group-stats proceed with the
uncropped fallback while correlate silently degrades to `res_raw=None` — a real divergence
in the code that decides which raw spectra feed the headline result and the saved provenance.
Because each copy lives in a nested Qt closure, none of it is unit-testable today.

### Task
1. Extract ONE pure, Qt-free function (numpy-only), e.g. in `raman/analysis/group_stats.py`
   or a new `raman/analysis/coprimary.py`:
   `raw_coprimary_matrix(br, cell_ids, wn_window, background) -> (raw_X, raw_wn) | None`
   It does the id→row join (returns `None` if any id is missing — do NOT silently mispair),
   the optional background subtraction, and the `searchsorted` crop to `wn_window`. Decide
   ONE canonical behavior for the empty-axis edge case (recommend: explicit `None` + a
   surfaced status, not a silent uncropped fallback that changes the reported window) and
   apply it everywhere.
2. Replace all three closures with a call to it. Each caller keeps only its own test
   (`permutation_test` for group-stats/compare, `spearman_perm` for correlate) — the SHARED
   part is the join+background+crop, not the test.
3. Unit-test the pure function: id-join miss (→ None), empty raw axis, crop-boundary
   (searchsorted lo/hi edges), background-length mismatch. Mutation-test the id-join-miss
   guard (prove it goes RED if the miss is ignored).
4. Fix the now-false "the two paths are identical" comments (or delete them — the shared
   function makes them true by construction).

### Why it matters
This selects which spectra become the headline RAW co-primary result and the saved
provenance for the paper. A crop off-by-one or a `band_results`/wn-axis edge case is a
wrong-but-plausible significant-wavenumber set, and today it must be found and fixed in three
already-inconsistent places. This is the one science path in the analysis layer left
untestable — the rest of the module is pure and tested; make this match.

### Acceptance criteria
- One pure `raw_coprimary_matrix` (or equivalent); all three closures call it; the empty-axis
  behavior is identical across the three paths.
- Unit tests cover id-miss / empty-axis / crop-boundary / background-mismatch; the id-miss
  guard mutation goes RED.
- Numbers are byte-identical to today for the normal (non-degenerate) case — prove it with a
  characterization test on the real band-09 fixture before and after. (No RESEARCH_NOTEBOOK
  entry needed IF numbers are unchanged in the normal case; add one if you change the
  empty-axis behavior, since that changes a reported window.)
- Fast suite + GUI golden green.

---

## PROMPT 3 — D9: Split the AcquisitionMixin junk drawer along its real seams

### Context (verified against current code, 2026-07-14)
`src/raman/targeting/targeting_acquisition.py` is 1,868 lines — `class AcquisitionMixin`
(line 17, ~53 methods) — one of the largest modules in the repo. "Acquisition" here bundles
at least FIVE unrelated concerns glued only by shared `self._state`:
- Focal-band planning: `_compute_band_plan`, `_export_one_band`, `_refresh_band_list`,
  `_on_compute_bands` (1631), `_on_export_remaining` (1597), band overlay/highlight.
- Gated export (3 variants): `_export_gated_targets` (504), `_on_run` (706),
  `_export_remaining` (1565) — each with its own nested export closures.
- Blank placement: `_build_blank_targets` (152), `_live_band_blanks` (184).
- Coverage-scan ingestion: `_load_scan_file`, `_apply_scan_from_path`, `_load_band_result`.
- Acquisition-time estimate UI: `_update_acq_estimate`, `_acq_make_table`.

A change to band planning sits next to CSV-export closures and coverage-overlay refresh, so
the blast radius of any edit is the whole 1,868-line file. The duplicated export logic (D1)
is a direct symptom of this crowding.

### Preconditions / sequencing
- Do D1 FIRST. Extracting `plan_gated_targets` already pulls the export planning logic out of
  the mixin, so D9 becomes "split what remains" rather than "untangle export too."
- This is a structural, BEHAVIOR-PRESERVING refactor. Note the architectural hazard flagged
  in the review (D6/D11): these mixins share one mutable `self` blob with an implicit
  ~120-attribute contract (attributes assigned in `targeting_window.open()`, read here) and
  no declared interface. Do NOT change behavior; only relocate.

### Task
1. Split along the five seams above into cohesive units. Prefer, per the review's D6
   direction, a real constructed object per subsystem with a DECLARED dependency list (or at
   least a `@dataclass`/`typing.Protocol` describing the widgets/state each needs) over
   another bare mixin sharing the blob — use `targeting_geometry.py` / the instrument driver
   as the reference style. At minimum, move each seam into its own mixin/module so the file
   drops well under the length ratchet.
2. Push any remaining pure math (band planning geometry, coverage classification, acq-time
   estimate) into Qt-free helpers with co-located tests, following the `cell_*`/
   `targeting_geometry` pattern. Keep only signal/slot wiring in the window layer.
3. Guard the implicit contract: add (or extend) an AST/symtable check that every `self._X`
   READ in a targeting mixin has a corresponding `self._X =` assignment somewhere in the
   class hierarchy — the analogue of `test_no_dangling_globals.py`, which the review (D11)
   flagged as a missing guard for exactly this refactor family. Prove it goes RED by deleting
   one assignment.

### Why it matters
For a solo-to-small-team project that keeps growing features (nucleus editing, subgating, ML),
the absence of a declared seam between the UI shell and its subsystems is the single biggest
brake on safe change. File sizes fell in the last refactor; coupling didn't. This finishes
the job on the heaviest remaining module.

### Acceptance criteria
- `targeting_acquisition.py` split into cohesive units; each new unit has a declared
  dependency surface (dataclass/Protocol or constructor args), not just shared `self`.
- Behavior byte-identical: full suite + GUI golden green; the `self._X` read/assign guard
  passes and mutation-goes-RED on a deleted assignment.
- Longest-function and file-size metrics do not regress (`test_codebase_metrics.py`).
- No RESEARCH_NOTEBOOK entry required (no science change) — but confirm via the dual-lens
  adversarial review that no export/band-planning behavior shifted.
```
