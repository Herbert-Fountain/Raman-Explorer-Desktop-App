# Phase-B decomposition tooling

Helpers for converting `targeting_window.open()`'s nested closures into
`TargetingWindow` methods (see `docs/superpowers/plans/2026-07-09-per-cell-data-model-plan.md`,
Phase B, and the `CODEBASE_HEALTH.md` progress log). Run from the repo root.

## `depgraph.py` — pick the next cluster
```
python tools/refactor/depgraph.py
```
Prints, for chosen targets, the transitive set of closures that must become methods
(a closure can only move once every closure it *calls* is a method) and the
non-closure locals (widgets/modules) it reads. Edit the target list at the bottom.
Pick the highest line-yield closure whose transitive closure-dep set is small.

## `convert_closure.py` — convert one closure, leaf-first
```python
import sys; sys.path.insert(0, "tools/refactor")
import convert_closure as cc
cc.convert("_corner_count", imports=["import landmarks as _lmk"], dry_run=True)   # inspect
cc.convert("_corner_count", imports=["import landmarks as _lmk"])                 # apply
```
Per closure it: dedents to a top-level function → inserts `self` → rewrites the
**exact** `_state`/widget NAME tokens via `tokenize` (comments & string literals are
never touched — a blind text-replace would corrupt e.g. a docstring that says
`_corner_pts()`) → injects `imports` after the docstring → re-indents into a method →
deletes the closure → rewires every `NAME(` call site to `self.NAME(`.

- `rewrites=`: extra name→replacement pairs beyond the default `_state`→`self._state`
  (e.g. `{"cfg": "self._cfg", "band_tol_spin": "self._band_tol_spin"}`). Only pass ones
  `symtable` says are *free* vars of the closure (not locally assigned).
- `imports=`: module imports to add in-method (do **not** hoist to module scope — that
  fights the app's lazy-import startup; see the plan's B2.5+ note).
- Widgets a converted method reads must be promoted first: add `self._X = X` at the
  widget's creation site (keep the local `X` for the closures still using it), then pass
  `rewrites={"X": "self._X"}`.

**Order matters:** convert leaves first, so each dependency is already a method (and its
call sites already `self.`-prefixed) when its callers are converted.

## Verify after each cluster (never skip)
```
python -m pytest src/test_no_dangling_globals.py src/test_codebase_metrics.py -q   # fast; guard catches a missed call site (unresolved global)
RAMAN_GUI_GOLDEN=1 python -m pytest src/test_gui_golden.py -q                      # ~90s
python -m pytest src -q --ignore=src/test_gui_golden.py                            # ~140s
```
Then ratchet `MAX_FN_LINES` down in `src/test_codebase_metrics.py`. Eyeball each
generated method against its original before applying (dry_run) — especially for
science-affecting closures — since the golden confirms build+load but does not drive
every interaction.
