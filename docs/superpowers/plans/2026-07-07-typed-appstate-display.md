# Typed AppState — Slice 1: DisplayState  (roadmap E11, leaf-first)

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **Sub-plan of** `docs/planning/REFACTORING_PLAN.md` milestone **E11**. This migrates the FIRST, lowest-risk
> concern (display) from the untyped `_state` dict to a dataclass, establishing the pattern +
> the dict-view shim that every later concern (FL → Analysis → Image/Segmentation) reuses.

**Goal:** Replace the display-concern keys in `_state` (`layer_display`, `scale_bar`, `view_flip_h`,
`view_flip_v`, `view_rot`, `subtract_background`) with a typed `DisplayState` dataclass, without
changing any behaviour.

**Architecture (three tasks, each independently green + committed):**
- **Task A — define the type (additive, ZERO risk, no launch).** New `app_state.py`: `DisplayState`
  dataclass (+ an `AppState` container skeleton) with `to_dict`/`from_dict` delegating `layer_display`
  / `scale_bar` to their existing `sanitize()` helpers. Unit-tested. Not yet used by the app.
- **Task B — migrate the SERIALIZATION boundary (localized, launch-verify save/reload).** Route the
  session save (the display keys in the manifest dict) and restore through `DisplayState.to_dict` /
  `from_dict`. The runtime `_state` dict still holds the same keys → app behaviour unchanged; only
  the save/restore code path is typed. Verify a save→reload preserves flips/rotation/bg-subtract.
- **Task C — migrate RUNTIME access via the dict-view shim (launch-verify interactions).** Introduce
  `AppState` as a `MutableMapping` shim: it stores a `DisplayState` and maps the old string keys
  (`_state["view_flip_h"]` etc.) onto its fields, so **all existing dict accesses keep working**.
  Make `_state` an `AppState` instance; the display keys now live in `_state.display`. Verify the
  view flip / rotate buttons + the Display-layers panel + scale bar all still work live.

**Tech stack:** Python `@dataclass`, existing `layer_display.py` / `scale_bar.py` sanitize helpers,
`collections.abc.MutableMapping`, pytest.

**Convention:** flat test imports; run `python -m pytest src/... -q` and check the exit code.
Commit trailer: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.

---

## Task A — `app_state.py`: `DisplayState` + `AppState` skeleton  *(additive, zero-risk)*  ✓ DONE 2026-07-07 (test_app_state.py: 5 passed)

**Files:** Create `src/app_state.py`, `src/test_app_state.py`.

- [ ] **A1 — Write the failing tests.** `src/test_app_state.py`:

```python
import app_state
import layer_display
import scale_bar


def test_display_defaults_match_module_defaults():
    d = app_state.DisplayState()
    assert d.layer_display == layer_display.default_settings()
    assert d.scale_bar == scale_bar.default_settings()
    assert d.view_flip_h is False and d.view_flip_v is False
    assert d.view_rot == 0 and d.subtract_background is False


def test_display_to_from_dict_roundtrip():
    d = app_state.DisplayState(view_flip_h=True, view_rot=90,
                               subtract_background=True)
    d.scale_bar["visible"] = True
    d.layer_display["cell_outlines"]["thickness"] = 7.0
    back = app_state.DisplayState.from_dict(d.to_dict())
    assert back.to_dict() == d.to_dict()
    assert back.view_flip_h is True and back.view_rot == 90


def test_display_from_dict_sanitizes_and_tolerates_missing():
    # missing keys -> defaults; nested dicts pass through their sanitizers
    d = app_state.DisplayState.from_dict({"view_rot": 450, "view_flip_v": 1})
    assert d.view_flip_v is True
    assert d.view_rot == 90            # 450 % 360
    assert d.layer_display == layer_display.default_settings()
    assert d.scale_bar == scale_bar.default_settings()


def test_appstate_has_display():
    s = app_state.AppState()
    assert isinstance(s.display, app_state.DisplayState)
```

- [ ] **A2 — Run to verify they fail** (`ModuleNotFoundError: app_state`).
  `python -m pytest src/test_app_state.py -q`

- [ ] **A3 — Write `src/app_state.py`:**

```python
"""app_state.py — typed application state (roadmap E11), migrated concern-by-concern.

Slice 1 = DisplayState. Each concern is a dataclass with to_dict/from_dict so it round-trips
through the session manifest; nested module-backed dicts (layer_display, scale_bar) delegate to
their existing sanitize() helpers. AppState is the aggregate; later slices add fl/analysis/image/
segmentation and a dict-view shim so the legacy _state["..."] accesses keep working during the
migration.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import layer_display as _ld
import scale_bar as _sb


@dataclass
class DisplayState:
    layer_display: dict = field(default_factory=_ld.default_settings)
    scale_bar: dict = field(default_factory=_sb.default_settings)
    view_flip_h: bool = False
    view_flip_v: bool = False
    view_rot: int = 0
    subtract_background: bool = False

    def to_dict(self) -> dict:
        return {
            "layer_display": _ld.sanitize(self.layer_display),
            "scale_bar": _sb.sanitize(self.scale_bar),
            "view_flip_h": bool(self.view_flip_h),
            "view_flip_v": bool(self.view_flip_v),
            "view_rot": int(self.view_rot) % 360,
            "subtract_background": bool(self.subtract_background),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "DisplayState":
        d = d or {}
        return cls(
            layer_display=_ld.sanitize(d.get("layer_display")),
            scale_bar=_sb.sanitize(d.get("scale_bar")),
            view_flip_h=bool(d.get("view_flip_h", False)),
            view_flip_v=bool(d.get("view_flip_v", False)),
            view_rot=int(d.get("view_rot") or 0) % 360,
            subtract_background=bool(d.get("subtract_background", False)),
        )


@dataclass
class AppState:
    """Aggregate typed state. Slice 1 holds only `display`; later slices add the other concerns
    and the dict-view shim."""
    display: DisplayState = field(default_factory=DisplayState)
```

  *(Note: confirm `layer_display.sanitize` / `scale_bar.sanitize` accept `None` → default. Both do
  — `sanitize(settings)` starts `settings = settings or {}` / `d = default_settings()`.)*

- [ ] **A4 — Run to verify pass.** `python -m pytest src/test_app_state.py -q` → 4 passed.
- [ ] **A5 — Commit.**

```bash
git add src/app_state.py src/test_app_state.py
git commit -m "feat(state): app_state.py DisplayState + AppState skeleton (E11 slice 1A)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task B — Route session save/restore of the display concern through `DisplayState`

**Files:** Modify `src/napari_explorer.py` (save manifest ~10659–10664; restore ~11496–11506).

- [ ] **B1 — Read** the save block (the manifest dict literal building `view_flip_h/v`, `view_rot`,
  `subtract_background`, `layer_display`, `scale_bar`) and the restore block, to get exact strings.
- [ ] **B2 — Save side:** build a `DisplayState` from the live `_state` values and emit
  `**app_state.DisplayState.from_dict(_state).to_dict()` (or set the six keys from it) so the saved
  manifest is produced by the typed round-trip. Behaviour identical (same keys, same values).
- [ ] **B3 — Restore side:** parse the restored display keys via `DisplayState.from_dict(...)`, then
  write its fields back into `_state[...]` (dict unchanged at runtime). The `view_rot % 360` and
  bool coercions now come from one place.
- [ ] **B4 — Verify headless:** `python -m py_compile`; scope-check; `python -m pytest src -q`
  (unchanged count + the new app_state tests).
- [ ] **B5 — LAUNCH-VERIFY (Herb):** set a view flip + 90° rotation + toggle background-subtract, Save
  Session, reopen — all three restore correctly. Tick only after this confirms.
- [ ] **B6 — Commit.**

---

## Task B — ✓ DONE 2026-07-07
Routed the four display scalars (`view_flip_h/v`, `view_rot`, `subtract_background`) through
`DisplayState.from_dict` on both save (manifest build) and restore, centralizing the
`view_rot % 360` + bool normalization. `layer_display`/`scale_bar` already round-trip via their own
sidecars, so they were left as-is. Behaviour-preserving; suite 412 passed, 10 skipped. **Launch-verify
(Herb): set a view flip + 90° rotation + toggle background-subtract → Save Session → reopen → all
three restore.**

## Task C — DEFERRED (expert call 2026-07-07)
Building a full `MutableMapping` shim to replace the core `_state` object is high-risk and
GUI-only-verifiable, and for the display concern (6 mostly-trivial keys, two already module-backed)
the payoff is ~nil. The shim decision is **revisited when migrating a high-value, entangled concern**
(FLState / AnalysisState) where typed runtime access genuinely pays off — at which point we choose
between the full shim vs. a lighter typed-accessor-at-boundaries approach. DisplayState is considered
migrated at the model + serialization level, which is the valuable, low-risk part.

## (superseded) Task C — Dict-view shim: make `_state.display` the home of the display keys

**Files:** Modify `src/app_state.py` (add the `MutableMapping` shim), `src/napari_explorer.py`
(construct `_state = AppState()`), `src/test_app_state.py` (shim tests).

- [ ] **C1 — Add a `MutableMapping` shim to `AppState`** so `s["view_flip_h"]`, `s.get("view_rot")`,
  `s["view_flip_h"] = True`, `s.setdefault(...)`, `in`, iteration all work — display keys route to
  `self.display`, every OTHER key falls through to an internal `_extra` dict (the un-migrated
  concerns). TDD the six display keys + fall-through for an arbitrary key.
- [ ] **C2 — Construct `_state` as `AppState()`** where it's initialized (napari_explorer ~5451),
  seeding `_extra` with the current non-display defaults. Every existing `_state["..."]` access is
  unchanged (routes through the shim).
- [ ] **C3 — Verify headless** (compile + scope-check + full suite) **and LAUNCH-VERIFY (Herb):** view
  flip/rotate buttons, the Display-layers panel (opacity/color/thickness), the scale bar, and a
  session save/reload all work live.
- [ ] **C4 — Commit.** Then update `docs/planning/REFACTORING_PLAN.md` E11 sub-checkbox `DisplayState` → done.

---

## Self-review

- **Spec coverage:** DisplayState covers exactly the audit's display concern (layer_display,
  scale_bar, view_flip_h/v, view_rot, subtract_background). `acquired_points_disp` is a *cache*, not
  persisted state — it stays a plain `_extra` key (falls through the shim), invalidated as today.
- **Risk gradient:** A additive/zero-risk → B localized serialization (launch-verify save/reload) →
  C runtime shim (launch-verify interactions). Never all-at-once.
- **No placeholders:** Task A carries complete code; B/C carry exact call-site anchors + the shim
  contract. Later concerns (FL/Analysis/Image/Seg) reuse this 3-step shape in their own sub-plans.
- **Types:** `DisplayState.to_dict`/`from_dict` are exact inverses over sanitized input; `view_rot`
  normalized `% 360` on both sides; nested dicts always sanitized so a hand-edited session can't
  inject an invalid shape.
