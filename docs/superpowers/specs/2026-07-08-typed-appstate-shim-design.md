# Typed AppState — the dict-view shim (E11 keystone) — design

> Origin: roadmap `docs/planning/REFACTORING_PLAN.md` milestone **E11**. The three completed slices
> (DisplayState / FLState / AnalysisState) each added a typed model + routed *serialization* through
> it, but each **deliberately deferred the dict-view shim** ("revisit on a high-value, entangled
> concern"). This is that concern. The shim is what makes a typed sub-object the runtime **source of
> truth** while every legacy `_state[...]` access keeps working — the precondition for
> `AnalysisState.invalidate()` to replace the scattered cache-clears, and the gate for the
> window-builder class work (E12+).
>
> **De-risking:** grounded in an exhaustive, adversarially-verified site-map of all 746 `_state`
> references (workflow `e11-state-site-map`, 2026-07-08; 12 agents; raw map saved to the session
> scratchpad). Every mapping-surface claim below was independently re-verified against the file by a
> completeness critic. Line anchors are from that sweep (they drift — match on content when editing).

## Problem

`_state` is a single untyped dict, created once inside the Targeting Setup builder
(`napari_explorer.py:5387`, 7 seed keys) and grown lazily to **84 keys** across ~656 accesses. It is
published by identity to the Explore/Results panels (`_targeting_shared["state"] = _state` at
`:5413`) and mutated live from all three windows. The typed models added in the prior slices only
bite at the serialization edge; at runtime the plain dict is still the source of truth, so:

- Cache invalidation is scattered and error-prone: `band_field`/`band_fill_rgba` are cleared to
  `None` at **5 sites** by hand (`:8395`, `:8396`, `:6094`, `:8601`, `:8656`), with a load-bearing
  **asymmetry** (see below) that is invisible and easy to break.
- There is no seam for the window-builder controllers (E12+): they need a typed state slice to take
  in their constructor, not a 84-key untyped dict.

## What the shim must reproduce (verified mapping surface)

The whole-`_state` object is touched by a **small, closed** set of operations (everything else is
per-key subscript on nested containers, which the shim never sees):

| Operation | Used? | Consequence for the shim |
|---|---|---|
| `_state[k]`, `_state[k] = v` | yes (pervasive) | `__getitem__`/`__setitem__` |
| `.get(k)`, `.get(k, default)` | yes (pervasive; non-None defaults at `:6222/:6749/:8322/:9102`) | must honor an arbitrary default |
| `setdefault(k, mutable)` | yes (~20 sites) | **must return the LIVE stored object** so chained `.append`/`.add`/`[k]=` mutate the persisted value |
| truthiness `… or {}` | yes (**~20** `_targeting_shared.get("state") or {}` sites) | **must be truthy when populated** — else the real state is silently swapped for a throwaway `{}` and reads/writes vanish (hazard H1) |
| `isinstance(x, dict)` | yes (**2** sites: `:14464`, `:14849`) | a non-`dict` mapping fails the check (hazard H2) |
| iterate / `.keys/.items/.values/.update/.copy/.pop`/`del`/`==`/`dict(_state)`/`**_state` | **no** (critic-confirmed) | not required; if ever called, fail loud (never silently) |

**Lifetime (verified):** exactly one construction site (`:5387`), **no rebind anywhere** (only ever
mutated in place → the shim can be a long-lived mutable object), one identity-preserving bridge
publish (`:5413`), and two whole-object reads (`:5413` bridge; `:10722`
`DisplayState.from_dict(_state)`, which is `.get`-only and keeps no reference).

## Approaches considered

**A. `AppState(collections.abc.MutableMapping)` — typed dataclasses are the source of truth; dict
syntax routes to them; everything unmigrated lives in a permissive `_extra` dict. (CHOSEN.)**
The `MutableMapping` mixin methods (`get`, `setdefault`, `__contains__`, …) are defined **in terms
of** our `__getitem__`/`__setitem__`, so routing is honored with **no possible silent bypass**.
Costs, both small and explicit: (1) `MutableMapping` is not a `dict`, so the 2 `isinstance(x, dict)`
sites must be widened to `isinstance(x, collections.abc.MutableMapping)`; (2) truthiness must be
pinned with `__bool__`. This keeps the existing, already-tested `AnalysisState` dataclass as the
genuine runtime core (matches the roadmap's "dataclasses at the core") and reuses it verbatim for
both runtime and serialization.

**B. `AppState(dict)` subclass with dataclasses that route data *out* of the dict.** Rejected:
`dict`'s C-level `get`/`setdefault`/`__contains__` **bypass** overridden `__getitem__`/`__setitem__`
and read the underlying storage directly. Since `setdefault("ask_results", [])` (`:4652`) and
pervasive `.get` are used on routed keys, this reintroduces exactly the silent-divergence class the
adversarial reviews exist to catch. This is the fragile shortcut to avoid.

**C. `AppState(dict)` subclass where the dict *is* the storage and the dataclasses are thin views
over it.** Robust (no overrides, `isinstance`/truthiness free), but the dict — not the dataclass —
owns the data, so it's a weaker realization of "typed at the core," and it forces a second,
dict-backed representation of each concern alongside the standalone dataclass used for
serialization (duplication). A reviewer suggested a dict subclass for the free `isinstance`;
approach A pays one explicit `isinstance` edit to avoid C's duplication and keep one authoritative
class per concern.

## Architecture (approach A)

`AppState` becomes a `MutableMapping` that holds the typed sub-objects (`display`, `fl`, `analysis`)
plus `_extra: dict`. A **routing table** maps a small allow-list of top-level string keys onto a
sub-object attribute of the same name; **every other key** (nested containers, glue, image arrays,
un-migrated scalars) falls through to `_extra` unchanged.

```
class AppState(MutableMapping):
    display, fl, analysis  (typed dataclasses, unchanged)
    _extra: dict           (everything not yet migrated — permissive, arbitrary keys incl. glue)

    _ROUTED = { "<key>": "<subobj-name>", ... }   # key routes to getattr(self.<subobj>, key)

    __getitem__(k)  -> routed ? getattr(sub, k) : _extra[k]   (routed keys never KeyError)
    __setitem__(k,v)-> routed ? setattr(sub, k, v) : _extra[k]=v
    __delitem__,(__iter__),(__len__)  # complete the ABC
    __contains__(k) -> k in _ROUTED or k in _extra
    __bool__        -> True   # an AppState is never the "missing" case the `or {}` guards against
```

**This milestone routes exactly one concern — AnalysisState** (the stated first consumer). Its 8
top-level keys route to `self.analysis`:
`band_field`, `band_fill_rgba`, `selected_band`, `band_results_token`, `group_stats_result`,
`ask_results`, `band_results`, `background_spectrum`. DisplayState scalars and everything else stay
in `_extra` for now (a clean follow-on), which keeps the live GUI-verify surface tight.

**Construction** (`:5387`): the 7-key dict literal becomes
`app_state.AppState.from_runtime({<the 7 keys>})` (a classmethod that seeds `_extra` via
`__setitem__`; none of the 7 are routed keys). **Publish** (`:5413`) is unchanged — the AppState
instance itself is placed at `_targeting_shared["state"]`, preserving the identity every alias
reader depends on.

### `invalidate()` and the verified asymmetry

The band-image cache has a load-bearing asymmetry the refactor **must preserve**:

- `band_field` is dropped **only** when the plan/transform changes (`:8395`).
- `band_fill_rgba` is dropped there **and** on collected/exported-status changes (`:6094`, `:8601`,
  `:8656`) — i.e. more often, because the fill re-tints when the target set changes but the
  underlying field does not.

So `AnalysisState.invalidate()` gains a keyword:

```
def invalidate(self, *, fill_only: bool = False) -> None:
    if not fill_only:
        self.band_field = None
    self.band_fill_rgba = None
```

Wiring: `:8395`+`:8396` (both drop) → `self.analysis.invalidate()`; `:6094`, `:8601`, `:8656`
(fill only) → `self.analysis.invalidate(fill_only=True)`. `:8397` `selected_band = None` is a
selection reset, **not** a cache drop — it stays a routed write, out of `invalidate()`.

## Hazards preserved (from the verified register)

- **H1 truthiness** → `__bool__` returns True (tested against the `… or {}` idiom).
- **H2 `isinstance(x, dict)`** → widen `:14849` (the check on the whole state `st`) to
  `MutableMapping`. `:14464` checks the **fl sub-dict** (`st.get("fl")`), which stays a plain dict in
  `_extra` → still passes `isinstance(_, dict)`, left unchanged.
- **H3 identity** → the AppState instance itself is published at `:5413`; never a snapshot.
- **H4 `setdefault` returns the live object** → guaranteed by the `MutableMapping` mixin
  (`ask_results` append chains land on `self.analysis.ask_results`).
- **H5 nested containers stay live** → `_state["fl"]`, `mosaic_cells`, `landmarks`, `stitch`,
  `layer_display`, `scale_bar`, sets, `nucleus_manual_mask` ndarray, etc. remain plain `_extra`
  entries; the getter returns the same object (never a copy). **`_state["fl"]` is the runtime plain
  dict, NOT the FLState object** — not routed.
- **H8 present-None sentinels** → routed dataclass fields default to `None` and accept explicit-None
  writes (e.g. `band_field`), so "present and None" is distinguishable and preserved.
- **H9 glue is untyped** → busy flags, Qt signal carriers, dialog handles, the smuggled
  `_update_acq_estimate` callable, and mode flags all land in `_extra` with no coercion. **No typed
  field ever holds glue** — the typed surface stays domain-only; a `RuntimeFlags` extraction is a
  separate future step, out of scope here.
- **H10 cross-window writes** → `background_spectrum` (`:15093`, routed) and `subtract_background`
  (`:13510`, `_extra`) written through the bridge alias land on the one shared AppState.
- **H13 `"fl"` collision** → top-level `_state["fl"]` (runtime dict) vs per-cell `cell["fl"]` inside
  `mosaic_cells`; only the former is a `_state` key — the shim never sees the latter.

## Scope

**In:** the `AppState` MutableMapping shim; routing the 8 AnalysisState keys; `invalidate(fill_only=)`;
the construction swap (`:5387`) and one `isinstance` widen (`:14849`); wiring the 5 invalidation
sites.

**Out (explicit non-goals):** routing DisplayState/FL/image/segmentation/blank/band_plan/calibration
keys (clean follow-ons, one concern per commit); extracting a typed `RuntimeFlags`; the full session
round-trip golden (roadmap P0, still open); AnalysisState Task B's explicit `from_dict` normalization
on restore (lower-value; the keys route correctly regardless).

## Testing

The shim is **pure Python → fully headless-testable**, which is where the real logic risk lives:

- Mapping surface: `__getitem__`/`__setitem__` round-trip for a routed key and an `_extra` key; `.get`
  with/without default; `setdefault` on a routed list (`ask_results`) returns the **same** list and
  appends persist to `self.analysis.ask_results`; `setdefault` on an `_extra` key returns the live
  container; `__contains__`; `bool(AppState())` is True; `isinstance(AppState(), MutableMapping)`;
  `from_runtime` seeds `_extra` and preserves a non-empty `landmarks`.
- Routing correctness: `_state["band_field"] = X` ⇒ `_state.analysis.band_field is X` and vice
  versa; `_state.analysis.invalidate()` clears both caches as seen through `_state["band_field"]`;
  `invalidate(fill_only=True)` clears only the fill.
- `AnalysisState.invalidate(fill_only=)` asymmetry unit test (additive; the existing
  no-arg-clears-both test stays green).

The only GUI-verifiable risk is the single construction swap + the live cross-window paths → one
focused launch-verify (band overlay re-tint on band-select/exported-status change; FL combine-export
toggle; Explore→Targeting cross-window write).

## Risk gradient (always-green, one commit per step)

1. `AnalysisState.invalidate(fill_only=)` + tests — additive, zero-risk, no launch.
2. `AppState` MutableMapping shim + exhaustive shim tests — additive (AppState not yet used by the
   app), zero-risk, no launch.
3. Construction swap (`:5387` → `from_runtime`) + `isinstance` widen (`:14849`) — behaviour-touching
   → launch-verify.
4. Wire the 5 invalidations through `invalidate()` — behaviour-touching → launch-verify (same
   session as step 3).

## Relationship to the roadmap

Delivers E11's "keep AppState dict-like (shim) during the transition." Unblocks E12 (typed bridge)
and E13 (window-builder controllers), which can now take a typed state slice. The
`_extra`-holds-glue split is the down payment on the roadmap's `RuntimeFlags` separation.
