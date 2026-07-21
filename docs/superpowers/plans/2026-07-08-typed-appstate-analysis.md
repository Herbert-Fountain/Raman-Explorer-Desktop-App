# Typed AppState — Slice 3: AnalysisState  (roadmap E11, leaf-first)

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: `superpowers:executing-plans` (inline; launch-verify
> at Task C). TDD each step. Steps use `- [ ]` checkboxes.

**Sub-plan of** `docs/planning/REFACTORING_PLAN.md` milestone **E11**, third concern after DisplayState +
FLState. Reuses the proven risk-graded shape: (A) define the typed model + `invalidate()` + tests
(additive, zero-risk, no launch), (B) route the persisted results through save/restore
(launch-verify), (C) wire the derived-cache `invalidate()` into the scattered call sites (runtime,
launch-verify).

**Goal:** Model the Raman analysis payload as a typed `AnalysisState` — a derived band-image
**cache** (`band_field`, `band_fill_rgba`) cleared through one `invalidate()` (replacing ~5 scattered
`_state["band_*"] = None` sites), plus the **persisted results** (`band_results_token`,
`group_stats_result`, `ask_results`, `selected_band`) that round-trip through the session.

**Scope (grounded in the code):**

| `_state` key | Kind | In AnalysisState |
|---|---|---|
| `band_field` (@12147 write, @8395 invalidate) | runtime cache (ndarray) | yes — cleared by `invalidate()` |
| `band_fill_rgba` (@12192 write; None @6094/8396/8601/8656) | runtime cache (ndarray) | yes — cleared by `invalidate()` |
| `selected_band` (@8591/8599 set, @8397 clear) | int index (persisted) | yes |
| `band_results_token` (@6750 set, @11549 restore) | str token (persisted) | yes |
| `group_stats_result` (@3991 set, @11502 restore) | dict result (persisted) | yes |
| `ask_results` (@11505 restore) | list result (persisted) | yes |
| `band_results` (@6748 set, npz-rehydrated @11548) | runtime source (rehydrated from npz, NOT JSON) | runtime field, NOT serialized |
| `background_spectrum` (@15088) | runtime co-primary bg (ndarray) | runtime field, NOT serialized |
| `blank_*`, `band_plan`, `band_audit`, band-acq counters | separate concerns (BlankState / BandPlanState) | **no** — out of scope |

**Non-goals:** blanks (BlankState), the band acquisition plan (`band_plan` — has the
`stitch["plan"]` name-collision hazard, type distinctly in its own slice), image/segmentation.

---

## Task A — `app_state.py`: `AnalysisState` + `invalidate()`  *(additive, zero-risk, no launch)*

**Files:** Modify `src/app_state.py`, `src/test_app_state.py`.

- [ ] **A1 — Failing tests** (append to `src/test_app_state.py`):

```python
# --- Slice 3: AnalysisState -------------------------------------------------

def test_analysis_defaults():
    a = app_state.AnalysisState()
    assert a.band_results_token is None
    assert a.group_stats_result is None
    assert a.ask_results == []
    assert a.selected_band is None
    assert a.band_field is None and a.band_fill_rgba is None


def test_analysis_invalidate_clears_only_the_derived_cache():
    a = app_state.AnalysisState(
        band_results_token="tok", selected_band=2,
        group_stats_result={"p": 1}, ask_results=[{"q": 2}])
    a.band_field = "FIELD"; a.band_fill_rgba = "RGBA"   # stand-ins for ndarrays
    a.invalidate()
    assert a.band_field is None and a.band_fill_rgba is None   # cache cleared
    # results/selection untouched
    assert a.band_results_token == "tok" and a.selected_band == 2
    assert a.group_stats_result == {"p": 1} and a.ask_results == [{"q": 2}]


def test_analysis_to_from_dict_roundtrip():
    a = app_state.AnalysisState(band_results_token="t1", selected_band=3,
                                group_stats_result={"result": [1, 2]},
                                ask_results=[{"a": 1}, {"b": 2}])
    back = app_state.AnalysisState.from_dict(a.to_dict())
    assert back.to_dict() == a.to_dict()
    assert back.band_results_token == "t1" and back.selected_band == 3
    assert back.group_stats_result == {"result": [1, 2]}
    assert back.ask_results == [{"a": 1}, {"b": 2}]


def test_analysis_to_dict_excludes_runtime_cache():
    a = app_state.AnalysisState(selected_band=1)
    a.band_field = "F"; a.band_fill_rgba = "R"
    d = a.to_dict()
    assert "band_field" not in d and "band_fill_rgba" not in d   # cache never serialized
    assert set(d) == {"band_results_token", "group_stats_result",
                      "ask_results", "selected_band"}


def test_analysis_from_dict_tolerates_none_and_coerces():
    assert app_state.AnalysisState.from_dict(None).to_dict() == app_state.AnalysisState().to_dict()
    a = app_state.AnalysisState.from_dict({"selected_band": "4"})
    assert a.selected_band == 4 and isinstance(a.selected_band, int)


def test_appstate_has_analysis():
    s = app_state.AppState()
    assert isinstance(s.analysis, app_state.AnalysisState)
```

- [ ] **A2 — Run, verify RED** (`AttributeError: ... 'AnalysisState'`).
  `python -m pytest src/test_app_state.py -q`

- [ ] **A3 — Implement in `src/app_state.py`** (add before `AppState`):

```python
@dataclass
class AnalysisState:
    """Raman analysis payload. The derived band-image cache (band_field, band_fill_rgba) is
    runtime-only and cleared via invalidate() — replacing the scattered `_state["band_*"] = None`
    invalidations; the results (token / group-stats / ask / selected band) round-trip via
    to_dict/from_dict. band_results (npz-rehydrated) and background_spectrum stay runtime fields,
    NOT serialized here."""
    # persisted results
    band_results_token: str | None = None
    group_stats_result: dict | None = None
    ask_results: list = field(default_factory=list)
    selected_band: int | None = None
    # runtime-only (never serialized)
    band_results: object = None        # the source dict, rehydrated from the merged npz
    band_field: object = None          # cached overlay field (np.ndarray | None)
    band_fill_rgba: object = None      # cached smoothed fill (np.ndarray | None)
    background_spectrum: object = None  # co-primary RAW background (np.ndarray | None)

    def invalidate(self) -> None:
        """Clear the derived band-image cache (call on band-selection / exported-status / source
        change). One place instead of the ~5 scattered `_state["band_field"|"band_fill_rgba"]=None`."""
        self.band_field = None
        self.band_fill_rgba = None

    def to_dict(self) -> dict:
        _sb = self.selected_band
        return {
            "band_results_token": self.band_results_token,
            "group_stats_result": self.group_stats_result,
            "ask_results": list(self.ask_results),
            "selected_band": (int(_sb) if _sb is not None else None),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "AnalysisState":
        d = d or {}
        _sb = d.get("selected_band")
        return cls(
            band_results_token=d.get("band_results_token"),
            group_stats_result=d.get("group_stats_result"),
            ask_results=list(d.get("ask_results") or []),
            selected_band=(int(_sb) if _sb is not None else None),
        )
```

  Add `analysis` to `AppState`:

```python
    analysis: AnalysisState = field(default_factory=AnalysisState)
```

- [ ] **A4 — Run, verify GREEN** (all app_state tests pass). **A5 — Full suite. Commit.**

```
feat(state): app_state.py AnalysisState + invalidate() (E11 slice 3A)
```

---

## Task B — Route the persisted analysis results through `AnalysisState`  *(launch-verify)*

**File:** `src/napari_explorer.py` — save (`group_stats_result`/`ask_results`/`selected_band` live in
the display manifest block; `band_results_token` alongside the npz) and restore (@11502/@11505/
@11549). Build an `AnalysisState.from_dict(...)` on restore to normalize, write fields back into
`_state`. Behaviour-preserving (same keys/values). Verify a Group-Stats/Ask result + selected band
round-trip through save/reopen.

## Task C — Wire the derived-cache `invalidate()`  *(runtime, launch-verify)*

Replace the scattered `_state["band_field"] = None` / `_state["band_fill_rgba"] = None`
invalidations (@6094, @8395-8397, @8601, @8656) with a single `_analysis.invalidate()` (or the
dict-view equivalent), and the cache writes (@12147, @12192) / reads through the typed fields.
Behaviour-touching → GUI launch-verify: select a band, change exported status, confirm the overlay
re-tints correctly (cache invalidates + rebuilds). This is the roadmap's headline AnalysisState ask.

---

## Self-review
- **Spec coverage:** cache (`band_field`/`band_fill_rgba`) + `invalidate()` (Task A model, Task C
  wiring) and persisted results (Task A model, Task B serialization); blanks / band_plan explicitly
  out of scope (separate slices).
- **Risk gradient:** A additive/zero-risk (no launch) → B serialization (launch-verify) → C runtime
  cache wiring (launch-verify). Cache fields are never serialized (`to_dict` excludes them) — a
  restored session can't inject a stale overlay.
- **Type consistency:** `invalidate()` clears exactly the two cache fields; `to_dict`/`from_dict`
  are inverses over the four persisted fields; `selected_band` coerced to int both ways.
