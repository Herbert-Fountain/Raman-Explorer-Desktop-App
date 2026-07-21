# Typed bridge interfaces (roadmap E12) — implementation plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> Grounded in the adversarially-verified bridge map (workflow `e12-bridge-map`, 2026-07-08; raw map
> in the session scratchpad). Replaces the two untyped bridge dicts with typed facades the window
> builders (E13) take in their constructor. TDD; each step always-green.

**Verified surface (from the map, critique verdict "complete enough to design"):**
- `_explore_ops` (created `:5221`, never reassigned): 7 ops registered atomically at the END of the
  Explore builder (`:15084-15111`). Data ops `get_art` (`lambda: art` → now a RamanDataset),
  `get_groups` (copy), `band_means` (`(a,b)` or `(None,None)`), `get_point_spectra` (`|None`),
  `get_gate_group` (**dormant — no bridge consumer**). Command ops `autobuild(sync=)`,
  `set_selection(ids)`. Consumers before Explore-open legitimately fall back.
- `_targeting_shared` (created `:5219`, never reassigned): `state` = the shared `AppState` **by
  identity** (`:5364`), + 5 optional callbacks published by different builders (`reapply_orient`,
  `show_nucleus_points`, `export_targets`, `reapply_explore_orient`, `reapply_results_orient`).
- The `get_art` None-sinks (`:3467/:4143/:15183/:15214`) are already safe (E17 P4: `from_art(None)` /
  `compute_snapshot(None)` handle None) — but the typed `get_art()` returns an empty `RamanDataset`,
  never None, removing the class entirely.

## Phase 1 (this plan) — additive typed facades  *(pure-ish, zero runtime risk, no launch)*

**Files:** create `src/bridges.py`, `src/test_bridges.py`; construct the facades where the dicts are
created (`napari_explorer.py` ~:5219-5221).

- [ ] **A1 — Failing tests** (`src/test_bridges.py`): `ExploreDataSource` dispatches each registered
  op; **falls back correctly when unregistered** (get_art → empty `RamanDataset` (never None), groups
  → `{}`, band_means → `(None,None)`, point_spectra/gate_group → None, commands no-op); command ops
  pass args. `TargetingBridge`: `.state` returns the live shared object by identity (None pre-publish),
  each callback dispatches or returns None when unpublished (no error).
- [ ] **A2 — RED.**
- [ ] **A3 — Implement `src/bridges.py`** — `ExploreDataSource(ops)` + `TargetingBridge(shared)` as
  thin facades over the underlying dicts, centralizing each op's correct fallback (`get_art` → empty
  `RamanDataset`). Pure (only imports `raman_dataset`).
- [ ] **A4 — GREEN. A5 — Full suite.**
- [ ] **A6 — Construct (additive, unused):** at `napari_explorer.py` ~:5221 add
  `_explore_source = bridges.ExploreDataSource(_explore_ops)` and
  `_targeting_bridge = bridges.TargetingBridge(_targeting_shared)`. `py_compile` + suite. Commit
  `feat(bridge): typed ExploreDataSource + TargetingBridge facades (E12 P1)`.

## Phase 2+ (separate plans) — migrate consumers  *(behaviour-preserving; adversarial review)*
Migrate `_explore_ops.get(name, ...)()` / `_targeting_shared.get("state") or {}` call sites to the
typed facades, cluster by cluster (get_art readers first). Then E13 gives each window builder the
typed facade in its constructor. Drop the dormant `get_gate_group` or fold the `ctx.gate_group`
channel onto it. The always-present-`state` win (killing the `or {}` idiom + the placeholder-clobber
latent bug at `:4595/:4626/:4662`) comes when `state` is guaranteed at construction.

## Self-review
- Phase 1 is additive (facades wrap the live dicts; nothing consumes them yet) → zero runtime risk.
  The fallback semantics are the map's (get_art never None; command no-op; state by identity). Consumer
  migration is deferred with adversarial review since it is behaviour-touching + un-GUI-verified.
