# Typed AppState — Slice 2: FLState  (roadmap E11, leaf-first)

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: use `superpowers:executing-plans` (inline, with a
> launch-verify checkpoint at Task B) to implement this plan task-by-task. Steps use checkbox
> (`- [ ]`) syntax for tracking.
>
> **Sub-plan of** `docs/planning/REFACTORING_PLAN.md` milestone **E11**. This migrates the SECOND concern
> (fluorescence) from the untyped `_state["fl"]` sub-dict to a dataclass, reusing the exact 2-step
> pattern proven on `DisplayState` (`2026-07-07-typed-appstate-display.md`): **(A)** define the type
> + tests (additive, zero-risk), **(B)** route the session save/restore boundary through it.

**Goal:** Model the persisted fluorescence concern (`rot`, `channel_names`, `orig_name`, `gates`)
as a typed `FLState` dataclass in `app_state.py`, and route the two on-disk FL serialization
surfaces — the **fl manifest block** and **`fl_gates.json`** — through it, without changing any
behaviour. Kill the `{"stack": None, "rot": 0, "channels": []}` default-shape literal duplicated
across 3 sites via one `FLState.new_state_dict()` factory.

**Architecture:** Two tasks, each independently green + committed.
- **Task A — define the type (additive, ZERO risk, no launch).** Add `FLState` + a module-level
  `sanitize_gates()` helper + `FLState.new_state_dict()` to `src/app_state.py`; add `fl` to the
  `AppState` aggregate. Unit-tested. Not yet used by the app.
- **Task B — migrate the SERIALIZATION boundary (localized, launch-verify save/reload).** Route the
  save-side fl manifest (`rot`, `channel_names`) + the `gates` key, and the restore-side fl-image
  apply (`fl_rot`, `fl_channel_names`, `fl_orig_name`) + gates apply, through `FLState`. Replace the
  3 duplicated default literals with `FLState.new_state_dict()`. The runtime `_state["fl"]` dict
  still holds the same keys → app behaviour unchanged; only the save/restore code path is typed.

**Tech Stack:** Python `@dataclass`, `pytest`. No new deps (mirrors `DisplayState`).

**Convention:** flat test imports; run `python -m pytest src/... -q` and check the exit code.
Commit trailer: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.

---

## Scoping note — what FLState models, and what it deliberately does NOT

The runtime `_state["fl"]` dict holds seven kinds of thing; only four **persist** through a session
and are the FLState concern. The rest stay plain `_state["fl"]` keys (handled elsewhere / runtime):

| `_state["fl"]` key | Kind | In FLState? | Why |
|---|---|---|---|
| `rot` | int 0–3 (quarter-turns) | **yes** | persisted in the fl manifest; normalize `% 4` in one place |
| `gates` | `{ch: {thresholds:[float], groups:[{name,exclude,target}]}}` | **yes** | persisted to `fl_gates.json`; nested shape needs one sanitizer |
| `orig_name` | str \| None | **yes** | persisted as the manifest `filename`, restored to `orig_name` |
| `channel_names` | (derived) list[str] | **yes** | on save read from the Qt widgets; on restore written back to them |
| `stack` | `np.ndarray \| None` | no | the image itself; stored as separate image bytes in the zip, not JSON |
| `channels` | `[{index, name_w:QLineEdit, mode_w:QComboBox}]` | no | **live Qt widget refs**, rebuilt from `stack` — not serializable |
| `combine_export` | bool | no | runtime-only export toggle (`~11975`, `~14712`); never persisted |
| `_fl_rotating`, `_fl_rot_sig` | transient guards | no | worker re-entrancy flags |

So `FLState` = the **persisted** FL view. `new_state_dict()` reproduces the runtime default shape
(`{"stack": None, "rot": 0, "channels": []}`) so the 3 duplicated literals collapse to one factory.
Gates stay a **dict** (sanitized), not nested dataclasses — mirroring how `DisplayState` keeps
`layer_display`/`scale_bar` as dicts behind their `sanitize()` helpers, and avoiding churn at the
~5 read sites that index `gates` as a dict (`~8198`, `~10030`, `~11878`).

### The two on-disk surfaces (verified against the code)

1. **fl manifest** (save `napari_explorer.py:10634`, part of the main manifest JSON) →
   `{filename, stored_as, sha256, rot, channel_names, shape}`. Restored at `:11384` as
   `bundle["fl_rot"]` / `bundle["fl_channel_names"]` / `bundle["fl_orig_name"]` (decoded at
   `:11172-11175` from `_flm`). `channel_names` are read from `ch["name_w"].text()` on save and
   `.setText(...)` back onto the widgets on restore.
2. **`fl_gates.json`** (save: manifest key `"gates"` at `:10811`, dumped to `fl_gates.json` by the
   sidecar loop at `:10508`) ← restored into `bundle["gates"]` at `:11081-11084`, applied at
   `:11302-11305`.

The 3 default-shape literals to replace: `napari_explorer.py:7540`, `:11303`, `:11386`.
*(The skeptic's `~12411` reference is stale — that line is nucleus-outline display, not FL.)*

---

## Task A — `app_state.py`: `FLState` + `sanitize_gates` + `AppState.fl`  *(additive, zero-risk)*  ✓ DONE 2026-07-07 (test_app_state.py: 12 passed)

**Files:**
- Modify: `src/app_state.py` (add `sanitize_gates`, `FLState`; add `fl` field to `AppState`)
- Modify: `src/test_app_state.py` (add FLState tests)

- [ ] **A1 — Write the failing tests.** Append to `src/test_app_state.py`:

```python
def test_fl_defaults():
    f = app_state.FLState()
    assert f.rot == 0
    assert f.channel_names == []
    assert f.orig_name is None
    assert f.gates == {}


def test_fl_new_state_dict_is_canonical_default_and_fresh():
    a = app_state.FLState.new_state_dict()
    assert a == {"stack": None, "rot": 0, "channels": []}
    b = app_state.FLState.new_state_dict()
    b["channels"].append("x")          # must not leak into the next default
    assert app_state.FLState.new_state_dict()["channels"] == []


def test_fl_to_from_dict_roundtrip():
    f = app_state.FLState(
        rot=2,
        channel_names=["DAPI", "GFP"],
        orig_name="scan.tif",
        gates={"GFP": {"thresholds": [12.5],
                       "groups": [{"name": "neg", "exclude": True, "target": False},
                                  {"name": "pos", "exclude": False, "target": True}]}},
    )
    back = app_state.FLState.from_dict(f.to_dict())
    assert back.to_dict() == f.to_dict()
    assert back.rot == 2 and back.channel_names == ["DAPI", "GFP"]
    assert back.orig_name == "scan.tif"


def test_fl_from_dict_normalizes_rot_mod_4_and_tolerates_missing():
    f = app_state.FLState.from_dict({"rot": 5})
    assert f.rot == 1                  # 5 % 4
    assert f.channel_names == [] and f.orig_name is None and f.gates == {}
    assert app_state.FLState.from_dict(None).to_dict() == app_state.FLState().to_dict()


def test_sanitize_gates_coerces_nested_shape_and_types():
    raw = {"ch0": {"thresholds": ["3.0", 4],
                   "groups": [{"name": "lo", "exclude": 1, "target": 0}]}}
    out = app_state.sanitize_gates(raw)
    assert out["ch0"]["thresholds"] == [3.0, 4.0]
    g = out["ch0"]["groups"][0]
    assert g == {"name": "lo", "exclude": True, "target": False}
    assert isinstance(g["exclude"], bool) and isinstance(out["ch0"]["thresholds"][0], float)


def test_sanitize_gates_drops_malformed_entries_and_tolerates_none():
    assert app_state.sanitize_gates(None) == {}
    out = app_state.sanitize_gates({"good": {"thresholds": [1.0], "groups": []},
                                    "bad": "not-a-dict"})
    assert "bad" not in out and out["good"] == {"thresholds": [1.0], "groups": []}


def test_appstate_has_fl():
    s = app_state.AppState()
    assert isinstance(s.fl, app_state.FLState)
```

- [ ] **A2 — Run to verify they fail.**
  Run: `python -m pytest src/test_app_state.py -q`
  Expected: FAIL (`AttributeError: module 'app_state' has no attribute 'FLState'`).

- [ ] **A3 — Implement in `src/app_state.py`.** Add above the `AppState` class (after `DisplayState`):

```python
def sanitize_gates(gates: dict | None) -> dict:
    """Coerce the nested FL-gate structure to its canonical shape.

    ``{ch_name: {"thresholds": [float, ...],
                 "groups": [{"name": str, "exclude": bool, "target": bool}, ...]}}``

    Well-formed gates (as built in the Gate dialog) pass through unchanged; malformed channel
    entries are dropped and scalar types are coerced, so a hand-edited/schema-drifted session can
    never inject an invalid gate shape.
    """
    out: dict = {}
    for ch, g in (gates or {}).items():
        if not isinstance(g, dict):
            continue
        thresholds = [float(t) for t in (g.get("thresholds") or [])]
        groups = []
        for grp in (g.get("groups") or []):
            if not isinstance(grp, dict):
                continue
            groups.append({
                "name": str(grp.get("name", "")),
                "exclude": bool(grp.get("exclude", False)),
                "target": bool(grp.get("target", False)),
            })
        out[str(ch)] = {"thresholds": thresholds, "groups": groups}
    return out


@dataclass
class FLState:
    """Persisted fluorescence concern. Models the four fields of ``_state['fl']`` that round-trip
    through a session; the runtime-only members (``stack`` ndarray, ``channels`` Qt-widget refs,
    ``combine_export``) stay plain ``_state['fl']`` keys — see the sub-plan scoping table."""
    rot: int = 0
    channel_names: list = field(default_factory=list)
    orig_name: str | None = None
    gates: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "rot": int(self.rot) % 4,
            "channel_names": [str(n) for n in self.channel_names],
            "orig_name": (str(self.orig_name) if self.orig_name is not None else None),
            "gates": sanitize_gates(self.gates),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "FLState":
        d = d or {}
        _orig = d.get("orig_name")
        return cls(
            rot=int(d.get("rot") or 0) % 4,
            channel_names=[str(n) for n in (d.get("channel_names") or [])],
            orig_name=(str(_orig) if _orig is not None else None),
            gates=sanitize_gates(d.get("gates")),
        )

    @staticmethod
    def new_state_dict() -> dict:
        """The canonical default runtime ``_state['fl']`` dict (a fresh copy each call).

        Replaces the ``{"stack": None, "rot": 0, "channels": []}`` literal duplicated at
        napari_explorer.py:7540 / :11303 / :11386."""
        return {"stack": None, "rot": 0, "channels": []}
```

  Then add `fl` to the `AppState` aggregate:

```python
@dataclass
class AppState:
    """Aggregate typed application state. Slices so far: ``display`` (slice 1), ``fl`` (slice 2);
    later slices add analysis / image / segmentation and a dict-view shim over the legacy
    ``_state`` keys."""
    display: DisplayState = field(default_factory=DisplayState)
    fl: FLState = field(default_factory=FLState)
```

- [ ] **A4 — Run to verify pass.**
  Run: `python -m pytest src/test_app_state.py -q`
  Expected: PASS (12 passed — the 5 existing + 7 new).

- [ ] **A5 — Commit.**

```bash
git add src/app_state.py src/test_app_state.py
git commit -m "feat(state): app_state.py FLState + sanitize_gates (E11 slice 2A)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task B — Route the FL save/restore boundary through `FLState`  ✓ DONE 2026-07-08 (suite 419; launch-verified — see B8)

> **B8 launch-verify CONFIRMED 2026-07-08.** Herb confirmed FL image + rotation + channel-name
> restore. The gate path was then verified against Herb's *real* saved session
> (`data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`): `fl_gates.json` was written with the
> gate intact (save side proven by the artifact), and re-running the restore code
> (`app_state.sanitize_gates`) on that file round-trips losslessly (restore side proven by
> reproduction). Herb's "gate didn't save" observation was traced to a *pre-existing* gate-feature
> gap — gates are keyed by the mutable channel-name string (saved key `"Live/Dead"` vs renamed
> channel `"Live&Dead"`) so a renamed channel orphans its gate, and gates have no visible indicator.
> NOT caused by this refactor. Follow-up: re-key gates by channel index (separate work).

**Files:** Modify `src/napari_explorer.py` — save fl manifest (`~10628-10643`), gates key (`~10811`),
default literals (`7540`, `11303`, `11386`), restore gates (`~11302-11305`), restore fl image
(`~11384-11397`).

- [ ] **B1 — Read the exact current strings** at each anchor (line numbers drift; match on content):
  the fl_manifest dict literal, the `"gates": (_state.get("fl") or {}).get("gates") or None,` line,
  the three `_state.setdefault("fl", {"stack": None, "rot": 0, "channels": []})` lines, the gates
  restore block, and the fl-image restore block. Confirm `import app_state as _app_state` is already
  present in the save gather scope (it is, at `~10651`, for `DisplayState`).

- [ ] **B2 — Save side (build one `FLState`, use it for both surfaces).** In the save gather block,
  *before* the `fl_manifest = {...}` literal (`~10628`, just after `_fl_path` is resolved), build the
  typed FL view once:

```python
            import app_state as _app_state
            _fl_typed = _app_state.FLState(
                rot=int((_state.get("fl") or {}).get("rot", 0)),
                channel_names=[ch["name_w"].text().strip()
                               for ch in (_state.get("fl") or {}).get("channels", [])],
                orig_name=(_os.path.basename(_fl_path) if _fl_path else None),
                gates=(_state.get("fl") or {}).get("gates"),
            ).to_dict()
```

  Then in the `fl_manifest` literal replace the `rot` and `channel_names` lines:

```python
                    "rot": _fl_typed["rot"],
                    "channel_names": _fl_typed["channel_names"],
```

  (Leave `filename`, `stored_as`, `sha256`, `shape` exactly as they are.)

- [ ] **B3 — Save side (gates key `~10811`).** Replace:

```python
                "gates": (_state.get("fl") or {}).get("gates") or None,
```

  with:

```python
                "gates": _fl_typed["gates"] or None,
```

  (`_fl_typed["gates"]` is the sanitized gates dict from B2; an empty dict falls back to `None`,
  preserving the current "omit `fl_gates.json` when there are no gates" behaviour.)

- [ ] **B4 — Restore side (gates `~11302-11305`).** Replace:

```python
            if bundle.get("gates") is not None:
                _state.setdefault("fl", {"stack": None, "rot": 0, "channels": []})
                _state["fl"]["gates"] = bundle["gates"]
                _log(f"  restored {len(bundle['gates'])} FL gate(s)")
```

  with:

```python
            if bundle.get("gates") is not None:
                import app_state as _app_state
                _state.setdefault("fl", _app_state.FLState.new_state_dict())
                _state["fl"]["gates"] = _app_state.sanitize_gates(bundle["gates"])
                _log(f"  restored {len(bundle['gates'])} FL gate(s)")
```

- [ ] **B5 — Restore side (fl image `~11384-11397`).** Build a typed FL view from the restored
  manifest fields and drive `rot` / `channel_names` / `orig_name` from it. Replace:

```python
            if bundle.get("fl") is not None:
                try:
                    _state.setdefault("fl", {"stack": None, "rot": 0,
                                             "channels": []})
                    _state["fl"]["rot"] = int(bundle.get("fl_rot", 0))
                    if _apply_fl_loaded(bundle["fl"], announce=False,
                                        clear_readouts=False):
                        for _ch, _nm in zip(
                                _state["fl"].get("channels", []),
                                bundle.get("fl_channel_names") or []):
                            _ch["name_w"].setText(_nm)
                        _state["fl"]["orig_name"] = bundle.get("fl_orig_name")
                        _refresh_fl_status()
                        _log("  restored fluorescence image")
                except Exception as _fe:
                    print(f"[session] FL image apply skipped: {_fe}", flush=True)
```

  with:

```python
            if bundle.get("fl") is not None:
                try:
                    import app_state as _app_state
                    _fl_r = _app_state.FLState.from_dict({
                        "rot": bundle.get("fl_rot", 0),
                        "channel_names": bundle.get("fl_channel_names") or [],
                        "orig_name": bundle.get("fl_orig_name"),
                    })
                    _state.setdefault("fl", _app_state.FLState.new_state_dict())
                    _state["fl"]["rot"] = _fl_r.rot
                    if _apply_fl_loaded(bundle["fl"], announce=False,
                                        clear_readouts=False):
                        for _ch, _nm in zip(
                                _state["fl"].get("channels", []),
                                _fl_r.channel_names):
                            _ch["name_w"].setText(_nm)
                        _state["fl"]["orig_name"] = _fl_r.orig_name
                        _refresh_fl_status()
                        _log("  restored fluorescence image")
                except Exception as _fe:
                    print(f"[session] FL image apply skipped: {_fe}", flush=True)
```

- [ ] **B6 — Replace the remaining default literal (`~7540`).** In `_state.setdefault("fl", ...)` at
  the FL-panel build:

```python
        _state.setdefault("fl", {"stack": None, "rot": 0, "channels": []})
```

  → (add a local `import app_state as _app_state` at the top of that builder if not already in scope):

```python
        import app_state as _app_state
        _state.setdefault("fl", _app_state.FLState.new_state_dict())
```

  *(If `app_state` is already imported in that scope, reuse it — do not double-import in the same
  local block.)*

- [ ] **B7 — Verify headless.**
  Run: `python -m py_compile src/napari_explorer.py`
  Run: `python -c "import ast,sys; ast.parse(open('src/napari_explorer.py',encoding='utf-8').read())"`
  Run: `python -m pytest src -q`
  Expected: `412 passed, 10 skipped` (unchanged count — the 7 new app_state tests were counted in
  Task A's commit, so the total here is the same 412 baseline the fl tests are already part of).

- [ ] **B8 — LAUNCH-VERIFY (Herb).** Load a BF + FL image, name ≥1 channel and set a **gate** on it,
  apply a **rotation** to the FL (Rotate FL button), Save Session, reopen. Confirm on reopen: the FL
  image + its rotation restore, the channel name(s) restore, and the gate (threshold + group
  names/exclude/target) restores. Tick only after Herb confirms.

- [ ] **B9 — Commit.**

```bash
git add src/napari_explorer.py
git commit -m "refactor(state): route FL save/restore through FLState (E11 slice 2B)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

- [ ] **B10 — Update roadmap.** In `docs/planning/REFACTORING_PLAN.md`: tick the E11 `FLState` sub-checkbox
  (note "model+serialization; shim deferred like DisplayState; awaiting launch-verify") and append a
  Progress-log entry (newest first).

---

## Task C — DEFERRED (same expert call as DisplayState)

The full `MutableMapping` dict-view shim (making `_state["fl"]` route into `_state.fl`) is
high-risk and GUI-only-verifiable. Per the DisplayState precedent, defer it: FLState is considered
migrated at the **model + serialization** level (the valuable, low-risk part). Revisit the shim vs.
lighter typed-accessor choice when migrating a high-fan-in concern (Analysis / Image / Segmentation)
where typed *runtime* access actually pays off.

---

## Self-review

- **Spec coverage:** FLState covers exactly the persisted FL concern the task named
  (`stack`/`rot`/`channels`/`path`/`gates{ch:{thresholds,groups}}`) — modeling the four persisted
  fields and documenting why `stack`/`channels`/`combine_export` stay runtime keys (scoping table).
  The default-literal deduplication (3 sites → `new_state_dict()`) is covered by B4/B5/B6.
- **Placeholder scan:** none — every code step carries complete code and exact anchors.
- **Type consistency:** `sanitize_gates` is defined once (module level) and reused by
  `FLState.to_dict`/`from_dict` and both restore sites; `new_state_dict()` is the single default
  factory used at all 3 setdefault sites; `_fl_typed` (save) and `_fl_r` (restore) names are used
  consistently within their blocks.
- **Behaviour-preserving:** gates built in the Gate dialog (`:8000-8001`) already have exactly the
  types `sanitize_gates` produces (`float` thresholds, `bool` flags, `str` names) → sanitization is
  a no-op on well-formed data; on malformed data it hardens rather than changing a real result.
  `rot % 4` matches the runtime invariant (`(rot+1) % 4` at `:7829`); the manifest previously stored
  a bare `int(rot)` which for in-range values is identical. `_fl_typed["gates"] or None` preserves
  the "no gates ⇒ no `fl_gates.json`" contract.
- **Risk gradient:** A additive/zero-risk (no launch) → B localized serialization (one launch-verify
  covering FL image + rotation + channel name + gate round-trip). Never all-at-once; shim deferred.
