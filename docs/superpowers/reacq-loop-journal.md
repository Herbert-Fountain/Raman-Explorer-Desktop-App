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
**Next turn: the Phase-1 Opus code-review subagent** over the full Phase-1 diff (per the mission's
AFTER-EACH-PHASE rule), fix any CONFIRMED bug via TDD, THEN start Phase 2 (Task 2.1 LOO gate).
