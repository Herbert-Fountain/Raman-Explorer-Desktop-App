# Typed AppState — the dict-view shim (E11 keystone) — implementation plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: `superpowers:executing-plans` (inline; launch-verify
> checkpoint at Tasks C+D). TDD every pure step. Steps use `- [ ]` checkboxes.

**Goal:** Make `_state` an `app_state.AppState` that behaves like a mutable mapping (all 746 legacy
`_state[...]` accesses keep working) while the typed `AnalysisState` dataclass becomes the runtime
**source of truth** for its 8 keys — proving the shim by replacing the 5 scattered band-cache
invalidations with `AnalysisState.invalidate()`.

**Architecture:** Spec `docs/superpowers/specs/2026-07-08-typed-appstate-shim-design.md` (read it — it
carries the verified mapping-surface census, the routing boundary, the invalidation asymmetry, and
the hazard register). Approach A: `AppState(collections.abc.MutableMapping)` with typed sub-objects +
a permissive `_extra` dict; route only the AnalysisState concern this milestone.

**Tech Stack:** Python stdlib (`collections.abc.MutableMapping`, `@dataclass`), pytest. No new deps.

**Convention:** flat test imports; `python -m pytest src/... -q` and check the exit code.
Commit trailer: `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.

**Verified anchors (2026-07-08 site-map; match on content — lines drift):** construction
`:5387-5410` (7 keys); bridge publish `:5413`; `isinstance(st, dict)` `:14849`; band-cache
invalidations `:8395`+`:8396` (both) / `:6094` `:8601` `:8656` (fill only); `:8397`
`selected_band=None` (selection reset, NOT a cache drop); band-cache reads all via `.get`
(`:12132`, `:12160`, `:12206`); cache writes `:12152`, `:12197`.

---

## Task A — `AnalysisState.invalidate(fill_only=)` — preserve the cache asymmetry  *(additive, zero-risk, no launch)*

**Files:** `src/app_state.py`, `src/test_app_state.py`.

The band-cache has a load-bearing asymmetry (spec §invalidate): `band_field` drops only when the
plan/transform changes (`:8395`); `band_fill_rgba` drops there **and** on collected/exported-status
changes (`:6094`/`:8601`/`:8656`). A single unconditional `invalidate()` would over-clear the field.

- [ ] **A1 — Failing test** (append to `src/test_app_state.py`):

```python
def test_analysis_invalidate_fill_only_keeps_the_field():
    a = app_state.AnalysisState()
    a.band_field = "FIELD"; a.band_fill_rgba = "RGBA"
    a.invalidate(fill_only=True)
    assert a.band_field == "FIELD"       # field survives a status-only change
    assert a.band_fill_rgba is None      # only the fill drops
    # and the default (both) still clears everything
    a.band_fill_rgba = "RGBA2"
    a.invalidate()
    assert a.band_field is None and a.band_fill_rgba is None
```

- [ ] **A2 — Run, verify RED** (`TypeError: invalidate() got an unexpected keyword 'fill_only'`).
  `python -m pytest src/test_app_state.py -q`

- [ ] **A3 — Implement** — replace `AnalysisState.invalidate` in `src/app_state.py`:

```python
    def invalidate(self, *, fill_only: bool = False) -> None:
        """Clear the derived band-image cache. Preserves the verified asymmetry (napari_explorer
        :8395 vs :6094/:8601/:8656): the smoothed fill (band_fill_rgba) re-tints whenever the
        collected/exported set changes, but the coarse field (band_field) only needs rebuilding
        when the plan/transform changes. So a status-only change passes fill_only=True."""
        if not fill_only:
            self.band_field = None
        self.band_fill_rgba = None
```

- [ ] **A4 — Run, verify GREEN** (the new test + the existing `test_analysis_invalidate_clears_only_the_derived_cache` both pass).
- [ ] **A5 — Full suite. Commit.**

```
feat(state): AnalysisState.invalidate(fill_only=) preserves the band-cache asymmetry (E11 shim A)
```

---

## Task B — `AppState` dict-view shim (`MutableMapping`) + exhaustive tests  *(additive, zero-risk, no launch)*

**Files:** `src/app_state.py`, `src/test_app_state.py`.

Make `AppState` a `MutableMapping` holding the typed sub-objects + `_extra`, routing only the 8
AnalysisState keys. AppState is not yet used by the app, so this is additive.

- [ ] **B1 — Failing tests** (append to `src/test_app_state.py`). Cover the full verified surface
  AND the real usage patterns from the site-map (so Task C's construction swap is de-risked headless):

```python
import collections.abc as _abc
import layer_display as _ld


_ANALYSIS_KEYS = {"band_field", "band_fill_rgba", "selected_band", "band_results_token",
                  "group_stats_result", "ask_results", "band_results", "background_spectrum"}


def test_appstate_is_a_mutable_mapping_and_truthy():
    s = app_state.AppState()
    assert isinstance(s, _abc.MutableMapping)     # H2: passes the widened isinstance gate
    assert bool(s) is True                        # H1: never the "missing" case behind `or {}`
    assert (s or {}) is s                          # the exact `_targeting_shared.get("state") or {}` idiom


def test_appstate_extra_key_roundtrip_and_get_default():
    s = app_state.AppState()
    s["bf_img"] = "IMG"
    assert s["bf_img"] == "IMG" and s.get("bf_img") == "IMG"
    assert s.get("missing") is None
    assert s.get("view_rot", 0) == 0              # H7: non-None default honored for an absent key
    assert "bf_img" in s and "missing" not in s


def test_appstate_routes_analysis_keys_to_the_typed_field_both_ways():
    s = app_state.AppState()
    s["band_field"] = "FLD"                        # dict-write -> typed field
    assert s.analysis.band_field == "FLD"
    s.analysis.band_fill_rgba = "RGBA"             # typed-write -> dict-read
    assert s["band_fill_rgba"] == "RGBA" and s.get("band_fill_rgba") == "RGBA"
    assert set(_ANALYSIS_KEYS) <= set(s)           # routed keys are always present
    # routed keys never KeyError even before first write (all reads in the app use .get anyway)
    assert app_state.AppState()["band_field"] is None


def test_appstate_invalidate_visible_through_the_mapping():
    s = app_state.AppState()
    s["band_field"] = "FLD"; s["band_fill_rgba"] = "RGBA"
    s.analysis.invalidate(fill_only=True)
    assert s["band_field"] == "FLD" and s.get("band_fill_rgba") is None
    s["band_fill_rgba"] = "RGBA2"
    s.analysis.invalidate()
    assert s.get("band_field") is None and s.get("band_fill_rgba") is None


def test_appstate_setdefault_returns_the_live_object():
    s = app_state.AppState()
    # H4/H5: extra-key mutable default — chained append must persist
    lst = s.setdefault("landmarks", [])
    lst.append({"label": "x"})
    assert s["landmarks"] == [{"label": "x"}]
    # routed list (ask_results) — setdefault returns the SAME list, appends land on analysis
    got = s.setdefault("ask_results", [])
    got.append({"q": 1})
    assert s.analysis.ask_results == [{"q": 1}] and s["ask_results"] is s.analysis.ask_results


def test_appstate_nested_fl_dict_stays_a_plain_dict():
    s = app_state.AppState()
    fl = s.setdefault("fl", app_state.FLState.new_state_dict())
    assert isinstance(fl, dict)                    # H2/H13: the runtime fl value is a plain dict
    fl.setdefault("gates", {})["0"] = {"thresholds": [1.0], "groups": []}
    assert s["fl"]["gates"]["0"]["thresholds"] == [1.0]   # in-place nested mutation persists


def test_appstate_from_runtime_seeds_extra_and_preserves_landmarks():
    seed = {"bf_img": None, "landmarks": [{"label": "TL"}], "active_landmark": None,
            "view_flip_h": False, "view_rot": 0}
    s = app_state.AppState.from_runtime(seed)
    assert s["landmarks"] == [{"label": "TL"}]     # seeded non-empty
    assert s.get("view_rot") == 0
    assert isinstance(s, _abc.MutableMapping) and bool(s) is True


def test_appstate_is_usable_by_displaystate_from_dict():
    # H14: DisplayState.from_dict(_state) is .get-only; must work on the shim
    s = app_state.AppState.from_runtime({"view_flip_h": True, "view_rot": 90})
    d = app_state.DisplayState.from_dict(s)
    assert d.view_flip_h is True and d.view_rot == 90
```

- [ ] **B2 — Run, verify RED** (`AttributeError`/`TypeError` — AppState isn't a MutableMapping yet).

- [ ] **B3 — Implement in `src/app_state.py`.** Add the import and rewrite `AppState`:

```python
from collections.abc import MutableMapping


@dataclass
class AppState(MutableMapping):
    """Aggregate typed application state, exposed as a mutable mapping (roadmap E11 dict-view shim).

    A routing table maps a small allow-list of top-level string keys onto a typed sub-object field
    of the same name; every other key — nested containers (fl/mosaic_cells/stitch/...), image
    arrays, glue/runtime flags, and un-migrated scalars — falls through to a permissive `_extra`
    dict. This lets the legacy ``_state[...]`` accesses keep working unchanged while a typed
    sub-object becomes the runtime source of truth for its concern, migrated one concern at a time.

    This slice routes ONLY the AnalysisState concern (the first consumer, `invalidate()`). No typed
    field ever holds glue — glue lives only in `_extra`.
    """
    display: DisplayState = field(default_factory=DisplayState)
    fl: FLState = field(default_factory=FLState)
    analysis: AnalysisState = field(default_factory=AnalysisState)
    _extra: dict = field(default_factory=dict)

    # key -> the sub-object attribute (same name) that owns it. Extend per concern.
    _ROUTED = {k: "analysis" for k in (
        "band_field", "band_fill_rgba", "selected_band", "band_results_token",
        "group_stats_result", "ask_results", "band_results", "background_spectrum")}

    @classmethod
    def from_runtime(cls, initial: dict | None = None) -> "AppState":
        """Build the runtime state from the legacy seed dict (napari_explorer :5387). Keys route
        through __setitem__ (none of the current 7 seed keys are routed, so they land in _extra)."""
        s = cls()
        for k, v in (initial or {}).items():
            s[k] = v
        return s

    # --- MutableMapping surface (routes analysis keys; _extra for the rest) ---
    def __getitem__(self, key):
        sub = self._ROUTED.get(key)
        if sub is not None:
            return getattr(getattr(self, sub), key)   # routed keys are always present
        return self._extra[key]

    def __setitem__(self, key, value):
        sub = self._ROUTED.get(key)
        if sub is not None:
            setattr(getattr(self, sub), key, value)
        else:
            self._extra[key] = value

    def __delitem__(self, key):
        if key in self._ROUTED:
            raise KeyError(f"routed key {key!r} cannot be deleted")   # no del site exists (verified)
        del self._extra[key]

    def __contains__(self, key):
        return key in self._ROUTED or key in self._extra

    def __iter__(self):
        seen = set(self._ROUTED)
        yield from self._ROUTED
        for k in self._extra:
            if k not in seen:
                yield k

    def __len__(self):
        return len(self._ROUTED) + sum(1 for k in self._extra if k not in self._ROUTED)

    def __bool__(self):
        # An AppState is never the empty/"missing" case that the ~20 `_targeting_shared.get("state")
        # or {}` sites guard against (that guard is really a None-check). Always truthy so a populated
        # state is never silently swapped for a throwaway {} (hazard H1).
        return True
```

  *Notes:* `MutableMapping` provides `get`/`setdefault`/`pop`/`update`/`keys`/`items`/`values`/
  `clear` in terms of the five methods above — all route correctly, no dict C-level bypass. The
  `@dataclass` + `MutableMapping` combo works: the dataclass supplies fields/`__init__`; we supply
  the abstract methods. (Dataclass generates `__eq__`; `MutableMapping` needs `__hash__=None` which
  dataclass already sets — fine, AppState is never hashed.)

- [ ] **B4 — Run, verify GREEN** (all new + existing app_state tests pass).
- [ ] **B5 — Full suite (`python -m pytest src -q`), expect 433+new passed, 10 skipped. Commit.**

```
feat(state): AppState dict-view shim (MutableMapping) routing the AnalysisState concern (E11 shim B)
```

---

## Task C — Swap the construction + widen the isinstance gate  *(behaviour-touching → launch-verify)*

**File:** `src/napari_explorer.py`.

- [ ] **C1 — Construction (`:5387-5410`).** Confirm `import app_state as _app_state` (or the alias
  used by the existing DisplayState/FL serialization) is available in this builder scope; add a local
  import at the top of the builder if not. Replace the `_state = { ... }` literal with:

```python
        _state = _app_state.AppState.from_runtime({
            "bf_img": None,
            "bf_path": None,
            "landmarks": _lmk.default_corner_landmarks(),
            "active_landmark": None,
            "view_flip_h": False,
            "view_flip_v": False,
            "view_rot": 0,
        })
```

  (Preserve the explanatory comments as-is above/inside the dict for the reader.) The publish at
  `:5413` (`_targeting_shared["state"] = _state`) is UNCHANGED — the AppState instance is published
  by identity.

- [ ] **C2 — Widen the isinstance gate (`:14849`).** `st = _targeting_shared.get("state")` is now an
  AppState (a `MutableMapping`, not a `dict`). Replace:

```python
            if isinstance(st, dict):
```

  with (add `import collections.abc as _cabc` near the top of that builder if not present, or use
  the module already imported):

```python
            if isinstance(st, _cabc.MutableMapping):
```

  Leave `:14464` unchanged — it checks the **fl sub-dict** (`st.get("fl")`), which stays a plain dict.

- [ ] **C3 — Verify headless.** `python -m py_compile src/napari_explorer.py`;
  `python -c "import ast; ast.parse(open('src/napari_explorer.py',encoding='utf-8').read())"`;
  `python -m pytest src -q` (unchanged count, green). This exercises import + the structural
  main()-smoke test; the runtime paths need C+D's launch-verify.

- [ ] **C4 — Commit** (do NOT tick the roadmap box until launch-verify).

```
refactor(state): construct _state as AppState shim + widen the fl-combine isinstance gate (E11 shim C)
```

---

## Task D — Wire the band-cache `invalidate()`  *(behaviour-touching → launch-verify, same session as C)*

**File:** `src/napari_explorer.py`. Replace the 5 hand invalidations with `invalidate()`, preserving
the asymmetry (spec):

- [ ] **D1 — Both caches (`:8395`+`:8396`).** Replace the two lines:

```python
            _state["band_field"] = None      # invalidate cached overlay field
            _state["band_fill_rgba"] = None  # + the cached smoothed fill
```

  with:

```python
            _state.analysis.invalidate()     # plan/transform changed → drop field + fill
```

  Leave `:8397` `_state["selected_band"] = None` unchanged (selection reset; routes to
  `analysis.selected_band`).

- [ ] **D2 — Fill only (`:6094`, `:8601`, `:8656`).** Replace each `_state["band_fill_rgba"] = None`
  with `_state.analysis.invalidate(fill_only=True)` (keep the existing inline comment / add
  "status changed → re-tint fill only").

- [ ] **D3 — (Leave cache writes/reads as `_state[...]`/`.get`.)** `:12152`/`:12197` writes and
  `:12132`/`:12160`/`:12206` reads route through the shim already; no change needed. (A later
  cleanup can move them to `_state.analysis.*`, but keep this diff minimal.)

- [ ] **D4 — Verify headless** (`py_compile`, `ast.parse`, full suite green).

- [ ] **D5 — Commit.**

```
refactor(state): route the 5 band-cache invalidations through AnalysisState.invalidate() (E11 shim D)
```

- [ ] **D6 — LAUNCH-VERIFY (Herb).** Load a session with a computed band plan, then:
  1. **Band select / overlay** — click bands in the list; the selected-band outline + the two-blue
     fill overlay render correctly (proves the field/fill caches build + read through the shim).
  2. **Exported-status re-tint** — export a band (per-row Export). The band turns amber and the fill
     re-tints **without** recomputing the whole field (proves `invalidate(fill_only=True)`).
  3. **Recompute bands** — change the plan / recompute. The overlay rebuilds fully (proves
     `invalidate()` drops both).
  4. **FL combine-export** — in Explore, toggle the "combine export" checkbox; confirm it still takes
     effect (proves the widened `isinstance` gate at `:14849`).
  5. **Cross-window** — confirm Explore still reads BF/labels and the Raman "Raw:" co-primary value
     shows (proves the bridge publishes the live AppState and `background_spectrum` cross-window
     write lands — hazards H1/H10).
  Tick the roadmap E11 `AnalysisState` sub-box + shim boxes only after Herb confirms.

- [ ] **D7 — Update roadmap.** Tick E11 `AnalysisState` (note "model+serialization done earlier;
  runtime shim + invalidate() wired; awaiting launch-verify"); append a Progress-log entry
  (newest first). Optionally a `RESEARCH_NOTEBOOK.md` entry is NOT required (no quantitative change —
  the overlay is a display cache; behaviour-preserving).

---

## Self-review

- **Spec coverage:** shim mapping surface (B: getitem/setitem/get/setdefault/contains/bool/len +
  isinstance via C2), AnalysisState routing (B), the invalidation asymmetry (A + D), construction +
  identity-preserving publish (C1), the 2 isinstance gates (C2 widens :14849; :14464 left as the fl
  sub-dict stays a plain dict). Non-goals (Display/FL/image/seg routing, RuntimeFlags, P0 golden,
  Task-B from_dict normalization) explicitly deferred.
- **Placeholder scan:** none — Tasks A/B carry complete code; C/D carry verified anchors + exact
  before/after strings.
- **Risk gradient:** A additive → B additive (AppState unused by the app until C) → C construction
  swap (launch-verify) → D invalidate wiring (launch-verify, same session). Never all-at-once.
- **Hazards:** H1 (`__bool__`→True + the `(s or {}) is s` test), H2 (isinstance widened + the
  MutableMapping test), H3 (publish unchanged at :5413), H4/H5 (MutableMapping setdefault + the
  live-object tests incl. nested fl dict), H7 (`.get` default test), H8 (routed None default +
  explicit-None writes), H9 (glue in `_extra`, no typed field), H13 (fl sub-dict test).
