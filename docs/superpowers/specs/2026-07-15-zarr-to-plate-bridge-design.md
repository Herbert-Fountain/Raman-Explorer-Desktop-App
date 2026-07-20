# Zarr → Plate Bridge: v1→v2 schema evolution + Phase-0 overlap map

**Status:** Design (planning; not built). Companion to
`plans/2026-07-15-zarr-transition-plan.md`, `specs/2026-07-14-experiment-plate-architecture-design.md`,
`specs/2026-07-15-ml-tab-design.md`, `plans/2026-07-15-experiment-plate-ml-program-plan.md`.
**Date:** 2026-07-15.

**Purpose:** so the zarr format we build **first** (single-session) doesn't need reworking when
the plate/ML work lands, and so we don't build the same thing twice across the two efforts. Two
parts: **(B)** the v1→v2 schema evolution; **(C)** which plate/ML Phase-0 challenges the zarr
transition subsumes, de-risks, or leaves.

---

## B. v1 → v2 schema evolution (build v1 plate-ready)

**Design principle:** the v1 single-session `.rmz` store **is** the future **per-well store**.
The plate is an **additive** layer — new obs columns + a new experiment-level index — reached by
`schema_version` + `migrate_zarr`, **never a format rewrite.** Zarr makes this natural: groups and
arrays can be added without touching existing ones.

### B.1 The store hierarchy

```
Project index  (.rmzp, NEW at v3)   lightweight: references N experiment indices
└─ Experiment index (.rmzx, NEW at v2)   lightweight: references N well stores + plate metadata,
   │                                     timeline, well-groups, color schemes, batch map
   └─ Well store (.rmz)   ← THIS IS THE v1 SINGLE-SESSION STORE, unchanged in shape
      ├─ manifest (attrs)         acquisition params, integrity sha256, display block, tsne_animation
      ├─ images/  bf, fl/<ch>     ORIGINAL encoded bytes + sha256 (not decoded)
      ├─ cells/   labels, nucleus masks
      ├─ obs/     ids, xs, ys, area, excluded, provenance, fl, fl_raw   (per-cell table)
      ├─ band_results/  raw MergedResult, float64, CSR point layer incl. blank sub-points
      ├─ raw_csv/ point_list, scan, exclusions_log   (raw bytes, latin-1 safe)
      ├─ results/ results.npz, embeddings   (must-carry blobs)
      └─ config/  gates, polys, blanks, layer_display, nucleus_status, scale_bar, stitch
```

**Key point:** a v1 `.rmz` written by the zarr transition is a *complete well store*. The plate
adds levels **above** it and columns **inside** `obs/` — it does not restructure it.

### B.2 What v2 adds to the *well store* (all additive → `migrate_zarr` v1→v2 fills defaults)

| Addition | Where | Default for a migrated v1 store |
|---|---|---|
| **`batch_id`** (first-class, ≠ well/plate) | `obs/batch_id` or store attr | one synthetic batch per experiment |
| **Per-point measured positions** (`obsm`) | `band_results/point_xy` (parallel to point spectra) | absent → `provenance_complete=False` (recompute-from-outline fallback) |
| **Per-point region / `r_ella` / medial-axis** | `band_results/point_region`, `point_rella`, `point_st` | absent → recomputed on demand |
| **Per-cell metadata columns** (cell type, passage, treatment, media, fixation, …) | `obs/<field>` (typed; categorical = codes+categories) | empty / null (broadcast from the experiment index when present) |
| **Predicted-stain columns** (virtual staining) | `obs/pred_<stain>` + a `pred/` provenance group | absent |

Because every addition is a new array/attr, an old v1 store opens under v2 unchanged and
`migrate_zarr(root, from=1)` supplies the defaults — **no rewrite, no data migration of existing
sessions.**

### B.3 What v2 adds *above* the well store (new artifacts, don't touch the well schema)

- **Experiment index** (`.rmzx`): a small store holding the plate metadata (the typed
  field cascade: plate defaults → well-group → well), the **timeline** event log, the **well-group**
  definitions, the **color-scheme registry**, the **batch map**, per-well **status/acquired-at**,
  and **references** (relative paths + `experiment_id`/`well_id` + content hash) to the N well
  stores. Materializing a well = opening its referenced `.rmz`.
- **Project index** (`.rmzp`, v3): references N experiment indices; holds project-level color
  schemes; enables cross-experiment pooling.

### B.4 How the lazy memory model (plate A0) rides on this

- The Experiment holds **lightweight handles** = (metadata + the well-store reference + a small
  cached `obs` table read from the store's `obs/` group **without** materializing `images/` or
  `band_results/`). Zarr's chunked lazy reads make "read just the obs table" cheap.
- **Activate a well** = open its `.rmz`, build the `AppState` (rebuild `X` from `band_results` as
  today); **evict on swap** = close the store.
- **Pooled cross-well analysis** = stream `obs/` + `band_results/` chunks from the N referenced
  well stores by the composite `(experiment, well, cell)` key — never 24 live `AppState`s. This is
  the direct payoff of the zarr out-of-core reads (transition Phase Z4).

### B.5 Concrete guidance for the zarr transition (so v1 is plate-ready)

1. **Reserve the namespaces now:** use `obs/` for per-cell columns and a `band_results/`-adjacent
   convention for per-point arrays, so v2 columns slot in beside them. (v1 only writes the columns
   that exist today; the *layout* leaves room.)
2. **Carry both `schema_version`s from day one** (store-format version for `migrate_zarr`; manifest
   version for the bundle) — already an invariant in the transition plan.
3. **Key the store by `(experiment_id, well_id)` in its attrs even at v1** (v1 = a single
   experiment with one well: stamp a real UUID + `well_id="A1"`-style default), so the composite
   key exists before the plate needs it and old stores are addressable.
4. **Don't fold the Experiment/Project index into the well store** — keep them separate artifacts,
   so a single well remains independently openable (and the v1 store stays exactly a well store).

---

## C. Zarr ↔ plate/ML Phase-0 overlap (don't build it twice)

The plate/ML program plan's Phase-0 challenges (A0–A13) were written before we decided to do the
zarr transition first. Several are **the same work.** Mapping them:

| Phase-0 challenge (program plan §A) | Relationship to the zarr transition | Net effect |
|---|---|---|
| **A0 — lazy per-well memory model** | The zarr **out-of-core reads (Z4)** + per-well store design (B.4) are its *foundation* | **De-risked.** Plate adds only the handle/evict layer on the zarr base |
| **A3 — session-format v4 migrate-on-read gate** | **Superseded.** We migrate to `.rmz` with `schema_version` + `migrate_zarr`, not `.zip` v4 | **Don't build the .zip v4 gate** — the zarr migration replaces it |
| **A4 — per-key scratch / session-key de-globalization** | The zarr reader **retires the scratch machinery** (Z4) and keys caches by store path | **Mostly done by zarr Z4.** Residual: per-store keying for the BF/FL bytes + embedding cache (already in the transition's Z4.2) |
| **A6/A8 — persist per-point provenance (measured xy/region/ELLA)** | The zarr schema provides the **storage slot** (`band_results/point_xy`, `point_region`, …, B.2) | **Storage done; capture remains.** Threading *measured positions* from the acquisition/export round-trip is still a plate/ML task, not format work |
| **A7 — P0 integrity net (spectra/gating/ingest god-functions)** | Zarr preserves the choke-points and doesn't edit those functions | **Orthogonal.** Still respect it before ML |
| **A9 — spectral-QC gate** | Independent of the persistence format | **Unchanged plate/ML task** |
| **A1/A2 — main() headroom & the function-length gate** (now **793**, zero headroom as of 2026-07-19) | UI wiring; independent of zarr | **Unchanged** (needed for the Experiment tab; extract `mode_wiring.py` first) |
| **A5 — per-well UI/widget state on swap** | Independent of zarr (it's Qt state) — but the well store gives it a clean home (`config/` + manifest) | **Unchanged**, slightly eased |
| **A10 — `ml`/`ml-export` deps** | Independent | **Unchanged** |
| **A12 — port the ML baseline (grouped CV, Pipeline)** | Independent | **Unchanged** |
| **A13 — Qt-free logic + mutation-checked guards** | Independent | **Unchanged** |

### C.1 Corrected critical path

```
ZARR TRANSITION (Z1–Z6)  ── delivers: out-of-core reads, migrate-on-read, scratch retirement,
   │                                   per-point storage slots, a plate-ready well store
   ▼
PLATE PHASE 0 (now SMALLER — A3 & A4 done, A0 foundation done, A6/A8 storage done):
   remaining = A0 handle/evict layer · A6/A8 measured-position CAPTURE · A9 QC gate ·
               A1/A2 main() headroom · A5 widget-state swap · A7 integrity net
   ▼
PLATE PHASES 1–3  →  ML PHASES 4–5   (per the program plan, unchanged)
```

### C.2 "Do not build twice" — explicit callouts for whoever executes

1. **Skip the `.zip` v4 migrate-on-read gate (program-plan Task 0.2 / A3).** The zarr transition's
   `migrate_zarr` + the retained `.zip` *importer* cover both old-session upgrade and future schema
   evolution. Building a `.zip` v4 branch would be dead on arrival.
2. **Skip a separate scratch de-globalization pass (program-plan Task 0.3 / A4)** beyond what the
   zarr transition's Z4.2 already does — zarr-native reads remove the extraction that motivated it.
3. **When the transition writes the per-point layer, reserve the `point_xy`/`point_region` arrays
   (B.2)** even if empty at v1, so the plate's measured-position capture writes into an existing
   slot rather than a schema change.
4. **The plate's per-well store = the v1 `.rmz`.** The plate work builds the Experiment/Project
   *index* + the additive `obs` columns — it does **not** touch the well-store format.

### C.3 One decision this surfaces (for later, not now)

Whether the Experiment/Project indices are their own tiny zarr stores (`.rmzx`/`.rmzp`) or plain
JSON sidecars. Recommendation: **tiny zarr stores** for consistency with the well store and to
reuse the atomic-write/verify machinery — but it's a v2 decision, deferred until the plate work
starts. Flagged so it isn't rediscovered mid-build.

---

## Net

Building the zarr transition **first**, with v1 shaped as a plate-ready well store (B), means the
plate work is **additive** (an index + obs columns) rather than a format migration — and it lets us
**delete three items** from the plate's Phase 0 (the `.zip` v4 gate, the standalone scratch
de-globalization, and the per-point *storage* design) because the zarr transition already delivers
them. Net: less total work, no double-build, and no "we froze the wrong shape" risk.
