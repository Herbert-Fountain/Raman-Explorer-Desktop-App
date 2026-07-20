# Canonical staleness signature — design (the caching correctness foundation)

**Status:** Design (pre-plan). Prerequisite for persistent derived-result caching (Herb's decision) and
register **gap-19**. **Date:** 2026-07-20. On `feat/phase1-container`.

## Problem (from the M3 recon, verified)

Persistent caching of expensive derived results (built art, embeddings) — Herb's "persist + reload, never
recompute" decision — is only SAFE if a cached result is reused **exactly when its inputs are unchanged** and
recomputed otherwise. Today the app's "what produced this art" fingerprint is **incomplete and non-canonical**:

- **Band-results (Raman) art** `built_from` (`explore_window.py:1519`, recomputed `:1865-1868`) =
  `f"{band_results_token}|bg={bg_on}|rv={round_view}"`. `band_results_token` is a **generation counter /
  path+entry_hash** (`targeting_acquisition.py:1982`, `targeting_session.py:540,556`) — NOT a content hash of
  the actual inputs. Crucially it **omits the excluded-cell set** (applied inside `_compute:1673`) and the
  **preprocessing config** (`self._cfg:1665`). So excluding a cell or changing preprocessing does **not** move
  `built_from`. Re-entry works today only because *other* event paths force a rebuild — but a cache keyed on
  `built_from` would serve a **stale art still containing the excluded cell / old preprocessing.**
- **Cells-only (BF+FL) art** `built_from` (`explore_window.py:1362`) = `cells_content_token(cells)` (id + FL
  per non-excluded cell; exclusion applied *before* the token, so it IS exclusion-correct here). Different
  *shape* from the band scheme — the "two incompatible `built_from` schemes" of gap-19.

Existing correct-hash templates to reuse: the `band_results.npz` content hash (`session_io.py:552-577`, hashes
spectra+wn+ids+groups+point_spectra+provenance) and `embedding_cache.data_fingerprint` (full-matrix hash,
already invalidates on exclude/preprocess).

## Decision (REVISED after design-review 2026-07-20 — both reviewers `ready_with_changes`)

The review VERIFIED the incompleteness claim **and found my first-draft input set was itself incomplete** —
it missed inputs that change the built art, each of which would make a cache reload show a **stale scientific
figure**. The complete, correct signature:

**ONE canonical signature helper** (pure, Qt-free, beside `analysis_ingest`), computed **once at the ingest
event**, over a **structured (not `|`-joined) record** with an explicit **mode tag**, composed from
**pre-stored cheap tokens** (hash the expensive content/labels ONCE at ingest; the comparer recombines cheap
terms — never re-hashes the spectra matrix per compare):

```
signature = sha256(canonical_struct(
    mode                      = "band" | "cells"          # explicit domain separator (avoid cross-scheme collision)
    band_content_hash         = session_io:552-577 recipe  # CONTENT hash (NOT the live generation counter — the
                                                           #   counter isn't stable across reload → unusable as a
                                                           #   persistent cache key). "cells" mode: absent.
    excluded_ids              = sorted(tuple)               # applied on BOTH paths, consistently
    preprocess_config_hash    = arPLS + L2 + despike + **crop_enabled/crop_range** + denoise/normalize
                                                           #   (crop changes BOTH wn and the matrix). "cells": absent.
    background_on             = bool
    round_view / fl_in_scope  = which rounds / FL channels are present
    per_cell_FL_digest        = id → FL VALUES  (the cells_content_token digest) — on BOTH paths (see F3)
    per_cell_geometry_digest  = id → (area_px, xs, ys)     # covers outline/mask edits that reshape a cell
    labels_fingerprint        = hash of the segmentation mask (once at ingest) — drives kept-set/centroids/area
    um_per_px                 = round(scale, 6)             # scales area + flips area_label; mutable via re-calibration
    # forward: sessions / fl_round / experiment_id / well_id  — None today, but the C1 spine will pass them;
    #   extend the signature IN LOCKSTEP when it does, or batch_id/fl-scope changes go uncached-stale.
))
```

**Why each was added (review findings, all verified against code):**
- **`um_per_px` (BLOCKER)** — `area = area_px·um_per_px²` + sets `area_label` (`analysis_ingest.py:173-178`);
  mutated by landmark re-fit / recalibration (`targeting_registration.py:211`, `targeting_acquisition.py:1506`)
  with no token move.
- **`labels_fingerprint` + `per_cell_geometry` (BLOCKER)** — centroids/area_px/kept-set come from the mask
  (`analysis_ingest.py:102-106,164-172`); an outline edit that RESHAPES a still-present cell is silent (the
  committed-well guard only catches DROPPED cells).
- **`per_cell_FL_digest` on the BAND path (BLOCKER/MAJOR)** — `art["fl"]` is joined from `mosaic_cells`
  readouts (`explore_window.py:1706-1713`), NOT from `band_results`; "Compute Per-Cell Readouts"
  (`targeting_segmentation.py:515`) changes FL values with no token move. The cells-only token already hashes
  FL values, so the band signature must too (my "identical for shared inputs" claim was false).
- **mode tag + structured serialization (MAJOR)** — avoid cross-scheme hash collision and `|`-delimiter
  ambiguity; do NOT "degrade to empty `|`-joined terms."
- **content-hash not generation counter (MAJOR)** — the live `band_results_token` is a per-session counter
  (`targeting_acquisition.py:1982`); a persistent cache key must be content-derived.
- **FL keyed by stable `cid`, not display name (MINOR)** — `_fl_cid_to_name_expl` reads live widget text; a
  rename must be a cheap re-key, not a full spectra rebuild.

## Full-purity: the build recipe object (ADOPTED — Herb, 2026-07-20)

The complete input list above is correct but, if left as a **hand-maintained checklist** inside a fingerprint
helper, it is drift-prone: a future input that affects the built art but isn't added to the checklist → a
silent stale cache. **Adopt the full-purity form instead:** make the built art a pure function of a single
explicit **`BuildRecipe`** object, and derive the fingerprint from *that object* — so completeness is
guaranteed **by construction**, not by discipline.

- **`BuildRecipe` (a frozen dataclass, Qt-free, beside `analysis_ingest`)** holds *every* input the build
  consumes — the fields ARE the complete list above: `mode`, `band_results` (or the cells source),
  `excluded_ids`, `preprocess_config`, `background_on`, `round_view`/`fl_in_scope`, per-cell FL values, per-cell
  geometry (area_px/xs/ys), `labels` (or its fingerprint), `um_per_px`, and the forward `sessions`/`fl_round`/
  `experiment_id`/`well_id`. It is **assembled at the single ingest call-site** in `explore_window._compute`
  (the one place that today reaches into `_state`/`mosaic_cells`/widgets for these).
- **`build_art_from_merged` reads ONLY from the recipe.** Refactor its signature to take the `BuildRecipe`
  (not the current loose arg list), and route the explore `_compute` glue (the FL join, `um_per_px`, `labels`)
  into the recipe *before* the build rather than around it. The build must not read any global/`_state`/widget
  value not carried by the recipe.
- **The fingerprint = a canonical hash of the `BuildRecipe`** (`recipe.signature()` — structured, mode-tagged,
  cheap-token composition per below). Because the build consumes nothing outside the recipe, anything that can
  change the art is necessarily in the recipe, hence in the hash. **A new input cannot be forgotten** — to make
  the build use it, you must add it to `BuildRecipe`, which automatically adds it to the fingerprint.
- **Drift-guard test (belt-and-suspenders):** a test that fails if `build_art_from_merged` reads any name
  outside its `BuildRecipe` parameter — e.g. an AST/symtable check that the function body references no
  module-global or extra argument for its inputs, mirroring `test_no_dangling_globals`. So even the refactor
  can't silently regress to reaching outside the recipe.

This is the moderate refactor Herb chose over the lighter enumerate-and-hash version: more surgery on the
shared build path, but the "did I remember all N inputs?" failure mode is **structurally eliminated**. The
input list, the symmetry invariant, and the cost invariant below all still apply — they now describe the
recipe's fields and how `recipe.signature()` is computed.

## Symmetry + cost (the two implementation invariants)
- **Setter and comparer MUST read the same source.** Today the setter reads `excluded_ids` from a worker
  snapshot (`_mcells` @ `explore_window.py:1521,1673`) while a live comparer would read `st['mosaic_cells']` —
  an asymmetry that would loop/storm. The ONE helper must be called with the SAME inputs on both sides
  (mirror `cells_content_token`'s "setter and comparer both call this" contract).
- **Compose from pre-stored cheap tokens.** Hash `band_content` + `labels` ONCE at the ingest event and store
  them on the art/state; the per-compare signature recombines those + the cheap scalars (excluded tuple,
  config hash, um_per_px, FL/geometry digests) — never re-hash the spectra/point matrix on each Explore entry.

## Scope
- **In:** the pure signature helper (structured, mode-tagged, pre-stored-token composition) + routing both
  `built_from` schemes through it symmetrically + tests: signature MOVES on each of {band-content, exclude,
  preprocess incl. crop, bg, round-view, FL-values, geometry, labels, um_per_px} change; STABLE across
  irrelevant changes (e.g. a pure FL rename); no cross-scheme collision; setter==comparer. No caching yet.
- **Out (next steps, gated on this):** persist the built art keyed by this signature (`session_zarr`); the
  reload hook in `well_swap._materialize_destination`; the per-`well_id` embedding-cache key.

## Verified-sound (don't re-litigate)
Reusing the existing hash templates (`session_io:552-577`, `embedding_cache.data_fingerprint`) is right;
`built_from` already round-trips through `RamanDataset` + `session_zarr` (persistence plumbing exists);
gating the build/cache on an INPUT hash (not the output) is the correct posture; computing once at ingest is
the right performance choice; and completing `built_from` does not by itself create a rebuild loop **provided
the setter/comparer symmetry invariant above holds**.
