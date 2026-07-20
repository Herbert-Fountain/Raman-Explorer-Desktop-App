# Canonical Staleness Signature (full-purity) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the built-`art` staleness fingerprint (`built_from`) **complete and content-derived** by turning the build into a pure function of one explicit `BuildRecipe` object, so a future persistent cache reuses a result **iff** every input is unchanged and recomputes after any exclude / re-segment / recalibrate / preprocess / FL-recompute change.

**Architecture:** A frozen, Qt-free `BuildRecipe` dataclass (beside `analysis_ingest`) holds *every* build input. `build_art_from_merged` is refactored to read **only** from the recipe. The fingerprint is `recipe.signature()` — canonical (sorted-JSON), mode-tagged (`band`/`cells`), composed from **pre-stored cheap tokens** (the band-content hash and labels fingerprint are computed once per content change and memoized; never re-hashed per compare). Both `built_from` schemes route through the one helper so setter and comparer are byte-identical by construction. An AST/symtable drift-guard fails if `build_art_from_merged` reaches outside its recipe.

**Tech Stack:** Python 3.14, numpy, `dataclasses(frozen=True)`, `hashlib`/`json` (canonical serialization), `symtable`/`ast` (drift guard), pytest. No new deps.

**Branch:** `feat/staleness-signature` (off `feat/phase1-container`). **Stay on build-path files only** — `analysis_ingest.py`, `explore_window.py` (`_build_from_band_results` / `_build_cells` / `_maybe_autobuild` only), `pointlist_results.py`, `session_io.py`, a new `build_recipe.py`, and the touched test files. **Do NOT touch** `app/mode_wiring.py`, `app/napari_explorer.py` main, or panel files (a parallel session owns Phase-2 there).

**Out of scope (gated on this, do NOT build):** persisting the art, the reload hook in `well_swap`, the per-`well_id` embedding-cache key. This delivers only the safe key.

---

## File structure

| File | Responsibility | Action |
|------|----------------|--------|
| `src/raman/session/pointlist_results.py` | Owns `merge_band_results` / `write_merged_npz`. **Add** the single-source band-content digest. | Modify |
| `src/raman/session/session_io.py` | Session bundling. **Replace** its inline band-hash block with a call to the shared digest. | Modify |
| `src/raman/analysis/build_recipe.py` | **NEW.** `BuildRecipe` frozen dataclass + `signature()` + `from_parts()` adapter + `recipe_from_explore_state(st, cfg)` + memoized cheap-token helpers. Qt-free, pure. | Create |
| `src/raman/analysis/analysis_ingest.py` | `build_art_from_merged` refactored to take **only** `recipe`. | Modify |
| `src/raman/app/explore_window.py` | Assemble recipe at the ingest call-site; set `built_from = recipe.signature()` on both paths; comparer uses the same helper. | Modify (`_build_from_band_results`, `_build_cells`, `_maybe_autobuild`) |
| `src/raman/session/test_pointlist_content_hash.py` | **NEW.** Characterization: shared digest == the old session_io bytes; moves on each hashed field. | Create |
| `src/raman/analysis/test_build_recipe.py` | **NEW.** Signature MOVES/STABLE/no-collision/setter==comparer; memoization; mutation-verified. | Create |
| `src/raman/analysis/test_build_recipe_purity.py` | **NEW.** AST/symtable drift-guard on `build_art_from_merged`. | Create |
| `src/raman/analysis/test_analysis_ingest.py` | Migrate ~30 loose-arg call-sites to `from_parts()`. | Modify |
| `src/raman/app/test_explore_window.py`, `test_well_swap.py` | Replace 2 hardcoded old-token assertions with the recipe signature. | Modify |

### Design invariants (must hold at the end)

1. **Setter == comparer.** Both the write of `built_from` and the autobuild staleness check call `recipe_from_explore_state(st, cfg).signature()` on the **same** `st`/`cfg`, so an unchanged well produces a byte-identical value → no rebuild storm.
2. **Cost.** The expensive hashes (band content, labels mask) are computed once per *content change* and memoized on `st`; `signature()` recombines cheap tokens + scalars only.
3. **Content-derived.** `built_from` embeds the band **content hash**, never the live `band_results_token` generation counter (the counter isn't stable across reload; it is used only as the memo-validity key).
4. **Purity (drift guard).** `build_art_from_merged` takes exactly one parameter `recipe` and references no module-global data outside a tiny pure-helper allowlist.

---

## Task 1: Single-source band-content digest

Extract `session_io`'s inline band-results content hash into a pure, reusable function so the persistence hash and the signature's `band_content_hash` can never drift. Byte-identical to today (a characterization test pins it, so copyforward dedup is provably unchanged).

**Files:**
- Modify: `src/raman/session/pointlist_results.py` (add `_band_content_digest` + `band_results_content_hash`)
- Modify: `src/raman/session/session_io.py:552-577` (call the shared fn)
- Test: `src/raman/session/test_pointlist_content_hash.py` (create)

- [ ] **Step 1: Write the failing characterization test**

`src/raman/session/test_pointlist_content_hash.py`:
```python
"""The shared band-content digest reproduces session_io's historical bytes (so copyforward
dedup is unchanged) and moves when any hashed field changes."""
import types
import numpy as np

from raman.session.pointlist_results import band_results_content_hash


def _res(**over):
    r = types.SimpleNamespace(
        spectra=np.array([[1.0, 2.0], [3.0, 4.0]]),
        wavenumbers=np.array([600.0, 610.0]),
        cell_ids=np.array([1, 2]),
        groups={1: "live", 2: "dead"},
        point_spectra={("cell", 1): {0: np.array([1.0, 2.0])},
                       ("cell", 2): {0: np.array([3.0, 4.0])}},
        sample_points={1: {0: (10.0, 20.0)}},
        round_id="r1",
        cell_round={1: "r1", 2: "r1"},
        blank_round={7: "r1"},
    )
    for k, v in over.items():
        setattr(r, k, v)
    return r


def test_digest_is_stable_and_hex():
    h = band_results_content_hash(_res())
    assert isinstance(h, str) and len(h) == 64          # sha256 hex
    assert band_results_content_hash(_res()) == h       # deterministic


def test_digest_moves_on_each_hashed_field():
    base = band_results_content_hash(_res())
    assert band_results_content_hash(_res(spectra=np.array([[9.0, 2.0], [3.0, 4.0]]))) != base
    assert band_results_content_hash(_res(cell_ids=np.array([1, 3]))) != base
    assert band_results_content_hash(_res(groups={1: "live", 2: "live"})) != base
    assert band_results_content_hash(
        _res(point_spectra={("cell", 1): {0: np.array([9.0, 9.0])}})) != base
    assert band_results_content_hash(_res(sample_points={1: {0: (11.0, 20.0)}})) != base
    assert band_results_content_hash(_res(cell_round={1: "r2", 2: "r1"})) != base


def test_missing_optional_attrs_ok():
    r = types.SimpleNamespace(spectra=np.array([[1.0]]), wavenumbers=np.array([600.0]),
                              cell_ids=np.array([1]), groups={}, point_spectra={})
    assert len(band_results_content_hash(r)) == 64      # sample_points/round_* absent → no crash
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python -m pytest src/raman/session/test_pointlist_content_hash.py -q`
Expected: FAIL — `ImportError: cannot import name 'band_results_content_hash'`.

- [ ] **Step 3: Add the shared digest to `pointlist_results.py`**

Append (module already imports numpy; add `hashlib` at top if absent):
```python
def band_results_content_hash(res) -> str:
    """Canonical content hash of a merged band-results object — the SINGLE source used by both
    session bundling (copyforward dedup) and the Explore staleness signature. Covers every array
    ``write_merged_npz`` serializes: per-cell means, axis, ids, gate-group labels, per-point
    sub-spectra, planned per-point XY (``sample_points``), and round provenance
    (``round_id``/``cell_round``/``blank_round``). Omitting any would let a re-merge that changed
    only that field copy a STALE bundle forward / reuse a STALE cached art. Returns a 64-char
    sha256 hex. Byte-compatible with the historical session_io block (pinned by
    test_pointlist_content_hash)."""
    import hashlib
    h = hashlib.sha256()
    for a in (res.spectra, res.wavenumbers, res.cell_ids):
        h.update(np.ascontiguousarray(a).tobytes())
    h.update(repr(sorted((int(k), str(v))
                         for k, v in (getattr(res, "groups", None) or {}).items())).encode())
    for (knd, cid), subs in sorted((getattr(res, "point_spectra", None) or {}).items()):
        for s in sorted(subs):
            h.update(f"{knd}:{cid}:{s}:".encode())
            h.update(np.ascontiguousarray(subs[s]).tobytes())
    for cid, subs in sorted((getattr(res, "sample_points", None) or {}).items()):
        for s in sorted(subs):
            x, y = subs[s]
            h.update(f"xy:{int(cid)}:{int(s)}:{float(x)!r}:{float(y)!r}:".encode())
    h.update(repr((
        str(getattr(res, "round_id", None)),
        sorted((int(c), str(r)) for c, r in (getattr(res, "cell_round", None) or {}).items()),
        sorted((int(b), str(r)) for b, r in (getattr(res, "blank_round", None) or {}).items()),
    )).encode())
    return h.hexdigest()
```

- [ ] **Step 4: Verify the digest matches session_io's historical value, then wire session_io to it**

First confirm byte-compatibility empirically (do NOT hardcode a guessed hex). Run this one-off:
```
python -c "import types,numpy as np; from raman.session.pointlist_results import band_results_content_hash as f; import hashlib
r=types.SimpleNamespace(spectra=np.array([[1.,2.],[3.,4.]]),wavenumbers=np.array([600.,610.]),cell_ids=np.array([1,2]),groups={1:'live',2:'dead'},point_spectra={('cell',1):{0:np.array([1.,2.])},('cell',2):{0:np.array([3.,4.])}},sample_points={1:{0:(10.,20.)}},round_id='r1',cell_round={1:'r1',2:'r1'},blank_round={7:'r1'})
# inline replica of session_io:552-577
b=hashlib.sha256()
for a in (r.spectra,r.wavenumbers,r.cell_ids): b.update(np.ascontiguousarray(a).tobytes())
b.update(repr(sorted((int(k),str(v)) for k,v in (r.groups or {}).items())).encode())
for (knd,cid),subs in sorted((r.point_spectra or {}).items()):
  for s in sorted(subs):
    b.update(f'{knd}:{cid}:{s}:'.encode()); b.update(np.ascontiguousarray(subs[s]).tobytes())
for cid,subs in sorted((getattr(r,'sample_points',None) or {}).items()):
  for s in sorted(subs):
    x,y=subs[s]; b.update(f'xy:{int(cid)}:{int(s)}:{float(x)!r}:{float(y)!r}:'.encode())
b.update(repr((str(getattr(r,'round_id',None)),sorted((int(c),str(rr)) for c,rr in (getattr(r,'cell_round',None) or {}).items()),sorted((int(bb),str(rr)) for bb,rr in (getattr(r,'blank_round',None) or {}).items()))).encode())
print('MATCH' if f(r)==b.hexdigest() else 'MISMATCH')"
```
Expected: `MATCH`. If MISMATCH, fix `band_results_content_hash` until it matches before proceeding.

Then in `session_io.py`, replace the inline `_brhash` block (lines ~552-577) so `_br_h` is produced by the shared fn:
```python
            from raman.session.pointlist_results import band_results_content_hash as _brhash_fn
            _br_h = _brhash_fn(_br)
```
(Delete the `_brhash = _hashlib.sha256()` … `_br_h = _brhash.hexdigest()` block; keep the surrounding `try/except`, the comment, and `_produce_band_results`/`_add(...)`.)

- [ ] **Step 5: Run tests**

Run: `python -m pytest src/raman/session/test_pointlist_content_hash.py src/raman/session/test_session_io.py -q`
Expected: PASS (characterization green; session_io round-trip/copyforward tests unaffected).

- [ ] **Step 6: Commit**

```bash
git add src/raman/session/pointlist_results.py src/raman/session/session_io.py src/raman/session/test_pointlist_content_hash.py
git commit -m "refactor(session): extract single-source band_results_content_hash (byte-compatible)"
```

---

## Task 2: `BuildRecipe` dataclass + `signature()`

The frozen, Qt-free recipe and its canonical mode-tagged fingerprint. Built and tested from **hand-constructed recipes** (no app/state) so the signature semantics are proven in isolation.

**Files:**
- Create: `src/raman/analysis/build_recipe.py`
- Test: `src/raman/analysis/test_build_recipe.py`

- [ ] **Step 1: Write the failing signature-semantics test**

`src/raman/analysis/test_build_recipe.py`:
```python
"""BuildRecipe.signature() — canonical, mode-tagged, moves on every build input, stable across
irrelevant changes, no cross-scheme collision. Each 'moves' assertion is a mutation of exactly one
field, so a dropped field fails here (mutation-verified by construction)."""
import numpy as np
import pytest

from raman.analysis.build_recipe import BuildRecipe


def _band(**over):
    base = dict(
        mode="band",
        cell_ids=np.array([1, 2]), wavenumbers=np.array([600.0, 610.0]),
        spectra=np.array([[1.0, 2.0], [3.0, 4.0]]),
        point_spectra={("cell", 1): {0: np.array([1.0, 2.0])}},
        groups={1: "live", 2: "dead"},
        labels=np.array([[0, 1], [2, 0]]),
        preprocessor=None,
        um_per_px=0.5, background_on=False,
        excluded_ids=(), fl_by_id={1: {"0": 10.0}, 2: {"0": 20.0}},
        round_of_cell={1: "r1", 2: "r1"}, committed=False,
        fl_round=None, sessions=None, experiment_id=None, well_id=None,
        round_view=None,
        band_content_hash="A" * 64, labels_fingerprint="B" * 64,
        preprocess_config=(("baseline_lam", 1e5), ("crop_enabled", True)),
    )
    base.update(over)
    return BuildRecipe(**base)


def test_signature_is_mode_tagged_string():
    s = _band().signature()
    assert isinstance(s, str) and s.startswith("band:")


@pytest.mark.parametrize("field,val", [
    ("band_content_hash", "Z" * 64),                       # band content changed
    ("labels_fingerprint", "Z" * 64),                      # mask reshaped / re-segmented
    ("excluded_ids", (1,)),                                # a cell excluded
    ("preprocess_config", (("crop_enabled", False),)),     # preprocessing (incl. crop) changed
    ("background_on", True),                                # background toggle
    ("round_view", "r1"),                                  # round-view scope
    ("round_of_cell", {1: "r2", 2: "r1"}),                 # per-cell round remap
    ("fl_by_id", {1: {"0": 99.0}, 2: {"0": 20.0}}),        # FL value recompute
    ("um_per_px", 0.6),                                    # recalibration
    ("fl_round", "r1"),                                    # forward FL scope
    ("experiment_id", "E1"),                               # forward identity
    ("well_id", "W1"),
])
def test_signature_moves_on_each_input(field, val):
    assert _band().signature() != _band(**{field: val}).signature()


def test_signature_stable_across_irrelevant_change():
    # A pure display-name rename never reaches the recipe (FL keyed by cid), so equal fl_by_id →
    # equal signature. Re-ordering an fl_by_id dict must not matter (canonicalized).
    a = _band(fl_by_id={1: {"0": 10.0}, 2: {"0": 20.0}})
    b = _band(fl_by_id={2: {"0": 20.0}, 1: {"0": 10.0}})
    assert a.signature() == b.signature()


def test_signature_deterministic():
    assert _band().signature() == _band().signature()


def test_nan_fl_is_canonical():
    a = _band(fl_by_id={1: {"0": float("nan")}, 2: {"0": 20.0}})
    b = _band(fl_by_id={1: {"0": float("nan")}, 2: {"0": 20.0}})
    assert a.signature() == b.signature()                  # NaN != NaN must not break determinism


def _cells(**over):
    base = dict(mode="cells",
                cells=((1, 100.0, 5.0, 6.0), (2, 80.0, 7.0, 8.0)),
                fl_by_id={1: {"0": 10.0}, 2: {"0": 20.0}}, um_per_px=0.5, excluded_ids=())
    base.update(over)
    return BuildRecipe(**base)


def test_cells_signature_mode_tagged():
    assert _cells().signature().startswith("cells:")


@pytest.mark.parametrize("field,val", [
    ("cells", ((1, 999.0, 5.0, 6.0), (2, 80.0, 7.0, 8.0))),   # geometry (area) change
    ("cells", ((1, 100.0, 9.0, 6.0), (2, 80.0, 7.0, 8.0))),   # centroid change
    ("fl_by_id", {1: {"0": 99.0}, 2: {"0": 20.0}}),
    ("um_per_px", 0.6),
    ("excluded_ids", (2,)),
])
def test_cells_signature_moves(field, val):
    assert _cells().signature() != _cells(**{field: val}).signature()


def test_no_cross_scheme_collision():
    # A band recipe and a cells recipe can never hash-collide (different prefix AND payload shape).
    assert _band().signature().split(":", 1)[1] != _cells().signature().split(":", 1)[1]
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python -m pytest src/raman/analysis/test_build_recipe.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'raman.analysis.build_recipe'`.

- [ ] **Step 3: Create `build_recipe.py` (dataclass + signature)**

`src/raman/analysis/build_recipe.py`:
```python
"""BuildRecipe — the complete, explicit input set of the Explore/Results built ``art``, and its
canonical staleness signature. Qt-free and pure (no widgets, no ``_state`` reach-in): the app
assembles it at the single ingest call-site (``recipe_from_explore_state``); ``build_art_from_merged``
consumes ONLY this object; ``signature()`` derives the ``built_from`` fingerprint from it.

Because the built art is a pure function of this object, completeness is guaranteed BY CONSTRUCTION:
to make the build use a new input you must add it to ``BuildRecipe``, which automatically adds it to
the fingerprint (a new input cannot be silently forgotten). See
docs/superpowers/specs/2026-07-20-canonical-staleness-signature-design.md.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Mapping


def _round_view_token(rv) -> str:
    """Canonical round-view scope key. None=all rounds; str=one round; iterable=explicit subset
    (order-independent). Mirrors ExploreWindow._round_view_token."""
    if rv is None:
        return "all"
    if isinstance(rv, str):
        return "one:" + rv
    return "set:" + ",".join(sorted(str(x) for x in rv))


def _fl_digest(fl_by_id) -> list:
    """Canonical id->(cid->value) digest. Keyed by the STABLE channel cid (never a display name),
    so a channel rename does not move the signature. NaN → the literal 'nan' (NaN != NaN would
    otherwise break determinism). Sorted for order-independence."""
    out = []
    for cid in sorted((fl_by_id or {}), key=lambda k: str(k)):
        chans = fl_by_id[cid] or {}
        vals = []
        for ch in sorted(chans, key=lambda k: str(k)):
            v = chans[ch]
            vals.append((str(ch), "nan" if (v is None or v != v) else repr(float(v))))
        out.append((str(cid), vals))
    return out


def _geometry_digest(cells) -> list:
    """Canonical (id, area_px, x, y) digest for cells-mode. NaN-safe, sorted by id."""
    def _f(v):
        return "nan" if (v is None or v != v) else repr(float(v))
    return sorted(([int(i), _f(a), _f(x), _f(y)] for (i, a, x, y) in (cells or ())),
                  key=lambda r: r[0])


@dataclass(frozen=True)
class BuildRecipe:
    """Every input the built ``art`` depends on. ``mode`` selects which fields apply.

    Band-mode build inputs (consumed by ``build_art_from_merged``): ``cell_ids``, ``wavenumbers``,
    ``spectra``, ``point_spectra``, ``groups``, ``labels``, ``preprocessor``, ``um_per_px``,
    ``background_on``, ``excluded_ids``, ``fl_by_id``, ``round_of_cell``, ``committed``,
    ``fl_round``, ``sessions``, ``experiment_id``, ``well_id``. ``round_view`` is a post-filter
    input consumed downstream (``apply_round_view``). The three pre-computed cheap tokens
    (``band_content_hash``, ``labels_fingerprint``, ``preprocess_config``) feed ``signature()`` only.

    Cells-mode: ``cells`` ((id, area_px, x, y), …), ``fl_by_id``, ``um_per_px``, ``excluded_ids``.
    """
    mode: str
    # --- band-mode build inputs ---
    cell_ids: Any = None
    wavenumbers: Any = None
    spectra: Any = None
    point_spectra: Any = None
    groups: Any = None
    labels: Any = None
    preprocessor: Any = None
    background_on: bool = False
    round_of_cell: Mapping = field(default_factory=dict)
    committed: bool = False
    fl_round: Any = None
    sessions: Any = None
    experiment_id: Any = None
    well_id: Any = None
    round_view: Any = None
    # --- cells-mode build inputs ---
    cells: tuple = ()
    # --- shared build inputs ---
    um_per_px: Any = None
    excluded_ids: tuple = ()
    fl_by_id: Mapping = field(default_factory=dict)
    # --- pre-computed cheap tokens (signature only; expensive hashes done once at assembly) ---
    band_content_hash: str = ""
    labels_fingerprint: str = ""
    preprocess_config: tuple = ()

    def signature(self) -> str:
        """Canonical staleness fingerprint: ``f"{mode}:{sha256(canonical_json(payload))}"``.
        Structured + sorted-key JSON (no ``|``-delimiter ambiguity); the mode tag lives in BOTH the
        prefix and the payload so band/cells can never collide. Cheap: recombines the pre-stored
        tokens + scalars — never re-hashes the spectra/labels matrix."""
        if self.mode == "band":
            payload = {
                "mode": "band",
                "band_content": self.band_content_hash,
                "labels": self.labels_fingerprint,
                "excluded": sorted(int(x) for x in (self.excluded_ids or ())),
                "preprocess": [[str(k), repr(v)] for k, v in (self.preprocess_config or ())],
                "background_on": bool(self.background_on),
                "round_view": _round_view_token(self.round_view),
                "round_of_cell": sorted((int(k), str(v))
                                        for k, v in (self.round_of_cell or {}).items()),
                "committed": bool(self.committed),
                "fl": _fl_digest(self.fl_by_id),
                "um_per_px": None if self.um_per_px is None else round(float(self.um_per_px), 6),
                "fl_round": None if self.fl_round is None else str(self.fl_round),
                "sessions": _sessions_digest(self.sessions),
                "experiment_id": None if self.experiment_id is None else str(self.experiment_id),
                "well_id": None if self.well_id is None else str(self.well_id),
            }
        elif self.mode == "cells":
            payload = {
                "mode": "cells",
                "geometry": _geometry_digest(self.cells),
                "fl": _fl_digest(self.fl_by_id),
                "um_per_px": None if self.um_per_px is None else round(float(self.um_per_px), 6),
                "excluded": sorted(int(x) for x in (self.excluded_ids or ())),
            }
        else:
            raise ValueError(f"BuildRecipe.signature: unknown mode {self.mode!r}")
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return f"{self.mode}:{hashlib.sha256(blob.encode()).hexdigest()}"


def _sessions_digest(sessions):
    """Forward field: acquisition-session identity (None today). Cheap, order-preserving repr of
    each session's identifying attrs; a plain repr fallback for unknown shapes."""
    if not sessions:
        return None
    out = []
    for s in sessions:
        if isinstance(s, dict):
            out.append(sorted((str(k), str(v)) for k, v in s.items()))
        else:
            out.append(repr((getattr(s, "session_id", None), getattr(s, "acq_date", None))))
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest src/raman/analysis/test_build_recipe.py -q`
Expected: PASS (all signature-semantics tests green).

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/build_recipe.py src/raman/analysis/test_build_recipe.py
git commit -m "feat(analysis): BuildRecipe dataclass + canonical mode-tagged signature()"
```

---

## Task 3: `from_parts()` adapter + `recipe_from_explore_state()` + memoization

`from_parts` maps the historical loose-arg build signature → a band recipe (migrates ~30 tests cheaply and is the app's build entry via the recipe). `recipe_from_explore_state` is the ONE place that reads app state into a recipe (used by both setter and comparer) with memoized cheap tokens.

**Files:**
- Modify: `src/raman/analysis/build_recipe.py` (add the two constructors + memo helpers)
- Test: `src/raman/analysis/test_build_recipe.py` (append state/adapter tests)

- [ ] **Step 1: Write the failing adapter + state tests**

Append to `src/raman/analysis/test_build_recipe.py`:
```python
from raman.analysis.build_recipe import from_parts, recipe_from_explore_state


class _StubPre:
    def __init__(self): self.wavenumbers_ = None
    def fit_transform(self, X, wn):
        self.wavenumbers_ = np.asarray(wn, dtype=float); return np.asarray(X, dtype=float)
    def transform(self, X): return np.asarray(X, dtype=float)
    def get_params(self): return {"crop_enabled": True, "baseline_lam": 1e5}


def test_from_parts_builds_band_recipe():
    r = from_parts(np.array([1, 2]), np.array([600.0, 610.0]),
                   np.array([[1.0, 2.0], [3.0, 4.0]]),
                   {("cell", 1): {0: np.array([1.0, 2.0])}}, {1: "live"},
                   np.array([[0, 1], [2, 0]]), 0.5, _StubPre(),
                   fl_by_id={1: {"0": 10.0}})
    assert r.mode == "band"
    assert r.preprocessor is not None
    assert len(r.band_content_hash) == 64
    assert r.signature().startswith("band:")


def _st(**over):
    """A minimal Explore state dict (targeting-bridge shape)."""
    import types
    res = types.SimpleNamespace(
        cell_ids=np.array([1, 2]), wavenumbers=np.array([600.0, 610.0]),
        spectra=np.array([[1.0, 2.0], [3.0, 4.0]]),
        point_spectra={("cell", 1): {0: np.array([1.0, 2.0])}},
        groups={1: "live", 2: "dead"}, cell_round={})
    st = dict(
        band_results=res, band_results_token="tok-1",
        labels=np.array([[0, 1], [2, 0]]), um_per_px=0.5, subtract_background=False,
        round_view=None, acquisition_sessions=[],
        mosaic_cells=[{"id": 1, "fl": {"0": 10.0}, "area_px": 4.0, "x": 1.0, "y": 1.0},
                      {"id": 2, "fl": {"0": 20.0}, "area_px": 3.0, "x": 4.0, "y": 4.0}])
    st.update(over)
    return st


_CFG = {"preprocess": {"crop_enabled": True, "baseline_lam": 1e5}}


def test_setter_equals_comparer():
    st = _st()
    a = recipe_from_explore_state(st, _CFG).signature()
    b = recipe_from_explore_state(st, _CFG).signature()      # comparer re-derives from same state
    assert a == b


def test_exclude_moves_signature():
    st = _st()
    base = recipe_from_explore_state(st, _CFG).signature()
    st["mosaic_cells"][0]["excluded"] = True
    assert recipe_from_explore_state(st, _CFG).signature() != base


def test_fl_value_recompute_moves_signature():
    st = _st()
    base = recipe_from_explore_state(st, _CFG).signature()
    st["mosaic_cells"][0]["fl"]["0"] = 999.0
    assert recipe_from_explore_state(st, _CFG).signature() != base


def test_recalibration_moves_signature():
    st = _st()
    base = recipe_from_explore_state(st, _CFG).signature()
    st["um_per_px"] = 0.6
    assert recipe_from_explore_state(st, _CFG).signature() != base


def test_band_hash_memoized_on_token():
    # Same token → the expensive band hash is reused (memo hit), not re-derived.
    st = _st()
    recipe_from_explore_state(st, _CFG)
    cached = st.get("_recipe_band_hash")
    assert cached and cached[0] == "tok-1"
    # A token bump forces a re-hash (content changed).
    st["band_results_token"] = "tok-2"
    recipe_from_explore_state(st, _CFG)
    assert st["_recipe_band_hash"][0] == "tok-2"


def test_cells_mode_when_no_band_results():
    st = _st(band_results=None)
    r = recipe_from_explore_state(st, _CFG)
    assert r.mode == "cells" and r.signature().startswith("cells:")


def test_cells_signature_ignores_display_only_state():
    # A key that is NOT a build input (e.g. a display-name map) must not move the cells signature.
    st = _st(band_results=None)
    base = recipe_from_explore_state(st, _CFG).signature()
    st["fl_channel_names"] = {"0": "Live/Dead renamed"}
    assert recipe_from_explore_state(st, _CFG).signature() == base
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest src/raman/analysis/test_build_recipe.py -q`
Expected: FAIL — `ImportError: cannot import name 'from_parts'`.

- [ ] **Step 3: Add `from_parts`, `recipe_from_explore_state`, and memo helpers to `build_recipe.py`**

Append to `src/raman/analysis/build_recipe.py`:
```python
def _preprocess_config_of(preprocessor) -> tuple:
    """Best-effort canonical, hashable snapshot of the preprocessor's parameters (drives crop +
    baseline + despike + denoise/normalize). Real ``RamanPreprocessor`` exposes sklearn-style
    ``get_params``; a duck-typed stub without it degrades to an empty config (its build output is
    still correct — only the signature loses preprocess sensitivity, which stubs don't exercise)."""
    gp = getattr(preprocessor, "get_params", None)
    if not callable(gp):
        return ()
    try:
        return tuple(sorted((str(k), v) for k, v in gp().items()))
    except Exception:
        return ()


def from_parts(cell_ids, wavenumbers, spectra, point_spectra, groups, labels, um_per_px,
               preprocessor, *, background_on=False, excluded_ids=(), round_of_cell=None,
               committed=False, fl_round=None, sessions=None, experiment_id=None, well_id=None,
               fl_by_id=None, round_view=None):
    """Assemble a band-mode BuildRecipe from the historical loose-arg build inputs. The one adapter
    used by tests and by the app's ingest glue, so the signature is computed the same way everywhere.
    ``background_on`` replaces the old precomputed ``background`` vector (the build derives the blank
    from ``point_spectra`` when on)."""
    import types
    res = types.SimpleNamespace(spectra=spectra, wavenumbers=wavenumbers, cell_ids=cell_ids,
                                groups=groups, point_spectra=point_spectra)
    return BuildRecipe(
        mode="band", cell_ids=cell_ids, wavenumbers=wavenumbers, spectra=spectra,
        point_spectra=point_spectra, groups=groups, labels=labels, preprocessor=preprocessor,
        background_on=bool(background_on),
        round_of_cell=dict(round_of_cell or {}), committed=bool(committed),
        fl_round=fl_round, sessions=sessions, experiment_id=experiment_id, well_id=well_id,
        round_view=round_view, um_per_px=um_per_px,
        excluded_ids=tuple(sorted(int(x) for x in (excluded_ids or ()))),
        fl_by_id=dict(fl_by_id or {}),
        band_content_hash=band_results_content_hash(res),
        labels_fingerprint=_labels_fingerprint(labels),
        preprocess_config=_preprocess_config_of(preprocessor),
    )


def _labels_fingerprint(labels) -> str:
    import numpy as np
    if labels is None:
        return ""
    return hashlib.sha256(np.ascontiguousarray(labels).tobytes()).hexdigest()


def _band_content_hash_cached(st) -> str:
    """Reuse the band-content hash unless the generation counter moved (its contract: it bumps iff
    band content changed). Both setter and comparer call this → identical value cheaply. The counter
    is the memo-validity key ONLY; the stored/returned value is the content hash (persistent-key safe)."""
    res = st.get("band_results")
    if res is None:
        return ""
    tok = st.get("band_results_token")
    cache = st.get("_recipe_band_hash")
    if cache is not None and cache[0] == tok and tok is not None:
        return cache[1]
    h = band_results_content_hash(res)
    st["_recipe_band_hash"] = (tok, h)
    return h


def _labels_fingerprint_cached(st) -> str:
    """Hash the mask once per labels-object change (memoized on object identity). A mask edit /
    re-segmentation always REPLACES st['labels'] with a fresh array → new id → re-hash. The tiny
    id-recycling risk is backstopped: every edit path also triggers an explicit rebuild with the
    fresh mask, and a cold cache (reload) always recomputes the content-derived value."""
    labels = st.get("labels")
    cache = st.get("_recipe_labels_fp")
    if cache is not None and cache[0] == id(labels):
        return cache[1]
    fp = _labels_fingerprint(labels)
    st["_recipe_labels_fp"] = (id(labels), fp)
    return fp


def recipe_from_explore_state(st, cfg):
    """THE single place app state becomes a recipe. Auto-selects mode from ``st['band_results']``.
    Qt-free (st/cfg are plain dicts); safe to call on the main thread from both the ingest setter and
    the autobuild comparer. Memoizes the two expensive hashes on ``st`` (see the *_cached helpers)."""
    import numpy as np
    st = st or {}
    res = st.get("band_results")
    mcells = st.get("mosaic_cells") or []
    if res is not None:
        excluded = tuple(sorted(int(c["id"]) for c in mcells
                                if c.get("excluded") and c.get("id") is not None))
        fl_by_id = {int(c["id"]): dict(c.get("fl") or {}) for c in mcells
                    if c.get("id") is not None and c.get("fl")}
        roc = dict(getattr(res, "cell_round", None) or {})
        acq = st.get("acquisition_sessions") or []
        if not roc and acq:
            from raman.core.acquisition_session import (
                round_of_cell as _roc_fn, sessions_from_jsonable as _sfj)
            sess = _sfj(acq) if (acq and isinstance(acq[0], dict)) else acq
            roc = _roc_fn(sess)
        from raman.imaging.preprocess import preprocessor_from_config
        pre = preprocessor_from_config(cfg or {})
        return BuildRecipe(
            mode="band",
            cell_ids=res.cell_ids, wavenumbers=res.wavenumbers, spectra=res.spectra,
            point_spectra=res.point_spectra, groups=res.groups,
            labels=st.get("labels"), preprocessor=pre, um_per_px=st.get("um_per_px"),
            background_on=bool(st.get("subtract_background")),
            excluded_ids=excluded, fl_by_id=fl_by_id, round_of_cell=roc, committed=bool(acq),
            fl_round=None, sessions=None, experiment_id=None, well_id=None,
            round_view=st.get("round_view"),
            band_content_hash=_band_content_hash_cached(st),
            labels_fingerprint=_labels_fingerprint_cached(st),
            preprocess_config=_preprocess_config_of(pre),
        )
    # cells mode: BF+FL dot plot, exclusion applied BEFORE the digest (as _build_cells does).
    cells = [c for c in mcells if not c.get("excluded")]
    geom = tuple((int(c["id"]), c.get("area_px"), c.get("x"), c.get("y"))
                 for c in cells if c.get("id") is not None)
    fl_by_id = {int(c["id"]): dict(c.get("fl") or {}) for c in cells
                if c.get("id") is not None and c.get("fl")}
    return BuildRecipe(mode="cells", cells=geom, fl_by_id=fl_by_id, um_per_px=st.get("um_per_px"))
```

Add near the top of `build_recipe.py` (module import, so `from_parts`/cached helpers see it):
```python
from raman.session.pointlist_results import band_results_content_hash
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest src/raman/analysis/test_build_recipe.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/build_recipe.py src/raman/analysis/test_build_recipe.py
git commit -m "feat(analysis): from_parts adapter + recipe_from_explore_state + memoized cheap tokens"
```

---

## Task 4: Refactor `build_art_from_merged` to consume ONLY the recipe

`build_art_from_merged(recipe)` — one parameter. Unpack every input from the recipe; derive the background blank internally from `recipe.point_spectra` when `recipe.background_on`. Behaviour of the returned art is unchanged; only the input surface changes. Migrate the ~30 test call-sites via `from_parts`.

**Files:**
- Modify: `src/raman/analysis/analysis_ingest.py:41-237`
- Modify: `src/raman/analysis/test_analysis_ingest.py` (call-site migration)

- [ ] **Step 1: Update the analysis-ingest tests to call through `from_parts` (RED first)**

In `src/raman/analysis/test_analysis_ingest.py`, add one import + a thin wrapper near the top, then replace every `ai.build_art_from_merged(<loose args>)` with `_build(<same args>)`:
```python
from raman.analysis.build_recipe import from_parts

def _build(cell_ids, wavenumbers, spectra, point_spectra, groups, labels, um_per_px=None,
           preprocessor=None, background=None, excluded_ids=None, round_of_cell=None,
           committed=False, fl_round=None, sessions=None, experiment_id=None, well_id=None):
    """Adapter: the historical loose-arg build call → recipe → build. ``background`` (a precomputed
    vector) becomes ``background_on`` — tests that passed a vector meant 'subtract it'; the recipe
    derives the blank from point_spectra, so pass background_on=True and rely on the same blank."""
    r = from_parts(cell_ids, wavenumbers, spectra, point_spectra, groups, labels, um_per_px,
                   preprocessor, background_on=(background is not None),
                   excluded_ids=excluded_ids, round_of_cell=round_of_cell, committed=committed,
                   fl_round=fl_round, sessions=sessions, experiment_id=experiment_id, well_id=well_id)
    return ai.build_art_from_merged(r)
```
Mechanically rename call-sites: `ai.build_art_from_merged(` → `_build(` and `build_art_from_merged(` (bare imports) → `_build(`. **Exception:** the two tests that pass an explicit `background=<vector>` and assert the subtracted values (search `background=`) must still get the SAME blank. If any test passes a background vector that is NOT `mean_blank_spectrum(point_spectra)`, convert it to build its `point_spectra` so the derived blank equals the intended vector, or keep that single test on a direct recipe with a matching `point_spectra`. Verify by running those specific tests after Step 4.

Also update `_tiny_inputs()`/`**kw`/`**inp` dict-splat sites: those dicts feed keyword args to the old function; point them at `_build(**inp)` instead of `ai.build_art_from_merged(**inp)`.

- [ ] **Step 2: Run to verify RED**

Run: `python -m pytest src/raman/analysis/test_analysis_ingest.py -q`
Expected: FAIL — `_build` calls `ai.build_art_from_merged(r)` with one positional arg, but the function still expects the old loose signature (`TypeError: missing required positional`).

- [ ] **Step 3: Refactor `build_art_from_merged` to take `recipe`**

In `analysis_ingest.py`, replace the signature + the input-binding preamble. Change:
```python
def build_art_from_merged(cell_ids, wavenumbers, spectra, point_spectra, groups,
                          labels, um_per_px, preprocessor, background=None,
                          excluded_ids=None, round_of_cell=None, committed=False,
                          fl_round=None, sessions=None, experiment_id=None, well_id=None):
```
to:
```python
def build_art_from_merged(recipe):
    """Build analysis ``art`` from a BuildRecipe (the complete, explicit input set). Reads ONLY the
    recipe — no module-global data, no state, no widgets (enforced by test_build_recipe_purity). The
    background blank is derived here from ``recipe.point_spectra`` when ``recipe.background_on``.
    See raman.analysis.build_recipe.BuildRecipe for the field contract."""
    from scipy import ndimage as _ndi
    from raman.imaging import background as _bg

    cell_ids = recipe.cell_ids
    wavenumbers = recipe.wavenumbers
    spectra = recipe.spectra
    point_spectra = recipe.point_spectra
    groups = recipe.groups
    labels = recipe.labels
    um_per_px = recipe.um_per_px
    preprocessor = recipe.preprocessor
    background = _bg.mean_blank_spectrum(point_spectra) if recipe.background_on else None
    excluded_ids = recipe.excluded_ids
    round_of_cell = recipe.round_of_cell
    committed = recipe.committed
    fl_round = recipe.fl_round
    sessions = recipe.sessions
    experiment_id = recipe.experiment_id
    well_id = recipe.well_id
```
Then **delete** the now-duplicate `from scipy import ndimage as _ndi` line further down (line ~95) and the inner `from raman.imaging import background as _bg` (line ~136) — they are hoisted into the preamble above. Keep the entire rest of the body byte-for-byte (the `cell_ids = np.asarray(...)` normalization onward is unchanged; it now operates on the recipe-bound locals).

Update the module docstring's parameter section to point at `BuildRecipe` (the `Parameters` block describing loose args is stale — replace with a one-line "Input: a `raman.analysis.build_recipe.BuildRecipe`; see its docstring." plus the unchanged `Returns` block).

- [ ] **Step 4: Run analysis-ingest tests to verify GREEN**

Run: `python -m pytest src/raman/analysis/test_analysis_ingest.py -q`
Expected: PASS. If a `background=`-vector test fails on a value, apply the Step-1 fix for that specific test (make its `point_spectra` yield the intended blank).

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/analysis_ingest.py src/raman/analysis/test_analysis_ingest.py
git commit -m "refactor(analysis): build_art_from_merged consumes only a BuildRecipe"
```

---

## Task 5: Purity drift-guard (AST/symtable)

A test that fails if `build_art_from_merged` regains a loose input arg or reads module-global data outside a tiny pure-helper allowlist — mirroring `test_no_dangling_globals`. Mutation-verified.

**Files:**
- Test: `src/raman/analysis/test_build_recipe_purity.py` (create)

- [ ] **Step 1: Write the guard**

`src/raman/analysis/test_build_recipe_purity.py`:
```python
"""Drift guard: build_art_from_merged must be a pure function of its BuildRecipe — exactly one
parameter (``recipe``), and no module-global DATA read outside a small pure-helper allowlist. This
structurally prevents the 'reach outside the recipe for a new input' regression the whole staleness
signature exists to prevent (a new input must go through BuildRecipe → the fingerprint). Static:
symtable + inspect, no import of app modules' heavy deps beyond analysis_ingest itself."""
import inspect
import symtable

import raman.analysis.analysis_ingest as ai

# Module globals build_art_from_merged may legitimately reference (pure helpers/constants — NOT
# per-well data). Everything else it needs is a function-LOCAL import or comes off ``recipe``.
_ALLOWED_GLOBALS = {"np", "_STORE_DTYPE", "_fl_gate_applies"}


def _func_symbol(func_name):
    src = inspect.getsource(ai)
    top = symtable.symtable(src, ai.__file__, "exec")
    for child in top.get_children():
        if child.get_type() == "function" and child.get_name() == func_name:
            return child
    raise AssertionError(f"{func_name} not found in {ai.__file__}")


def test_build_takes_only_the_recipe():
    params = list(inspect.signature(ai.build_art_from_merged).parameters)
    assert params == ["recipe"], (
        f"build_art_from_merged must take exactly one param 'recipe' (a BuildRecipe carrying every "
        f"input); got {params}. A loose input arg re-opens the 'forgotten input' staleness bug.")


def test_build_reads_no_data_global_outside_allowlist():
    sym = _func_symbol("build_art_from_merged")
    referenced_globals = {s.get_name() for s in sym.get_symbols()
                          if s.is_global() and not s.is_assigned()}
    leaked = referenced_globals - _ALLOWED_GLOBALS - set(dir(__builtins__))
    assert not leaked, (
        "build_art_from_merged references module-global name(s) outside the pure-helper allowlist: "
        f"{sorted(leaked)}. Route per-well data through BuildRecipe (so it enters the fingerprint), "
        "or, if this is genuinely a pure helper/constant, add it to _ALLOWED_GLOBALS deliberately.")
```

- [ ] **Step 2: Run to verify GREEN on the refactored function**

Run: `python -m pytest src/raman/analysis/test_build_recipe_purity.py -q`
Expected: PASS (Task 4 already made it recipe-only).

- [ ] **Step 3: Mutation-verify BOTH assertions go RED**

Prove the guard bites. Temporarily apply each mutation, run, confirm RED, then revert:

Mutation A (arity): in `analysis_ingest.py` change `def build_art_from_merged(recipe):` → `def build_art_from_merged(recipe, cell_ids=None):`.
Run: `python -m pytest src/raman/analysis/test_build_recipe_purity.py::test_build_takes_only_the_recipe -q` → Expected FAIL. Revert.

Mutation B (global data read): add module-level `_SNEAKY = 1` near `_STORE_DTYPE`, and inside `build_art_from_merged` add `_ = _SNEAKY` after the preamble.
Run: `python -m pytest src/raman/analysis/test_build_recipe_purity.py::test_build_reads_no_data_global_outside_allowlist -q` → Expected FAIL naming `_SNEAKY`. Revert both edits.

Confirm the file is back to Task-4 state: `git diff --stat src/raman/analysis/analysis_ingest.py` shows no change.

- [ ] **Step 4: Commit**

```bash
git add src/raman/analysis/test_build_recipe_purity.py
git commit -m "test(analysis): AST drift-guard — build_art_from_merged reads only its BuildRecipe"
```

---

## Task 6: Wire `explore_window` — both `built_from` schemes through `recipe.signature()`

Route the band setter, the cells setter, and both autobuild comparers through the one helper. Assemble the recipe on the MAIN thread (symmetry), build on the worker from the frozen recipe (no state reach-in), stamp `built_from = sig`.

**Files:**
- Modify: `src/raman/app/explore_window.py` (`_build_from_band_results`, `_build_cells`, `_maybe_autobuild`)
- Modify: `src/raman/app/test_well_swap.py`, `src/raman/app/test_explore_window.py` (2 hardcoded-token assertions)

- [ ] **Step 1: Update the tests that hardcode the old token format (RED first)**

In `test_well_swap.py` (~line 267) replace:
```python
        assert ew._art.get("built_from") == "tok-B|bg=0|rv=all"
```
with:
```python
        from raman.analysis.build_recipe import recipe_from_explore_state
        assert ew._art.get("built_from") == recipe_from_explore_state(shared, ew._cfg).signature()
```
In `test_explore_window.py` (~lines 203, 208) replace the `_expect = f"{st['band_results_token']}|bg=0|rv=all"` construction and its use with:
```python
        from raman.analysis.build_recipe import recipe_from_explore_state
        _expect = recipe_from_explore_state(st, ew._cfg).signature()
```
(the loop `if ew._art.get("built_from") == _expect:` stays).

- [ ] **Step 2: Run to verify RED**

Run: `python -m pytest src/raman/app/test_well_swap.py::test_load_builds_dest_art_before_restore_which_survives_async_apply src/raman/app/test_explore_window.py::test_cancel_build_then_async_autobuild_actually_rebuilds -q`
Expected: FAIL — the app still writes the old `|bg=|rv=` token, which ≠ the recipe signature.

- [ ] **Step 3: Wire the band path (`_build_from_band_results`)**

Assemble the recipe + signature on the MAIN thread (replace the `_token`/`_umpp`/`_mcells`/`_bg_on` capture block at lines ~1512-1525):
```python
        from raman.analysis.build_recipe import recipe_from_explore_state
        _recipe = recipe_from_explore_state(st, self._cfg)   # frozen snapshot; symmetric with comparer
        _sig = _recipe.signature()
        _base_levels = st.get("bf_base_levels")   # display overlay snapshot (not a build input)
        _acq_sessions_present = bool(st.get("acquisition_sessions"))  # (only if still referenced below)
```
In `_compute` (worker), replace the body from `_pre = preprocessor_from_config(...)` through the `build_art_from_merged(...)` call so it builds from the recipe and no longer reads `self._cfg`/`_mcells`/`_umpp`/`_bg_on`/`_acq_sessions`:
```python
                from raman.analysis import analysis_ingest as _ai
                out = _ai.build_art_from_merged(_recipe)
```
Keep the display-overlay computation (`H, W, ds, ov, lo, hi` from `bf`/`_base_levels`) unchanged. Replace the FL-join source so it reads the recipe, not `_mcells` (alignment to `out["ids"]` is preserved exactly):
```python
                _fl_by_id = _recipe.fl_by_id
                _ch_fl = sorted({_k for _fl in _fl_by_id.values() for _k in _fl})
                if _ch_fl:
                    fl = {_ch: _np.array(
                        [self._as_float(_fl_by_id.get(int(_id), {}).get(_ch))
                         for _id in out["ids"]]) for _ch in _ch_fl}
                else:
                    fl = {}
                return {"out": out, "ov": ov, "lo": lo, "hi": hi, "ds": ds,
                        "H": H, "W": W, "fl": fl, "ch_fl": _ch_fl,
                        "background": (_bgm.mean_blank_spectrum(_recipe.point_spectra)
                                       if _recipe.background_on else None)}
```
(Keep `from raman.imaging import background as _bgm` if the `background` payload key is still consumed by the co-primary path. `res`/`labels`/`bf` guards at the top of `_build_from_band_results` stay.) In `_apply`, replace `self._art["built_from"] = _token` (line ~1594) with:
```python
            self._art["built_from"] = _sig
```

- [ ] **Step 4: Wire the band comparer (`_maybe_autobuild`)**

Replace the `_expect = f"{band_results_token}|bg=|rv="` block (lines ~1865-1868) with:
```python
            from raman.analysis.build_recipe import recipe_from_explore_state
            _expect = recipe_from_explore_state(st, self._cfg).signature()
            if _expect != self._art.get("built_from"):
                self._build_from_band_results(sync=sync)
```

- [ ] **Step 5: Wire the cells setter + comparer**

In `_build_cells`, replace `self._art["built_from"] = _flc_u.cells_content_token(cells)` (line ~1362) with:
```python
        from raman.analysis.build_recipe import recipe_from_explore_state
        self._art["built_from"] = recipe_from_explore_state(st, self._cfg).signature()
```
In `_maybe_autobuild` cells branch (lines ~1878-1883) replace the `cells_content_token` comparison with:
```python
        from raman.analysis.build_recipe import recipe_from_explore_state
        _tok = recipe_from_explore_state(st, self._cfg).signature()
        if (st.get("mosaic_cells") or []) and self._art.get("built_from") != _tok:
            self._build_cells()
```
(`_flc_t`/`_flc_u` imports for `cells_content_token` may now be unused there — remove only if they have no other use in that scope.)

- [ ] **Step 6: Run the targeted app tests to verify GREEN**

Run: `python -m pytest src/raman/app/test_well_swap.py src/raman/app/test_explore_window.py -q`
Expected: PASS (both migrated assertions now match; re-entry/gate-survival/no-storm tests stay green).

- [ ] **Step 7: Commit**

```bash
git add src/raman/app/explore_window.py src/raman/app/test_well_swap.py src/raman/app/test_explore_window.py
git commit -m "feat(explore): route both built_from schemes through recipe.signature() (setter==comparer)"
```

---

## Task 7: Full fast suite + offscreen boot-check + notebook

**Files:**
- Modify: `RESEARCH_NOTEBOOK.md` (dated entry, newest first)

- [ ] **Step 1: Run the full fast suite**

Run: `python -m pytest src/ -q`
Expected: PASS (≈2056+ tests; the new tests add to the count). Investigate any failure before proceeding — a `built_from`-format assumption elsewhere is the likely suspect.

- [ ] **Step 2: Offscreen GUI boot-check (construction changes can crash the panel build while the suite stays green)**

Run: `python tools/gui_capture.py --scenario coverage` (or the project's documented offscreen boot-check).
Expected: the app constructs + the Explore panel builds without a blank napari welcome / traceback. If it errors, getattr-guard the wiring and re-run.

- [ ] **Step 3: Notebook entry**

Prepend a dated entry to `RESEARCH_NOTEBOOK.md`: motivation (persistent caching needs a complete, content-derived staleness key), what (BuildRecipe + recipe.signature() + purity guard + single-source band hash), **methodological decision** — the fingerprint now moves on every input that changes the built scientific figure (exclude, re-segment/outline reshape via labels, recalibration `um_per_px`, preprocessing incl. crop, FL recompute, background, round scope), so a reload can NEVER show a stale figure; it is content-derived (not the session-local generation counter) so it is valid across reloads; the FL is keyed by the stable channel cid so a display rename does not spuriously invalidate. How verified (signature moves/stable/no-collision/setter==comparer, mutation-verified drift guard, byte-compatible session hash, full suite + boot-check).

- [ ] **Step 4: Commit**

```bash
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): canonical staleness signature (full-purity BuildRecipe)"
```

---

## Task 8: Adversarial code review (requesting-code-review)

- [ ] **Step 1:** Invoke `superpowers:requesting-code-review` and run the fan-out adversarial review workflow over the diff `feat/phase1-container..feat/staleness-signature`, focused on: setter/comparer symmetry (any read-source asymmetry → storm), completeness of the input set vs. the design's list, the band/labels memo correctness (token-validity + id-recycling backstop), the `background=`→`background_on` test migration (no changed subtracted values), and that no forbidden file (mode_wiring / napari main / panels) was touched.
- [ ] **Step 2:** Triage findings via `superpowers:receiving-code-review` (verify before implementing); fix confirmed issues with the same TDD loop; re-run the full suite.

---

## Self-review (against the spec)

- **Spec §"Full-purity: the build recipe object":** BuildRecipe (Task 2), build reads only the recipe (Task 4), signature = recipe.signature() (Task 2/3), drift guard (Task 5). ✔
- **Spec complete input set** (band_content, excluded_ids, preprocess incl. crop, background, round/FL scope, per-cell FL from mosaic_cells, per-cell geometry, labels, um_per_px, forward sessions/fl_round/experiment/well): every one is a recipe field hashed by `signature()` and has a "moves" test (Task 2/3). ✔
- **Spec §Symmetry:** both sides call `recipe_from_explore_state(st, cfg).signature()` (Task 6); `test_setter_equals_comparer` (Task 3). ✔
- **Spec §Cost (pre-stored cheap tokens):** memoized band hash (on the counter) + labels fp (on object id); `test_band_hash_memoized_on_token` (Task 3). ✔
- **Spec §content-hash not generation counter:** signature embeds `band_content_hash`; counter is memo-validity only (Task 3). ✔
- **Spec §mode tag + structured serialization + no cross-scheme collision:** sorted-JSON, mode in prefix+payload; `test_no_cross_scheme_collision` (Task 2). ✔
- **Spec §FL keyed by cid not display name:** `_fl_digest` keys on cid; `test_cells_signature_ignores_display_only_state` (Task 3). ✔
- **Task item (4) drift-guard mirrors test_no_dangling_globals:** symtable-based, mutation-verified (Task 5). ✔
- **Scope OUT (no caching):** nothing persists or reloads the art; only `built_from` changes. ✔
- **Discipline:** fresh branch (done), TDD per task, full suite + boot-check (Task 7), code review (Task 8), forbidden files untouched. ✔
```
