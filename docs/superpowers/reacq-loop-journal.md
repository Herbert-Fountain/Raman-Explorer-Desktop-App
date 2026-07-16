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
Commit: <pending>.

**Next unchecked task:** Task 1.4 — multi-session merge: `MergedResult` gains `round_id` +
`with_round`; `merge_band_results(seed=...)` refuses a CROSS-round `(kind,cell_id)` re-claim while
within-round duplicates stay first-wins. In `src/raman/session/pointlist_results.py`.
