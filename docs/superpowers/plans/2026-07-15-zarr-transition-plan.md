# Zarr Session-Format Transition — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this task-by-task. Steps use
> checkbox (`- [ ]`) syntax. **Execute on a fresh branch off current `main`** (the old
> `docs/planning-consolidated` branch and its `C:/Code/raman-planning-docs` worktree no longer
> exist; the plan and its companion specs are on `main`).
>
> **Revised 2026-07-15 after a dual-perspective adversarial review** (migration-engineer +
> scientific-data-integrity lenses). The review found **three P0s** and several P1s, all folded
> in below; see §R.

**Goal:** Replace the `.zip`-of-`.npz` session bundle with a single-file **zarr v3 store
(`.rmz`)** as the app's live save/load format — **losslessly** (bit-identical *analysis*, not just
equal files), keeping `.zip` *import* working, so sessions become out-of-core-readable and
chunk-incremental-writable. Foundation for the plate/ML per-well stores.

**Architecture:** A new backend (`write_session_zarr` / `read_session_zarr`) consumes the **exact
same `data` dict** and returns the **exact same `bundle` dict** as today's `write_session_zip` /
`read_session`, so the swap is a **dispatch at those two choke-points** and the 11 `_restore_*`
methods are unchanged. **Critically (review P0/P1):**
- The analysis matrix **`X` is NOT persisted** — it is *recomputed on every load* from
  `band_results` + `labels` + `subtract_background` + excluded ids + FL + the preprocessor config
  + `um_per_px` (via `explore_window.autobuild → analysis_ingest.build_art_from_merged`). The
  session stores the **raw inputs**, never the derived art. So `write_dataset_zarr` (which stores
  the *preprocessed* `X`) has **no place** in the session composition — the existing
  `write_rasters_zarr`/`write_config_zarr` are reused, `write_dataset_zarr` is not.
- BF/FL are stored as **original encoded file bytes + their `sha256`**, never decoded arrays (the
  in-memory BF is a lossy grayscale collapse; storing the array silently loses the colour mosaic
  *and* breaks the manifest integrity hash).

**Tech stack:** `zarr==3.2.1` + `numcodecs==0.16.5` (already pinned), single-file
`zarr.storage.ZipStore`, Python 3.14. No new heavyweight dependency.

**Governing design:** `docs/ZARR_MIGRATION.md`. Current code: `session_zarr.py` (Phase 1 + C1),
`session_io.py` (`.zip` choke-points + side-effecting restores), `session_incremental.py` (atomic
`.zip` write), `pointlist_results.py` (float64 raw `MergedResult`), `targeting_session.py`.

---

## Decisions (locked 2026-07-15)

1. **Store type = single-file `.rmz` ZipStore, written only on explicit Save.** Directory-store
   autosave hybrid deferred.
2. **Faithful 1:1 port first; refine schema later.** Carry `schema_version` + a `migrate_zarr`
   hook so plate/ML shape changes land as zarr **v2** without another rewrite. *Safe for the
   canonical-spectrum question (Decision 3) **only because the raw point layer is retained** — see
   invariant 4.*
3. **Canonical per-cell spectrum** (`preprocess(mean)` vs `mean(preprocess)`) **out of scope** —
   `X` is recomputed from the retained raw points, so the format freezes nothing.

**Non-negotiable invariants (enforced by tests):**
1. **Atomic write** `tmp → verify → os.replace` — built into `write_session_zarr` from the start
   (a ZipStore `mode="w"` truncates in place; writing live without this can destroy the prior
   `.rmz`).
2. **Correctness = art-and-stat identity, not bundle-equality.** Because `X` is recomputed, two
   equal bundles can still yield different science; equivalence must be proven at the rebuilt-art
   and downstream-statistic level (§Z2).
3. **BF/FL = original bytes + `sha256`**; masks/labels = arrays.
4. **Raw `band_results` stays float64** with per-point `sub` + `kind` (so **blank** sub-points for
   background subtraction survive); never narrowed to the `float32` analysis store dtype.
5. **Deterministic bytes** — engineered (fixed ZipInfo `date_time`, pinned zstd), with a
   write-twice byte-identity test. (zarr's ZipStore stamps wall-clock mtime by default —
   *verified non-deterministic* in the review.)
6. **Audit-trail & cache side-effects preserved** — exclusions log, embedding cache, and
   `_current_session_path` restore to their **canonical** injected paths, not a temp dir.
7. `RamanDataset.validate_or_raise` passes; exclusions/gating drop cells via the choke-point; no
   new heavyweight dependency.

---

## File structure

- **Modify** `src/raman/session/session_zarr.py` — add `write_session_zarr(data, path)` +
  `read_session_zarr(path, *, read_bf_arrays, read_fl_arrays, exclusions_log_path,
  results_embcache_path) -> bundle`, atomic-write + determinism helpers, `migrate_zarr`, and the
  missing manifest/display/mosaic_cells/raw-band_results/CSV/results coverage.
- **Modify** `src/raman/session/session_io.py` — dispatch `write_session_zip`/`read_session` on
  extension (`.rmz` vs `.zip`); the `.rmz` reader reproduces the three side-effect writes and the
  `_current_session_path` advance/rollback.
- **Modify** `targeting_session.py` — delegators pass the format; **no `_restore_*` changes**.
- **Modify** `pyproject.toml`/`requirements.txt` — reconcile the zarr opt-in-vs-pinned
  discrepancy; promote to hard dep at the flip (Z6).
- **Test** `test_session_zarr.py` (extend) + new `test_session_format_equivalence.py`.

---

## Phase Z0 — Safety harness (H1–H6) — build the rails FIRST

**The loop is supervised-only until these are green** (`ralph-execution-protocol.md` §9). Nothing in
Z1+ touches a real session until Phase Z0 passes. Full build detail:
**`plans/2026-07-15-safety-rails-plan.md`**. The gating tasks:

- **Z0.1 [H1] Immutable protected-gate guard** — a fast-suite guard test that FAILS if any protected
  file (`verify_zarr_equivalence.py`, the equivalence assertions, the "Non-negotiable invariants",
  §5 data-safety, this protocol) changes content-hash without a Herb-signed token. The loop can pass
  a gate only by changing **product** code, never gate code.
- **Z0.2 [H2] Mutation-proof + positive-control the equivalence gate** — a committed mutation battery
  (perturb `subtract_background` / `um_per_px` / one `excluded` id / one gate label / drop one
  `point_spectra` blank) asserting the gate goes **RED** for each, plus positive controls (nonzero
  variance, non-empty ids) so `empty == empty` can't pass.
- **Z0.3 [H3] ★ published-number guard** — the per-cell aggregation, pooled-vector form, and L2-floor
  code paths cannot change without a Herb token (they move published numbers).
- **Z0.4 [H4] Mechanically-verified review materials** — the orchestrator passes review artifacts as
  real content-blocks + records `sha256` / captured exit codes; a verdict gates on that **out-of-band**
  evidence, not the persona's self-report.
- **Z0.5 [H5] Filesystem-enforced data safety** — OS read-only (ACL) on the real-session dir for the
  run + an orchestrator `sha256`-manifest pre/post-iteration check that **aborts the loop on any
  mutation** of the protected tree.
- **Z0.6 [H6] Model-tier fail-closed** — every spawned agent reports its actual model id; the
  orchestrator halts if any review/verify/persona agent isn't Opus 4.8.

**Exit criterion:** H1–H6 implemented, their own guard tests green in the fast suite, and the loop's
pre/post-iteration enforcement (H5 manifest, H6 model-check) wired and demonstrated to abort on a
seeded violation. Only then may the loop run Z1+ against a real session. (H7 liveness + H8–H15 land
in the safety-rails plan alongside; H7's no-auto-relax rule is in force throughout.)

---

## Phase Z1 — Full-session zarr backend (lossless coverage + atomic + deterministic)

### Task Z1.1 — Manifest + display + tsne_animation coverage
- [ ] Failing test: a full `manifest` (all scalar/provenance fields incl. the `bright_field`/
  `fluorescence` descriptors **with `sha256`**, landmarks, acquisition params, the full `display`
  block, **and `tsne_animation`** — a real bundle key the first draft missed) round-trips
  JSON-equivalent. → implement `write_manifest_zarr`/`read_manifest_zarr` (nested manifest as one
  JSON-encoded attr). → PASS → commit.

### Task Z1.2 — mosaic_cells (per-cell obs table)
- [ ] Failing test: the parsed `cells` list (`id, x_px, y_px, area_px, outline, fl, fl_raw,
  excluded, excl_reason, provenance`) round-trips with exact field fidelity (distinct-values probe:
  excluded cell keeps `excl_reason`; manual cell keeps `provenance="manual"`). → implement a
  `cells/` group (scalar columns as id-keyed arrays; ragged columns as an aligned JSON attr). →
  PASS → commit.

### Task Z1.3 — Raw band_results (float64, blanks) + raw CSVs as BYTES
- [ ] Failing test: a `MergedResult` (`spectra, wavenumbers, cell_ids, groups, point_spectra
  {(kind,cid):{sub:spec}}` **incl. blank sub-points**) round-trips **bit-for-bit at float64**
  (dtype-asserted); and `point_list.csv`/`scan.csv`/`exclusions_log.csv` round-trip **byte-identical
  including non-ASCII latin-1 bytes** (fixture contains 0x80–0xFF). → implement a `band_results/`
  group (CSR-flatten reusing `write_merged_npz` member names) storing float64, and a `raw_csv/`
  group storing **raw bytes** (uint8), never decoded str. → PASS (mutation-probe a blank kind + a
  latin-1 byte) → commit.

### Task Z1.4 — `write_session_zarr` / `read_session_zarr`: contract parity + atomic + deterministic
- [ ] **Step 1 — failing test:** `write_session_zarr(data, path)` writes one `.rmz`;
  `read_session_zarr(path, **helpers)` returns a `bundle` whose keys are the **union of what
  `read_session` returns** (incl. `tsne_animation`, `stitch_ntiles`; assert by iterating the union,
  not a hand-list). BF/FL come back as the **decode-dicts** the injected `_read_bf_arrays`/
  `_read_fl_arrays` produce.
- [ ] **Step 2 — FAIL.**
- [ ] **Step 3 — implement** `write_session_zarr` = manifest(Z1.1) + cells(Z1.2) + band_results/
  CSV(Z1.3) + `write_rasters_zarr` **for masks/labels only** + `write_config_zarr`, PLUS:
  - **BF/FL as original encoded bytes + `sha256`** (STORED blobs mirroring the `.zip`); **do NOT
    compose `write_dataset_zarr`** (no `X` in `data`).
  - **results.npz + results_embeddings.npz as STORED blobs** (must-carry, bit-identical — *not*
    "recomputable": PCA has ~1e-15 BLAS drift, UMAP is stochastic, cluster/CSV byte-stability is a
    project prerequisite).
  - **Atomic write:** serialize to `path + ".tmp"`, reopen-and-**verify** (every expected group/
    array key + a checksum + re-read manifest), then `os.replace`. Fixed ZipInfo `date_time` +
    pinned zstd for **deterministic bytes**.
  - **`schema_version` discipline:** `bundle["schema_version"]` = the **manifest** value (3, drives
    the newer-than-app warning); the zarr **store** `SCHEMA_VERSION` (1) drives only `migrate_zarr`.
  `read_session_zarr` inverse: masks/spectra as arrays; **BF/FL bytes materialized to the managed
  scratch dir and fed through the injected decoders**; small path-handoff CSVs + `band_results.npz`
  re-materialized to temp so `*_path` bundle keys stay valid; **side-effect writes reproduced to
  canonical paths** (exclusions log → `exclusions_log_path`; embedding cache → `results_embcache_path`;
  stitch tiles → sibling `<session>_tiles/` dir + `build_plan`/`apply_positions`); own
  `_current_session_path` advance + rollback-on-failure.
- [ ] **Step 4 — PASS** (interrupted-before-replace test leaves the prior `.rmz` byte-intact).
- [ ] **Step 5 — commit** `feat(zarr): atomic, deterministic write/read_session_zarr (bundle parity)`.

---

## Phase Z2 — Cross-format equivalence (art + stat level, not just bundle)

### Task Z2.1 — Three-level equivalence on an edge-matrix synthetic session
- [ ] **Failing test**, on a synthetic session whose fixture exercises the **dtype/edge matrix**
  (uint8 **and** uint16 images, int32 masks, **float64** raw payload, categorical gate with
  non-trivial labels, ragged `point_spectra` **with blanks**, None/empty optionals, latin-1 CSV
  bytes):
  1. **Bundle level** — `assert_bundles_equivalent(bundle_zip, bundle_zarr)` over the **union of
     keys**, comparing path-handoff artifacts by **content**, and **excluding writer-internal
     fields** (`manifest.entry_hashes`, `built_from`).
  2. **Art level (the real criterion)** — build the art **synchronously** from both restored states
     (`build_art_from_merged`) and assert `X`, `ids`, `point_spectra`, `gate_group`, `fl`, `area`
     are **bit-identical** and `validate_or_raise` passes on both.
  3. **Stat level** — one Group-Stats permutation result matches bit-for-bit.
  Plus a **determinism** test: `write_session_zarr` twice on identical data → identical bytes.
- [ ] Implement `assert_bundles_equivalent` + the art/stat harness. → PASS → commit.

### Task Z2.2 — Real-session equivalence harness (manual gate, re-run after Z4 and Z5)
- [ ] `scripts/verify_zarr_equivalence.py`: on Herb's real 1.65 GB `.zip`, run the **art+stat**
  equivalence + peak-RSS/timing; record in `RESEARCH_NOTEBOOK.md`. **Required gate before Z3, and
  re-run at the END of Z4 and Z5** (both rewrite the read/write paths and neither is CI-coverable).
  → commit the harness.

---

## Phase Z3 — Wire into the live path behind a flag (`.zip` stays default)

- [ ] **Task Z3.1** — dispatch `read_session`/`write_session_zip` on extension (`.rmz`→zarr). Because
  Z1.4 already made the writer atomic, wiring is safe. `.zip` behaviour byte-identical. A `.rmz`
  opened without the `[zarr]` extra installed shows a clear **"install `.[zarr]`"** message (not a
  raw ImportError) until the Z6 dep flip. Test: `.rmz` round-trips through the live path; `.zip`
  unaffected. → commit.
- [ ] **Task Z3.2** — headless GUI smoke: `_save_session` to `.rmz` → `_load_session_path` →
  `_apply_session` restores; spot-check pixel_size_um, a gate, a mosaic cell. → commit.

---

## Phase Z4 — Out-of-core reads; retire scratch **where it's actually possible**

**Reconciliation (review P1):** out-of-core and "no `_restore_*` changes" **conflict for the two
biggest payloads**, so be explicit:
- **BF/FL cannot go out-of-core** — they're original-bytes + a path-decoder contract; they stay
  materialized to managed scratch.
- **`band_results` stays whole-loaded** via a re-materialized `.npz` in Z1–Z4 (keeps `_restore_display`
  unchanged). **True out-of-core for `band_results` is a separate, explicitly-scoped task** that
  changes `_restore_display` to consume a lazy handle — tracked with its own review, **not** claimed
  here.
- [ ] **Task Z4.1** — for masks/config (the safely-lazy payloads) read in-place; stop extracting
  them to scratch. Test: a `.rmz` load creates no scratch dir for masks/config.
- [ ] **Task Z4.2** — derive `current_session_key()` for `.rmz` from the store-path hash (so the
  UMAP cache still survives reopen); keep managed scratch only for BF/FL bytes + the residual CSVs.
  Test: no orphaned scratch dirs; embedding cache re-found on reopen. → commit each.

---

## Phase Z5 — Chunk-incremental save (optimization only; atomicity already shipped in Z1.4)

Atomicity moved to Z1.4, so Z5 is **only** the copy-forward optimization — and it's modest: a
ZipStore is rewritten whole every save, so the win is **avoided re-compression of unchanged
chunks**, not avoided I/O.
- [ ] **Task Z5.1** — derive per-chunk **source hashes** from the rows feeding each chunk of
  `band_results`; on save, copy compressed chunks forward when the source hash is unchanged instead
  of re-encoding. Measure the win by **counting produced-vs-copied members/bytes** (not zip mtimes,
  which are meaningless in a rewritten archive). **Defer entirely if the re-compression cost is
  acceptable** on the real session (decide from the Z2.2 timing). → commit if pursued.

---

## Phase Z6 — Flip default; promote deps; re-bless golden

- [ ] **Z6.1** — default save format → `.rmz`; `.zip` **import** stays working permanently. Test:
  no-extension save yields `.rmz`; legacy `.zip` still opens.
- [ ] **Z6.2** — promote `zarr`+`numcodecs` from the `[zarr]` extra into core `dependencies`;
  reconcile the pyproject-vs-`requirements.txt` discrepancy; update `docs/PACKAGING.md`. Test: a
  plain `pip install -e .` imports the live load path.
- [ ] **Z6.3** — `.rmz` golden fixture (or keep `DEFAULT_SESSION` on `.zip` via the retained
  importer); re-bless GUI goldens on Windows if any fingerprint shifts (the `save_session`
  fingerprint pins the `data` dict, which is unchanged — verify it holds). → commit each.

**Done when:** a fresh `pip install -e .` app saves/loads `.rmz` by default, opens legacy `.zip`,
restores audit log + caches to canonical paths, writes atomically + deterministically, and the
Z2.2 real-session harness shows **art-and-stat** parity on the 1.65 GB session (recorded post-Z4
and post-Z5).

---

## R. Dual-perspective review (2026-07-15) — findings & disposition

Two adversarial reviewers (migration-engineer; scientific-data-integrity) read the plan, design,
and code. ✅ = folded into this revision.

**P0**
1. **[integrity] Bundle-equal cannot prove identical science** — `X` is recomputed from the
   bundle, so a subtly-dropped/mistyped field (`subtract_background`, `um_per_px`, an `excluded`
   flag, a gate label) passes a bundle compare yet changes the permutation-test wavenumbers. ✅ →
   Z2 art-and-stat equivalence + invariant 2.
2. **[both] Decoded images are lossy + break the integrity hash** — the `.zip` stores original
   bytes + `sha256`; the in-memory BF is a grayscale collapse. Storing the array loses the colour
   mosaic on first round-trip. ✅ → invariant 3, Z1.4 (original bytes + decoder).
3. **[migration] Live wiring (Z3) before atomic write (Z5)** — ZipStore `mode="w"` truncates in
   place; a crash between Z3 and Z5 destroys the prior `.rmz`. ✅ → atomicity moved into Z1.4
   (invariant 1); Z5 is now optimization-only.

**P1** — all ✅: `write_dataset_zarr` removed from the session composition (no `X` in `data`;
Architecture note); raw payload float64 + blanks invariant (4); deterministic `.rmz` bytes
(invariant 5, verified non-deterministic today); latin-1 CSVs as raw bytes (Z1.3); `tsne_animation`
coverage + union-based equivalence (Z1.1/Z1.4/Z2.1); side-effecting restores to canonical paths +
`_current_session_path` (invariant 6, Z1.4); `results.npz`/embeddings are must-carry not
recomputable (Z1.4); band_results out-of-core vs npz-path conflict resolved (Z4); real-session
re-gated after Z4/Z5 + edge-matrix fixture (Z2).

**P2** — ✅: two `schema_version` namespaces kept separate, bundle carries manifest's 3 (Z1.4);
compare band_results by reconstructed content, consider storing the npz bytes as a blob (Z1.3/Z2);
exclude writer-internal manifest fields (`entry_hashes`, `built_from`) from equivalence (Z2.1);
right-size Z5.2 (optimization, measure produce-vs-copied); interim "install `.[zarr]`" message (Z3.1).

## Self-review
- **Coverage:** every `.zip` artifact from the recon inventory + the two reviewer-found omissions
  (`tsne_animation`, the audit-log/cache/stitch side-effects) maps to a task.
- **The load-bearing correctness idea:** the session persists **raw inputs**, `X` is rebuilt — so
  the equivalence proof must be at the **rebuilt-art + statistic** level, and the raw float64 point
  layer must be retained (which is also what keeps the canonical-spectrum decision un-frozen).

---

## Gap-fix addenda (2026-07-15, from the completeness audit)

Concrete tasks/invariants folding in `planning-gaps-and-decisions.md`. Placement + gap# noted.

- **[gap 8] Invariant 8 — composite key at v1 (Z1.4 sub-task):** the v1 store stamps attrs
  `experiment_id=uuid4()`, a `well_id` default (e.g. `"A1"`), and a synthetic `batch_id`;
  round-trip test asserts they persist and are stable across re-save (bridge B.5.3). Without this
  the plate layer has no key to attach to.
- **[gap 12] Invariant 9 — rollback/recovery:** on the first `.zip → .rmz` upgrade **keep the
  original as `.bak`** (never overwrite in place); a store whose schema is **newer than the app
  hard-refuses to load** (not a warning); document a downgrade / export-to-`.zip` path one version
  back. Record alongside the atomic-write invariants.
- **[gap 9] Task Z1.5 — legacy bundle up-migrate:** the retained `.zip` importer runs
  `migrate_bundle(bundle, from_manifest_version)` filling batch/experiment/metadata defaults so an
  imported v3 `.zip` matches the current manifest shape *before* it is written as a store.
  Round-trip test on a real v3 `.zip`. (`migrate_zarr` evolves the *store*; this covers the legacy
  *bundle*.)
- **[gap 11] Task Z2.3 — read-path failure tests:** corrupt/truncated `.rmz` → clear error, not
  silent mis-decode; BF/FL `sha256` mismatch on load → explicit refuse/warn; missing optional group
  → documented degradation.
- **[gap 25] Z2.1 fixture additions:** a small **real-format encoded colour image** (so the
  original-bytes + `sha256` + decoder path is CI-covered, not only the manual gate) and a minimal
  **multi-tile stitch** case.
- **[Decision 3] Z2.2 concretized — loop-runnable gate:** `scripts/verify_zarr_equivalence.py` reads
  `RAMAN_ZARR_VERIFY_SESSION`, writes `.rmz` to a **temp dir only**, asserts art-and-stat parity +
  logs RSS/timing to `RESEARCH_NOTEBOOK.md`, exit 0 = PASS; real sessions **read-only** (asserts the
  original `sha256` is unchanged). Loop-runnable per `ralph-execution-protocol.md` §4.
- **[gap 15] Z4 — honest goal + perf bound:** restate the v1 goal as "chunked / atomic /
  deterministic single-file store" (band_results stays whole-loaded via a re-materialized `.npz`;
  true out-of-core for it is a separate reviewed task) and add a **load-peak-RSS / timing acceptance
  bound** measured by Z2.2 — so "out-of-core" is measured, not asserted.
- **[gap 13] Z6.2 — cp314 wheel audit:** before promoting `zarr`+`numcodecs` to core deps, confirm
  **cp314 Windows wheels** exist for the pinned versions (`numcodecs` has C extensions; source
  install is the only setup path). If missing: pin a version with wheels, keep zarr opt-in with the
  install message, or gate the default-flip on wheel availability.
- **[gap 10] `migrate_zarr` v1→v2 equivalence (stub → plate Phase-1 sub-plan):** write a v1 store,
  run `migrate_zarr(from=1)`, assert the rebuilt art (`X`/`ids`/`point_spectra`/`gate_group`) is
  bit-identical and `validate_or_raise` passes — the invariant the "plate is additive" strategy
  rests on, equivalence-gated like the format swap.
