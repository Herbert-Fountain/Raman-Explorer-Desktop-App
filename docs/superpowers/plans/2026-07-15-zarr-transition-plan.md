# Zarr Session-Format Transition — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this task-by-task. Steps use
> checkbox (`- [ ]`) syntax. **Read on branch `docs/plate-ml-specs`.**

**Goal:** Replace the `.zip`-of-`.npz` session bundle with a single-file **zarr v3 store
(`.rmz`)** as the app's live save/load format — losslessly, keeping `.zip` *import* working, so
sessions become out-of-core-readable and chunk-incremental-writable. This is the foundation the
plate/ML per-well stores will later sit on.

**Architecture:** A new backend (`write_session_zarr` / `read_session_zarr`) consumes the **exact
same `data` dict** and returns the **exact same `bundle` dict** as today's `write_session_zip` /
`read_session` (`session_io.py`). The format swap is therefore a **dispatch at those two
choke-points** — `_save_session`/`_apply_session` and the 11 `_restore_*` methods are unchanged.
The existing (already-tested) `write_dataset_zarr`/`write_rasters_zarr`/`write_config_zarr` become
internal building blocks, extended to cover the full session.

**Tech stack:** `zarr==3.2.1` + `numcodecs==0.16.5` (already pinned), single-file
`zarr.storage.ZipStore`, Python 3.14. No new heavyweight dependency (a hard invariant of
`docs/ZARR_MIGRATION.md`).

**Governing design:** `docs/ZARR_MIGRATION.md` (target layout §33–63, migration strategy §96–110,
invariants §112–120). Current code: `src/raman/session/session_zarr.py` (Phase 1 + C1 done),
`session_io.py` (the `.zip` choke-points), `targeting_session.py` (the delegators + `_restore_*`).

---

## Decisions & assumptions (confirm before executing)

The design doc leaves three questions open. This plan assumes the low-risk default for each;
flag if you want a different call.

1. **Store type = single-file `.rmz` ZipStore, written only on explicit Save** (mirrors today's
   behaviour). The directory-`LocalStore` autosave hybrid (`ZARR_MIGRATION.md:91–94`) is
   **deferred** — it reintroduces the many-small-files / Windows file-locking exposure the
   single-file store avoids, and should be decided "after measuring real autosave cost."
2. **Faithful 1:1 port first, refine the schema later.** This plan serializes the *current*
   session content into zarr (warts and all) to reach a flipped default quickly. The 7
   data-model prerequisites in `ZARR_MIGRATION.md:122–148` (AppState persistence boundary,
   validated `Cell` record, point-level `obsm`, …) are **not** blockers here; the store carries a
   `schema_version` + a **migrate-on-read** hook so the later plate/ML shape changes land as a
   zarr **v2** without another format rewrite. (Several of those prerequisites are also plate/ML
   work you're doing next anyway.)
3. **The canonical per-cell spectrum question** (`preprocess(mean(points))` vs
   `mean(preprocess(points))`, `ZARR_MIGRATION.md:151`) is **out of scope** — it changes what `X`
   *means*, not how it's stored; the format stores whatever the current pipeline produces. Track
   it as a separate scientific decision.

**Non-negotiable invariants preserved throughout** (`ZARR_MIGRATION.md:112–120`): atomic
`tmp → verify → os.replace`; `RamanDataset.validate_or_raise` at the ingest choke-point;
exclusions/gating drop cells everywhere via that choke-point; deterministic bytes; float64
preserved for stats bit-identity; no new heavyweight dependency.

---

## File structure

- **Modify** `src/raman/session/session_zarr.py` — extend to a full-session backend:
  add `write_session_zarr(data, path)` + `read_session_zarr(path, **helpers) -> bundle`, plus
  the missing manifest/display/mosaic_cells/raw-band_results/CSV coverage; add `SCHEMA_VERSION`
  read + `migrate_zarr(root, from_version)`.
- **Modify** `src/raman/session/session_io.py` — dispatch `write_session_zip`/`read_session` on
  format (extension/flag); re-home the scratch model for zarr (in-memory arrays; temp-materialize
  only the small path-handoff CSVs).
- **Modify** `src/raman/targeting/targeting_session.py` — the two delegators pass the chosen
  format; no `_restore_*` changes (bundle contract stable).
- **Modify** `pyproject.toml` / `requirements.txt` — promote `zarr`+`numcodecs` to hard deps at
  the flip (Phase Z6); reconcile the current opt-in-vs-pinned discrepancy.
- **Test** co-located `src/raman/session/test_session_zarr.py` (extend) + a new
  `test_session_format_equivalence.py`.
- **Fixture** a small synthetic `.zip` session for CI equivalence (the real 1.65 GB bundle is
  untracked; used only for local/manual verification).

---

## Phase Z1 — Full-session zarr backend (close the coverage gaps)

**Goal:** `write_session_zarr(data)` / `read_session_zarr(path)` round-trip the **entire** `data`
→ `bundle` contract, not just dataset/rasters/config. All headless, in the fast suite (CI has
zarr via `requirements.txt`).

### Task Z1.1 — Manifest + display block coverage

**Files:** Modify `session_zarr.py`; Test `test_session_zarr.py`.

- [ ] **Step 1 — failing test:** a `manifest` dict (schema_version, app, created, landmarks,
  pixel_size_um, blanks, points_per_cell, laser_power_mw, acq_objective, acq_integration_s,
  acq_accumulations, focal_tile_um, output_csv, avg_cell_diam_px, roi_source, scan/bright_field/
  fluorescence descriptors incl. sha256, and the full `display` block) round-trips JSON-equivalent
  through a new `write_manifest_zarr`/`read_manifest_zarr` (stored as `root.attrs["manifest"]` or a
  `manifest/` group of attrs).

```python
def test_manifest_round_trips_json_equivalent(tmp_path):
    man = _full_manifest()  # every field listed above
    p = tmp_path / "s.rmz"
    write_manifest_zarr(man, p)
    got = read_manifest_zarr(p)
    assert got == json.loads(json.dumps(man))
```

- [ ] **Step 2 — run, expect FAIL** (`ImportError`). `pytest src/raman/session/test_session_zarr.py::test_manifest_round_trips_json_equivalent -v`
- [ ] **Step 3 — implement** `write_manifest_zarr`/`read_manifest_zarr` following the `config`
  pattern (`session_zarr.py:270-301`), storing the nested manifest as a JSON-encoded attr (nested
  dicts aren't attr-native — encode the whole manifest as one JSON attr to preserve structure,
  decode on read).
- [ ] **Step 4 — run, expect PASS.**
- [ ] **Step 5 — commit** `feat(zarr): manifest + display coverage`.

### Task Z1.2 — mosaic_cells (per-cell obs table)

**Files:** Modify `session_zarr.py`; Test `test_session_zarr.py`.

- [ ] **Step 1 — failing test:** the parsed `cells` list (`id, x_px, y_px, area_px, outline, fl,
  fl_raw, excluded, excl_reason, provenance` — `session_io.py:622-668` schema) round-trips through
  `write_cells_zarr`/`read_cells_zarr` with **exact** field fidelity (outline polygons preserved;
  `fl`/`fl_raw` cid-keyed dicts preserved; `excluded` bool; strings intact).
- [ ] **Step 2 — run, expect FAIL.**
- [ ] **Step 3 — implement** a `cells/` group: scalar columns as parallel arrays keyed by `id`
  (id/x_px/y_px/area_px/excluded), and the ragged/structured columns (outline, fl, fl_raw,
  excl_reason, provenance) as a JSON attr list aligned to the id array. (This is the faithful port;
  the "validated `Cell` record" refactor is deferred per Decision 2.)
- [ ] **Step 4 — run, expect PASS** incl. a distinct-values probe (excluded cell keeps its
  `excl_reason`; a manual cell keeps `provenance="manual"`).
- [ ] **Step 5 — commit** `feat(zarr): mosaic_cells coverage`.

### Task Z1.3 — Raw band_results (the acquired payload) + raw CSVs

**Files:** Modify `session_zarr.py`; reference `pointlist_results.MergedResult`; Test.

- [ ] **Step 1 — failing test:** a `MergedResult` (`spectra, wavenumbers, cell_ids, groups,
  point_spectra {(kind,cid):{sub:spec}}` incl. **blank** sub-points — `pointlist_results.py:55-60`)
  round-trips bit-for-bit through `write_bandresults_zarr`/`read_bandresults_zarr`; and
  `point_list.csv`/`scan.csv`/`exclusions_log.csv` text round-trips through a `raw_csv/` group.
- [ ] **Step 2 — run, expect FAIL.**
- [ ] **Step 3 — implement** a `band_results/` group (CSR-flatten the point layer exactly as
  `write_merged_npz` does — reuse its member names `spectra, cell_ids, wavenumbers,
  group_cell_ids, group_labels, point_cell_ids, point_sub, point_kinds, point_spectra` so parity is
  obvious) and a `raw_csv/` group of text arrays. Note: this is the **raw** payload, distinct from
  the *preprocessed* `analysis/point_spectra` that `write_dataset_zarr` already stores.
- [ ] **Step 4 — run, expect PASS** (blank sub-points preserved — mutation-probe a blank kind).
- [ ] **Step 5 — commit** `feat(zarr): raw band_results + CSV coverage`.

### Task Z1.4 — The full `write_session_zarr` / `read_session_zarr` (contract parity)

**Files:** Modify `session_zarr.py`; Test.

- [ ] **Step 1 — failing test:** `write_session_zarr(data, path)` (same `data` dict shape that
  `_save_session` builds — `targeting_session.py:261-301`) writes one `.rmz`; `read_session_zarr(
  path, *, read_bf_arrays, read_fl_arrays, exclusions_log_path, results_embcache_path)` returns a
  `bundle` dict with **exactly the keys** `read_session` returns (`session_io.py` bundle key list:
  `path, warnings, skipped, names, manifest, schema_version, bf, fl, labels, nucleus_mask,
  nucleus_manual_mask, point_list_path, scan_path, band_results_npz_path, stitch, cells, gates,
  region_polys, include_polys, blank_px, blank_ids, blank_seq, layer_display, nucleus_cell_status,
  scale_bar, fl_rot, fl_channel_names, fl_orig_name, fl_readout_flatfield`).
- [ ] **Step 2 — run, expect FAIL.**
- [ ] **Step 3 — implement** `write_session_zarr` as the composition of Z1.1–Z1.3 +
  dataset/rasters/config, and `read_session_zarr` as the inverse: images/masks/spectra returned as
  **in-memory arrays** (no scratch), while the small **path-handoff** artifacts (point_list.csv,
  scan.csv, exclusions_log.csv, band_results as an npz, stitch tiles) are **materialized to a temp
  dir** so the `*_path` bundle keys stay valid and `_apply_session` is unchanged. Add
  `SCHEMA_VERSION` **read + validation** and a `migrate_zarr(root, from_version)` no-op-for-v1 hook
  (fixes the recon finding that version is written but never checked).
- [ ] **Step 4 — run, expect PASS.**
- [ ] **Step 5 — commit** `feat(zarr): full write/read_session_zarr with bundle-contract parity`.

---

## Phase Z2 — Cross-format equivalence (the crux)

**Goal:** prove `.zip` and `.rmz` produce **identical** bundles (and therefore identical analysis).

### Task Z2.1 — Bundle-equivalence test on a synthetic session

**Files:** Create `test_session_format_equivalence.py`; create a small synthetic `.zip` fixture builder.

- [ ] **Step 1 — failing test:** build a small synthetic session `data` dict; `write_session_zip`
  → `read_session` = bundle_zip; `write_session_zarr` → `read_session_zarr` = bundle_zarr; assert
  the two bundles are **equal** for every key (arrays bit-identical + dtype; manifest/config
  JSON-equivalent; path-handoff artifacts compared by *content*, not temp path). A helper
  `assert_bundles_equivalent(a, b)` encapsulates the per-key comparison.
- [ ] **Step 2 — run, expect FAIL** (until Z1 complete) → **PASS** once it is.
- [ ] **Step 3 — commit** `test(zarr): zip↔rmz bundle equivalence on synthetic session`.

### Task Z2.2 — Real-session equivalence harness (manual/local, not CI)

**Files:** Create `scripts/verify_zarr_equivalence.py`.

- [ ] **Step 1:** a script that, given a real `.zip` (e.g. the 1.65 GB
  `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`), loads it, saves it as `.rmz`, reloads
  both, and asserts `assert_bundles_equivalent`; prints peak RSS + timing. **Run it on Herb's real
  session** and record the result in `RESEARCH_NOTEBOOK.md` (this is `ZARR_MIGRATION.md` strategy
  step 2 — the gate before wiring). Not a CI test (data untracked).
- [ ] **Step 2 — commit** `test(zarr): real-session equivalence harness`.

---

## Phase Z3 — Wire into the live path behind a flag (keep `.zip` default)

**Goal:** the app can save/load `.rmz`, `.zip` stays the default, both fully supported.

### Task Z3.1 — Dispatch at the two choke-points

**Files:** Modify `session_io.py` (`write_session_zip`, `read_session`), `targeting_session.py`
(delegators); Test `test_session_io.py`.

- [ ] **Step 1 — failing test:** `read_session` on a `.rmz` path routes to `read_session_zarr` and
  returns a valid bundle; `write_session_zip` with a format arg (or `.rmz` output path) routes to
  `write_session_zarr`; `.zip` behaviour is byte-identical to before.
- [ ] **Step 2 — run, expect FAIL.**
- [ ] **Step 3 — implement** a thin format dispatch keyed on the path extension (`.rmz` → zarr,
  else zip). Keep the delegators' signatures; thread the format through `_save_session`'s save-path
  choice (the Save dialog offers `.rmz`/`.zip`; default `.zip` this phase).
- [ ] **Step 4 — run, expect PASS** (existing `test_session_io.py` + `test_session_scratch.py`
  green — no `.zip` regression).
- [ ] **Step 5 — commit** `feat(session): dispatch save/load on .rmz vs .zip`.

### Task Z3.2 — GUI round-trip smoke (headless)

**Files:** Test `targeting/test_targeting_window.py` (extend).

- [ ] **Step 1 — failing test:** headless, `_save_session` to a `.rmz` then `_load_session_path`
  reloads it and `_apply_session` restores without error; a couple of restored fields match
  (pixel_size_um, a gate, a mosaic cell). Uses `RAMAN_SYNC_COMPUTE` (already on in conftest).
- [ ] **Step 2 → 4 — run FAIL → implement (already wired in Z3.1) → PASS.**
- [ ] **Step 5 — commit** `test(session): headless .rmz save/load round-trip`.

---

## Phase Z4 — Out-of-core reads; retire the scratch-extract machinery

**Goal:** loading a `.rmz` reads arrays lazily/in-place instead of extracting to a scratch dir —
the payoff that makes 24-well plate handles feasible later.

- [ ] **Task Z4.1** — make `read_session_zarr` return **lazy** array handles for the big payloads
  (bf/fl/masks/band_results) via `zarr.open` without materializing, and adapt the `_restore_*`
  consumers to accept an array-like (they already receive arrays). Test: a load does not create a
  scratch dir for images/masks/spectra.
- [ ] **Task Z4.2** — for the `.rmz` path, **bypass** `_begin_session_scratch`/
  `commit_session_scratch`/`current_session_key`'s image-extraction role; keep a minimal temp only
  for the residual path-handoff CSVs (or migrate `_restore_scan`/`_restore_point_list` to consume
  content, eliminating temp entirely). Test: `test_session_scratch.py` equivalents for the zarr
  path assert no orphaned dirs. Commit each task.

*(Note: `current_session_key()` also feeds the embedding-cache filename — for `.rmz` derive the key
from the store path hash, same as today, so the UMAP cache still survives reopen.)*

---

## Phase Z5 — Atomic + chunk-incremental save

**Goal:** `.rmz` saves are crash-safe and only rewrite changed chunks.

- [ ] **Task Z5.1 — atomic write:** `write_session_zarr` writes to `path + ".tmp"`, **verifies**
  (reopen, check every expected group/array key + a checksum, re-read manifest), then
  `os.replace` — reproducing `session_incremental.py`'s tmp→verify→replace contract for zarr.
  Test: a write interrupted before replace leaves the prior `.rmz` intact.
- [ ] **Task Z5.2 — chunk-level copy-forward:** on save, copy unchanged chunks forward from the
  prior store (hash per array/chunk) instead of re-serializing whole arrays — the zarr analogue of
  the current per-member copy-forward, giving fast incremental saves of a big `band_results`.
  Test: touching one cell rewrites only its chunk(s), asserted by chunk mtime/hash. Commit each.

---

## Phase Z6 — Flip the default; promote deps; re-bless the golden

**Goal:** `.rmz` is the default save format; `.zip` remains importable (one-way upgrade).

- [ ] **Task Z6.1 — flip default** save format to `.rmz`; keep `.zip` **load/import** working
  permanently (migration strategy step 5). Test: saving with no explicit extension yields `.rmz`;
  opening an old `.zip` still works.
- [ ] **Task Z6.2 — promote zarr to a hard runtime dependency:** move `zarr`+`numcodecs` from the
  `[zarr]` extra into core `dependencies` in `pyproject.toml`, and reconcile the
  pyproject-vs-`requirements.txt` discrepancy (recon: they currently disagree). Update
  `docs/PACKAGING.md`. Test: a plain `pip install -e .` now imports the live load path.
- [ ] **Task Z6.3 — golden fixture + re-bless:** produce a `.rmz` twin of the golden session (or
  keep `DEFAULT_SESSION` on `.zip` via the retained importer) and re-bless the GUI goldens on the
  Windows box (`RAMAN_GUI_BLESS=1`) if any render/fingerprint shifts. The `save_session` fingerprint
  golden pins the `data` dict, which is unchanged — so it should hold; verify. Commit each.

**Transition complete when:** a fresh `pip install -e .` app saves/loads `.rmz` by default, opens
legacy `.zip`, reads sessions out-of-core (no scratch), saves incrementally + atomically, and the
real-session equivalence harness (Z2.2) shows zip↔rmz parity on Herb's 1.65 GB session.

---

## Self-review

- **Coverage vs the `.zip` inventory:** every artifact from the recon inventory maps to a task —
  manifest/display → Z1.1; mosaic_cells → Z1.2; raw band_results + CSVs → Z1.3; images/masks/config
  → existing functions composed in Z1.4; results caches → carried in Z1.4 (write-only/rebuildable,
  low-risk); stitch tiles → Z1.4 (raster bytes into a `stitch/` group). If a results-cache parity
  gap is found in Z2, add a task.
- **Contract stability:** the `data`-in / `bundle`-out shape is held fixed (Z1.4, Z2.1), so
  `_save_session`/`_apply_session`/`_restore_*` need no changes — the blast radius stays at the two
  choke-points.
- **Placeholder scan:** none — each code step names the concrete function and the group layout.
- **Decision consistency:** ZipStore-only-on-save (Decision 1) means Z5 does whole-store atomic
  replace + chunk copy-forward, not in-place directory writes — consistent throughout.
- **Deferred (flagged, not gaps):** the directory-store autosave hybrid; the 7 data-model
  prerequisites (handled later as zarr v2 via the `migrate_zarr` hook); the canonical-spectrum
  scientific decision.

## Execution handoff

Two options once the decisions are confirmed:
1. **Subagent-driven (recommended)** — a fresh subagent per task (Z1.1, Z1.2, …), review between
   tasks. Phases Z1–Z2 are the highest-value, lowest-risk start.
2. **Inline** — execute in-session with checkpoints after each phase.
