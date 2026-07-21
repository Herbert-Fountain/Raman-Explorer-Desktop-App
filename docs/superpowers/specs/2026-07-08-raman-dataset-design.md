# RamanDataset — the typed analysis data model (E17) — design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> Origin: roadmap `docs/planning/REFACTORING_PLAN.md` milestone **E17** (Phase 6) + §3.2(a). The analysis
> `art` dict is the second untyped god-object (after `_state`, now shimmed): a 12-key dict with
> **hand-maintained row-alignment** across `ids/spectra/xs/ys/area/point_spectra/gate_group/fl` — one
> missed alignment = silently mismatched cells in a statistic. It is also the ML/scaling attach point.
>
> **De-risking (this migration is done with NO GUI verification — Herb accepted the risk):** grounded
> in an exhaustive, adversarially-verified map of the `art` dict (workflow `e17-art-dict-map`,
> 2026-07-08; 5 agents; raw map in the session scratchpad). Critique verdict: *"complete and accurate
> enough to write a lossless `as_art()`."* Every behaviour-touching step is additionally guarded by an
> adversarial-review workflow before it lands.

## Verified facts about `art` (the design's ground truth)

- **Exactly 12 keys:** `ids, wn, spectra, xs, ys, area, area_label, built_from, point_spectra,
  gate_group, fl, fl_cid`.
- **9 "skeleton" keys** (present from creation at `:13585`, value may be `None`): `ids, wn, spectra,
  xs, ys, area, built_from, point_spectra, gate_group`. Some readers subscript these **unguarded**
  (`art["ids"]`), so they must stay **present-with-None**, never missing.
- **3 "post-build" keys** (absent in the skeleton; every reader uses `.get` with a default):
  `area_label` (default `"Cell Area"`), `fl` (default `{}`), `fl_cid` (default `{}`).
- **Lifecycle:** created **once**, **never reassigned**, mutated **in place**; published by
  **identity** (`_explore_ops["get_art"] = lambda: art`, and the Results `ctx` closure captures the
  same object). Four build paths populate it: skeleton, cells-only (Path A: `wn/spectra/
  point_spectra/gate_group → None`), area-scan (Path B: never sets `fl/fl_cid`), band-results
  (Path C: full, via `analysis_ingest.build_art_from_merged`).
- **Whole-`art` mapping surface used (the ONLY surface a runtime wrapper must reproduce):**
  `__getitem__`, `__setitem__`, `.get(key[,default])`, and dict truthiness (`if art:` / `… or {}`).
  **Never**: iterate / `.keys/.items/.values` / `.update` / `dict()` / `**` / `.copy` / `del` /
  `.pop` / `==` / `in`.
- **Types:** `ids/xs/ys/area` → ndarray; `wn/spectra` → ndarray | None; `area_label` → str;
  `built_from` → str | None (byte-identical — it feeds cache/staleness equality checks);
  `point_spectra/gate_group` → dict | None; `fl` → `{name: ndarray}`; `fl_cid` → `{name: cid}`.

## Approach

`RamanDataset` (new `src/raman_dataset.py`) — a typed dataclass modeling the 12 keys, AnnData-inspired
in its accessor shape: `X` = preprocessed spectra, `wn` = the var axis, `ids` = obs_names, `xs/ys/
area` = per-cell obs, `point_spectra` = a point-level layer, `fl` = name-keyed FL readouts, with
`area_label`/`built_from` as metadata. The strangler seam is `from_art(art)` / `as_art()`: a
**lossless** round-trip so the ~15 existing consumers migrate one at a time.

Chosen over: (a) adopting the `anndata` dependency — rejected per roadmap Open Decision #1 (stdlib
`@dataclass` at the core; `anndata` is a heavy dep in a Qt app and the art shape isn't clean AnnData);
(b) a big-bang rewrite of every consumer — rejected (the whole roadmap principle is strangler, not
big-bang, and doubly so with no GUI verify).

### `as_art()` losslessness contract

`as_art()` returns a **real dict** (so `bool()`/`or {}` work) that always emits **all 12 keys** — the
9 skeleton keys present-with-`None`-or-value, and the 3 post-build keys with their defaults
(`area_label="Cell Area"`, `fl={}`, `fl_cid={}`). This is **consumer-lossless**: every reader uses
`art["skeleton_key"]` (always present) or `art.get("post_build_key", default)` (default matches), and
the map confirmed no consumer does `art == …`, iterates keys, or `dict(art)` — so byte-identical dict
equality is not required, only read-equivalence. `built_from` is preserved **verbatim** (its equality
checks demand it).

## Phasing (risk-graded; each always-green)

**Phase 1 — the additive pure model (this milestone; ZERO runtime risk, no launch).** Build
`RamanDataset` + `from_art`/`as_art` + typed accessors (`n_obs`, `n_var`) + a non-enforcing
`validate()` (row-alignment / fl-fl_cid key-equality checker, available but NOT called by `from_art`
so it can't reject current data). Nothing in the app uses it yet. Exhaustively unit-tested: lossless
round-trip on the full art, the skeleton, and each build-path art (key-by-key, array-aware);
`from_art` tolerates `None`/missing; accessors; `validate` catches a seeded misalignment.

**Phase 2 — wire ONE consumer behind `as_art()` (behaviour-touching; adversarial review).** Pick a
low-fan-in read consumer (e.g. `_compute_results_snapshot`, which already takes `art`) and route it
through `RamanDataset.from_art(art)` + typed access, proving the model in the live path. Adversarial-
review the diff. Do NOT change how `art` is produced yet.

**Phase 3 — produce a RamanDataset at the choke-point.** Have `analysis_ingest.build_art_from_merged`
(the already-golden-pinned, single-writer choke-point) optionally return a `RamanDataset`, with the
Explore Path-C copy using `.as_art()`. Incremental; review each step.

**Phase 4 (LATER, needs its own verification) — the runtime-object shim.** IF warranted, make the
live `art` a `RamanDataset` that is also a MutableMapping (the proven `AppState` pattern: identity
preserved at `:13585`, the 4-op surface, `__bool__`) so `art[...]` routes to typed fields. Highest
risk; only after Phases 1–3 prove the model.

## Deferred behaviour-CHANGES (noted from the map's hazard register; NOT in the behaviour-preserving
phases above — each needs its own spec + verification)

- **cid-keyed FL internally** (fixes a real latent bug: two channels with the same display name
  overwrite each other in `fl`/`fl_cid`, silently dropping a channel). Phase 1 keeps `fl` name-keyed,
  exactly as today.
- **content-hash `built_from`** (fixes staleness holes where a count-based token misses a real change).
- **row-alignment assertion enforced** at construction (today nothing checks it; enforcing could
  reject a latently-misaligned art → behaviour change).
- **live `wavenumbers`/`gate_group` properties** on the Results ctx (fixes a snapshot-by-value
  staleness fork).
- **atomic snapshot swap** on rebuild (removes the non-atomic multi-field update window under
  `processEvents`).

## Testing

Phase 1 is pure → fully headless. The round-trip test is the core golden: for the full Path-C art,
`_art_equal(rd.as_art(), art)` key-by-key (np.array_equal for arrays, `==` for scalars/dicts, deep
for point_spectra/gate_group); for the skeleton art, the 9 keys round-trip and the 3 post-build keys
carry their defaults; `from_art(None)`/`from_art({})` yield a safe empty dataset; `validate()` returns
ok for aligned data and flags a seeded length/key mismatch. Reuse the P2 `build_art` fixture so the
model is pinned against a real ingest output.

## Relationship to the roadmap

Delivers the E17 core (Phase 6) and is the ML attach point (Phase 8's `to_feature_matrix` hangs off
`RamanDataset`). It is the `art`-side analog of the `_state` → `AppState` shim already landed, and it
consumes the `analysis_ingest` choke-point that P2 golden-pinned this session.
