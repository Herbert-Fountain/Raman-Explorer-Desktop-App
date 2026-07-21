# RamanDataset (E17) — implementation plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> Spec: `docs/superpowers/specs/2026-07-08-raman-dataset-design.md` (read it — carries the verified
> 12-key art map + the lossless `as_art()` contract). TDD; each step always-green. `- [ ]` steps.

**Phase 1 only in this plan** (the additive pure model — zero runtime risk, no launch). Phases 2–4
(wiring) get their own plans + adversarial review as they land.

## Task A — `raman_dataset.py` + exhaustive round-trip tests  *(pure, additive, no launch)*

**Files:** create `src/raman_dataset.py`, `src/test_raman_dataset.py`.

**The 12 art keys** (from the map): 9 skeleton-nullable (`ids, wn, spectra, xs, ys, area,
built_from, point_spectra, gate_group`) + 3 post-build-default (`area_label`→`"Cell Area"`,
`fl`→`{}`, `fl_cid`→`{}`). `X` aliases `spectra`, `wn` is the var axis.

- [ ] **A1 — Failing tests** (`src/test_raman_dataset.py`):
  - `from_art(None)` / `from_art({})` → a dataset whose `as_art()` has all 12 keys with skeleton
    `None` + the 3 defaults; `n_obs == 0`.
  - **Lossless round-trip on a full (Path-C-shape) art** — build an art with every key populated
    (ndarray ids/wn/spectra/xs/ys/area, str area_label, str built_from, dict point_spectra/
    gate_group, name-keyed fl + fl_cid), assert `_art_equal(RamanDataset.from_art(art).as_art(), art)`
    key-by-key (np.array_equal for arrays; deep-equal dicts; `==` scalars).
  - **Skeleton round-trip** — art with the 9 skeleton keys (spectra/wn/point_spectra/gate_group None,
    no area_label/fl/fl_cid): the 9 keys round-trip; `as_art()` adds `area_label="Cell Area"`,
    `fl={}`, `fl_cid={}`.
  - **built_from preserved verbatim** (a token string round-trips byte-identical).
  - **typed accessors:** `.ids/.X/.wn/.xs/.ys/.area/.fl/.fl_cid/.area_label/.built_from`;
    `.n_obs == len(ids)`; `.n_var == len(wn)` (0 when wn None); `X is spectra` object-identity
    (no copy of the big array).
  - **`validate()`** — returns `(True, [])` for aligned data; flags a length mismatch
    (`len(xs) != len(ids)`) and an `fl`/`fl_cid` key-set mismatch; is NOT called by `from_art`
    (constructing misaligned data does not raise).
  - **fl name-keying preserved** (Phase 1 is behaviour-preserving — fl stays name-keyed, no cid
    re-keying).

- [ ] **A2 — RED.** `python -m pytest src/test_raman_dataset.py -q`

- [ ] **A3 — Implement `src/raman_dataset.py`:**

```python
"""raman_dataset.py — typed model of the analysis `art` dict (roadmap E17).

AnnData-inspired accessor shape (X = preprocessed spectra, wn = var axis, ids = obs_names,
xs/ys/area = per-cell obs, point_spectra = point-level layer, fl = name-keyed FL readouts), with a
LOSSLESS from_art/as_art strangler seam so the ~15 art consumers migrate one at a time. Pure numpy;
no Qt. See the design doc for the verified 12-key art contract. Phase 1 is behaviour-preserving:
fl stays name-keyed and validate() is available but NOT enforced.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class RamanDataset:
    ids: object = None            # (N,) obs_names (np.ndarray | None)
    wn: object = None             # (n_wn,) var axis (np.ndarray | None)
    X: object = None              # (N, n_wn) preprocessed spectra == art["spectra"] (np.ndarray | None)
    xs: object = None             # (N,) per-cell obs
    ys: object = None
    area: object = None
    point_spectra: object = None  # {cid: {sub: ndarray}} | None
    gate_group: object = None     # {cid: label} | None
    fl: dict = field(default_factory=dict)       # {name: (N,) ndarray} — name-keyed (Phase 1)
    fl_cid: dict = field(default_factory=dict)   # {name: cid}
    area_label: str = "Cell Area"
    built_from: object = None     # str | None (verbatim — feeds staleness equality checks)

    # --- strangler seam over the art dict ---
    @classmethod
    def from_art(cls, art) -> "RamanDataset":
        art = art or {}
        return cls(
            ids=art.get("ids"), wn=art.get("wn"), X=art.get("spectra"),
            xs=art.get("xs"), ys=art.get("ys"), area=art.get("area"),
            point_spectra=art.get("point_spectra"), gate_group=art.get("gate_group"),
            fl=dict(art.get("fl") or {}), fl_cid=dict(art.get("fl_cid") or {}),
            area_label=art.get("area_label", "Cell Area"),
            built_from=art.get("built_from"),
        )

    def as_art(self) -> dict:
        """Reconstruct the art dict — always all 12 keys (9 skeleton present-with-None + the 3
        post-build defaults), a real dict so `bool()`/`or {}` behave. Consumer-lossless."""
        return {
            "ids": self.ids, "wn": self.wn, "spectra": self.X,
            "xs": self.xs, "ys": self.ys, "area": self.area,
            "area_label": self.area_label, "built_from": self.built_from,
            "point_spectra": self.point_spectra, "gate_group": self.gate_group,
            "fl": self.fl, "fl_cid": self.fl_cid,
        }

    # --- typed accessors ---
    @property
    def n_obs(self) -> int:
        return 0 if self.ids is None else int(len(self.ids))

    @property
    def n_var(self) -> int:
        return 0 if self.wn is None else int(len(self.wn))

    def validate(self):
        """Non-enforcing integrity check (roadmap E17 hazard 3/4). Returns (ok, problems). NOT called
        by from_art — Phase 1 stays permissive/behaviour-preserving. Checks row-alignment of the
        per-cell arrays to ids, and that fl / fl_cid share the same key set."""
        problems = []
        n = self.n_obs
        for name, v in (("xs", self.xs), ("ys", self.ys), ("area", self.area)):
            if v is not None and len(v) != n:
                problems.append(f"{name} length {len(v)} != n_obs {n}")
        if self.X is not None and getattr(self.X, "shape", (0,))[0] != n:
            problems.append(f"X rows {getattr(self.X, 'shape', ('?',))[0]} != n_obs {n}")
        for name, v in self.fl.items():
            if v is not None and len(v) != n:
                problems.append(f"fl[{name!r}] length {len(v)} != n_obs {n}")
        if set(self.fl) != set(self.fl_cid):
            problems.append(f"fl keys {set(self.fl)} != fl_cid keys {set(self.fl_cid)}")
        return (not problems), problems
```

- [ ] **A4 — GREEN. A5 — Full suite. Commit** `feat(analysis): raman_dataset.py — typed art model + lossless as_art (E17 P1)`.
  Roadmap: tick E17 `[~]` (Phase-1 model landed; wiring Phases 2–4 pending, per the design's risk
  ladder). No notebook entry (additive model; no scientific result changes).

## Self-review
- Phase-1 additive/pure/zero-risk; the lossless as_art contract + the 12-key map are the spec. fl
  name-keyed + non-enforcing validate keep it behaviour-preserving. Wiring (Phase 2+) is deferred with
  adversarial review, since it is behaviour-touching and done without GUI verify.
