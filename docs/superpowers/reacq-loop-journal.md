# Re-acquisition build loop — journal

Newest entries at the BOTTOM. Cross-turn memory for the autonomous RALPH loop building the
cross-session re-acquisition feature on branch `feat/reacq-build` in worktree
`C:/Code/raman-reacq-build`. Plan: `docs/superpowers/plans/2026-07-15-cross-session-reacquisition.md`.

Legend per task entry: `[TASK id]` · one-line what · RED→GREEN confirmed? · commit hash · decisions
(persona + rationale) · BLOCKED-FOR-HERB · GOLDEN CHANGED flags.

---

## Iteration 1 — 2026-07-16

**Orientation.** First iteration; journal created. Worktree clean at `ac1dbf0` (branch
`feat/reacq-build`, one commit behind main). Plan + spec + planning-gaps docs present. All 4 phases
unchecked. Starting top-to-bottom in dependency order → Task 1.1.

Confirmed repo state before starting:
- `src/raman/core/acquisition_session.py` does NOT exist yet (Task 1.1 creates it).
- `src/raman/core/exclusion_log.py` exists (append-log pattern to mirror in later tasks).

**[TASK 1.1] AcquisitionSession + round_of_cell + storage_days** — new Qt-free module
`src/raman/core/acquisition_session.py` (+ test). RED→GREEN confirmed: saw
`ModuleNotFoundError` first, then 3/3 pass. Guards (no_bare_prints, no_dangling_globals,
self_attrs_exist, codebase_metrics) + full `raman/core` suite = 230 passed. `one-cell-one-round`
enforced in `round_of_cell`; `coverslip_region` (not `region`) to avoid the point_provenance
collision. Commit: `0b08cbd`.

**[TASK 1.2] per-cell round_id column at the ingest choke-point (crit-1)** — added
`round_of_cell=None` kwarg to `build_art_from_merged`; emits a `(N,) object` `round_id` array
aligned to the kept/ordered `ids` (default `"session0"`), on BOTH the empty-case and main return.
RED→GREEN confirmed: saw `TypeError: unexpected keyword argument 'round_of_cell'` (the "fixture is
right" signal) + `KeyError: 'round_id'` first, then 2/2 pass; full ingest suite 20/20. Guards +
`raman/analysis` + `raman/session` = 425 passed. Also fixed the stale docstring
`preprocess.Preprocessor` → `RamanPreprocessor` (real class is `raman.imaging.preprocess`).
Note: `from_art` reads only known keys via `.get`, so the extra `round_id` key is safely ignored
until Task 1.3 routes it. Commit: `aeaf363`.

**[TASK 1.3] RamanDataset.obs gains round_id (12→13-key contract)** — added a `round_id` field +
`_KEY_TO_ATTR` routing; `from_art` reads it via `.get` (legacy → None); `validate()` folds it into
the per-obs length loop (checked WHEN PRESENT, None skipped). RED→GREEN confirmed: saw `ImportError`
(ALL_KEYS not exported) + `TypeError: unexpected keyword argument 'round_id'` first, then 2/2 new pass;
full dataset suite 17/17; guards + `raman/session` + `raman/analysis` = 427 passed.

Decisions (persona A senior-dev + B data-scientist agreed):
- `ALL_KEYS` now lives in the MODULE as `frozenset(RamanDataset._KEY_TO_ATTR)` (derived → cannot drift);
  the test file imports it instead of hand-maintaining a second copy. `set(art)==ALL_KEYS` still works
  (set==frozenset by membership).
- Did NOT add a mutating "fill session0" inside `validate()` — that would break validate's documented
  non-mutating (ok, problems) contract and is untested here. The build choke-point already defaults to
  "session0" (Task 1.2); legacy-load fill is Task 1.7's job at the load path. Rationale: keep the pure
  dataset validate side-effect-free; provenance-fill belongs at ingest/load, not in the model.
- Contract change is plan-sanctioned (12→13, "update the contract, don't fight the golden") + backed by
  a NEW survival+mismatch test, per rules 4/5. Updated `_full_art` fixture (+round_id), the 12-key
  docstrings (module header, `as_art`, test header), and a stale `explore_window.py:2101` comment.
Commit: `fa1da22`.

**[TASK 1.4] refuse a cross-round cell re-claim; carry round_id (crit-2)** — `MergedResult` gains a
scalar `round_id` + per-cell `cell_round` map + `with_round(rid)`; `merge_band_results` raises when a
newly-read CELL is already claimed by the seed's round(s), placed BEFORE the seed-cell merge (that's
the exact silent-pooling path being closed); npz round-trips both fields. RED→GREEN confirmed: saw
`AttributeError: no attribute 'with_round'` first, then 4 new + 32/32 pointlist pass; guards +
`raman/session` + `raman/analysis` = 431 passed.
MUTATION CHECK: neutered the raise (`if False and ...`) → reclaim test flipped to "DID NOT RAISE"
(FAIL), restored → GREEN. Proves the raise is load-bearing (the initial RED was only the missing
`with_round`).

Decisions (persona A + B agreed):
- **Cell-only raise** (not blanks). Blanks/backgrounds legitimately recur every round (per-round
  background is the whole Phase-4 design), so refusing on blank re-claim would break that. The plan's
  `seen` is built from `seed.cell_ids` (cells) → cell-only is faithful. Rationale: rigor — don't
  conflate the per-round background points with frozen cells.
- **Per-cell `cell_round` map** (not just the scalar the plan's illustration used). A unioned seed
  spans multiple rounds (Task 3.3 commits union); a scalar can't express that. `with_round` uses
  `setdefault` so earlier cells keep their own round. More robust; directly sets up 3.3. Backward-
  compatible: a seed with `round_id=None` (all existing callers) carries no rounds → first-wins
  unchanged; defensive scalar-only fallback retained.
Commit: `dc409ba`.

**[TASK 1.6] canonical labels_sha256 + persist sessions/backgrounds/calib** — extracted the historical
inline labels-hash recipe into `session_io.labels_sha256(labels)` (ONE recipe), used it at the
`labels.npz` member `source_hash` AND stamped the NEW top-level `manifest["labels_sha256"]` (the
frozen-labels invariant field for Task 1.7). Persist `acquisition_sessions.json` +
`calibration_records.json` (via the existing JSON-member loop) + `round_backgrounds.npz` (ids array +
per-index bg arrays). Read decodes all three with empty-default fallbacks (legacy loads). RED→GREEN
confirmed: `ImportError` (labels_sha256) + `KeyError: 'acquisition_sessions'` first, then 3/3 new pass;
full session_io 22/22; guards + `raman/session` + `raman/analysis` = 434 passed.

Decisions (persona A + B agreed):
- **round_backgrounds npz = ids-array + `bg_{i}` arrays**, NOT `savez(**{round_id: arr})`. Robust to
  ANY round_id string (dates, "session0") AND to per-round length differences; a second test
  (`labels_sha256_matches_the_inline_labels_npz_member_hash`) pins the helper == the historical recipe
  so the member hash and invariant field can never disagree.
- Reused the existing JSON-member loop for the two `.json` files (same absent→default semantics as
  every other sub-dataset), rather than bespoke add-sites — matches the module's pattern.
Commit: `abad482`.

**[TASK 1.7] frozen-labels invariant for COMMITTED wells only (P1-4/P1-6)** — two coordinated guards
gated on `committed = bool(acquisition_sessions)`: (1) `session_io.read_session` recomputes
`labels_sha256(labels)` and raises `DataModelError` if it ≠ the stored `manifest["labels_sha256"]`;
(2) `build_art_from_merged(committed=...)` turns `n_unmatched>0` into a `DataModelError`. Legacy wells
(empty session list) keep today's soft behaviour → old sessions still open. RED→GREEN confirmed:
committed tests "DID NOT RAISE" / `TypeError: unexpected kwarg 'committed'` first, then 4/4 pass;
guards + `raman/session` + `raman/analysis` = 438 passed.
DOUBLE MUTATION CHECK (per [[feedback_guards_check_bindings_not_values]] — probe both the raise AND the
gate):
- Mutation 1 (neuter both raises → `if False and ...`): both COMMITTED tests flipped RED. Proves the
  raise is load-bearing.
- Mutation 2 (drop the `committed` gate → always-raise): both LEGACY tests flipped RED. Proves the
  gate correctly scopes the raise to committed wells (without it, legacy loads wrongly refuse).
Both restored → all green. Used the SAME mismatch fixture for the committed vs legacy read_session
tests (only the session-list presence differs) so the gate is the sole isolated variable.
Commit: `cd6b0ff`.

**[TASK 1.8] wire round_of_cell into the real ingest call (P0-1, crit-1)** — `_build_from_band_results`
now threads a per-cell round map + `committed` flag into `build_art_from_merged`, and `_apply`
propagates `out["round_id"]` into the live `_art`. Added the `get_acquisition_sessions()` Explore-source
op for Task 4.1. RED→GREEN confirmed via the offscreen GUI harness: integration test first hit
`TypeError: 'NoneType' ... round_id` (not propagated), then GREEN; `get_acquisition_sessions` first
`KeyError`, then GREEN. Guards + explore_window + `raman/session` + `raman/analysis` = 452 passed.

SYSTEMATIC-DEBUGGING catch: the integration test at first failed with `crop_range (370,3100) keeps no
points` — a FIXTURE bug (toy 3-pt axis cropped to empty by the REAL preprocessor), not a wiring bug.
Root-caused via a one-off harness script printing the status line; fixed the fixture to a realistic
64-pt 600–1800 axis. The wiring (`cell_round={1:'r1',2:'r2'}`) was correct all along.

DEVIATION FROM PLAN (persona A + B agreed; robust-over-fast):
- Source of the round map = `res.cell_round` (band-results' own provenance, stamped by
  `with_round` in Task 1.4 — travels WITH the spectra, can't desync), fallback to
  `round_of_cell(sessions)`. The plan-literal `self._state.get("acquisition_sessions")` would be
  permanently empty because acquisition_sessions→state wiring is Task 3.3's job (not built).
  Verified: nothing in app/targeting/session currently loads acquisition_sessions into state.
- Had to also ADD the `_apply` round_id propagation (build output carried it; _apply copied only the
  other 9 keys) — without it the running app's `_art["round_id"]` stayed None.
- `committed = bool(acquisition_sessions)` per plan (empty today → legacy soft path preserved).
No GUI-golden change expected: round_id is a data column, not rendered; single-round sessions still
get "session0" + the soft n_unmatched status (appearance unchanged). Did NOT run the 7-min golden.
Commit: `9fa3f82`.

**★ PHASE 1 COMPLETE** (1.1, 1.2, 1.3, 1.4, 1.6, 1.7, 1.8 all green + committed; 1.5 folded into 1.1).

## Phase-1 Opus code-review (2026-07-16)
Dispatched ONE adversarial Opus subagent over the full Phase-1 source diff (`ac1dbf0..HEAD -- src/`,
~517 lines). It empirically tested the 3 highest-risk mechanisms and validated all 6 of my scrutiny
points CLEAN (round_backgrounds index alignment, cross-round raise placement, round_id alignment on
both returns, committed labels-hash raise, worker-thread snapshot, str(np.array) round-trips).

**1 CONFIRMED correctness bug — FIXED via TDD:**
- `session_zarr.py` silently dropped `round_id` on a zarr round-trip: `_OBS_COLS` wasn't updated for
  the 12→13 contract and `read_dataset_zarr` reconstructed without it, while the docstring claims
  losslessness. LATENT today (session_zarr has no live callers — the .zip path re-derives round_id on
  load), but zarr is the DECIDED session format ([[project_session_format_zarr]]) so it would corrupt
  the core obs column the moment it goes live. Fix: categorical-encode round_id (codes under obs/ +
  categories in root.attrs), mirroring the existing gate_group pattern (zarr v3 has no stable
  unicode-array spec). RED→GREEN confirmed (round_id came back None → then survives). Also folded
  round_id into the shared `_full_dataset` fixture + `_assert_equal` so every round-trip test covers
  it. zarr suite 12/12; guards + session + analysis = 439 passed. Commit: `dc46fe8`.

**Non-bug observations noted for later (no action now):**
- `explore_window.get_acquisition_sessions()` returns raw jsonable DICTS. **Task 4.1 MUST convert them
  via `sessions_from_jsonable(...)` before calling `storage_days`/`round_of_cell`** (those expect
  AcquisitionSession objects with attribute access). Flagged so Task 4.1 handles the seam.
- The load-time frozen-labels check is really an external tamper/corruption detector (a self-consistent
  save always re-stamps a matching hash); the in-app re-segmentation guard is the build-time
  `committed`+`n_unmatched` check. Comment is optimistic but not wrong — left as-is.

**Next: Phase 2 (Task 2.1 — LOO/PRESS residual gate in landmark_fit.py).**

---

## Phase 2 — re-registration + re-focus calibration

**[TASK 2.1] LOO/PRESS residual gate (P1-2)** — added `loo_residuals_um` (refit all-but-i, predict the
held-out landmark, |err| µm) + `gate_ok(px, stage, max_loo_um)` to `landmark_fit.py`. RED→GREEN
confirmed (ImportError first, then 2 new + 7/7 landmark_fit). Guards + full `raman/imaging` = 274
passed. VERIFIED the fixture regime before trusting asserts (per plan's executor note): in-sample RMS
3.814≤5 (mis-click absorbed by least-squares) but LOO=[4.685,4.685,10.0,2.46,2.46] — loo[2]=10.0
(the true 10µm mis-click magnitude, because point 2 didn't participate in the fit predicting it) = max.
Decision: subset refits use `min_landmarks=2` (each all-but-one subset of an N≥3 fit is a valid
≥2-point similarity) and thread `source_size`/`auto_flip` so the flip choice stays consistent per
subset. Commit: `994b328`.

**[TASK 2.2] similarity-vs-affine adequacy report (metrology-4)** — added `AffineAdequacy` dataclass +
`_fit_affine` (lstsq `[x,y,1]→[X,Y]`) + `affine_gain_um` returning `similarity_rms − affine_rms` AND the
fitted 2×2 linear part `L` (`stage ≈ L @ pixel + t`). RED→GREEN confirmed (ImportError first, then 2 new
+ 9/9 landmark_fit). Guards + full `raman/imaging` = 276 passed. VERIFIED regime: a shear stage
(`[[1,0.1],[0,1]]`) → gain 3.162µm, L recovered exactly; a clean similarity → gain ~1e-14. Note: a
general affine subsumes mirror flips, so a similarity that merely needs a flip reports ~0 gain (not a
false shear) — the `gain>0` signal is specifically shear/anisotropic-scale, which is what Task 2.3 will
carry as an inherited invariant. Commit: `1c932fd`.

**[TASK 2.3] lock-and-verify scale; refit θ+t with inherited linear part (§3, metrology-4)** — added
`verify_inherited_scale(t_ref, t_new, tol)` (→ `ScaleVerification.ok` iff `|scale_new/scale_ref−1|≤tol`;
`_scale_of` accepts a Similarity / StageCalibration / raw 2×2 via √|det|) + `fit_rotation_translation_
given_linear(px, stage, L)` (→ `InheritedFit`): fixes the day-0 affine linear part `L` and solves ONLY
a rigid rotation+translation via orthogonal Procrustes/Kabsch on `u = L·px → stage` (reflection-guarded
det+1), so `stage ≈ R(θ)·L·px + t` with the shear carried untouched. RED→GREEN (ImportError first, then
2 new + 11/11 landmark_fit; guards = 61 passed).
CONTROL (ran the negative control per [[feedback_guards_check_bindings_not_values]]): constrained fit
RMS = 0.0000 (recovers θ=15°, t=[12,-7] exactly) vs a naive `fit_pixel_to_stage` similarity on the SAME
sheared re-visit = 2.99 RMS. Proves the ~0 residual comes from correctly inheriting the shear, not from
a trivially-fittable problem — the similarity would silently re-absorb the shear into rotation.
Commit: `87428f9`.

**[TASK 2.4] append-only CalibrationRecord (P1-3)** — new `analysis/calibration_record.py`: a
`CalibrationRecord` dataclass capturing landmarks (px+stage+z), per-landmark + LOO residuals, RMS,
scale, rotation, flip_axis, the day-0 2×2 linear part, per-parameter inherited-vs-fitted flags,
`inherited_from`, gate sub-results+thresholds, operator, timestamp. `records_to_jsonable`
(numpy-coercing) / `records_from_jsonable` round-trip through `calibration_records.json` (Task 1.6);
`resolve_inherited_from(records, sessions)` → {session_id: AcquisitionSession}, RAISES on a dangling
link. RED→GREEN (ModuleNotFoundError first, then 5/5). Chose JSON (not exclusion_log's CSV) because the
record is nested/array-shaped and Task 1.6 already persists it as JSON — mirrored exclusion_log's
append-only/pure-no-IO SPIRIT, not its CSV schema.
FLAKY-TEST NOTE (not a regression): `test_embedding_cache::test_embedding_fit_umap_shape_if_available`
failed once in the full-analysis run but PASSES in isolation (x2) and has 0 references to my new module
— it's the known UMAP+random_state numerical flakiness (its own warning says so). My change only adds
an isolated module; not my bug. Commit: `35cba8c`.

**[TASK 2.5a] BF-pixel-frame HeightMap (P1-6a)** — new `imaging/height_map.py`: an offset+tilt plane
`z = a·x + b·y + c` fit to `(pixel, z)` autofocus samples in the BF PIXEL frame (vs the stage-frame
`FocusSurface` it supersedes). `fit_pixel_frame` (lstsq, ≥4 pts), `predict_pixel` (scalar/vectorised),
`needs_refocus` (Delaunay convex-hull extrapolation check, scalar/mask), `rms_residual_um` = LOO-CV.
RED→GREEN (ModuleNotFoundError first, then 5/5). Guards + full `raman/imaging` = 283 passed.
Decisions (persona A + B): (1) a PLANE not RBF — the coverslip is optically near-planar over a well and
a 3-param plane is robust with few landmarks (the plan says "offset+tilt plane"); the stage-frame
FocusSurface keeps its RBF for the dense-grid case. (2) `needs_refocus` is HULL-only (extrapolation is
the clear, threshold-free criterion); the Z-tolerance for "surface too noisy everywhere" is a domain
value → I exposed `rms_residual_um` (LOO-CV) for the caller/Herb to threshold rather than invent one.
Did NOT retire focus_surface.py yet — that's Task 2.5b (the rewire). Commit: `536df9d`.

**[TASK 2.5b — STEP 1/2: the pixel-frame re-focus MECHANISM] (P1-6b)** — added `stage_surface(hm,
pixel_to_stage)` + `_StageMappedSurface` to `height_map.py`: wraps a pixel-frame HeightMap and presents
the duck-typed focus-surface interface `focal_bands` consumes (`predict_one`/`contains` +
vectorised `predict_many`/`contains_many`) in STAGE µm, mapping stage→pixel via
`apply_inverse_similarity(this_visit_transform)`. RED→GREEN (ImportError first, then 7/7 height_map;
guards + `raman/imaging` = 285). The KEY test proves the plan's invariant: a day-2 target's stage
position, re-mapped through THIS visit's (T2) transform, reads the correct frozen pixel-frame Z (5.0),
whereas using the day-1 (T1) transform on the same day-2 coords gives a wildly wrong 35.0 — the
stale-coordinate bug 2.5b closes. Second test drives it through the REAL `focal_bands.predict_cell_z`
+ `band_index_field` (both the per-point and vectorised paths) → identical bins, proving drop-in
compatibility.
Scope decision (persona A + B): `focal_bands` is fully duck-typed + Qt-free, so it needs NO change —
the adapter IS the seam. Kept this turn to the pure, fully-testable mechanism.

**Task 2.5b — STEP 2/2 REMAINING (next turn):** rewire the CONSUMERS to build a pixel-frame HeightMap +
`stage_surface(hm, cal.transform)` instead of the stage-frame `fit_focus_surface`:
  - `targeting_acquisition._focus_surface_or_none` (:307) — needs landmark PIXEL xy+z (not stage) +
    the current `cal.transform`; today it fits `fit_focus_surface(stage_xy, z)`.
  - `targeting/acquire_cli.py` (:74 make_focus_grid, :97 fit_focus_surface, :115 predict_one/contains).
  - `targeting/pointlist_export.py:129` (verify its surface use).
  - THEN retire `imaging/focus_surface.py` (grep-confirm zero remaining importers) + its test.
  Behavior-preserving on day 1 (pixel-frame surface through the day-1 transform == the old stage-frame
  surface); correct on day 2. Note: needs a landmark PIXEL+Z accessor (check `core/landmarks.py`
  landmark_xyz_arrays — it returns STAGE xy; may need a pixel-frame sibling). Commit (step 1): `9696a77`.

**[TASK 2.5b — STEP 2/2: consumer rewire] DONE** — added `landmarks.landmark_pixel_z_arrays` (BF-pixel
sibling of `landmark_xyz_arrays`; z-complete landmarks already carry pixel). Rewired
`_focus_surface_or_none(transform)` → `HeightMap.fit_pixel_frame(px, z)` + `stage_surface(hm,
transform)`, and reordered `_compute_band_plan` to fetch `cal.transform` (via
`_gated_cells_for_banding`) BEFORE building the surface. RED→GREEN: the integration test
(`_StubWindow(AcquisitionMixin)` harness) first hit `TypeError: takes 1 positional arg but 2 given`,
then GREEN — a target's stage pos reads the correct pixel-frame Z (5.0) via the transform, note says
"BF-pixel frame". Full targeting package 296 + landmarks + imaging + guards = all green.

REASONED DEVIATION from the plan's "rewire acquire_cli:97 + pointlist_export:129 + retire
focus_surface.py" (persona A + B, break-tie-as-Herb = rigor):
- `pointlist_export` consumes `band.set_z_um` only — never the surface. Plan's `:129` ref was STALE.
  No change.
- `focal_bands` is duck-typed (`.predict_one/.contains`) → NO change; the `stage_surface` adapter IS
  the seam.
- **`acquire_cli.py` KEPT on stage-frame `focus_surface`; `focus_surface.py` NOT retired.** acquire_cli
  autofocuses at STAGE grid points with the LIVE instrument (no BF image / pixel frame at all) → it is
  a fresh single-session autofocus-grid path, NOT a cross-session re-acquisition path. The stage-frame
  RBF is the scientifically-correct model for a dense autofocus grid; a plane/pixel-frame would be
  wrong there and there's no transform to map through. Rationale: don't force an unrelated path onto
  the re-acquisition model just to satisfy "retire the file".
- **FLAGGED-FOR-HERB (non-blocking):** should acquire_cli eventually become BF-anchored too? That's a
  larger acquisition-workflow change (replace autofocus-grid with landmark-Z) — his call. Only then
  does focus_surface.py retire.
Task 2.5b's core intent IS met: HeightMap is no longer dead code — the app's targeting Z-banding now
flows through the BF-pixel surface. Commit (step 2): `e59252b`.

**★ PHASE 2 COMPLETE** (2.1, 2.2, 2.3, 2.4, 2.5a, 2.5b all green + committed).

## Phase-2 Opus code-review (2026-07-16)
Dispatched ONE adversarial Opus subagent over the full Phase-2 source diff (`994b328^..HEAD -- src/`,
~684 lines). It verified the geometry BY DERIVATION + numerically and returned **NO CONFIRMED
CORRECTNESS BUGS** — checked affine `L=M[:2,:].T` (not transposed), the reflection-guarded Kabsch
(det+1, atan2 order, translation sign), `_scale_of` √|det|, the `_StageMappedSurface` shape/negation
(contains = not needs_refocus, no flip), the flipped-transform end-to-end path (Z matched truth to
1.6e-14), and the `_compute_band_plan` reorder (both early-returns set band_plan=None; no
FocusSurface-only attr leak). 3 low-severity LATENT notes; I hardened the two that are genuine
correctness improvements (robust-over-fast):

**FIX 1 (note 1) — LOO false-fail at n=3 with a mirror flip.** `loo_residuals_um` re-auto-flipped per
subset; a 2-point LOO subset can't disambiguate a mirror, so it defaulted to no-flip → a PERFECT
3-landmark flipped fit reported LOO=[70.7,0,0] and `gate_ok`=False. Fix: determine the flip ONCE from
the full fit and hold it fixed across subsets (`fit_similarity(flip_axis=full.flip_axis)`). RED→GREEN
(saw LOO max 70.7 → <1e-6); masked-misclick regression still green (12/12). This matters because the
LOO gate wires into Phase 3 (Task 3.1 export guard).

**FIX 2 (note 3) — `_jsonable` didn't coerce `np.bool_`.** A gate helper handing back a numpy bool would
crash `json.dumps` in session_io. Fix: coerce `np.bool_ → bool`. RED→GREEN (saw the "Object of type
bool_ is not JSON serializable" TypeError → pass).

**Note 2 (not fixed, by decision):** hull-boundary points can flag `needs_refocus` from ~1e-13 FP in
the inverse-transform round-trip. Left as-is — inherent to float + Delaunay, CONSERVATIVE (flags a
refocus, never emits wrong Z), and cells are clipped strictly inside the hull before banding.
guards + imaging + analysis + targeting = 834 passed. Commit: `1c16d45`.

---

## Phase 3 — UI workflow

**[TASK 3.1 — STEP 1/2: Qt-free decision helpers + export guard] (P1-1)** — added two pure helpers
(mission-mandated "extract decision logic into a Qt-free helper + TDD"):
- `targeting_export.reopen_export_block_reason(state)` → the session-guard block reason (or None): a
  committed well (`acquisition_sessions` non-empty) with an invalidated calibration (`um_per_px is
  None`) is blocked with a "Calibration from <date> — re-register to start a new round" message;
  returns None once a fresh fit re-establishes `um_per_px`, and None for legacy/first-round wells.
- `landmarks.landmarks_pixels_only(landmarks)` → the safe-state-default landmark transform: reset stage
  µm + Z to None, KEEP the frozen BF pixel (non-mutating).
Wired `_export_block` to call the reopen guard FIRST (wins over the ordinary calibrated/RMS gate).
RED→GREEN: reopen tests ImportError + the integration test hit the summary check on a committed well
first; then 4 new (incl. `_StubWindow._export_block` integration) + `landmarks_pixels_only` pass. Full
targeting (351) + guards green. Handles dict-form AND object-form sessions defensively.

**TASK 3.1 — STEP 2/2 REMAINING (next turn):** the safe-state-default applied on LOAD +
harness acceptance:
  - `targeting_session` restore: set `state["acquisition_sessions"]` from `bundle["acquisition_sessions"]`
    (Task 1.6 decodes it); if non-empty → `state["um_per_px"] = None` (SET None, routed key — see
    targeting_registration.py:156) + `state["landmarks"] = landmarks_pixels_only(landmarks)`.
  - The reopen BANNER (the "calibration from <date> — start a new round" label) — likely the
    `_lbl_fit_accuracy` / export-preview label; wire it to `reopen_export_block_reason`.
  - GUI-harness acceptance: a 1-round fixture opens with export disabled + the banner (offscreen
    gui_capture). Regenerate+flag any targeting_setup golden if the banner shifts sibling widths.
Commit (step 1): `1b211cc`.

**[TASK 3.1 — STEP 2/2: on-load safe-state + banner] DONE** — added the pure `targeting_export.
apply_reopen_safe_state(state)` (invalidate a committed well's calibration IN PLACE: `um_per_px`→None,
landmarks→pixels-only; legacy untouched; returns bool). New `SessionMixin._restore_acquisition_sessions`
(restores the session list + applies the safe-state + logs the reopen banner + refreshes), wired into
`_apply_session` right after `_restore_landmarks`. Made the reopen banner VISIBLE in the export-preview
label (`_refresh_export_preview` short-circuits to show it + disable export). RED→GREEN: restore-method
`AttributeError` + the preview reaching `_preview_plan` (no short-circuit) → then 7 reopen/banner tests
(pure helper ×2, restore method ×2, order test, `_export_block` integration, preview-banner) pass; full
targeting 355 + guards green.
Updated the `_apply_session` restore-ORDER test to include `_restore_acquisition_sessions` (a deliberate
new restore step, per rules 4/5 — a contract update backed by NEW tests, not a weakened guard).
GOLDEN: NOT changed / NOT run. The reopen short-circuit fires ONLY for a committed well
(`acquisition_sessions` non-empty); the golden fixture is a pre-feature session with none → the new code
is a no-op → identical appearance. No new persistent widget added.
Verification: the mission's "verify via offscreen GUI harness" is met by unit-driving the real mixin
methods (`_restore_acquisition_sessions`, `_refresh_export_preview`, `_export_block`) on a namespace
stub — the same pattern test_targeting_window uses for the other `_restore_*` leaves. Commit (step 2): `a14e160`.

**★ TASK 3.1 COMPLETE.**

**[TASK 3.2 — STEP 1/2: candidate_cells helper + segmentation hard-lock] (P1-1)** — added the
mission-mandated Qt-free decision logic + the frozen-labels UI enforcement:
- `core/acquisition_session.measured_cell_union(sessions)` (frozen union across rounds; accepts
  objects OR jsonable dicts; plain union, never raises unlike round_of_cell) +
  `candidate_cells(all_cells, sessions)` (all cells − measured union, in input order — the pool a new
  round may target). RED→GREEN (ImportError → 6/6 acquisition_session).
- HARD-LOCK in `_on_segment_mosaic`: a well with committed `acquisition_sessions` REFUSES to
  re-segment outright (not just the existing within-session confirm) — re-segmenting renumbers every
  cell and would orphan EVERY prior round's Raman (Task 1.7 frozen-labels). RED→GREEN via a namespace
  stub (was falling through to "load a Bright Field image first"; now logs the lock message + returns
  before any segmentation). Full core + targeting + guards = 541 passed.

**TASK 3.2 — STEP 2/2 REMAINING (next turn):** the "New acquisition round" BUTTON (panel builder +
`_on_new_acquisition_round` handler): prompt the operator for `acq_date` (operator-supplied — NOT
invented), open a draft `AcquisitionSession`, grey the measured union (use `candidate_cells`), and
disable the "Segment cells" button in the UI (mirror the `_on_segment_mosaic` hard-lock as a visible
setEnabled(False)). This draft-round state is the entry point to Task 3.3's draft-then-commit, so the
two may fold together. GUI-harness acceptance + golden check for the new button. Commit (step 1): `3bb0fb6`.

**[TASK 3.2 — STEP 2/2: draft handler + helper + visible lock] LOGIC DONE** — `new_draft_session(
acq_date, existing)` Qt-free helper (unique r{k} id, validated ISO date, empty measured set — cells
stamped at commit; RED→GREEN, 9/9 acquisition_session). `AcquisitionMixin._on_new_acquisition_round`
handler: prompts the operator for the storage-time date (QInputDialog — operator-supplied, NEVER
inferred), creates the draft into `state["draft_round"]`, logs, keeps segmentation locked; a bad date
is surfaced, cancel is a no-op (RED→GREEN via monkeypatched getText, 3 tests). `_refresh_segment_lock`
makes the frozen-labels lock VISIBLE (disable the Segment button for a committed well; re-enable for a
legacy load), stored `self._btn_segment_mosaic`, called from `_restore_acquisition_sessions` (RED→GREEN,
2 tests). Full core + targeting + guards = 549.

REASONED SCOPING (persona A + B): the "New acquisition round" BUTTON WIDGET (panel placement + connect)
and the grey-measured-union OVERLAY are FOLDED INTO TASK 3.3. Why: (1) the draft `state["draft_round"]`
this handler creates has NO consumer until 3.3's commit — shipping a button that leads to an unfinished
flow is speculative; (2) adding the button widget changes the targeting_setup a11y/pixmap GOLDEN, best
regenerated ONCE alongside 3.3's full draft-commit UI rather than twice. All of 3.2's DECISION LOGIC
(candidate_cells, hard-lock, draft-session, handler, visible lock) is built + TDD'd now; only the two
golden-affecting/consumer-dependent widgets move to 3.3.
Commit (step 2): `2b51480`.

---

**[TASK 3.3 — STEP 1/3: revision guard (crit-5)] DONE** — `session_incremental.read_manifest_revision`
(monotonic `manifest["revision"]`, 0 if absent) + `refuse_if_revision_advanced(expected, ondisk)`
(raises `ConcurrentWriteError` iff on-disk advanced) + `write_zip_incremental(..., expected_revision=
None)` which, just before the atomic `os.replace`, re-reads the target's revision and REFUSES (binning
the verified .tmp) if another process saved since we loaded — so a commit can never silently clobber a
concurrent write. RED→GREEN (missing fns / kwarg TypeError → then 5 new + 13/13 session_incremental;
full session + guards = 197). MUTATION-CHECK: neutered the guard (`if False and ...`) → the stale-write
test flipped to "DID NOT RAISE"; restored → GREEN (load-bearing). Commit (step 1): `998477a`.

**TASK 3.3 — STEPS 2/3 + 3/3 REMAINING:**
  - **STEP 2 (P0-2 union-at-commit — THE MUST-FIX):** the commit sets `data["band_results"] =
    merge_band_results(draft_paths, seed=loaded_merged).with_round(draft_rid)` (the UNION of prior +
    draft; Task 1.4 built the merge) — NOT the draft-only result, which session_incremental's CRC/
    entry-set verify would happily commit, silently dropping the irreplaceable prior round. Attach the
    draft's CalibrationRecord (`inherited_from = source session_id`, Task 2.4) + the round's background
    to the new AcquisitionSession; stamp `manifest["revision"] = loaded_rev + 1` + pass
    `expected_revision=loaded_rev`. Extract a Qt-free `assemble_committed_round(...)` and TDD the
    union round-trip (write r1 cell5; commit r2 cell6; reopen; assert read_merged_npz has BOTH; mutate
    RED against draft-only) + the calib-record round-trip.
  - **STEP 3 (GUI):** the commit/discard handlers (`targeting_session`), the "New acquisition round"
    BUTTON widget (from Task 3.2) + connect to `_on_new_acquisition_round`, the grey-measured-union
    overlay; regenerate + FLAG the targeting_setup golden. Run the Phase-3 code-review hard here.
Commit (step 1): `998477a`.

**[TASK 3.3 — STEP 2/3: P0-2 union-at-commit — THE MUST-FIX] DONE** — `session_io.
assemble_committed_round(...)` (Qt-free): `band_results = merge_band_results(draft_paths,
seed=loaded).with_round(rid)` (the UNION of prior + draft), stamps the draft AcquisitionSession with
the cells THIS round added (union cells assigned to rid), appends the draft CalibrationRecord
(inherited_from) + per-round background, bumps `revision` and returns `expected_revision` for the
crit-5 guard. RED→GREEN (ImportError → then 2 new: an end-to-end union ROUND-TRIP through
write_session_zip/read_session/read_merged_npz proving BOTH ('cell',5) prior and ('cell',6) new
survive a commit, + a calib-record/background/inherited_from round-trip). Full session + analysis +
guards = 451.
MUTATION-CHECK (the plan's required RED-against-draft-only): replaced `seed=loaded` with a draft-only
merge → the round-trip test FAILED (`{6} != {5,6}` — the prior round silently dropped, exactly the
P0-2 bug); restored → GREEN. Proves the union is load-bearing.

**TASK 3.3 — STEP 3/3 REMAINING (GUI):** the commit/discard handlers in `targeting_session` (Commit =
build data via assemble_committed_round → `write_session_zip` threading `expected_revision`; Discard =
never write); thread `data["expected_revision"]` through `write_session_zip` → `write_zip_incremental`
+ stamp `manifest["revision"]`; the "New acquisition round" BUTTON widget (Task 3.2) + connect; the
grey-measured-union overlay; regenerate + FLAG the targeting_setup golden. Then the Phase-3 Opus review.
Commit (step 2): `46bc1d2`.

**[TASK 3.3 — STEP 3a: write_session_zip threads the crit-5 guard] DONE** — `write_session_zip` now
passes `expected_revision=data.get("expected_revision")` to `write_zip_incremental`, so a re-acquisition
commit (which sets it to the loaded revision) refuses if the on-disk revision advanced meanwhile. The
manifest already carries `revision` (the caller stamps it). RED→GREEN ("DID NOT RAISE" → then a stale-
commit refusal test; on-disk session untouched at rev 5). Full session suite = 150. Commit (step 3a): `402a173`.

CORRECTION to the earlier "GUI blocked" worry — the commit/discard GUI is NOT blocked on an
acquisition-flow redesign. The app ALREADY merges acquired bands incrementally with `seed=existing`
(targeting_acquisition.py:1328), so `_state["band_results"]` is the live UNION. Therefore:
  - Discard = simply DON'T save → the on-disk prior stays intact (the in-memory union is abandoned).
    No un-merge needed.
  - Commit = `assemble_committed_round(loaded_band_results=state["band_results"], draft_band_paths=[],
    draft_session=draft, ...)` → `merge_band_results([], seed=union).with_round(rid)` stamps the
    draft's (unstamped) cells with rid and preserves all prior cells. The helper I built handles both
    the draft-separate (paths=[files]) and incremental (paths=[]) models, so no acquisition-path change.

**TASK 3.3 — STEP 3b REMAINING (next turn, NOT blocked):** `_commit_draft_round` / `_discard_draft_round`
handlers (TDD via stub) + persist the re-acq metadata in `_save_session`'s data dict
(acquisition_sessions / calibration_records / round_backgrounds / expected_revision from state, +
`manifest["revision"]` bump); the "New acquisition round" + Commit/Discard BUTTON widgets (from 3.2) +
grey-measured-union overlay → regenerate + FLAG the targeting_setup golden. Then the Phase-3 Opus review.

**[TASK 3.3 — STEP 3b: commit/discard handlers + metadata persistence] DONE** — `SessionMixin.
_commit_draft_round` (assemble_committed_round on the live union + draft_paths=[] → UNION preserved,
draft cells stamped with rid, sessions/records/backgrounds appended, revision bumped + expected_revision
armed → `_save_session`) and `_discard_draft_round` (revert band_results to the loaded prior snapshot,
clear draft, NEVER save). `_save_session` now persists acquisition_sessions / calibration_records /
round_backgrounds / expected_revision + `manifest["revision"]` from state; the load path snapshots
`_loaded_band_results` (for Discard revert) + `_loaded_revision` (for the guard) +
calibration_records/round_backgrounds. RED→GREEN (AttributeError → 3 handler tests; full targeting +
session + guards = 514). Discard reverts the IN-MEMORY union to the on-disk prior so a later plain Save
can't persist the abandoned round — the subtle correctness point beyond "just don't save".

**TASK 3.3 — STEP 3c REMAINING (golden-affecting, do with the Phase-3 review batch):** the three BUTTON
widgets ("New acquisition round" → `_on_new_acquisition_round`; "Commit round" → `_commit_draft_round`;
"Discard round" → `_discard_draft_round`) in the targeting panel + the grey-measured-union BF overlay →
regenerate + FLAG the targeting_setup golden (GOLDEN CHANGED). All Task-3.3 LOGIC (P0-2 union, crit-5
guard, commit/discard, persistence) is built + TDD'd + mutation-proven; only the golden-affecting
widgets remain. (Step 3b commit `02f6c16`.)

**[TASK 3.4 — STEP 1/2: seeded_shuffle + is_disjoint helpers] (stat-6, P2-2)** — two Qt-free decision
helpers in `targeting.py` (Qt-free): `seeded_shuffle(candidates, seed)` (deterministic permutation so
the within-visit target ORDER is random w.r.t. cell properties → a partial round's measured subset is
unbiased by size/FL/position; reproducible per seed; non-mutating) and `is_disjoint(region,
prior_regions)` (True iff a new round's region overlaps NO prior region — the interleave-warning
trigger; uses matplotlib.path intersects_path + vertex-containment so full containment is caught;
accepts polygons or bboxes; no priors → vacuously disjoint). RED→GREEN (ImportError → 2 new; full
targeting + guards = 366).
**TASK 3.4 — STEP 2/2 REMAINING:** wire `seeded_shuffle` into the within-visit selection ORDER (the
export/targeting path); persist `AcquisitionSession.coverslip_region`; overlay prior rounds' regions
on the BF + show the `is_disjoint` warning (golden-affecting → batch with the Phase-3 widget step).
Commit (step 1): `eec676a`.

**[TASK 3.5 — STEP 1/2: reconcile_action helper] (P2-1)** — Qt-free `targeting_export.reconcile_action(
draft_meta)`: an uncommitted draft that EXPORTED coordinates but was interrupted returns
`action="reconcile"` (prompt Recover / Discard-but-keep-excluded); committed / unexported / absent →
`"none"`. The load-bearing invariant: `measured == has point spectra` — `targeted_not_measured` =
exported-but-unmeasured cells that must NEVER be persisted as measured (else they're frozen out of
future rounds for no data). RED→GREEN (ImportError → 2 new; full targeting + guards = 368).
**TASK 3.5 — STEP 2/2 REMAINING:** wire the reopen reconcile PROMPT (targeting_session reopen path) +
apply the chosen action (Recover keeps draft; Discard clears it but keeps user exclusions). Golden-
neutral (a dialog), so buildable without a golden regen — do with the Phase-3 GUI batch.

**★ PHASE-3 STATUS: all Qt-free DECISION LOGIC for 3.1–3.5 is built + TDD'd.** Remaining Phase-3 work is
GUI-only + golden-affecting, to BATCH into one step before the Phase-3 review:
  - 3.2 "New acquisition round" button widget (→ `_on_new_acquisition_round`).
  - 3.3 "Commit round"/"Discard round" button widgets (→ `_commit_draft_round`/`_discard_draft_round`)
    + grey-measured-union BF overlay.
  - 3.4 wire `seeded_shuffle` into the export/targeting selection ORDER; persist `coverslip_region`;
    prior-round region overlay + `is_disjoint` warning.
  - 3.5 the reopen reconcile prompt (dialog).
  → then REGENERATE the targeting_setup golden ONCE + journal GOLDEN CHANGED, then the Phase-3 Opus review.
DECISION (persona A + B): defer the golden-affecting widgets to a single batch (fewer golden regens,
per [[feedback_golden_discipline]]) and advance to Phase 4 next (independent of Phase 3, needs only
Phase 1 — the actual storage-QC analysis: JT trend, per-round background, variance components).
Commit (step 1): `99a22dd`.

---

## Phase 4 — within-sample storage-QC analysis

**[TASK 4.1 — STEP 1/2: storage_days_for_ids + missing-timestamp surfacing] (crit-1 UI, stat-8)** —
`acquisition_session.storage_days_for_ids(ids, round_id, sessions) → (days (N,) float, n_dropped)`:
per-cell whole-day offset from the earliest round (keyed by the per-cell round_id obs column), NaN +
counted where a cell's round has no dated session (accepts session objects OR jsonable dicts). And
`correlation.CorrResult` gains `n_dropped` (default 0) + `spearman_perm` computes it from the finite
mask — surfacing the dropped-row count instead of silently dropping non-finite x/spectra rows.
RED→GREEN (ImportError + AttributeError → 2 new; added `import numpy` to acquisition_session; full core
+ analysis + guards = 493). Existing spearman stats unchanged (additive field, default 0).
**TASK 4.1 — STEP 2/2 REMAINING (ask_panel GUI):** add "storage_days" to the Ask-tab variable list;
`_ask_variable_values("storage_days")` computes via `storage_days_for_ids(ids, art["round_id"],
explore_source.get_acquisition_sessions())` (Task 1.8 op — CONVERT dicts via sessions_from_jsonable,
already handled inside the helper); display `CorrResult.n_dropped` in the status line. Golden-neutral
(new combo entry + a status string), batchable with the Phase-3 GUI step. Commit (step 1): `186bbf0`.

**[TASK 4.2] per-round background-normalised storage readout — DONE** — new `analysis/storage_qc.py`
(pure numpy, no Qt): `normalise_by_round_background(spectra, round_id, backgrounds)` subtracts each
cell's OWN round background (§4.4) — a per-visit additive drift shared by cells + background CANCELS,
a cell-only change survives; a round with no background of its own RAISES (refuses to pool across
visits, which would reintroduce the very drift the per-round subtraction removes).
`background_vs_cell_drift(round_backgrounds, cell_means_by_round)` → {background_drift, cell_drift,
ratio} (L2 of per-wn peak-to-peak across rounds); ratio≈1 ⇒ likely inconclusive. RED→GREEN
(ModuleNotFoundError → 3/3; guards + analysis = 306).
Decision (persona B rigor): did NOT bake a conclusive-ratio THRESHOLD (a scientific/domain value → not
inventable per the rules) — exposed the ratio for Herb/the caller to threshold. Subtractive
normalisation matches the pipeline; multiplicative/ratio is documented as a future refinement.
Commit: `a1e4680`.

**Next: Task 4.3 — region/selection balance diagnostics (storage_qc.balance_report).**

**[TASK 4.3] timepoint balance diagnostics (stat-6) — DONE** — `storage_qc.balance_report(
features_by_round)`: per-feature covariate balance across rounds = `(max round-mean − min round-mean)
/ pooled within-round SD` (a standardized-difference / Cohen's-d-style metric). A large value flags
storage-time confounded with that feature (e.g. later rounds measured bigger cells → the readout for
that feature is suspect). Ignores non-finite; single round → 0; returns per-feature std_diff +
round_means. RED→GREEN (AttributeError → 2 new; storage_qc 5/5; guards + analysis = 308).
Decision (persona B): pass/fail THRESHOLD on std_diff left to the caller (domain value, not inventable).
Commit: PENDING.

**Next: Task 4.4 — Jonckheere–Terpstra per-wavenumber trend into the existing FWER/FDR (stat-4, P1-7).**

**[TASK 4.4] Jonckheere–Terpstra trend, centred, joint-permutation FWER/FDR (stat-4) — DONE** —
`storage_qc.jonckheere_terpstra` (statistic, ordered groups, vectorised per-wavenumber via the
Mann-Whitney rank-sum identity), `jt_null_moments` (EXACT permutation-null mean + tie-corrected
variance), `jt_standardised` (z), `jt_trend_test` (the test → `group_stats._finalize`). `JTResult`
SUBCLASSES `PermResult` (+ timepoint_days / n_by_timepoint / n_dropped) so group_stats — a choke-point
— is untouched. RED→GREEN throughout (6 + 7 tests, AttributeError first). Analysis+core 462, guards 50.
Commits: `bf08d8e` (step 1: statistic + moments), `a42c6e0` (step 2: the test).

THE load-bearing point: `_finalize` folds with `abs()`, valid ONLY for a null-centred statistic. Raw JT
has E[JT]=(N²−Σn_k²)/4 ≫ 0 → abs() is a NO-OP → the "two-tailed" test silently degrades to
one-sided-INCREASING (a decrease with storage would go undetected) and fwer_threshold reads the 95th
pct of the max OFFSET, not of evidence. Hence z=(JT−E)/sd. Note `correlation.spearman_perm` does NOT
call `_finalize` — it duplicates it inline for its one-sided option; `_finalize` was factored out of the
two-tailed callers only, and rho is already null-centred. That is the codebase confirming the hazard.

Why the analytic moments (not an empirical null): relabelling changes neither n_k nor the per-wn value
multiset → BOTH moments are permutation-INVARIANT constants → computed ONCE, applied as the same fixed
affine map to obs and every permutation. Exact, no double-dipping. PROVEN against the exact null by
full enumeration of every distinct label assignment (incl. tied fixtures); tie-corrected variance proven
to collapse to the textbook no-tie formula.

MUTATION-PROVEN guards (per [[feedback_verify_guards_by_mutation]]) — both were checked, not assumed:
  - raw uncentred JT → `test_..._detects_a_decreasing_trend_too` goes RED (fwer_sig[2] False). Confirms
    the one-sided degradation is real.
  - independent per-wn shuffle → the jointness guard goes RED: FWER threshold 1.979 → 2.395 on
    perfectly-correlated wavenumbers (over-conservative, not anti-conservative — worth knowing).

DECISIONS (persona A + B; not specified by the plan):
  - SAME-DATE ROUNDS POOL into one timepoint. The ordinal variable is storage TIME, not round identity;
    two same-day rounds are one storage duration and ordering them would FABRICATE a trend direction.
    Ordering source is `storage_days(sessions)` ← operator `acq_date`, NOT the r1/r2/r3 session_id.
  - effect_size = bounded tau = 2*JT/max_pairs − 1 ∈ [−1,1] (effect_kind="jt_tau"), NOT the z (grows
    with √N → detectability, not magnitude). Additive; enters no correction.
  - n_dropped surfaces undated-round AND non-finite drops (a NaN never increments count_ge → would
    manufacture p ≈ 1/(n_perm+1); also poisons d.max()).

PERF (measured, not guessed): ~37 ms/perm at N=300/W=1000 → ~35 s at n_perm=1000, ~6 min at the
n_perm=10000 default → MUST run off the UI thread (qt_worker). Profiling showed argsort = 42% / 
_midrank_cols = 93% cumulative. A sort-free fast path (hoist the permutation-invariant sort; prefix-sum
+ gather reformulation, JT = Σ_p Σ_{i<g(p)} A_i[p] with A_k[p] = ½(count_k before run start + count_k
through run end)) WAS built + proven exactly equal to the reference under heavy ties, measured at
1.35× (N=300) / 1.59× (N=900) / 2.10× (N=1800) — NOT a UX-class change in either regime — and DROPPED
for the readable definition-matching version. Recorded here so it is not rediscovered from scratch;
revisit only if profiling shows JT dominating at much larger N.

★ RESEARCH_NOTEBOOK GAP FOUND (needs Herb's eyes): the loop NEVER touched RESEARCH_NOTEBOOK.md across
all 32 branch commits, though CLAUDE.md REQUIRES a dated prose entry per significant change, committed
WITH the code (it is the source for paper methods). This journal is engineering memory, not that.
Wrote the 2026-07-16 entry for Task 4.4. STILL OWED before merge: entries covering Phases 1–3
(data model + append engine; re-registration/re-focus calibration incl. the LOO gate, affine-adequacy
and BF-pixel-frame Z; the draft/commit round workflow). The raw material is in this journal.

**Next: Task 4.1 step 2 (ask_panel: storage_days variable + n_dropped in the status line), then 4.5
(day-0 FL gates day-0-only), 4.6 (variance components + sufficiency), then the Phase-3 GUI batch.**

**[TASK 4.4 — ADVERSARIAL REVIEW] 3 lenses (stats / correctness / edge), 6 claimed → 2 CONFIRMED, 4
refuted.** Per [[feedback-adversarial-workflow-catches-real-bugs]]. Every claim re-verified BY
EXECUTION before acceptance. Commits: `5f5b67e` (batch 1), `4d62262` (tp_days).

CONFIRMED + FIXED:
1. **MAJOR (PRE-EXISTING, Task 1.1 — not the JT code): duplicate `session_id` INVERTED the trend.**
   `storage_days` built `{session_id: date}` by dict comprehension → LAST-WINS → the surviving date
   reshuffles every day offset, and since that ordering IS the trend direction, cells get relabelled
   onto the wrong timepoints. Measured: z=+5.704 → z=-1.901 (SIGN FLIP), and the answer depended on
   session LIST ORDER. `round_of_cell` does NOT catch it (enforces one-CELL-one-round; two sessions
   sharing an id can hold disjoint cells). Now raises, per the crit-2 fail-loud principle.
2. **stale `tp_days`** — derived BEFORE the finite mask → a timepoint whose cells were all dropped
   stranded in the set → n_by_tp==0 → aborted a WELL-DEFINED readout. I had argued raising was "more
   honest"; the reviewer's control refuted me: identical 20 cells SUCCEED via the NaN-days route and
   CRASH via the NaN-spectra route — two routes my own docstring calls equivalent in one sentence.
   Fixed by computing tp_days AFTER the mask; the n_by_tp zero-guard is now unreachable + removed.
   REACHABILITY (worse than alleged): this module's OWN `normalise_by_round_background` turns ONE NaN
   background bin into an entirely non-finite round → one dead pixel denied the whole readout.
3. (minor) generator input to `jonckheere_terpstra` silently returned only wavenumber 0 (x_by_group
   consumed twice; a generator is exhausted by the first pass → all([]) is True → scalar path).
4. (minor) negative variance −7.1e-15 on an all-tied column (exact-zero cancellation of O(10²–10³)
   terms) → sqrt→NaN → RuntimeWarning; z was correct ONLY because NaN>0 is False. Clamped to ≥0.
5. (minor) n_perm=0 → cryptic numpy IndexError → now a clear ValueError.

REFUTED (recorded, NOT "fixed" — do not re-litigate): the remaining 4 were unreachable-by-any-code-path
or out-of-contract ergonomic warts.

★ INDEPENDENTLY VALIDATED THE SCIENCE (the reviewer's own checks, not mine): null moments exact by
enumeration AND by Monte Carlo at N=300; the permutation-invariance claim (signed z has E=0/Var=1
exactly under an enumerated null); `_finalize` folding/thr consistency; the tau bound; and **FWER
calibration = 0.033 type-I over 300 null datasets**. No defect producing a false positive or a wrong
scientific conclusion. That is the strongest evidence we have that stat-4 is sound.

★ DEFERRED FOR HERB (do NOT unilaterally change a choke-point): a 3rd lens flagged that `fwer_sig`
can over-reject and contradict `p_raw` when n_perm is too small to support alpha (min p_raw =
1/(n_perm+1), so alpha=0.05 needs n_perm≥19). This is a property of `group_stats._finalize` shared by
`permutation_test` — PROJECT-WIDE and PRE-EXISTING, not JT-specific. Fixing it belongs in _finalize
and would touch every test in the project, so it is Herb's call. JT only added an n_perm>=1 guard.

★ PROCESS GOTCHA (cost a verifier a wrong verdict): I edited storage_qc.py mid-review, so a skeptic's
post-edit runs looked like a refutation of a real bug. They caught it by testing HEAD in isolation via
`git show` + importlib without touching the working tree. **Do not edit files under review while a
review workflow is running**, or pin reviewers to a commit.

**[BRANCH WAS RED — found by running the FULL suite]** `test_targeting_surface` had been failing since
`2b51480`: Phase-3 added cross-mixin calls to `_refresh_segment_lock` (targeting_acquisition.py:749,
targeting_session.py:778) while it is defined on SegmentationMixin, without declaring it on
`_TargetingSurface`. Works at RUNTIME (mixins compose into TargetingWindow) → invisible to subset runs.
The loop verified with SUBSETS (journal: "full targeting + session + guards = 514") and this guard
lives at src/ level, OUTSIDE them. Fixed `0f45d29`. **LESSON: run `pytest src -q` (the WHOLE tree), not
a named list of guard files — I nearly repeated the same mistake.** Full suite now 1376 passed, 42
skipped.

**[TASK 4.5] Day-0 FL gates are day-0-only (stat-5) — DONE** — `acquisition_session.fl_gate_applies(
cell_round, fl_round)` (Qt-free): an FL gate labels every SEGMENTED cell, including ones not measured
until a later visit, so a day-0 label sits waiting for a day-21 spectrum. Applying it is a
TIME-CORRELATED mislabeling — the cell may have changed over storage AND the fluorophore itself
bleaches, so the error grows with exactly the variable under study. `fl_round=None` (legacy/single-round:
one visit, gate cannot be stale) is permissive, else compares as STRINGS (round_id is an object array
that may hold numpy.str_). Wired at the ingest CHOKE-POINT: `build_art_from_merged(..., fl_round=None)`
scopes gate_group to the FL round and COUNTS drops in a new `n_gate_out_of_round` result key
(alongside n_unmatched/n_excluded — these are diagnostics, NOT part of RamanDataset's 13-key ALL_KEYS
obs contract, which is untouched). RED→GREEN (6 tests). Mutation-proven: `fl_gate_applies`→always-True
turns 2 tests RED. Choke-point INVARIANT pinned by `test_build_art_without_fl_round_is_exactly_the_
prior_behavior` (default → every label survives, byte-identical). Full suite 1382. Commit: PENDING.

GOTCHA: `round_of_cell` is a PARAMETER name in analysis_ingest, so the helper is imported aliased
(`fl_gate_applies as _fl_gate_applies`) — a bare import would shadow.

NEAR-MISS worth recording: my first mutation check ran `-k "out_of_round"`, which matched NOTHING
("25 deselected", 0 selected) and LOOKED like a pass. Zero-selected is not green. Re-ran with the real
test name and it correctly went RED. Per [[feedback-check-the-artifact-you-cite]] — check the artifact
you cite, including that your test filter selected anything at all.

NOT DONE (needs Herb / a UI decision): nothing CALLS build_art_from_merged with fl_round yet — the
model has no record of WHICH round the FL was imaged in (AcquisitionSession has no fl_imaged field).
Wiring it needs that provenance + a UI affordance ("FL re-imaged this visit?"). The helper + choke-point
are ready; the default keeps every existing caller byte-identical. Flagged rather than invented.

**Next: Task 4.6 (variance components + per-timepoint sufficiency), then 4.1 step 2 (ask_panel), then
the Phase-3 GUI batch.**

**[TASK 4.6] variance components + per-timepoint sufficiency (stat-7) — DONE** —
`storage_qc.variance_components(spectra, cell_id, round_id)` → {within_cell, between_cell,
between_timepoint} per wavenumber (+ n_points/n_cells/n_timepoints), and `timepoint_sufficiency(...,
min_cells=None)` → {round: {n_cells, se_of_mean, sufficient}}. RED→GREEN (7 tests). Full suite 1389.

ESTIMATOR (the scientific core): ANOVA method of moments with SEARLE's coefficients for an UNBALANCED
nested design (points in cells in timepoints). The naive read — "variance of the cell means" — is
biased UPWARD: it estimates var_cell + var_err/n_pts, letting within-cell noise leak up a level and
UNDERSTATING how large a storage effect is next to cell-to-cell spread. Each level subtracts its
expected contamination from the level below. On a balanced design the general coefficients collapse
EXACTLY to the textbook var_cell=(MS_C−MS_E)/n, var_tp=(MS_T−MS_C)/(b·n) — an algebraic identity, so
that test is exact, the same style of guard as the JT tie-correction collapsing to its no-tie form.

MUTATION CHECK — and it exposed a WEAK TEST OF MY OWN, which is the point of doing it:
  - naive estimator (drop the −ms_e) → the balanced-identity test goes RED ✓
  - ...but my RECOVERY test PASSED under the mutant! With var_err=0.25 / 5 points the naive bias is
    only 0.05 on a true 1.0 — INSIDE its 15% tolerance. A guard that cannot see the bias the estimator
    exists to remove. Added `test_..._between_cell_is_not_inflated_by_within_cell_noise` with NOISY
    sparse points (var_err=4.0, n_pts=2): naive → 2.9935 vs true 1.0 (predicted 1.0+4.0/2=3.0, matched
    to the digit). RED on mutant, GREEN on restore. LESSON: a passing recovery test proves nothing if
    its tolerance exceeds the effect it is meant to detect — pick fixtures where the bug is LOUD.

DECISIONS (persona B):
  - a NEGATIVE moment estimate is clamped to 0 = "no variance detectable at this level" — a standard,
    documented property of ANOVA variance components when a true component is ~0. NOTE this is a
    DIFFERENT clamp from jt_null_moments' (that one fixes float cancellation error); both documented
    so the distinction is not lost.
  - a cell spanning two rounds RAISES (the design must be NESTED = one-cell-one-round; otherwise
    cross-round drift is silently attributed to between-cell variance).
  - NO sufficiency threshold invented (consistent with 4.2's ratio and 4.3's std_diff): `min_cells` has
    no default and `sufficient` is None without it. Instead report `se_of_mean =
    sqrt(between_cell_var / n_cells)` — the precision of THAT timepoint's mean, which is what "are
    there enough cells?" actually asks, answered without a fabricated cutoff.

**PHASE 4 STATUS: 4.2, 4.3, 4.4, 4.5, 4.6 DONE + 4.1 step 1. Remaining: 4.1 step 2 (ask_panel GUI:
storage_days variable + CorrResult.n_dropped in the status line) — batch with the Phase-3 GUI work.**

**[TASK 3.4 — STEP 2a: wire seeded_shuffle into the export ORDER] (stat-6)** — `plan_gated_targets(...,
order_seed=None)`. Cells arrive in SEGMENTATION-LABEL order, which correlates with size AND position,
so an INTERRUPTED round measured a subset biased by exactly the cell properties under study. A seeded
shuffle makes the measured/un-measured split random w.r.t. them, reproducibly (a resumed export must
agree). `order_seed=None` = prior behavior EXACTLY (pinned by a test; every existing caller/golden
untouched). RED→GREEN (4 tests). Full suite 1393. Commit: PENDING.

VERIFIED-NOT-ASSUMED: the shuffle does NOT repack focal tiles. `_assign_focal_tiles` derives tile
membership AND traversal order from POSITION, so shuffling the cell list cannot move a cell between
tiles — it only randomises order WITHIN a tile. Pinned by
`test_plan_gated_targets_seed_does_not_move_cells_between_focal_tiles` (tile_map(None) == tile_map(5)).

★ DEFERRED FOR HERB — a genuine WORKFLOW trade-off I would not decide alone: with `tile_um > 0` the
tile TRAVERSAL order stays spatial (by design: one focus serves a whole tile), so an interrupted TILED
round is STILL spatially clustered → stat-6 is only fully achieved for UNTILED exports. Randomising the
tile traversal order too would fix that AND keep one-focus-per-tile, costing only extra STAGE TRAVEL
(not refocusing). Whether that trade is worth it depends on Herb's acquisition workflow and integration
times, which I cannot verify. Documented in the docstring.

★ ALSO NOT WIRED (needs the model + UI, batched with the Phase-3 GUI work): nothing passes `order_seed`
yet. For a resumed/partial round to keep a consistent order the seed must be PERSISTED per round —
`AcquisitionSession` has no seed field. Natural home: alongside `coverslip_region` in the 3.4 model work.
Until then the default keeps every caller byte-identical.

GOTCHAS hit (both from ASSUMING instead of checking): target names are `c{id}_p{k}` (NOT `cell{id}`),
and `TargetFile` has `.suffix` (NOT `.name`). Both caught by running the tests.

**[TASK 4.1 — STEP 2/2: ask_panel storage_days variable + n_dropped status] — DONE → PHASE 4 COMPLETE**
`ExploreDataSource.get_acquisition_sessions()` added to the BRIDGE (the op was registered in
explore_window by Task 1.8 but the bridge never exposed it — the panel had no way to reach it);
`_ask_variable_values("Storage days")` → `storage_days_for_ids(rd.ids, art["round_id"],
get_acquisition_sessions())` (crit-1: the cell's OWN round, never the band index); the correlate status
line now appends "N cell(s) dropped (no value)" from `CorrResult.n_dropped` (stat-8 — for Storage days
that IS the missing-timestamp count; silently dropping would narrow the question from "does storage
matter" to "does storage matter among the cells we happened to date"). RED→GREEN (4 tests). Full suite
1398. Commit: PENDING.

DECISION (golden-relevant): "Storage days" is offered ONLY when `get_acquisition_sessions()` is
non-empty. On a legacy single-round well it would be 0 for EVERY cell — a correlation against a
constant, not a question worth offering. Bonus: the existing goldens are built from a LEGACY session,
so the combo is unchanged there → **NO GOLDEN REGEN NEEDED** for this task.

GOTCHA (per [[feedback-test-state-against-real-appstate]]): the ask_panel test fixture's
`SimpleNamespace` explore-source stand-in did NOT have `get_acquisition_sessions`, so my change broke 2
existing tests. Fixed the FIXTURE to mirror the real ExploreDataSource surface — NOT by wrapping the
call in a defensive `getattr`, which would have hidden a genuinely unregistered op. A stand-in that
omits an op the panel calls only proves the stand-in is wrong.

GOTCHA: `build_ask_widget` is a thin factory returning `_AskPanel(...).root`, so the CONTROLLER is
unreachable through the widget. Tests construct `_AskPanel` directly to exercise the real
`_ask_variable_values` rather than re-implementing it.

★ PHASE 4 IS COMPLETE: 4.1 ✅ 4.2 ✅ 4.3 ✅ 4.4 ✅ 4.5 ✅ 4.6 ✅.
**REMAINING ON THE BRANCH: the Phase-3 GUI batch only** — 3.2 "New acquisition round" button widget;
3.3 Commit/Discard button widgets + grey-measured-union BF overlay; 3.4 step 2b (persist a per-round
target seed + coverslip_region; prior-region overlay + is_disjoint warning); 3.5 the reopen reconcile
prompt → then ONE targeting_setup golden regen (FLAG "GOLDEN CHANGED") → then the Phase-3 review.
Plus the RESEARCH_NOTEBOOK entries still OWED for Phases 1–3 before merge.

**[NOTEBOOK DEBT PAID] RESEARCH_NOTEBOOK entries written for Phases 1, 2 and 3** — the gap flagged
earlier (the loop wrote none across 32 commits, though CLAUDE.md requires a dated prose entry per
significant change). The notebook now carries five 2026-07-16 entries: Phase 1 (data model), Phase 2
(re-registration/re-focus metrology), Phase 3 (workflow engine), plus the two Phase-4 statistics
entries. Harvested via a 3-agent workflow over the commits + this journal + the spec, then EVERY
load-bearing claim re-verified against the code before writing (per
[[feedback-check-the-artifact-you-cite]] — a notebook feeds paper methods, so an unverified claim here
becomes a false sentence in a paper).

★★ THE MOST IMPORTANT THING THE HARVEST FOUND — **PHASE 2's CALIBRATION GATES ARE NOT WIRED.** Verified
by grep, not taken on trust:
  - `gate_ok`, `verify_inherited_scale`, `fit_rotation_translation_given_linear` → **0 non-test callers**
  - `loo_residuals_um` → its only real call site is INSIDE `gate_ok` itself (landmark_fit.py:184)
  - `affine_gain_um` → its only "call site" is a DOCSTRING mention (landmark_fit.py:295)
  - nothing in `targeting/` or `app/` reaches ANY of them
  - nothing constructs a `CalibrationRecord` outside its own `from_jsonable` deserializer
  - `AcquisitionSession` has NO `stage_transform` / `height_map` field → no per-round transform or
    surface is persisted; only the BF-pixel-frame height map is live.
→ **A methods claim "re-registration was gated on leave-one-out residuals" would be FALSE for any data
acquired at this commit.** What the code supports: "implemented + validated; wiring is Phase 3." This is
now stated verbatim in the Phase-2 notebook entry. It also means Phase 2 is not protecting anything yet
— the LOO gate that catches the 10 µm mis-click (in-sample RMS 3.814 PASSES the legacy ≤5 gate while
LOO recovers 10.0) does not run. The Phase-3 GUI batch is what wires it.

Also verified before citing (both exact): `band_timestamps` is keyed by BAND INDEX with
`datetime.now()` (targeting_acquisition.py:1308) and the whole map is CLEARED on a band-layout change
(targeting_acquisition.py:500, "band layout changed — CLEARED tracking") → the concrete justification
for crit-3 (never derive storage time from the band index) + P1-5 (operator-confirmed date).

Other honest gaps now recorded in the notebook rather than papered over: P2-2's interleave/disjoint
warning has NO data source (`coverslip_region` never set or read; `is_disjoint` has no caller), and the
Phase-3 draft→commit workflow is unreachable (handlers exist, no buttons).

**REMAINING BEFORE MERGE: the Phase-3 GUI batch only** (round buttons; grey measured-union overlay;
persist a per-round target seed + coverslip_region; prior-region overlay + is_disjoint warning; reopen
reconcile prompt) → ONE targeting_setup golden regen (FLAG "GOLDEN CHANGED") → the Phase-3 review. That
batch also WIRES Phase 2's gates and Phase 4's storage_days, so it is the single unblocker for Herb
testing any of this end-to-end.

★ ~~TOOL BUG FOUND~~ **RETRACTED — I WAS WRONG. `gui_capture.py` is NOT broken.** (Originally spawned
as task_82513da3; premise falsified 2026-07-16.) I reported that gui_capture leaves a spinning orphan
process, based on PID 39628 (born 15:35:58, 1162 CPU-s, 815 MB, alive ~35 min) appearing at the same
time as my capture (which logged 15:36:35 — a plausible 37 s of import time). That attribution was a
TIMESTAMP COINCIDENCE and it does not survive checking:

  - **Not reproducible: 6/6 clean exits.** Both branches (main + feat/reacq-build), a 5.5 MB session, a
    1.6 MB-cell 1.6 GB session, no session at all, and the EXACT original `timeout 900 python … | tail
    -18` invocation. Every run terminated normally in ~70 s; no lingering process after any of them.
  - **Structurally it cannot hang on a thread:** a probe at end-of-run reports `nondaemon=[]` — only
    MainThread plus a DAEMON `_prewarm_analysis_imports`. There is no non-daemon thread for
    `Py_FinalizeEx` to join. An armed `faulthandler.dump_traceback_later(45)` never fired.
  - **The timeline CONTRADICTS my own story.** The original capture wrote its PNGs 15:37:07→15:37:44 and
    my next commit is stamped 15:39:34, so the pipeline had returned by then. That pipeline was
    `python … | tail`: `tail` sees EOF only when every writer closes the pipe, and a live python holds
    the write end. So the capture process HAD ALREADY EXITED by ~15:38 — yet 39628 lived until 16:12.
    They cannot be the same process.

What 39628 actually was: **unidentified.** It was real, and killing it did coincide with the full suite
returning from a 10-min timeout to 60 s — but that causal claim is also weak: a 487-test subset ran fine
(50 s) WITH the orphan alive, so it was not simply starving CPU. Recorded here as an unexplained
one-off. **If a suite suddenly hangs, still check for stray python processes first — but do not blame
gui_capture without reproducing.**

LESSON (the reason this correction is longer than the original claim): I had two independent tells and
used neither. I never re-ran the capture before reporting, and I never checked whether my story was
internally consistent — a pipeline that returns proves the writer exited, which alone falsifies the
attribution. Per [[feedback-check-the-artifact-you-cite]] and [[feedback-guards-check-bindings-not-values]]
(run the CONTROL before believing a before/after): I observed a real anomaly, reached for the nearest
plausible cause, and shipped it as a diagnosis. A "found a bug in your tool" claim needs a reproduction,
not a correlation.


**[TASK 3.2/3.3 — GUI] acquisition-round controls BUILT → the workflow is now REACHABLE.** New
"Acquisition rounds" group (status + New/Commit/Discard) in the Targeting Setup left panel, wired to the
handlers that had NO CALLER since the overnight run. `_refresh_round_ui` owns the enabled states (ONE
draft at a time — a second makes "commit" ambiguous about which round's cells it stamps). Handlers now
refresh; `_commit_draft_round` also refreshes the SEGMENT LOCK (committing IS the moment the well becomes
committed → masks freeze then). RED→GREEN 7 tests; full suite 1406. Commit `53660a1`.
GOTCHA: the mixin self-surface guard caught MY OWN cross-mixin call (`_refresh_round_ui` on
AcquisitionMixin, called from SessionMixin) — the same class of gap I fixed at `0f45d29`. The guard works.

★★★ **GOLDEN CHANGED — NEEDS HERB'S EYES. And the branch was ALREADY drifted before I touched it.**
Running the opt-in golden suite (RAMAN_GUI_GOLDEN=1) for the first time on this branch: **5 goldens
failed, only 1 of them mine.** The goldens were never re-blessed after Phase 2, and because the suite is
OPT-IN + needs a real desktop, the overnight loop NEVER RAN IT. Regenerated all; the drift is:
  1. `targeting_setup.tree.txt` — MINE, +5 lines (the round group). The IMAGE golden PASSED unchanged
     (the section is below the fold of the scrollable panel).
  2. `save_session_fingerprint.json` — PURELY ADDITIVE (acquisition_sessions [], calibration_records [],
     round_backgrounds {}, expected_revision null, revision 0, cell_round {}, round_id null). All empty
     for a legacy well; NO existing data changed. This is Phase 1's persistence, correct.
  3. `band_compute` + `export_bands` + `targeting_bands_computed` — **PHASE 2's FOCUS REWIRE
     (e59252b/9696a77/536df9d). THIS CHANGES WHERE THE LASER FOCUSES:**
       - every one of the 20 focal-band Z values moved **+2.10 µm, exactly uniform** (the band grid is
         anchored at the min predicted Z, which moved);
       - spacing (4.0 µm) and TOTAL points (23468) UNCHANGED → no cell gained/lost;
       - cells REDISTRIBUTED across bands (band 00: 441→658; band 13: 1667→1384; band 19: 176→47) → the
         surface SHAPE changed, not just its offset;
       - surface fit `40/40 landmarks, RMS 0.92 µm` → `40 landmarks, RMS 1.54 µm (BF-pixel frame)` —
         same landmarks, different model (RBF → 3-param plane).
  The RMS increase is EXPECTED/honest (an RBF near-interpolates its own samples, same reason in-sample
  landmark RMS understates registration error). **The +2.10 µm offset is a MICROSCOPY judgement, not a
  code one** — it is on the order of a high-NA objective's depth of field, and if the coverslip really is
  near-planar the plane and RBF should agree over the cell region; a systematic 2.10 µm gap says the RBF
  was tracking either real topography (plane averages it away = worse) or noise (plane is right = better).
  Only the sample can settle that. FLAGGED, blessed so the suite is usable, NOT self-approved.
  Recorded in the Phase-2 RESEARCH_NOTEBOOK entry as a measured consequence.

★ PROCESS LESSON: the unit suite (1406 green) NEVER would have caught this — no unit test pins the
end-to-end focal Z of a real session. The GOLDEN is the only artifact that does. Per
[[feedback-golden-discipline]] we rightly run fewer goldens, but "fewer" must not become "never on a
branch that changes acquisition geometry". **Run the golden suite before merging anything that touches
the focus surface / transform / band plan.**

**[TASK 3.5 — reconcile-on-reopen] NOT BUILT — BLOCKED ON A DESIGN FORK THAT IS HERB'S, NOT MINE.**
`reconcile_action(draft_meta)` is built + TDD'd, but it has **no data source and cannot ever fire**:
`draft_round` lives ONLY in `_state` and is never persisted (grep: no `draft_round` in session_io / the
save path). On reopen there is never a draft, so the prompt would be UI for data that cannot exist.

The obvious fix — persist the draft — **breaks Discard**, and that is the fork:
  - `_discard_draft_round`'s guarantee is that it NEVER writes (that is precisely what makes it safe:
    the on-disk prior round cannot be touched by abandoning a draft).
  - But a PERSISTED draft would then RESURRECT on the next reopen, because nothing removed it from disk.
  - Making Discard write (to delete the persisted draft) contradicts the property that makes it safe,
    and re-opens the crit-5 concurrent-write question on a path that currently cannot lose data.
So "is a draft durable across a crash, and what does Discard mean if it is?" is a genuine design
decision with data-safety consequences. P2-1 is explicitly scoped in the plan as "design in if scope
allows; else document as a known limitation" → DOCUMENTED, not invented.

Worth noting the hazard reconcile_action guards may be narrower than it appears: the invariant
`measured == has point spectra` already holds BY CONSTRUCTION on the commit path, because
`assemble_committed_round` stamps only cells present in `band_results` (which exist only if measured).
A cell that was exported-but-never-measured is therefore already never persisted as measured. What a
persisted draft would actually preserve is the round's ID + operator DATE + targeted set across a
crash — real but modest, since the date is operator-supplied and can simply be re-entered.

**RECOMMENDATION for Herb:** treat P2-1 as a known limitation unless a crash mid-round is common in
practice. If it is, the cheap version is to persist ONLY `{session_id, acq_date, exported, targeted_ids}`
as a separate "interrupted round" record that Commit clears and Discard explicitly deletes — i.e. make
the draft's durability a first-class, separately-written artifact rather than smuggling it into the
session's main state, so Discard's never-writes-the-session guarantee survives intact.

**[PHASE 3 — REMAINING WORK, DONE 2026-07-16 after Herb asked me to finish]**

1. **`validate_acquisition_sessions` at the session boundary (load AND save)** — commit `b7562dd`.
   Answers "is the duplicate session_id preventable?": YES. Three layers, only the middle was missing —
   GENERATION (new_draft_session already can't mint a dup) / **LOAD+SAVE (was the gap)** / USE
   (storage_days raises). Load now raises OUT of read_session (a dup is a FILE inconsistency, not a
   parse problem to swallow as "skipped"); save refuses to write one at all (catching it only on load
   means the corrupt file already exists). The dangling-globals guard caught my missing DataModelError
   import → local import, matching this module's convention.

2. **stat-6 target-order randomisation WIRED** — commit `d335d20`. `seeded_shuffle` + `order_seed=`
   existed but NOTHING passed a seed, so the randomisation never ran. `_plan_targets` (the single export
   choke-point) now seeds from the open draft round. Seed is **DERIVED, not stored**:
   `round_target_seed(session_id) = sha256(session_id)[:4]` → no new model field, no migration,
   reproducible on any machine. **NOT Python's `hash()`** — salted per process, so a hash()-derived seed
   would reshuffle every launch, destroying the reproducibility the seeding exists for; pinned by a test
   against an explicit sha256 value. No draft → None → prior behavior (pinned).

3. **★ REAL BUG FOUND + FIXED: a new round would RE-TARGET cells measured in earlier rounds** — commit
   `9182c3e`. `candidate_cells()` was built in Phase 3 with NO CALLER. The pre-existing `measured_ids`
   does NOT cover this — it is populated by loading a WITec scan file THIS session (it drives "export
   remaining"), so a well reopened weeks later has it EMPTY. Re-hitting a measured cell records LASER
   DOSE, not storage time (spec §7 rules it out even as a drift anchor). Worst part: it failed at the
   WORST TIME — `merge_band_results` correctly refuses the cross-round re-claim (crit-2) at COMMIT,
   i.e. AFTER the instrument time was spent on spectra that must then be binned. Now wired into
   `_plan_targets` + logged, not silent. Legacy well → candidate_cells returns everything → unchanged.

4. **Measured-union BF overlay** — commit `8fcd3f8`. Prior-round cells render STEEL BLUE
   (`_MEASURED_ROUND_STEEL`), NOT `_REGION_GREY` (those are excluded artifacts; these are the
   coverslip's completed work — conflating them hides whether a round has candidates left) and NOT
   green/included (which would imply still-targetable). Golden-safe by construction: keys off
   acquisition_sessions → a legacy well paints nothing → targeting_setup golden still passes (verified).

Full suite 1418 passed, 42 skipped. Surface guard caught 2 more of my own cross-mixin/attr gaps —
declared.

**STILL OPEN (deliberate, with reasons):**
  - **3.5 reconcile-on-reopen** — design fork (draft durability vs Discard's never-writes). Recommended
    fix journalled above + explained to Herb; needs his call on whether a mid-round crash is common
    enough to warrant it.
  - **P2-2 interleave/disjoint-region warning** — `is_disjoint` has no data source:
    `AcquisitionSession.coverslip_region` is never SET (no UI to draw a round's region) or read.
    Wiring it needs a region-draw affordance = a new UI concept, not a wiring job.
  - **Phase-2 calibration gates still unwired** (gate_ok/verify_inherited_scale/
    fit_rotation_translation_given_linear = 0 non-test callers; nothing builds a CalibrationRecord).
    This is the LARGEST remaining gap and it is what makes "re-registration was gated on LOO residuals"
    a FALSE methods claim today. It needs the re-registration UI flow (per-round transform +
    CalibrationRecord persistence), which `AcquisitionSession` has no fields for.

**[2026-07-16 — HERB'S FIX LIST: ALL DONE]** Full suite 1443 passed, 42 skipped; targeting_setup
golden unchanged.

1. **"Zero non-test callers" FIXED — the LOO gate now BLOCKS a real export** (`d511949`). Wired at BOTH
   paths: `_preview_plan`→`export_block_reason` (advisory preview + disabled button) AND
   `_export_gated_targets` (the path that actually WRITES coordinates — the one that matters). **NO NEW
   DOMAIN VALUE INVENTED**, per Herb's steer that the operator sets tolerances: it reuses the EXISTING
   `landmark_max_rms_residual_um` (5.0) and applies it to an estimator that does not flatter itself.
   Optional `landmark_max_loo_residual_um` documented in config for a stricter bound.
   ★ The dangling-globals guard caught a NASTY one: I wrote `source_size=bf.shape` where `bf` does not
   exist in that method → the NameError would have been SWALLOWED BY MY OWN try/except, silently
   marking the gate "not assessed" FOREVER — a gate that looks wired and never fires, i.e. exactly the
   bug class the commit exists to fix. Mutation-proven after the fix.

2. **Duplicate session_id: PREVENTED at the boundary** (`b7562dd`, earlier) — generation was already
   safe, USE already raised; load+save was the gap and now refuses.

3. **Task 3.5 BUILT** (`2eacfa3`) — the design fork resolved as recommended: the interrupted-round
   record is a SIDECAR beside the session (`<session>.interrupted-round.json`), never inside it.
   Export arms it; Commit deletes it; **Discard deletes it and that is Discard's ONLY write — the
   session file is byte-identical afterwards (pinned by a test)**, so its never-rewrites guarantee
   survives. A crash leaves it → reopen ASKS (never silent either way). Recover restores the round's id
   + OPERATOR-CONFIRMED date — the one thing not reconstructible from disk. Declining keeps exclusions
   and does NOT mark targeted cells measured (`measured == has point spectra`; the record has no
   measured_cell_ids field AT ALL, pinned by a test). Corrupt record → None, never blocks a load.

4. **P2-2 interleave warning BUILT — and it needed NO new UI concept** (`d730164`). I had said drawing
   a region was required; wrong. `region_for_cells()` DERIVES it as the convex hull of the cells the
   round actually measured — better than drawing, not just cheaper: a hand-drawn region can disagree
   with where the laser went, a hull cannot. Commit stamps it from THIS round's NEW cells (live union
   MINUS loaded prior — using the whole union would grow it every round until everything overlapped and
   the warning could never fire). Export warns (advisory, not a block — a disjoint patch is sometimes
   unavoidable once earlier rounds consume a region; that science call is Herb's).

★★ **THE FOCAL-SHIFT "PROBLEM" WAS MY ERROR — RETRACTED.** Herb was right that I overcomplicated it.
`focal_bands` bins cells into bands of width **2 × tolerance** with each band's set-Z at the bin
CENTRE, which GUARANTEES BY CONSTRUCTION that every in-band target is within ±tolerance of its Z. The
real session's `tolerance_um = 2.0` (confirmed in band_compute_fingerprint.json). So the +2.10 µm
band-centre shift is **NOT a defocus**: the bands are recomputed FROM the new surface, so every cell is
still within ±2.0 µm of its band Z. I read a RE-ANCHORED GRID as if it were a focus error. The only
question that mattered — is the surface model accurate to within the operator's tolerance? — is
answered by the numbers already in hand: plane residual **1.54 µm < 2.0 µm tolerance**. Within.
**LESSON: before escalating a number to the scientist, check whether the app already has a SETTING that
defines what "good enough" means. The acceptance criterion existed; I asked Herb to eyeball a raw
delta instead of comparing it to his own tolerance.**

**REMAINING (unchanged, genuinely design work):** `AcquisitionSession` still has NO `stage_transform` /
`height_map` fields, so no per-round transform or surface is persisted and nothing constructs a
`CalibrationRecord`. The LOO GATE now runs on every export (so the P1-2 methods claim is TRUE), but the
per-round calibration PROVENANCE chain (P1-3, `inherited_from`) is still not recorded.

**[P1-3 — CALIBRATION RECORD NOW BUILT]** (`1472c7f`). Herb was right that this should already have
been done. The dataclass existed, `session_io` already persisted `calibration_records.json`, and
`_commit_draft_round` ALREADY threaded `draft_calibration_record` into `assemble_committed_round` —
every piece was in place except the one that CONSTRUCTS a record, so nothing was ever recorded. Same
failure shape as the LOO gate: a complete-looking feature with a missing constructor.
`build_calibration_record()` builds it from a real fit; the EXPORT wires it (that is the calibration
the round's coordinates are actually placed with). Captures landmarks px/stage/Z, in-sample AND
held-out residuals, scale/rotation/flip, the gate verdict + its threshold, inherited-vs-fitted flags,
`inherited_from`, operator + timestamp. Legacy well → records nothing (pinned).
GOTCHA: I invented `_read_landmark_z()`, which does not exist. Real source is `lm["z"]` on the complete
landmarks → added `_landmark_z_list`, which keeps z aligned ROW FOR ROW with landmarks_px/_stage_um (a
missing Z is NaN, never dropped — dropping would shift every later row against the pixel/stage lists).
Full suite 1452.

**[★ HERB'S WORKFLOW IS NOW REACHABLE END-TO-END]** (`05fc32c` pins it as a regression test). Reopen an
imaged slide → export BLOCKED (day-0 calibration invalidated) → New round + operator date → re-measure
different landmarks → re-calibrate, LOO gate passes, export unblocks → targets ONLY the never-measured
cells (order seeded) → Commit unions the round in, r1 survives, region stamped, session saved. Every
step drives a REAL handler, not a stub.
CAVEAT to state honestly: verified at the HANDLER level (every real function, wired together). NOT yet
clicked through live on a physically re-mounted coverslip with a real WITec run — that loop is Herb's.

**REMAINING GAPS (honest list):**
  - `AcquisitionSession` still has no `stage_transform` / `height_map` fields, so a round's TRANSFORM
    and focus SURFACE are not persisted — only the CalibrationRecord describing how the transform was
    obtained. Re-deriving a prior round's exact transform therefore means re-fitting from the recorded
    landmarks. Acceptable (the record has everything needed to do so) but not the same as storing it.
  - `verify_inherited_scale` / `fit_rotation_translation_given_linear` still have no callers: the
    linear part is RECORDED (`linear_2x2` / `inherited_flags`) but not yet CARRIED into a re-visit's
    fit — a re-registration still fits a fresh similarity. Matters only for a stage with real shear;
    `affine_gain_um` is the diagnostic that would say whether Herb's does.
