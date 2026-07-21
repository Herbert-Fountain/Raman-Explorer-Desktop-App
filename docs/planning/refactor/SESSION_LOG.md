# Refactor SESSION_LOG — cross-iteration memory

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

Append-only working log for the `targeting_window.open()` decomposition loop (newest at bottom of each
day). Read the TAIL of this + the bottom of `docs/CODEBASE_HEALTH.md` Progress log to orient each iteration.
Per increment: **Landed** (id + numbers), **Struggles/surprises**, **Risks/left open**.

Tooling: `python tools/refactor/depgraph.py` (rank next cluster by yield/cost; `<name>` for leaf-first
detail); `tools/refactor/convert_closure.py` (tokenize/ast closure→method: dry-run + eyeball, then apply).
Gates: dangling-globals guard, `test_codebase_metrics.py` (ratchet MAX_FN_LINES *value*, not just comment!),
full suite (~638), full golden (`RAMAN_GUI_GOLDEN=1`). Acquisition/science writers get a before/after
worktree-diff (byte-identical fingerprint) + a permanent `gui_capture.py` scenario+golden.

## 2026-07-09 → 07-10 — B2.2 through B2.13 (this session)

**Landed (open() 7,279 → 5,563 = 23.6% below audit; subscripts 528-era → 437; suite 638; golden 15):**
- B2.2–B2.4: the entire `_state`-only + thin-delegator closure tiers → methods (seam `self._state = _state`).
- B2.5: promoted the GUI status writer `_log` → `self._log` + `status_box`→`self._status_box`, 188 call
  sites rewritten via tokenize (a blind replace would corrupt `_ensure_exclusion_log(` etc.).
- B2.6: the 2 closures `_log` unblocked (`_live_band_blanks`, `_ensure_band_fill`).
- B2.7: `_compute_band_plan` cluster (8 closures) — built `convert_closure.py`/`depgraph.py`.
- B2.8: `_export_gated_targets` (gated WITec export). B2.9: `_on_run` "Run pipeline" cluster (open()<6000).
  B2.10: `_export_one_band`. B2.11: `_on_segment_mosaic` "Segment cells" cluster (3 closures + 12 promotions).
- B2.12: converted `_overlay_pointlist_from_path`, found it UNCALLED. B2.13: investigated → it's
  intentionally-dead (see below) → DELETED it (78 lines) + fixed the stale CI ceiling.
- Acquisition guards (before/after proven byte-identical + permanent golden): `compute_bands`,
  `export_gated`, `run_pipeline` scenarios in `gui_capture.py` + `*_fingerprint.json` goldens.

**Struggles / surprises (READ THESE — they cost time):**
- **CI ceiling bug (B2.13 found it):** from B2.5–B2.12 I ratcheted the `MAX_FN_LINES` *history comment* but
  left the *value* at 6946. Test stayed green (open() < 6946) so it hid, but the guard was loose by ~1,383
  lines. LESSON: after each increment, assert `m.MAX_FN_LINES == actual open() length`, not just edit prose.
- **Converter only rewired `NAME(` calls at first:** `_export_gated_targets` is registered by VALUE in an
  ops-dict (`targeting_shared['export_targets'] = _export_gated_targets`). Hardened `convert_closure.py` to
  rewire EVERY non-attribute/non-def ref, not just calls. Re-check bare-value registrations on each convert.
- **Windows console can't print `→`/`µ`/`·` (cp1252):** dry-run prints crash on UnicodeEncodeError. Route
  converter dry-runs to a UTF-8 file (`PYTHONIOENCODING=utf-8` + write to file, then Read), don't print.
- **JSON goldens for temp-path scenarios must be JSON-only:** export/run-pipeline scenarios set a per-run
  temp Output-CSV path → the panel tree/image embed a volatile path → non-deterministic. Pin only the
  fingerprint JSON (basename + coordinate SHA), drop the png/tree goldens for those.
- **Dead code with a stale NOTE:** `_overlay_pointlist_from_path`'s comment claimed "session-load uses it,"
  but `_restore_point_list` explicitly does `# path only; no stale overlay — gate workflow draws its own`
  and CLEARS the overlay. The design deliberately dropped it. LESSON: for a delete-vs-restore call, read the
  actual consumer code (here the restore path), not just git history / a comment — the comment lied.
- **Cellpose isn't bit-deterministic:** `_on_segment_mosaic` re-segments; a before/after diff of a fresh
  segmentation is meaningless. Rely on body-identity + dangling guard + the golden RENDER of the loaded
  (already-segmented) session. State this in the notebook; do NOT fake a before/after.
- **I twice stopped to "summarize at a milestone"** — Herb (correctly) hates this; the loop is the
  continuation. Just start the next STEP 0. (Also in memory `feedback_dont_over_ask`.)

**Risks / left open:**
- STEP-6 DUAL REVIEW not yet done for the B2.7–B2.13 acquisition/segmentation clusters — do it next.
- Phase B parent items still `[ ]`: open() is 5,563 with ~220 nested funcs — many clusters remain
  (`_refresh_band_list`, `_save_session`, `_load_band_result`, `_restore_display`, `_on_segment_nuclei`, …).
- P0 residual: `RamanDataset.validate()` FL re-keying by cell id (wide blast radius, deferred). P1: float32
  at ingest + centroid-alloc; thread the permutation/PCA. P2/P3 untouched.
- The spawned "resolve dead _overlay_pointlist_from_path" task was resolved inline (B2.13) but couldn't be
  dismissed (already marked started) — ignore that chip.

## 2026-07-10 — STEP-6 DUAL REVIEW of clusters B2.7–B2.13 (synthesis)

Two independent reviews (subagents; I own synthesis + fixes). **Both confirm the refactor is
body-identical** — the data-scientist independently extracted each pre-refactor closure (`b601f44^`) and
diffed vs the committed method: every delta is a mechanical `self.` rebind or an injected import (no changed
rounding/branch/dtype/default/accumulation). The senior-dev manually verified all 35 `self._X = X`
promotions are assigned once at the creation site with no stale/reassigned widget, every `self._X` read
resolves (a hand check beyond what `test_no_dangling_globals.py` can see — AttributeError ≠ NameError),
nested closures close over the right locals, zero leftover bare calls. **No refactor-correctness bug found.**

Real findings (all TEST-GUARD quality/completeness, to fix as their own increments — priority order):
1. **[data-sci] `_export_one_band` is a live acquisition writer with NO golden** — per-band WITec CSV
   (`<out>_band_NN_z±d.csv`), called from the batch loop (`_on_export_remaining`) + per-band Export button.
   Body-identity is confirmed by review, but there's no forward regression net. → add an `export_bands`
   scenario + golden. (THIS increment.)
2. **[data-sci] export/run-pipeline fingerprints are order-INSENSITIVE** — `_export_fingerprint` hashes
   `sorted(rows)`, so a future blank-interleave reorder (stage-visit order matters for background timing)
   keeps the same hash. Immaterial to a body-identical refactor, but a guard hole. → add an `order_sha256`.
3. **[data-sci] `band_compute_fingerprint.json` doesn't scale** — embeds per-cell dicts (`band_cells`,
   `cell_band` 5,277 entries) → ~600 KB / 16k lines; at 52k–527k cells it's tens of MB with unreadable
   rebless diffs. → hash the big per-cell dicts (keep scalars + `transform_sig` + samples readable).
4. **[senior-dev] cosmetic:** stale comment `targeting_window.py:2127` ("`_update_dot_sizes()` (defined
   below)") — it's now a method above open(), not a nested closure below. Fold into a nearby commit.

Disagreements: none — the reviews are complementary (correctness vs guard-completeness) and consistent.

## 2026-07-10 — Review-follow-up increments
- **[#1 + #4 DONE]** Added the `export_bands` GUI scenario/golden guarding `_export_one_band` (per-band WITec
  export) with dual sorted+order hashes; fixed the stale `_update_dot_sizes` comment. Suite 638, golden 16.
- **[#2 + #3 DONE, this increment]** Hardened the fingerprints: `_export_fingerprint` now emits BOTH
  `sorted_sha256` and `order_sha256` (was sorted-only — a reorder was invisible); `_band_plan_fingerprint`
  now HASHES the per-cell dicts (`band_cells`/`cell_band`/`cell_ids`/`cell_group`/`band_blanks`) instead of
  embedding them (keeps scalars + per-band COUNTS + a 5-entry sample readable) — `band_compute_fingerprint.json`
  was ~600 KB/16k lines (all ~5k cell ids inlined) and won't scale to 52k–527k cells. Re-blessed the
  compute_bands / export_gated / run_pipeline goldens; the underlying app output is unchanged (format-only),
  equivalence already proven earlier. All 4 dual-review findings now resolved.

## 2026-07-10 — Cluster-selection note: `_refresh_band_list` has a CYCLE (defer / special-case)
`depgraph.py` top target `_refresh_band_list` (141L) is NOT a DAG: `_refresh_band_list_soon` →
`_refresh_band_list` → `_export_band_from_button` → `_refresh_band_list_soon` form a cycle, so
`convert_closure.py`'s leaf-first assumption fails (whichever you convert first, its body still calls a
sibling that's a bare closure → the method can't see it). **Cycle-handling recipe (for a future iteration):**
convert all cycle members in one batch, passing each sibling's name in `rewrites` (`{'_refresh_band_list':
'self._refresh_band_list', ...}`) so intra-body sibling calls become `self.<sibling>`; then MANUALLY verify
every `self._x` method exists after (the dangling guard can't — AttributeError ≠ NameError, per the
senior-dev review). Also its `_export_band_from_button` calls `_export_one_band` (acquisition), already
guarded by the `export_bands` golden. Took `_open_gate_dialog` (clean single closure) instead this iteration.

## 2026-07-10 — B2.14: _open_gate_dialog → method
Landed: open() 5563→5472 (91 lines); subscripts 437; single closure; FL gate-config dialog (writes
fl.gates from user input, no science computed). Ceiling ratcheted VALUE+comment (5472). suite 638, golden 16.
Struggle: none — clean single closure. Deps were Qt classes + modules (import in-method) + already-promoted
`central`. Applied the B2.13 lesson: printed `ceiling` in the metrics check to confirm VALUE==actual.

## 2026-07-10 — B2.15: the _refresh_band_list cluster (5 closures, incl. a CYCLE)
**Landed:** open() 5472→5330 (142 lines); subscripts 437; suite 638; golden 16. Converted
`_update_band_sel_edge`, `_refresh_band_overlay`, `_refresh_band_list_soon`, `_export_band_from_button`,
`_refresh_band_list`; promoted `_band_sel_edge_item`, `_band_overlay_item`, `chk_show_bands`, `band_list`;
Qt classes import in-method.

**Struggles / surprises:**
- **CYCLE recipe CONFIRMED WORKING** (`soon → list → export_btn → soon`). Convert the non-cycle leaves
  first, then break the cycle by converting ONE member with an explicit forward rewrite of its sibling call
  (`rewrites={'_refresh_band_list': 'self._refresh_band_list'}`) — safe because Python resolves the
  attribute at CALL time and nothing executes mid-conversion. After that the remaining members convert in
  ordinary dependency order (each earlier conversion's global rewire already `self.`-prefixed their bodies).
  No sibling-rewrites needed for the rest. Total: 1 forward rewrite broke the whole cycle.
- **The `self._x` existence audit is essential and NOT covered by any test.** A missing method after a
  conversion is an AttributeError, not a NameError, so `test_no_dangling_globals.py` is blind. Ran it by
  hand: 43 methods / 39 assigned attrs / 80 refs → 0 missing. **Gotcha:** a naive regex over the whole file
  false-positives on nested classes (`_ScaleBarROI._bar_len` has its own `self`) — exclude nested ClassDef
  spans.
- Reminder (cost me a corrupted doc earlier): never put backtick content inside `python -c "..."` in bash —
  bash executes the backticks as command substitution. Use the Edit tool or a single-quoted heredoc.

**Risks / left open:**
- **NEXT INCREMENT (high value):** make the `self._x` existence audit a permanent test
  (`src/test_self_attrs_exist.py`) — it closes the exact gap the senior-dev review identified and guards
  every future closure→method conversion. Must exclude nested ClassDef spans.
- Remaining big clusters: `_save_session` (324L/29 promotions — should delegate to `session_io`),
  `_load_band_result` (373L), `_on_segment_nuclei` (266L), `_toggle_cell_exclusion` (271L),
  `_restore_display` (650L/25 closures).

## 2026-07-10 — BUGFIX: the session temp-file leak (a red gate, fixed at the cause)

**Landed:** `session_io` session-scratch lifetime. `read_session()`'s five `NamedTemporaryFile(delete=False)`
extracts (BF image, FL stack, `point_list.csv`, `scan.csv`, band-results `.npz`) now go into a per-load dir
under `%TEMP%/raman_explorer_sessions/pid<N>_<rand>/`, reclaimed by `commit_session_scratch()` (called from
`_apply_session`), `atexit`, and a dead-owner sweep. New `src/test_session_scratch.py` (16 tests).
Suite 638→654 passed / 10 skipped; golden 16 passed. `open()` 5330→5335 (+5, necessary bugfix);
subscripts 437 (unchanged).

**Struggles / surprises:**
- **The red gate was NOT a code defect in the increment under test.** Three golden runs errored 16×. First
  hypothesis (concurrent Qt/GL instances) was a real but secondary effect. Actual cause:
  `OSError: [Errno 28] No space left on device` — C: had 115 MB free of 952 GB, from **476 orphaned
  `tmp*.tif` totalling 337 GB**, oldest 3 July. Lesson: when a gate goes red in a way that has nothing to
  do with the diff, read the *whole* error, don't pattern-match to the change you just made.
- **The obvious fix is wrong, and the existing tests certify it.** Unlinking the extracts at the end of
  `read_session` passes ALL 18 pre-existing session tests — and silently breaks Save-after-Load, because
  `write_session_zip()` re-opens `bf_path` to re-embed the ORIGINAL bytes (the in-memory BF is a float32
  grayscale collapse via `img.mean(axis=-1)`, so it cannot round-trip a colour mosaic). I confirmed this by
  applying the naive fix and running the suite. **Mutation-test any guard you write for a bug like this**:
  a test that passes both before and after the "fix" is guarding nothing.
- **`delete=False` was not sloppiness — it was load-bearing.** The temps must outlive the load. The bug is
  a *lifetime* bug. Reading the consumer (`write_session_zip` line 38) is what revealed it; the extract site
  alone reads exactly like a missing `unlink`. Same lesson as the dead `_overlay_pointlist_from_path`
  investigation: **read the consumer, not the comment.**
- **Commit point matters.** `read_session` runs on a worker thread; `_apply_session` on the GUI thread. If
  the previous session's dir were dropped at the end of the read, a Save in that window would hit deleted
  files. Dropping it in the apply half also means a *failed* load never destroys the still-open session.
- **Sweeping needs ownership proof.** Deleting bare `tmp*` from the shared system temp could eat another
  app's files. A dedicated root + `pid<N>_` prefix makes "did we create this?" answerable. `_pid_alive()`
  errs toward True on every ambiguity (access denied, API failure, exit-code-259) — a wrong guess must only
  defer a cleanup, never delete a live instance's session.
- Census confirming the mechanism (post-hoc, in `%TEMP%`): 401 `.png` + 223 `.csv` + 196 `.npz` + `.tif`
  mosaics — i.e. **every one of the five extract sites** was leaking, not just the images.
- Empirical end-to-end check: scratch root observed **empty** after a full suite run (atexit path), and
  holding exactly **1** directory during a 6-boot golden run (bound holds under repeated real loads).

**Risks / left open:**
- The interactive **Save-on-a-loaded-session** path is exercised but not asserted end-to-end through the
  GUI; the round-trip is pinned at the `session_io` API level. A `gui_capture` scenario that loads then
  saves would close this. Logged, not done (would be its own increment).
- `stitch_montage.py:797` also uses `NamedTemporaryFile(delete=False)`, but for a `.dat` memmap with a
  `try:`/cleanup, and it is the legacy stitch path. Not part of this leak; not touched.
- The 23 GB of pre-existing orphans were deleted by hand. Nothing in the app deletes bare `tmp*` files and
  nothing should.
- **NEXT INCREMENT (unchanged, high value):** make the `self._x` existence audit a permanent test
  (`src/test_self_attrs_exist.py`); it closes the gap the senior-dev review identified and guards every
  future closure→method conversion. Must exclude nested `ClassDef` spans.

## 2026-07-10 — GUARD: `test_self_attrs_exist.py` (the review follow-up, now landed)

**Landed:** the `self._x` existence audit is a permanent test (12 tests). Cross-checks, for every class in
`src/`, the attributes read off `self` against the attributes the class defines. Suite 654→666 passed / 10
skipped; golden 16 passed. `open()` 5335 (unchanged); subscripts 437 (unchanged). No production code
changed — `src/targeting_window.py` is byte-identical to the previous commit.

**Struggles / surprises:**
- **The blindness is total, not partial.** With a real promotion (`self._band_list = band_list`) deleted,
  the ENTIRE 654-test suite passes — dangling-globals guard included. Only the new guard goes red. That is
  the whole justification for the test, and it is now measured rather than asserted. (Ran the full suite
  under mutation, not a subset, precisely because "the suite is blind to this" is the load-bearing claim.)
- **Scoping had to be derived from evidence, not guessed.** A probe over every class in `src/` found
  **0 private-missing** and exactly **5 public-missing**, all genuinely inherited from external bases:
  `_DropWidget(QWidget).setAcceptDrops`, and `_ScaleBarROI(pg.ROI)`'s `pen`/`state`/`pixelWidth`/
  `pixelHeight`. So the rule is: a class WITH bases is checked for `_`-prefixed attrs only; a class with NO
  bases must define everything it reads. Strict where it can be, quiet where it must be — and every
  Phase-B promotion is `_`-prefixed, so the decomposition is fully covered by the strict half.
- Nested `ClassDef`s excluded (own `self`), nested `FunctionDef`s NOT excluded (same `self`, and that is
  exactly where converted closures read promoted widgets). Both directions pinned by their own unit tests,
  so a future edit cannot silently loosen the scoping.
- Walking `ast.Attribute` nodes and splitting on `ctx` (Store/Del vs Load) gets tuple unpacking, `AnnAssign`,
  `for self.x in`, and `with ... as self.x` for free — no special-casing of assignment targets needed.
- `setattr(self, k, v)` classes are detected and skipped rather than silently mis-analysed; none exist today.
- Added `test_the_decomposition_targets_are_actually_covered` — if `TargetingWindow`/`ExploreWindow` ever
  stop being found, the audit would quietly cover nothing. Guard the guard.

**Risks / left open:**
- The guard proves an attribute is *assigned somewhere in the class*, not that the assignment *runs before*
  the read (e.g. a promotion inside a branch of `open()` that never executes). Ordering/flow is out of reach
  for a static check of this kind; the golden's real-app boot is what covers it.
- Attributes injected from OUTSIDE a class (`win._x = ...` in another module) would be false positives.
  None exist today; if one appears, the failure message points at the class and the fix is a real promotion.
- **NEXT INCREMENT:** back to Phase B. `python tools/refactor/depgraph.py` for the top yield/cost cluster —
  remaining big ones: `_restore_display` (650L/25 closures), `_load_band_result` (373L), `_save_session`
  (324L/29 promotions — should delegate to `session_io`), `_toggle_cell_exclusion` (271L),
  `_on_segment_nuclei` (266L).

## 2026-07-10 — AUDIT (no code): is a saved session self-contained? (Herb's question)

**Landed:** roadmap items only — three findings recorded in `docs/CODEBASE_HEALTH.md`, one promoted to P0.
No production code touched.

**Findings, from the REAL `Save_Session_21_Date_7_7_26.zip` (1.65 GB), not from memory:**
- **The data IS self-contained.** `bright_field.tif` (395 MB), `fluorescence.tif` (1.19 GB),
  `band_results.npz` (60 MB — the acquired Raman: per-cell means AND per-point sub-spectra), labels, both
  nucleus masks, point list, scan, FL gates, polygons, blanks, exclusions log. Every artifact SHA-256'd in
  the manifest. Scanned every manifest string for machine-specific paths: **none** (`output_csv` is
  repo-relative). Sessions are portable.
- **P0 — the embedding cache is shared across sessions and weakly keyed.** `read_session` writes the bundled
  `results_embeddings.npz` to ONE project-wide file (`processed_dir/results_embeddings_cache.npz`,
  `session_io.py:503`); a session with no cache leaves the PREVIOUS session's file in place. The key uses
  `data_fingerprint = md5(shape + spec.tobytes()[:512])` = the first 128 wavenumbers of cell 0. Re-merge a
  banded acquisition with band 1 unchanged → same shape, same leading bytes, same key → Results serves a
  UMAP built from different spectra. **This is the only finding that can put wrong numbers on a figure.**
- The exclusions audit log lives at `%TEMP%/raman_explorer_exclusions_log_<pid>.csv`, outside the session,
  never deleted — same family as the extract leak fixed today.
- Provenance gap: manifest has `app`/`created`/`schema_version` but no app version, git commit, or the
  preprocessing params behind the bundled `band_results.npz`. Matters for the methods section.

**The architectural conclusion:** BF/FL are `STORED` (uncompressed) inside a zip, and a zip cannot be read
in place. So opening a session extracts ~1.6 GB to decode, and saving reads it back to re-embed. The scratch
dir, the `delete=False` extracts, their lifetime rules, and the re-read-on-save coupling are all downstream
of that container choice — the P3 AnnData/zarr migration would delete the entire category. Noted on that
item. What the current writer gets RIGHT and must be preserved: copy-forward by content hash, `STORED` for
already-compressed binaries, verified `.tmp` + atomic replace.

**Risks / left open:** all four items are recorded, none implemented — out of scope for this loop
(refactor + guard + review, no features). The P0 cache bug should be taken before any new Results work.

## 2026-07-10 — P0 BUGFIX: the embedding cache could serve a UMAP of DIFFERENT spectra

**Landed:** `embedding_cache.data_fingerprint` now hashes the full spectra array (dtype + shape + every
byte) behind a `v2-` scheme tag; `save_embedding` evicts superseded-scheme entries. 7 new tests.
Suite 666→673 passed / 10 skipped; golden 16 passed. `open()` 5335, subscripts 437 (both untouched).

**Deviation from STEP-1 ordering, deliberate:** the mission says take the top depgraph cluster while
`open()` is large. I took this instead. Herb's question about session self-containment surfaced a P0 that
can put wrong numbers on a published figure, the checklist's own P0 rule is "before any new work on
spectra/gating/ingest", and I had full context on it in-hand. A stale figure outranks `open()` sitting at
5335 for one more iteration. It is a bugfix, not a feature, so it stays in scope. Next iteration returns
to depgraph.

**Struggles / surprises:**
- **The existing test looked like it already guarded this, and could not have.**
  `test_data_fingerprint_is_stable_and_sensitive` asserted golden md5s on a 3×4 float64 array = **96 bytes**,
  entirely inside the 512-byte window the fingerprint hashed. It appeared sensitive only because the window
  happened to cover the whole fixture. **A fixture smaller than the code's blind spot cannot detect it.**
  Check the fixture's SIZE against the mechanism under test, not just its values.
- **The docstring's two justifications were both false.** "Hashing the whole matrix is slow" → measured
  **7.7 ms** for SHA-256 over 33.8 MB, versus the 5–30 s UMAP fit the cache exists to skip. "MUST stay
  stable — existing on-disk caches are keyed by it" → stability was simply the wrong invariant; the one
  that matters is *different spectra ⇒ different keys*. A confidently-worded comment is not evidence.
- **One weak hash, two symptoms.** The same value is the background precompute's staleness token
  (`napari_explorer.py:772`), so besides serving a stale cached embedding, a genuinely new dataset could be
  mistaken for the run already in flight and skip recomputation. Found by grepping every consumer of the
  fingerprint before changing its format — worth doing, since `token` is compared only for equality and so
  the format change was safe there.
- Deliberately breaking a documented "MUST stay stable" contract was the right call and needed saying out
  loud in the code: cached coordinates are recomputable, silently wrong ones are not detectable. The scheme
  tag makes the break structural rather than a silent collision.
- Mutation test kept the scheme tag and restored only the v1 hashing body, so exactly the hashing weakness
  was under test. Result: 1 red (the regression guard), 13 green. A guard that isolates the defect, not one
  that merely notices change.

**Risks / left open:**
- The fix is verified at the `embedding_cache` API and at its one fingerprint consumer. **No golden renders
  the Results/Clustering tab**, so the end-to-end GUI path is not asserted. A `gui_capture` scenario that
  opens Results → Clustering would close this; logged, not done.
- First session opened after this change recomputes UMAP/t-SNE once (5–30 s). Expected and correct.
- **Methodological:** any UMAP/t-SNE figure already exported from a re-merged session may have been drawn
  from other spectra. Recorded in RESEARCH_NOTEBOOK with a recommendation to regenerate. Statistics, gating
  and WITec exports never consulted this cache and are unaffected.
- `embedding_cache` still has two silent `except Exception: pass` and a bare `print()` — outside the four
  modules the ticked "adopt app_logging" P0 item scoped, so that tick is accurate, but the item's claim that
  "every silent except: pass in the app path is now loud" is too strong. Follow-up, not silently fixed.
- **NEXT INCREMENT:** back to Phase B — `python tools/refactor/depgraph.py` for the top yield/cost cluster.

## 2026-07-10 — DECISION recorded: the AnnData session store is ZARR, not HDF5 (Herb)

**Landed:** docs only. The P3 AnnData item no longer says "`.h5ad`/zarr" — the store is **zarr**.

Herb's reasoning: zarr chunks historically meant a directory of many small files, a leaky abstraction for a
"session file" (users don't want a folder pretending to be a document). Zarr **v3 sharding** packs chunks
together and fixes most of that; a **zip store** gives a single file. In exchange you get what HDF5 is bad
at: chunk-level **incremental writes** (autosave rewrites only what changed — decisive here, sessions are
saved often), **crash resilience** (a bad chunk needn't kill the store), **safe concurrent writes from
background workers** (this app decodes and fits off-thread), and no HDF5 deleted-space bloat.

Ties directly to today's session audit: the zip's read-in-place impossibility is what forces
extract-to-decode and read-back-to-re-embed, hence the `delete=False` extracts and the whole scratch-dir
lifetime machinery. Chunk-level incremental writes would also subsume the hand-rolled copy-forward writer.

Also written to durable memory (`project_session_format_zarr.md`) so the question is not re-opened.

## 2026-07-10 — B2.16: the three `_save_session` leaves → methods

**Landed:** `_sessions_dir`, `_write_session_zip`, `_show_loading` converted. `open()` 5335→5283;
subscripts 437 (unchanged); suite 673 passed / 10 skipped; golden 16 passed.

**Struggles / surprises:**
- **Every promotion already existed.** `symtable` said the free vars were `root`, `_sio`, `Qt`, `_state`,
  `central`, `viewer` — and `self._root` / `self._central` / `self._viewer` / `self._state` were all already
  attributes from earlier increments. So the whole cluster was a name rewrite + two in-method imports. Check
  the existing `self._x` set BEFORE assuming a promotion is needed; depgraph's "29 promotions" counts
  non-closure locals, not locals that still need promoting.
- **The converter's import injection has a subtle failure mode.** It places injected imports after the
  docstring, i.e. OUTSIDE any guard. `_show_loading` is documented "best-effort: if the dialog can't be
  created, the load still proceeds", and its whole body sits in `try/except Exception`. Hoisting
  `from qtpy.QtCore import Qt` above that try would let an ImportError escape and abort the load. Moved it
  inside, next to the existing QtWidgets import. **Eyeball where injected imports land relative to guards.**
- `_hide_loading` was already a method while `_show_loading` was still a closure — a pre-existing asymmetry,
  now fixed. Worth scanning for more of these pairs.
- Body-identity was proved by AST, not by eyeball: map `self._x` back to bare names, drop injected imports
  and `self`, compare `ast.dump`. First diff run showed 2/3 "different" — purely docstring continuation-line
  indentation, which MUST change when a closure at 8 spaces becomes a method at 4. Normalizing docstring
  whitespace gave 3/3 identical. Keep this checker; it is cheap and far stronger than reading the dry-run.
- The only surviving bare mentions of the three names are inside **comments** (lines 2683, 5760) — correct,
  since the converter is tokenize-based and never touches comments or string literals.

**Risks / left open:**
- `_show_loading` still contains a bare `print(f"[loading] indicator skipped: ...")`. Body-identity was the
  priority, so it was NOT changed here. Same family as the `embedding_cache` prints — the ticked
  "adopt app_logging" P0 covered ~95 sites in four modules but its claim that *every* silent path is now
  loud is too strong. Follow-up.
- **NEXT INCREMENT — B2.17: `_save_session` itself** (274 L, top of depgraph). It assembles the session
  manifest = scientific metadata, so STEP-3 requires a before/after byte-identity proof. Note the zip is NOT
  byte-comparable directly (zipfile stores mtimes, and `manifest["created"]` is a timestamp): compare the
  **set of entry names + per-entry SHA-256**, and the manifest JSON with `created` removed. Then add a
  permanent `gui_capture.py` `save_session` scenario + golden fingerprint.

## 2026-07-10 — B2.17: `_save_session` → method, PROVED output-identical (+ a PCA determinism finding)

**Landed:** `_save_session` (274 L) converted; +11 promotions; `_SESSION_SCHEMA_VERSION` lifted to module
scope; new permanent `save_session` golden scenario + `_save_session_fingerprint` helper.
`open()` 5283→5019 (7279→5019 since the audit); subscripts 437; suite 673 passed / 10 skipped;
golden 16→17 passed.

**Struggles / surprises:**
- **The before/after proof FAILED at first, and the failure was not mine.** `results_snapshot` /
  `results_csv` differed. Instead of assuming the refactor broke something (or, worse, waving it away as
  "probably noise"), I ran the **unchanged pre-change tree twice** as a control. Identical set of differing
  fields ⇒ nothing attributable to the conversion. **Always run the control before believing a diff.**
- **Finding: PCA is not bit-reproducible here.** Identical code, identical input: PC1/PC2 move ≤6.2e-15
  absolute (2.4e-10 relative, inflated by near-zero scores). Threaded/randomized SVD.
  `cluster_kmeans3`/`band_a`/`band_b`/`area`/`ids` are bit-identical, so clustering is stable. Logged as a
  new P3 roadmap item + a notebook entry; the golden excludes the PCA-bearing caches for that reason,
  which is a *measured* exclusion, not a convenient one.
- **AST body-identity is necessary but NOT sufficient for a promotion cluster.** It cannot see that
  `self._pxsz_spin is pxsz_spin`. Mutation test: bind `self._accum_spin = integration_spin` — the
  dangling-globals guard passes, the new `self._x` existence guard passes (the attribute *exists*), and
  only the `save_session` golden fails. A wrong-widget promotion silently writes a wrong `acq_accumulations`
  into every saved session. **Any cluster with widget promotions that feed a manifest needs a runtime
  fingerprint, not just a static proof.**
- The `data` dict is the right thing to fingerprint, not the zip: the zip embeds mtimes + a `created`
  timestamp so it can never be byte-compared, while `data` IS the function's output and the writer is a
  deterministic, separately-tested function of it.
- First golden bless produced a **7.8 MB** file — `_fp` enumerated `band_results.point_spectra` (2,051
  entries) and inlined the 4 MB `mosaic_cells_csv` string. Fixed by hashing any string >200 chars and any
  container >24 items with a rolling canonical-JSON sha. 14 KB, still fully order/content sensitive. (Same
  mistake as the 600 KB band_plan golden — worth remembering the third time.)
- `_capture` in `test_gui_golden.py` requires `<name>.png` to exist even for JSON-only goldens; a scenario
  that never calls `_grab_and_tree` fails with a confusing "capture missing outputs".
- `git worktree` checks out only TRACKED files, and this repo does not track raw data — so the worktree has
  no `data/`. The driver takes CODE from the worktree and cwd/config/session from the main repo.
- `_targeting_session_ops["save"] = _save_session` is a **by-value** registration; the converter's
  rewire-every-reference hardening (added for `export_targets`) handled it correctly → `self._save_session`.

**Risks / left open:**
- `_SESSION_SCHEMA_VERSION` (writer, targeting_window) and `session_io._KNOWN_SCHEMA_VERSION` (reader) are
  two separate `3`s that must be bumped together. Noted in a comment at the lifted constant; a single source
  of truth would be better. Not changed here (would alter coupling, not body-identical).
- The `save_session` golden intercepts the write, so it guards what `_save_session` ASSEMBLES, not the final
  archive bytes. `session_io`'s writer has its own byte-exact round-trip test.
- **NEXT INCREMENT:** `python tools/refactor/depgraph.py` — expect `_on_segment_nuclei` (266 L),
  `_toggle_cell_exclusion` (271 L), `_load_band_result`, `_rebuild_landmark_table`, then the big
  `_restore_display` (509 L / 20 closures). Note `_on_segment_nuclei` is Cellpose/aiSEGcell → NONDETERMINISTIC,
  so no before/after re-run: rely on body-identity + the golden render + dangling guard, and say so.

## 2026-07-10 — STEP-6 DUAL REVIEW of the `_save_session` cluster (B2.16 + B2.17), and its fix

**(A) Senior developer.** Independently re-derived the claims by reading the code rather than trusting the
commit messages. Verified all 11 promotions bind the right widget; confirmed `_bc_vals` is only ever
mutated in place (5 write sites, all `__setitem__`) so the identity seam holds; confirmed `_show_loading`'s
imports are inside the guard and nothing can escape its best-effort contract; confirmed
`_SESSION_SCHEMA_VERSION` has no leftover shadowing local; confirmed the gui_capture monkeypatches are
restored in a `finally` and cannot leak (the golden runs gui_capture in a **subprocess**); re-derived
`open()` = 5019 directly rather than trusting the ratchet (this file had a real stale-ceiling bug once).
**No findings.**

**(B) Data scientist.** Confirmed the proof object is sound (fingerprint `data`, not the zip) and the
PCA exclusion is honest — `band_a`/`band_b` (the quantitative readout) and the content-hashed
`band_results.spectra` remain pinned, so a single changed spectrum WOULD be caught. Two real findings:

1. **The golden had an equal-value blind spot (REAL, now fixed).** In the real session
   `acq_accumulations == 5` and `points_per_cell == 5`. A cross-binding
   `self._accum_spin = pts_per_cell_spin` fingerprints as 5 either way → golden green, before/after proof
   green, every saved session silently records a wrong accumulation count. My own mutation test had
   accidentally picked a *differently*-valued widget (`integration_spin` = 1.0) and so missed it. **The
   guard was checking values, not bindings.**
2. **The notebook over-claimed on PCA (REAL, now corrected).** "No statistical test consumes them" is true
   but understates it: `cluster_kmeans3` is a per-cell label **exported to results.csv and stored in the
   session**, computed by `KMeans.fit_predict` on the nondeterministic PCA coords. Stable *because
   measured*, not *by construction*. Root cause is narrower than I wrote: `PCA()` has **no `random_state`**
   (`results_snapshot.py:57`, `napari_explorer.py:1011`) and sklearn picks the *randomized* solver at these
   dimensions. Verified first-hand (sklearn 1.8, `svd_solver='auto'`, 10 < 0.8·min(2051,1024)). Both KMeans
   sites are already seeded.

**Reconciliation / disagreement.** A said "no findings"; B found two. Not a contradiction — A reviewed the
diff as a code change (it is correct), B reviewed it as a *scientific guarantee* (the guarantee had a hole).
The lesson is that the two lenses are not redundant: a refactor can be perfectly faithful and its *proof*
still be too weak. B's finding is about my verification, not my code.

**Fix landed (this increment):** phase-2 widget-binding probe in `_scenario_save_session` — set every
acquisition widget to a DISTINCT value, save again, pin what the manifest reports. An alias loses a value to
last-write-wins; a read-site swap reports its neighbour's number. Plus
`test_save_session_binding_probe_values_are_pairwise_distinct` (guard the guard: if two probe values ever
collide, the probe silently stops discriminating — the exact 5==5 defect). Phase 1 still covers the third
case (an attribute bound to an *unrelated* widget), because `_restore_params` writes the *local* widget, so
the restored value would never reach the manifest.

**Mutation-proved, both halves:** with `self._accum_spin = pts_per_cell_spin` (both 5), the phase-1
value-fingerprint golden **PASSES** (the blind spot, confirmed empirically) and the phase-2 binding probe
**FAILS**. Notebook corrected; the PCA root cause is now a sharpened P3 item with file:line.

**Risks / left open:**
- Phase 2 cannot catch an attribute bound to a widget that is in neither the promoted set nor the manifest;
  phase 1 covers the realistic form of that. Full independent identification would need label-walking the
  form layouts, and `pxsz_spin`/`focal_tile_spin` have no `addRow` label to walk.
- PCA `random_state` NOT fixed here: it changes numeric output and belongs in its own verified increment.
- **NEXT INCREMENT:** back to depgraph. `_on_segment_nuclei` (Cellpose/aiSEGcell → NONDETERMINISTIC: no
  before/after re-run; rely on body-identity + golden render + dangling guard, and say so),
  `_toggle_cell_exclusion`, `_load_band_result`, `_rebuild_landmark_table`, then `_restore_display`.

## 2026-07-10 — B2.18: the `_lod_update` zoom level-of-detail cluster

**Landed:** `_lod_update_single` + `_lod_update` → methods; +3 promotions; new `zoom_lod` golden scenario.
`open()` 5019→**4901** (7279→4901 since the audit); subscripts 437; suite 673 passed / 10 skipped;
golden 19→21 passed.

**Struggles / surprises:**
- **The golden did not exercise the code I was converting.** `_lod_update_single` only crops when zoomed in;
  every scenario renders at the default view, where it takes the zoomed-out branch and clears the detail
  layer. Body-identity + a render that never runs the branch is thin cover. Added `zoom_lod`: zoom to a
  fixed 1/40th-width window, pin each ImageItem's z/visible/rect/shape/pixel-sha256. **Before trusting "the
  golden covers it", check that the golden's inputs actually reach the branch.**
- Applied the binding lesson from the previous review immediately: the scenario walks the pyqtgraph ViewBox
  instead of reading `self._bf_detail`, so it is not circular. Mutation-proved: `self._bf_detail = _bf_item`
  → dangling-globals guard GREEN, `self._x` guard GREEN, `zoom_lod` golden RED.
- `_lod_detail_region = {"box": None}` is a mutate-in-place dict (6 write sites, all `["box"] = ...`), so
  `self._lod_detail_region = _lod_detail_region` is a safe identity seam — same shape as `_bc_vals`.
- depgraph re-ranked `_lod_update` to the top (13.2 yield/cost) once `_save_session` landed: the ranking is
  dynamic, so re-run it every iteration rather than working from a remembered list.
- Two "guard the guard" tests added this session now: probe values pairwise-distinct (save_session), and
  `n_with_image >= 1` (zoom_lod, so an un-tripped threshold cannot silently pin an empty canvas).

**Risks / left open:**
- `zoom_lod` pins one zoom level at one viewport size. The pan-margin skip-recrop optimisation is exercised
  implicitly, not asserted.
- **NEXT INCREMENT:** depgraph top — expect `_on_segment_nuclei` (266 L; Cellpose/aiSEGcell →
  NONDETERMINISTIC, so no before/after re-run: body-identity + golden render + dangling guard, and say so
  in the notebook), then `_toggle_cell_exclusion`, `_load_band_result`, `_rebuild_landmark_table`,
  `_restore_display` (509 L / 20 closures).

## 2026-07-10 — B2.19: `_update_sample_preview` → method

**Landed:** `_update_sample_preview` converted; +1 promotion (`chk_preview_pts`); `pyqtgraph` in-method.
`open()` 4901→4842; subscripts 437; suite 673 passed / 10 skipped; golden 21 passed. AST body-identical.

**Struggles / surprises:**
- Nothing hard. Worth noting *why* this needed no output-identity proof: it only DRAWS the sample dots.
  The math that places them (`_cached_sample_points`) and the code that writes them to a WITec point list
  (`_export_gated_targets`) are already methods, and both are pinned by the `export_gated` /
  `export_bands` golden fingerprints. The preview reads that math; it does not own it.
- Signature is `(*_a)` (a Qt signal slot), so the method is `def _update_sample_preview(self, *_a)`. The
  converter handled it; the AST comparison drops `self` and matches.
- `_sample_pts_item` was already promoted by an earlier increment — the "4 promotions" depgraph reports is
  again the count of non-closure locals, not of locals still needing promotion.

**Risks / left open:**
- **NEXT INCREMENT:** depgraph top. `_on_segment_nuclei` (266 L, 5 closures) is the next big one and is
  **NONDETERMINISTIC** (Cellpose / aiSEGcell): do NOT fake a before/after re-run. Rely on body-identity +
  the golden render of the loaded session + the dangling and `self._x` guards, and say so explicitly in the
  notebook. Then `_toggle_cell_exclusion` (271 L — touches the exclusions audit trail, which IS data
  integrity: it needs a real before/after on the audit log), `_load_band_result`, `_rebuild_landmark_table`,
  and finally `_restore_display` (509 L / 20 closures).

## 2026-07-10 — B2.20: `_on_compute_readouts` → method (science path, PROVED byte-identical)

**Landed:** `_on_compute_readouts` converted; in-method `import fl_channels as _flc` (both widgets already
promoted in B2.17). New `compute_readouts` golden scenario + `_readouts_fingerprint` helper.
`open()` 4842→4781; subscripts 437; suite 673 passed / 10 skipped; golden 21→23 passed.

**Struggles / surprises:**
- depgraph called this "60 lines, 3 promotions" and it *looked* like a cheap one. It is not: it computes
  the per-cell FL intensities the gate thresholds on, i.e. it decides **which cells get acquired**.
  **Read what a target WRITES before deciding how much proof it needs** — the line count says nothing.
- Deterministic (pure numpy/scipy, no RNG), so a genuine before/after was possible. Cleared
  `c["fl"]` on every cell before clicking, so the proof pins what the CLICK computed rather than what the
  session bundle restored — otherwise the fingerprint would have passed trivially without the code running.
- The permanent golden's hash equals the worktree proof's hash (`f3f26af7…`). Worth doing deliberately: it
  means the guard pins exactly the value the one-off proof established, instead of some later re-derivation.
- Mutation (`self._chk_flatfield` → `self._chk_show_bands`, silently skipping flat-field) again leaves BOTH
  structural guards green and fails only the science golden. That is now three separate demonstrations that
  **`self._x` existence is not `self._x` correctness**; only a runtime fingerprint of the output catches it.

**Risks / left open:**
- Proof + golden cover the one FL channel this session carries (`Live&Dead`, plane 0), flat-field ON,
  method `local`. The `global` flat-field method and the multi-channel case are covered by neither; the
  underlying `fl_channels` math is untouched and separately unit-tested.
- **NEXT INCREMENT:** depgraph top. `_on_segment_nuclei` (266 L) is Cellpose/aiSEGcell → NONDETERMINISTIC:
  do NOT fake a before/after; rely on body-identity + the golden render + the dangling and `self._x`
  guards, and say so in the notebook. `_toggle_cell_exclusion` (271 L) touches the exclusions audit trail —
  that IS data integrity and needs a real before/after on the log. Then `_load_band_result`,
  `_rebuild_landmark_table`, `_restore_display` (509 L / 20 closures).

## 2026-07-10 — B2.21: the three display leaves of the `_on_segment_nuclei` cluster

**Landed:** `_nucleus_cell_footprint`, `_refresh_nucleus_points`, `_show_nucleus_overlay` → methods;
+4 plot-item promotions. All AST body-identical. `open()` 4781→4704; subscripts 437; suite 673 passed /
10 skipped; golden 23 passed.

**Struggles / surprises:**
- Deliberate split, same shape as B2.16→B2.17: `_on_segment_nuclei` (116 L) runs aiSEGcell inference and is
  NONDETERMINISTIC, so it cannot get a before/after re-run proof. Its leaves carry no model inference at
  all, so landing them first is cheap, fully verifiable, and shrinks the hard node from 266 L to 116 L.
- **Promotion insert point matters.** `_nucleus_overlay_item` and `_nucleus_points_item` are multi-line
  constructor calls; inserting `self._x = x` after the *first* line would land inside the call. Used
  `ast.Assign.end_lineno` to insert after the statement. Worth reusing — earlier increments got away with
  single-line creations.
- These three only DRAW (overlay image, outlines, centroid scatter). The static-tour golden renders
  Targeting Setup with the session's stored nucleus mask, so their output IS covered by the image + tree
  goldens — no new scenario needed. Checked rather than assumed.

**Risks / left open:**
- `_nucleus_cell_footprint` is geometry used only by `_show_nucleus_overlay` (1 call site). If it ever
  feeds `nucleus_cell_status` (which IS data), that path needs its own fingerprint.
- **NEXT INCREMENT:** `_apply_layer_display` (72 L, deps `_refresh_nucleus_points` — now a method, so it is
  unblocked), then `_on_segment_nuclei` itself (116 L): **do NOT fake a before/after** (aiSEGcell/torch);
  rely on body-identity + the golden render of the loaded session + the dangling and `self._x` guards, and
  say so explicitly in the notebook. Then `_toggle_cell_exclusion` (271 L — touches the exclusions audit
  trail, which IS data integrity: needs a real before/after on the log), `_load_band_result`,
  `_rebuild_landmark_table`, `_restore_display` (509 L / 20 closures).

## 2026-07-10 — B2.22: `_apply_layer_display` → method (unblocks `_on_segment_nuclei`)

**Landed:** `_apply_layer_display` converted (15 call sites rewired); +3 promotions; `_EXCL_PURPLE` /
`_REGION_GREY` lifted to module scope. AST body-identical. `open()` 4704→4632; subscripts 437; suite 673
passed / 10 skipped; golden 23 passed.

**Struggles / surprises:**
- **The body-identity check reported False, and the checker was wrong, not the code.** Two causes: the
  usual docstring reflow, and — more interesting — `_refresh_nucleus_points` was ALREADY
  `self._refresh_nucleus_points` in the "before" file, because B2.21 had rewired that call site when it
  converted the leaf. My un-promoter stripped the `self.` from the AFTER side and produced a phantom diff.
  **When comparing across increments, the baseline already contains the previous increment's rewrites** —
  only un-promote the names THIS increment rewrote.
- Confirmed with symtable that the two lifted constants now resolve as module GLOBALS inside the method
  (not as stale free vars), so the lift is real and not merely a duplicate definition.
- `_cell_fill_items = {}` is mutated in place (`[_s] = _cfi`), never rebound → safe identity seam, same
  shape as `_bc_vals` and `_lod_detail_region`. That is now three of these; the pattern is worth trusting
  but still worth grepping each time.

**Risks / left open:**
- **NEXT INCREMENT: `_on_segment_nuclei`** (116 L) — the last node of the nuclei cluster. It runs aiSEGcell
  (torch) inference: **NONDETERMINISTIC**. Do NOT fake a before/after re-run. Rely on body-identity + the
  golden RENDER of the loaded session (which carries a stored nucleus mask) + the dangling and `self._x`
  guards, and state that calibration explicitly in the notebook. Its promotions include `_NucSegSignals`
  (a nested QObject class) and `_btn_excl_nonuc` / `_nuc_status` / `_nuc` — check each before assuming.
- Then `_toggle_cell_exclusion` (247 L, 8 closures) — touches the exclusions audit trail, which IS data
  integrity: it needs a real before/after on the log file, not just a render.

## 2026-07-10 — B2.23: `_on_segment_nuclei` → method (NONDETERMINISTIC; no before/after, and said so)

**Landed:** `_on_segment_nuclei` converted; +3 promotions (`_btn_excl_nonuc`, `_nuc_status`, and the nested
`_NucSegSignals` class object). AST body-identical. The nucleus cluster (5 closures, 266 L) is now fully
converted across B2.21–B2.23. `open()` 4632→4518; subscripts 437; suite 673 passed / 10 skipped;
golden 23 passed.

**Struggles / surprises:**
- **Promoting a nested CLASS, not a widget.** `_NucSegSignals(QObject)` is defined inside `open()` with a
  lazily-imported base. Lifting it to module scope would force an eager `qtpy` import at module import and
  undo deliberate startup work; moving it into the method would rebuild the class object on every click (a
  real behavioural change, if a benign one). Promoting the **class object** to `self._NucSegSignals` at its
  definition site keeps it constructed exactly once and the body identical. New pattern; reuse it.
- **The ratchet caught me.** I set `MAX_FN_LINES = 4516` from a stale reading while the true value was 4518,
  and `test_longest_function_does_not_grow` went red. That is the B2.13 stale-ceiling bug in miniature —
  except this time the guard exists and it fired. Always re-read `actual` after the edit, never before.
- Checked that the `open()`-scope `import nucleus_seg as _nuc` is not orphaned by the conversion: it still
  has users at lines 4715/4718 in `open()`'s own body. Confirmed with an AST enclosing-scope lookup rather
  than by eyeballing indentation.
- Nearly launched two concurrent golden runs (a stray `&` in a shell chain backgrounded the whole command).
  Killed it before it could collide — concurrent Qt/GL app boots previously produced spurious 16× failures.

**Risks / left open:**
- **The segmentation inference was never re-executed.** The golden loads a session whose nucleus mask is
  already stored, so what is guarded is the surrounding orchestration (checkpoint resolution, thresholding,
  coverage, worker-signal wiring, UI updates) being textually unchanged and rendering identically — not the
  numerical output of a fresh `segment_nuclei_prob` call. Inherent to a nondeterministic model; recorded in
  the notebook, and the reason the conversion was kept to a pure mechanical rewrite.
- **NEXT INCREMENT:** `_toggle_cell_exclusion` (247 L, 8 closures). It writes the **exclusions audit trail**,
  which is data integrity (an excluded cell must drop out of ALL analysis). Deterministic → it DOES get a
  real before/after: drive the exclusion toggle on the real session in a pre-change worktree and diff the
  audit-log rows + the resulting excluded-cell set. Then `_load_band_result`, `_rebuild_landmark_table`,
  `_restore_display` (509 L / 20 closures).

## 2026-07-10 — STEP-6 DUAL REVIEW of the nuclei cluster (B2.21–B2.23), and its fix

**(A) Senior developer.** Verified by reading the code, not the commit messages: every promotion binds the
right object and lands after the full (sometimes multi-line) constructor statement; `_cell_fill_items`,
`_lod_detail_region` and `_bc_vals` are all single-bind mutate-in-place dicts, never rebound; the
`_NucSegSignals` class object is created once per `open()` and `self._NucSegSignals()` instantiates a fresh
QObject exactly as the bare call did, with the `qtpy` import still lazy; `_EXCL_PURPLE` / `_REGION_GREY`
have exactly one definition site and no surviving shadow; `import nucleus_seg as _nuc` in `open()` is still
used at 4715; no injected import escaped a try/except guard. He also re-derived `open()` = 4518 against the
ratchet rather than trusting it. **No findings.**

**(B) Data scientist. TWO REAL FINDINGS — both about my CLAIMS, not my code. Both verified first-hand.**
1. **The notebook lied.** I wrote that the golden "exercises the nucleus overlay, outlines and per-cell
   coverage status." `nucleus_cell_status` is **`null`** in `save_session_fingerprint.json`. The golden loads
   a session whose mask is already stored, round-trips it and renders it; it never calls
   `segment_nuclei_prob`, never recomputes `coverage_two_pass`, never fills `nucleus_cell_status`. That
   number drives "exclude cells with no nucleus", which removes cells from ALL analysis. The real guard is
   `test_nucleus_seg.py::test_coverage_two_pass_*` — which **predate this refactor**, so the increment added
   no guard, and my claim overstated the net.
2. **"Nondeterministic ⇒ impossible" was too strong.** `segment_nuclei_prob` runs `.eval()` under
   `torch.no_grad()`: no dropout, no sampling. On **CPU the forward is bit-deterministic**; the GPU's cuDNN
   kernel selection is controllable with `manual_seed` / `use_deterministic_algorithms` /
   `cudnn.deterministic`, none of which `nucleus_seg` sets. A proof IS feasible by forcing `device="cpu"`.
   The decision to skip stands — re-running a 158 MB checkpoint over 191 megapixels buys ~nothing over AST
   body-identity for a rewrite touching no numerics — but the justification had to become
   **"feasible, low-value, costly"** rather than an imagined impossibility.

**Reconciliation.** A reviewed the change; B reviewed the *guarantee*. Same split as the `_save_session`
review: the code was right both times and the claims about it were not. **The lesson is now twice-proved —
a refactor can be perfectly faithful while the sentence describing its verification is false.** Write the
verification claim only after checking the artifact it names (I could have opened
`save_session_fingerprint.json` and grepped `nucleus_cell_status` in ten seconds).

**Landed as this increment:** notebook + session-log corrections (docs only, no production code); the two
genuine gaps B identified — nothing pins the labels/cids/thresholds handoff into `coverage_two_pass`, the
no-cells fallback `_mask = _prob >= 0.5` is untested, and `nucleus_seg` sets no determinism flags — are now
a P3 roadmap item.

**Risks / left open:**
- Memory (B, informational): at full resolution `_prob` f32 ≈764 MB and `_labels` int32 ≈764 MB co-reside,
  and `_show_nucleus_overlay` upcasts the mask to float64 for `find_contours` (~1.53 GB transient). Peak
  ≈3–4 GB, linear in area. **Entirely pre-existing** — allocations are identical before and after the
  conversion — but it will OOM at 10–100× area. Worth its own ticket, not this one.
- **NEXT INCREMENT:** `_toggle_cell_exclusion` (247 L, 8 closures). Writes the exclusions audit trail =
  data integrity. Deterministic → it DOES get a real before/after: drive the toggle on the real session in a
  pre-change worktree, diff the audit-log rows + the resulting excluded-cell set.

## 2026-07-10 — B2.24: the four display leaves of the `_toggle_cell_exclusion` cluster

**Landed:** `_render_cell_fills`, `_refresh_cov_counts`, `_show_coverage_image`, `_rerender_coverage` →
methods; +2 widget promotions (`lbl_cov_counts`, `btn_export_remaining`). All AST body-identical.
`open()` 4518→4447; subscripts 437; suite 673 passed / 10 skipped; golden 23 passed.

**Struggles / surprises:**
- **Applied the new lesson immediately and it paid.** Before writing "the golden covers these", I grepped
  `gui_golden/targeting_setup.tree.txt`: it does show `(no scan loaded)` and `Export remaining targets…`.
  But `(no scan loaded)` is `lbl_cov_counts`'s CONSTRUCTOR text, and the real session has **no `scan.csv`**
  (`manifest["scan"]` is null) — so these four never execute under the golden. A tree golden showing a
  widget's default value is not evidence the code that would change it ran. Logged as a P3 gap instead of
  claimed as coverage.
- The body-identity checker reported all four False on the first pass. Again the checker, not the code: I
  omitted `_state` from the un-promote map, and `_cell_fill_items` / `_coverage_item` were still bare
  *inside these closures* even though B2.22 had rewritten them elsewhere. **The un-promote map must list
  every name THIS increment rewrote in THESE bodies — not the names promoted globally.** Third time this
  exact mistake; the checker needs the converter's own rewrite dict passed to it.

**Risks / left open:**
- New P3 item: the coverage / cell-fill / exclusion-overlay path is exercised by no golden (no scan in the
  fixture session). Pure fill maths has `test_cell_fill.py`; the GUI wiring has nothing.
- **NEXT INCREMENT:** `_ensure_exclusion_log` + `_append_exclusion_log` (the audit-trail writers, 39 L
  combined). These ARE data integrity and deterministic → real before/after on the log file, then
  `_toggle_cell_exclusion` itself (67 L).

## 2026-07-10 — TOOLING: `convert()` now proves body-identity itself

**Landed:** `tools/refactor/body_identity.py` + `convert(..., verify=True)` (default) +
`src/test_body_identity.py` (10 tests). Suite 673→683 passed. No production code changed.

**Struggles / surprises:**
- **Fixed at the cause, not the symptom.** The body-identity check had produced a false "differs" three
  times (B2.16 docstring reflow; B2.22 sibling already `self.`-prefixed by B2.21; B2.24 `_state` +
  `_cell_fill_items` still bare in *those* bodies). Each time I patched my ad-hoc script. The actual defect
  was that I snapshotted the baseline ONCE before a batch of conversions, so every conversion after the
  first compared against a stale baseline. `convert()` now snapshots right before its own edit; the un-promote
  map is derived by inverting the converter's own `rewrites`, and the injected imports it declared are the
  only ones dropped. Nothing hand-built.
- **A guard is only worth its rejection test.** The unit tests pin ACCEPT (faithful, docstring reflow, auto
  `_state`, prior-increment `self.`) *and* REJECT (changed value, wrong attribute, dropped branch, smuggled
  import, missing method form). Integration-proved on the real file: faithful → `[body-identity PROVED]`;
  corrupt one written token → `BodyDiffers` naming the changed AST node.
- Two of my own probe attempts were vacuous (the corruption string wasn't present at write time, so
  `str.replace` no-opped and the check "passed"). An `assert TOK in s` in the probe caught it. **A mutation
  test that silently fails to mutate reports a false pass** — assert the mutation applied.
- Scope note: this proves the BODY is unchanged. It says nothing about whether `self._x` is bound to the
  right widget — `self._x = x` lives at the creation site, outside the body. Only a runtime fingerprint
  catches that (`save_session` / `compute_readouts` goldens). Stated in both module docstrings.

**Risks / left open:**
- `src/test_body_identity.py` reaches into `tools/refactor` via `sys.path` (with `importorskip`). Slightly
  unusual, but it means `pytest src` — the gate everyone runs — guards the tool.
- **NEXT INCREMENT:** `_ensure_exclusion_log` + `_append_exclusion_log` (the audit-trail writers). Data
  integrity, deterministic → real before/after on the log file. Then `_toggle_cell_exclusion` itself.

## 2026-07-10 — B2.25: the manual-exclusion chain → methods (audit trail PROVED byte-identical)

**Landed:** `_ensure_exclusion_log`, `_append_exclusion_log`, `_toggle_cell_exclusion` → methods; zero
promotions; new `exclude_cell` golden + `_exclusion_fingerprint`. `open()` 4447→4338; subscripts 437;
suite 683 passed / 10 skipped; golden 23→25 passed.

**Struggles / surprises:**
- **`test_self_attrs_exist` caught a real bug I introduced.** I passed `rewrites={"_elog": "self._elog"}`,
  treating a MODULE alias as a widget. Nothing assigns `self._elog`, so the first user exclusion would have
  raised AttributeError. The dangling-globals guard PASSED (the name resolves); only the `self._x` guard
  fired, naming `targeting_window.py:2994 TargetingWindow.self._elog`. **A module goes in an in-method
  import, never a promotion.** The guard was written for exactly this and paid for itself here.
- The new self-verifying converter printed `[body-identity PROVED]` for all three, including on the retry.
  No hand-built un-promote map, no phantom diffs. That machinery is now load-bearing.
- **Driving a canvas click without a real mouse:** `plot.scene().sigMouseClicked.emit(fake)` where `fake`
  implements only `button()` / `double()` / `scenePos()` / `accept()`. That runs the REAL
  `_on_plot_mouse_clicked` → `CanvasClickDispatcher` → `_click_exclude` chain, so the proof covers the
  dispatcher too, not just the handler. Reusable for the other click modes (blank, band, landmark, polygon).
- Target cell chosen as "lowest id not already excluded" so the proof and the golden are stable across runs
  and machines. Volatile columns (`timestamp`, `user`) dropped from the fingerprint; everything else hashed,
  so a change to ANY historical row fails the golden.
- The golden's audit hash `8898201b…` is the same hash the worktree proof produced — deliberate, so the
  permanent guard pins the value the one-off proof established rather than a later re-derivation.
- A `sed` mutation silently no-opped (indentation changed when the closure became a method). Caught by an
  `assert OLD in s` before writing. **Assert the mutation applied**, or a vacuous test reports a false pass.

**Risks / left open:**
- The **restore** branch (clicking an already-excluded cell to un-exclude, which recomputes spatial gates and
  may find the cell still gated out by a polygon) is exercised by neither the proof nor the golden — the
  scenario does one exclusion, not a round trip. Cheap follow-up: click twice.
- `_ensure_exclusion_log`'s header-migration path is covered by `exclusion_log.py`'s unit tests, not here.
- **NEXT INCREMENT:** depgraph top — expect `_load_band_result` (136 L, 4 closures; loads banded Raman into
  the analysis art → science, deterministic → real before/after), then `_rebuild_landmark_table`,
  `_apply_scan_from_path`, and finally `_restore_display` (509 L / 20 closures).

## 2026-07-10 — BLOCKER logged: `_load_band_result` cannot get a real-data before/after (no WITec fixture)

**Not landed. Blocker recorded so the next iteration does not re-derive it.**

depgraph now ranks `_load_band_result` top (25.2 yield/cost; 2 closures, 101 L). It is science: its leaf
`_set_band_results(res)` makes `res` the **ACTIVE merged Raman analysis source** and bumps the
`band_results_token` generation so Explore rebuilds. So by the rule "decide the proof by what the target
WRITES", it needs a real before/after.

**The blocker:** `_load_band_result(path)` parses a raw **WITec export** (`*.csv` / `*.txt`, via
`pointlist_results.read_pointlist_result`), and **`data/` contains zero `.csv`/`.txt` files** — the session
bundle carries the already-merged `band_results.npz`, not the raw exports it was merged from. So the real
button cannot be driven on real data, and fabricating a WITec file would mean inventing domain values,
which is exactly what Herb's working style forbids.

`_apply_scan_from_path` (next by rank, 16.8) is blocked the same way: the fixture session has no
`scan.csv` (`manifest["scan"]` is null) — the same reason its coverage overlay is unguarded (see the P3
item added in B2.24).

**Resolution path, in preference order:**
1. **Ask Herb for one real WITec band-result export** (a single band's `.txt` is enough) and one `scan.csv`,
   to live under `data/targeting/fixtures/`. Both are small, and they would unblock a real proof for
   `_load_band_result`, `_apply_scan_from_path`, AND the coverage/cell-fill golden gap.
2. **Split the cluster and prove the half that can be proved.** `_set_band_results` (24 L, a leaf, zero
   promotions) can be driven with the session's OWN real `MergedResult` already in `_state["band_results"]`:
   re-ingest it before/after and fingerprint the resulting analysis art + token. That covers the ingest into
   analysis with real data. `_load_band_result` — the parser wrapper around it — would then land with
   body-identity + the parser's own 25 unit tests (`test_pointlist_results.py`), and the notebook must say
   that its WITec-parsing branch was never executed in the proof.
3. Do NOT synthesize a WITec export to manufacture a green proof.

**Chosen for the next iteration:** option 2 — convert `_set_band_results` alone as a leaf increment with a
real before/after on the analysis ingest, and hold `_load_band_result` until either the fixture arrives or
it lands with an explicit, honest calibration.

**Also flagged for Herb:** a `data/targeting/fixtures/` directory with one WITec band export + one scan CSV
would close three separate verification gaps at once. That is the single highest-leverage thing that could
be added to this repo's test data.

## 2026-07-10 — B2.26: `_set_band_results` → method (ingest PROVED identical around the blocker)

**Landed:** `_set_band_results` converted (`[body-identity PROVED]` by the self-verifying converter); new
`set_band_results` golden + `_merged_result_fingerprint`. `open()` 4338→4313; subscripts 437; suite 683
passed / 10 skipped; golden 25→27 passed.

**Struggles / surprises:**
- **Worked AROUND the blocker without faking the proof.** `_set_band_results` is unreachable except through
  the two WITec loaders, and there is no WITec fixture. Rather than synthesize one (fabricated domain values
  → a green proof that means nothing), the driver clicks the REAL "Load band results…" button and injects
  the session's OWN REAL `MergedResult` at the `pointlist_results.merge_band_results` boundary. The spectra
  are genuinely acquired; only the *parser* is bypassed, and the parser has 25 unit tests of its own.
  **Inject at the boundary of the thing you cannot supply — never at the boundary of the thing under test.**
- Session restore does NOT go through `_set_band_results`: it writes `_state["band_results"]` directly with a
  `bandresults:bundle:…` token. So loading a session does not exercise the ingest at all. Checked, rather
  than assumed — this is why the golden had to drive the button.
- The spectra hash `6abb75ba…` produced here equals the one `save_session_fingerprint.json` already pins for
  the same bundled npz, via a completely different helper. A free cross-check; worth noticing when two
  independent fingerprints agree.
- Mutation chosen to be the bug the code itself warns about: drop the `+1` from `band_results_gen`. The
  docstring says a monotonic counter is what makes the token change "so the rebuild always fires"; without
  it Explore's `_maybe_autobuild` shows the PREVIOUS session's spectra. Structural guards green, golden red.

**Risks / left open:**
- The WITec parsing branch is not exercised by the proof or the golden (injected away). `_load_band_result`
  (the per-band wrapper) is still unconverted and still blocked on the same missing fixture.
- **NEXT INCREMENT:** depgraph top. `_apply_scan_from_path` is blocked identically (no `scan.csv`) — expect
  `_rebuild_landmark_table` (284 L, 13 closures) or `_restore_gates_and_overlays` (183 L, 7 closures) to be
  the next unblocked cluster. `_restore_display` (509 L / 20 closures) remains the biggest.
- Standing ask for Herb: `data/targeting/fixtures/` with one real WITec band export + one real `scan.csv`
  closes three verification gaps (`_load_band_result`, `_apply_scan_from_path`, the coverage overlay golden).

## 2026-07-10 — B2.27: the laser-spot physics leaves (`_rebuild_landmark_table` cluster)

**Landed:** `_laser_na`, `_laser_spot_diam_um`, `_laser_spot_radius_px` → methods; +2 promotions
(`na_edit`, `_laser_nm`). `open()` 4313→4295; subscripts 437; suite 683 passed / 10 skipped; golden 27.

**Struggles / surprises:**
- depgraph's top two (`_load_band_result` 38.5, `_apply_scan_from_path` 16.8) are the logged fixture
  blockers, so this took the top UNBLOCKED cluster and carved off its pure sub-DAG:
  `_laser_na → _laser_spot_diam_um → _laser_spot_radius_px`. 18 lines, zero risk, and it shrinks a 13-closure
  cluster. Blocked ≠ stuck: there is almost always a leaf.
- **The tree golden already guarded these and I nearly missed it.** Grepping
  `gui_golden/targeting_setup.tree.txt` found `532 nm spot Ø 1.30 µm  (1.7 px)` — the chained output of all
  three functions. Checked the arithmetic against the physics rather than trusting the string: 1.22×0.532/0.50
  = 1.298 µm ✓, and 1.30/0.765 = 1.7 px where 0.765 µm/px is implied by the session's own fit (2.21 µm / 2.9 px)
  — NOT `pxsz_spin` (0.363). Two different pixel scales live in this app; don't conflate them.
- Mutation chosen to be scientifically meaningful, not cosmetic: bind `self._laser_nm = 405.0`. Herb only ever
  uses 532 nm, so a wrong wavelength would rescale every reported spot size and never look obviously wrong.
  Structural guards green; tree golden red.

**Risks / left open:**
- The `NA invalid → None` branches and the `"run fit for px"` path (no calibration yet) are exercised by
  neither the golden nor a unit test — the fixture session never occupies those UI states.
- **NEXT INCREMENT:** the rest of the `_rebuild_landmark_table` cluster, leaf-first: `_lm_stage_from_fields`
  (5 L), `_update_err_circle` (8 L), `_redraw_corners` (23 L), then `_refresh_laser_label` (10 L),
  `_refresh_fit_accuracy` (73 L), `_update_corner_ui`, `_arm_landmark`, `_delete_landmark`, and finally
  `_rebuild_landmark_table` (105 L). Landmarks drive the pixel↔stage transform, so `_refresh_fit_accuracy`
  (which reports fit RMS) and anything touching `_lmk.sanitize_landmarks` deserve a real look before
  conversion — the fit RMS string IS in the tree golden (`Fit RMS: 2.21 µm (2.9 px) over 40 landmarks`).

## 2026-07-10 — B2.28: four more `_rebuild_landmark_table` leaves

**Landed:** `_lm_stage_from_fields`, `_update_err_circle`, `_update_laser_circle`, `_refresh_laser_label`
→ methods; +3 promotions (`_err_circle`, `_laser_circle`, `lbl_laser_spot`). All `[body-identity PROVED]`.
`open()` 4295→4263; subscripts 437; suite 683 passed / 10 skipped; golden 27 passed.

**Struggles / surprises:**
- `_update_laser_circle` became a leaf only because B2.27 converted `_laser_spot_radius_px`. The dependency
  graph re-shapes as you go; re-running `depgraph.py <name>` each iteration is not optional.
- **Deliberately did NOT take `_redraw_corners`** even though depgraph offers it: its `_polygon_item` is
  bound *inside a nested block* (`targeting_window.py:3497`, 12-space indent), not at `open()`'s top level.
  Promoting a conditionally-bound local needs a look at whether the binding always executes; an unbound
  `self._polygon_item` would be an AttributeError the `self._x` guard cannot see (it checks for a static
  assignment, which exists). Left for the next increment with that question written down.
- `_refresh_laser_label`'s output IS pinned by `targeting_setup.tree.txt` (`532 nm spot Ø 1.30 µm  (1.7 px)`)
  and that guard was mutation-proved last increment, so no new scenario was needed. Checked, not assumed.
- `_lm_stage_from_fields` parses a landmark's stage coordinates from two QLineEdits. Those coordinates feed
  `_lmk.sanitize_landmarks` → the pixel↔stage similarity transform → every acquisition coordinate. It is a
  pure two-float parse and body-identity covers it, but the *cluster* it belongs to is the most
  science-adjacent remaining work in this file. The fit RMS string (`Fit RMS: 2.21 µm (2.9 px) over 40
  landmarks`) is in the tree golden, which is a real guard on `_refresh_fit_accuracy`'s output.

**Risks / left open:**
- `_redraw_corners` — check whether `_polygon_item`'s conditional binding always runs before promoting.
- `_refresh_fit_accuracy` (73 L) computes and reports the landmark fit RMS. Before converting it, confirm the
  tree golden's `Fit RMS:` line really is its output (grep the format string), and mutation-test that guard —
  a wrong transform would silently move every acquisition target.
- **NEXT INCREMENT:** `_redraw_corners` (after the `_polygon_item` question), then `_refresh_fit_accuracy`.

## 2026-07-10 — B2.29: `_redraw_corners` (and the conditional-binding question, resolved)

**Landed:** `_redraw_corners` → method; +2 promotions (`_corners_item`, `_polygon_item`).
`open()` 4263→4241; subscripts 437; suite 683 passed / 10 skipped; golden 27 passed.

**Struggles / surprises:**
- **The deferred question was worth deferring.** `_polygon_item` is bound inside a `try/except` that guards a
  pyqtgraph version quirk — but the `except` branch assigns `_polygon_item = None`, so it is bound on every
  path. Promotion is safe, placed after the whole `Try` statement (found via `ast.Try.end_lineno`, not by
  eyeballing indentation). Had only the `try` branch bound it, `self._polygon_item` would have been an
  AttributeError that **`test_self_attrs_exist` cannot catch** — it looks for a static assignment, which
  exists. That guard's blind spot is conditional binding; noted here so it is not forgotten.
- Found that the tree golden's `Fit RMS: 2.21 µm (2.9 px) over 40 landmarks; worst 4.17 µm` is produced by
  `_refresh_fit_accuracy` at `targeting_window.py:4340`. So that method's output IS pinned — but the guard
  has never been mutation-tested, and a wrong pixel↔stage transform would silently move every acquisition
  target. It is now a leaf (its three deps landed in B2.27/B2.28) and is the next increment.

**Risks / left open:**
- **NEXT INCREMENT: `_refresh_fit_accuracy` (73 L).** Before converting: confirm the `Fit RMS` line is its
  only observable output, convert, then **mutation-test the tree golden** (e.g. perturb the RMS scale) to
  prove the guard is real. Its NEEDS: `_lm_row_widgets`, `lbl_fit_accuracy`, and in-method `_lmk` / `_np`.
  Check whether `_lm_row_widgets` is a mutate-in-place container before promoting it.
- Then `_update_corner_ui`, `_arm_landmark`, `_delete_landmark`, `_rebuild_landmark_table` (105 L) close the
  cluster, and a STEP-6 dual review is due on it.

## 2026-07-10 — B2.30: `_refresh_fit_accuracy` (the pixel↔stage fit readout), guard mutation-proved

**Landed:** `_refresh_fit_accuracy` → method (8 call sites rewired); +2 promotions.
`open()` 4241→4169; subscripts 437; suite 683 passed / 10 skipped; golden 27 passed.

**Struggles / surprises:**
- **"Pinned" is not "guarded".** The tree golden has contained `Fit RMS: 2.21 µm (2.9 px) over 40 landmarks`
  for a long time, so the output was pinned — but nobody had checked the golden would FAIL if the number were
  wrong. Mutation: inflate reported RMS by 5%, the size of error a mis-scaled pixel↔stage transform gives.
  Structural guards green; tree golden red. The guard is real. **Test the guard before trusting the pin.**
- My first mutation attempt was VACUOUS: the target line had moved (indentation 12→8) when the method was
  extracted, so `str.replace` no-opped and the golden "passed". The `assert OLD in s` caught it. Third time
  this session that assert has saved a false pass — it is now reflex.
- The ratchet caught a stale ceiling: I wrote 4172 from a pre-revert reading while the true value was 4169.
  Re-read `actual` AFTER the last edit, never before. (Second time; the guard fired both times.)
- `_lm_row_widgets` verified mutate-in-place (`.clear()`, index writes) with exactly one binding → safe
  identity seam. Fourth container of this shape (`_bc_vals`, `_lod_detail_region`, `_cell_fill_items`).

**Risks / left open:**
- Guarded: the REPORTED rms/worst/count for this session's 40 landmarks, via one golden string. The fit
  mathematics itself lives in `landmarks.py` / `landmark_fit.py` with its own unit tests; this method's
  µm↔px conversion and per-row residual assignment are covered only by that string. The "<3 landmarks" and
  "no stage coords" branches are never exercised (the fixture always has a complete fit).
- **NEXT INCREMENT:** `_update_corner_ui`, `_arm_landmark`, `_delete_landmark`, then `_rebuild_landmark_table`
  (105 L) closes the cluster — after which a **STEP-6 dual review of the landmark cluster is due**.

## 2026-07-10 — B2.31: CLOSED the landmark cluster (cycle broken; two guards caught two real mistakes)

**Landed:** `_update_corner_ui`, `_arm_landmark`, `_delete_landmark`, `_rebuild_landmark_table` → methods;
+2 promotions (`lbl_next_corner`, `_lm_table_l`). `open()` 4169→**4027**; subscripts 437; suite 685 passed /
10 skipped; golden 27 passed. The `_rebuild_landmark_table` cluster (13 closures, 284 L) is fully converted
across B2.27–B2.31.

**Struggles / surprises:**
- **The body-identity checker refused to certify, and it was RIGHT to.** `_rebuild_landmark_table` nests a
  documented per-row handler; when the outer closure drops 8→4 spaces, the INNER docstring's continuation
  lines re-indent too. `_normalize_docstring` only touched the outermost. Fixed at the cause: it now walks
  the whole subtree. Two new tests pin BOTH directions — nested reflow accepted, a real nested edit
  (`b + 1` → `b + 2`) still rejected, so the tolerance is not a hole.
- **Then the dangling-globals guard caught a genuine bug of mine.** `_update_corner_ui` reads
  `_lm_row_widgets`, which B2.30 had already promoted — so my NEEDS check reported nothing to promote and I
  passed no rewrite for it. Once the closure became a method the bare name was an unresolved global.
  **The promote-list is NOT the rewrite-list.** Every free var that is now an instance attribute must be in
  `rewrites`, whether or not this increment created it. Fixed by passing one shared `ATTRS` map to all four.
- Two guards, two different failure modes, both caught before commit. The tooling is now doing the work the
  eyeball used to fail at.
- A compound line (`_lm_table = QWidget(); _lm_table_l = QVBoxLayout(_lm_table)`) broke the promotion
  inserter: `ast.Assign.col_offset` is the column of the *statement*, mid-line, not the line's indent. Use
  the line's leading whitespace. (Third distinct promotion-placement trap after multi-line constructors and
  conditional `try/except` binding.)
- The 2-cycle `_delete_landmark ⇄ _rebuild_landmark_table` was broken exactly as B2.15 documented: convert
  the child with a forward `self._rebuild_landmark_table` rewrite; attributes resolve at call time and the
  sibling lands in the same commit.

**Risks / left open:**
- **STEP-6 DUAL REVIEW of the landmark cluster (B2.27–B2.31) is DUE** before further conversion. It is the
  most science-adjacent cluster in the file: the pixel↔stage transform behind every acquisition coordinate.
- **NEXT after the review:** `_restore_gates_and_overlays` (183 L, 7 closures) and `_restore_display`
  (378 L, 16 closures) are the remaining big ones; `_load_band_result` / `_apply_scan_from_path` stay
  blocked on the missing WITec / scan fixtures.

## 2026-07-10 — STEP-6 DUAL REVIEW of the landmark cluster (B2.27–B2.31), and its fix

**(A) Senior developer.** Read the landed code rather than the commit messages. Verified all 13 promotions
land after the full statement and bind the right object (including `_polygon_item` after the whole
`try/except`, and `_lm_table_l` after the whole compound line); `_lm_row_widgets` and the four plot items
are single-bound and mutated in place; the `_delete_landmark ⇄ _rebuild_landmark_table` cycle resolves
correctly at call time with zero leftover bare references; the in-method qtpy imports shadow nothing and no
module-level qtpy import was added; and `_normalize_docstrings` collapses whitespace only on docstring
constants, so a real wording change is still rejected. **No findings.**

**(B) Data scientist. ONE REAL, HIGH-CONSEQUENCE FINDING — pre-existing, not a refactor regression.**
`_lm_num` (`targeting_window.py:70`) matches only an ASCII hyphen-minus and an ASCII decimal point, then
falls through to "first integer run". Reproduced every case first-hand before acting:
`−636.1` (U+2212) → **`636.1`, sign dropped**; `8280,9` → `8280.0`; `1,234.5` → `234.5`; `8,280` → `8.0`;
`3.2e3` → `3.2`; `1.2.3` → `1.2`.

**Why it is dangerous, and why the existing safety nets miss it:** these are µm stage coordinates feeding
the pixel↔stage similarity fit. A *large* error trips the fit RMS and the >5 µm pre-run abort. A **small**
one (a lost 0.9 µm from a decimal comma) does not: it is absorbed into the least-squares fit and biases every
exported WITec target by a plausible amount, while the reported RMS still looks healthy. That is exactly the
failure mode this whole verification effort exists to prevent, and it was in the input path all along.

**Fixed as its own increment: refuse, do not guess.** Ambiguous text → `None`, which
`_lm_stage_from_fields` already maps to "drop this landmark" (visible in the table). Unicode minus/en dash/
em dash/hyphen normalised so a negative keeps its sign. Deliberately did NOT interpret `8280,9` as `8280.9`:
that needs the operator's locale, and guessing wrong writes a silent error. Six tests, one per hazard, each
naming the wrong value it used to return; the old `assert _lm_num("1,234") == 1.0` — self-described as
"documents (not endorses)" — is inverted. Mutation-proved (drop the dash translation → only the
unicode-minus test fails).

**B's second finding, logged not fixed:** every transform/acquisition guard (the `Fit RMS` and `532 nm`
golden strings, `transform_sig`'s 4-fixed-point application of the real transform, the hashed WITec export
coordinates) lives in `test_gui_golden.py`, which **skips unless `RAMAN_GUI_GOLDEN=1`**. The fast suite each
commit cites does not run them. Real safety net, but opt-in. New P3 item.

**Reconciliation.** A reviewed the change and found it clean; B reviewed the *domain* the change lives in and
found a live defect the change did not introduce. Third time this session the two lenses have not been
redundant. **A refactor review that only asks "did this diff break anything?" will never find the bug that
was already there** — and the person best placed to find it is the one who just spent five commits reading
that code.

**Risks / left open:**
- **Existing sessions:** landmarks already stored in a bundle were parsed under the old rules. If any were
  pasted with a Unicode minus, the stored value is wrong. Recorded in the notebook; cannot be detected from
  the data.
- **NEXT INCREMENT:** back to depgraph — `_restore_gates_and_overlays` (183 L, 7 closures) and
  `_restore_display` (378 L, 16 closures) are the remaining big clusters.

## 2026-07-10 — B2.32: `_load_band_results` (the bulk loader) — a pre-blessed golden as the before/after

**Landed:** `_load_band_results` → method; zero promotions (`cfg` → `self._cfg` only).
`open()` 4027→**3990** (below 4,000); subscripts 437; suite 690 passed / 10 skipped; golden 27 passed.

**Struggles / surprises:**
- **The blocker did not extend as far as I had assumed.** `_load_band_result` (per-band) is blocked on the
  missing WITec fixture. `_load_band_results` (BULK) is not: the `set_band_results` golden already clicks its
  button with the parser injected. **Re-check the blast radius of a logged blocker before letting it stop the
  next item** — I nearly skipped a 37-line conversion that was fully drivable.
- **A golden blessed at an earlier commit IS a before/after.** `set_band_results_fingerprint.json` was blessed
  at `1b84065` (B2.26), before this conversion. Running it unblessed compares the converted code against a
  fingerprint committed earlier — the same guarantee a `git worktree` run gives, at zero cost. Worth reaching
  for whenever the target is already covered by a scenario blessed before the change.
- Mutation chosen for consequence, not convenience: `self._set_band_results(res)` → `pass`. The loader still
  merges the files, writes `merged_per_cell_spectra.npz`, and logs success — while the analysis silently keeps
  the PREVIOUS session's spectra. Structural guards green; golden red.

**Risks / left open:**
- The WITec parsing branch is still injected away (`merge_band_results`), so it remains covered only by
  `test_pointlist_results.py` (25 tests). The `merged_per_cell_spectra.npz` the loader writes is produced
  during the golden run but its bytes are not fingerprinted — only the in-memory result reaching the analysis.
- `_load_band_result` and `_apply_scan_from_path` stay blocked on `data/targeting/fixtures/`.
- **NEXT INCREMENT:** depgraph top unblocked — `_apply_session` (914 L / 35 closures) is now the largest, and
  `_restore_display` (262 L / 9 closures) sits inside it. Take `_restore_display`'s leaves first.

## 2026-07-10 — B2.33: the eight display leaves of `_restore_display`

**Landed:** `_bc_target`, `_levels_for`, `_apply_levels`, `_apply_bc`, `_on_bc_target_changed`,
`_on_toggle_layers`, `_apply_view_flip`, `_apply_view_rot` → methods; +4 promotions (`bc_target_combo`,
`sld_bright`, `sld_contrast`, `_fl_item`). `open()` 3990→3929; subscripts 437; suite 690 passed / 10 skipped;
golden 27 passed.

**Struggles / surprises:**
- Applied B2.31's lesson BEFORE it could bite: built one shared `ATTRS` rewrite map from *all* free vars that
  are already instance attributes (`_bc_vals`, `_bf_item`, `_bf_detail`, `plot`, `tgl_bf`, `tgl_fl`), not just
  the four needing promotion. Zero dangling-globals failures across eight conversions.
- Checked, not assumed, that `_apply_view_flip` is display-only: it calls `vb.invertX/invertY`, and
  pyqtgraph's `mapSceneToView` handles inversion, so click→data coordinates (and hence acquisition targets)
  are unaffected.
- **The first mutation PASSED, and that was the interesting result.** Perturbing `m = mid - b*0.5*width` to
  `0.45*width` left the image golden green. Reason: the fixture session has `bc = {'bf': [0,0], ...}`, so
  `b == 0` for BF and the term vanishes. Perturbing `hi` instead (survives `b=c=0`) fails the golden. Then a
  third, isolating mutation: a 10% error applied to the **FL layer only** passes BOTH goldens — FL renders at
  38% opacity and the difference stays under `TOL_MEAN = 1.0`.
- So the measured boundary is: **BF display levels are guarded; FL display levels are not.** Confirmed there
  is no scientific consequence — `_on_compute_readouts` reads the raw plane `stack[idx]`, never display
  levels. Logged as a P3 item rather than left as a comfortable assumption. **A mutation that passes is data,
  not a relief: find out WHY before moving on.**
- The ratchet is now computed from `actual` in the same script that writes it, so a stale-guess ceiling
  cannot recur (it bit twice: B2.23, B2.30).

**Risks / left open:**
- FL-only display-level regressions are invisible to the golden (display only). P3 item added.
- **NEXT INCREMENT:** `_restore_display` itself (204 L) — the parent, now with all eight leaves converted.
  It reads the session's stored display dict, so a before/after via the pre-blessed static-tour goldens is
  the natural proof.

## 2026-07-10 — B2.34: `_restore_display` — the biggest single drop (3929 → 3727)

**Landed:** `_restore_display` → method; +3 promotions (`btn_flip_h`, `btn_flip_v`, `lbl_fb_status`);
one in-method `import numpy as _np`. `open()` 3929→**3727**; subscripts 437; suite 690 passed / 10 skipped;
golden 27 passed.

**Struggles / surprises:**
- Reused B2.32's technique: this method's ENTIRE observable output is the restored display, which the
  static-tour image + tree goldens pin — and those were blessed long before this change. Running them
  unblessed against the converted code is a genuine before/after, no worktree needed.
- Reused B2.33's `ATTRS` map discipline: 10 of the 14 free vars were ALREADY instance attributes and still
  had to be rewritten. Building the rewrite map from *free vars that are attributes*, not from *names needing
  promotion*, is now the standard step. Zero guard failures.
- Mutation: drop the restored `view_flip_h` (this session has the mirror ON). Structural guards green; the
  **image** golden fails. The **tree** golden does NOT — it records a QPushButton's `text`, not its
  `checked` state. Worth knowing: for toggle-state regressions the image golden is the only guard.

**Risks / left open:**
- `_restore_display` is one of `_apply_session`'s steps; `_apply_session` (now ~700 L) is the largest
  remaining closure and is next by depgraph, but it is mostly a sequence of `_restore_*` calls, so its own
  leaves (`_restore_gates_and_overlays`, `_restore_cells`, `_restore_fl`, …) are the real work.
- **NEXT INCREMENT:** depgraph → expect `_restore_gates_and_overlays` (183 L, 7 closures). It restores FL
  GATES, which decide which cells are acquired — treat as science: check whether the `save_session` /
  `compute_bands` goldens already pin the restored gate state before assuming the render covers it.

## 2026-07-10 — B2.35: `_restore_cells`

**Landed:** `_restore_cells` → method; zero promotions. `open()` 3727→3693; subscripts 437; suite 690 passed
/ 10 skipped; golden 27 passed.

**Struggles / surprises:**
- Nothing hard, but the verification is worth recording. Before assuming "restore is just plumbing", I checked
  what pins its output: the `save_session` golden hashes the bundled artifacts, and `compute_readouts` pins
  6,422 per-cell FL readouts — both blessed before this change. **Two independent goldens, two different
  code paths, both anchored on the same cell set.**
- Mutation chosen for consequence: drop ONE cell from the restored list. That is a cell that silently never
  gets acquired. Structural guards green; BOTH goldens red. A single-cell loss is caught.
- Also checked (rather than assumed) that the `save_session` golden already pins the full restored **gate**
  config — `artifacts.gates` carries every group's name/target/exclude/limit. So when
  `_restore_gates_and_overlays` is converted, that golden is already its before/after.

**Risks / left open:**
- `_restore_cells` also migrates pre-Phase-2 name-keyed FL readouts to channel ids. That migration branch is
  a no-op for this (already cid-keyed) session, so it is body-identical-proved but never executed under test.
  A legacy session fixture would be needed to exercise it.
- **NEXT INCREMENT:** `_restore_gates_and_overlays` (183 L, 7 closures). Its NEEDS list is large
  (`_redraw_include_polys`, `_redraw_region_polys`, `_refresh_blank_overlay`, `_refresh_scale_bar`,
  `_resync_layer_panel`, `_chk_scalebar`, `_sb_font`, `_sb_thick`, `_sb_um`) — convert those leaves first.

## 2026-07-10 — B2.36: the six overlay leaves of `_restore_gates_and_overlays`

**Landed:** `_resync_layer_panel`, `_refresh_blank_overlay`, `_redraw_include_polys`,
`_redraw_region_polys`, `_place_scalebar_text`, `_refresh_scale_bar` → methods; +6 promotions.
`open()` 3693→3598; subscripts 437; suite 690 passed / 10 skipped; golden 27 passed.

**Struggles / surprises:**
- **Fourth distinct promotion-placement trap.** For a MULTI-LINE constructor, `lines[end_lineno-1]` is the
  closing-paren line, whose indent is deeper — inserting with that indent is a syntax error. The correct rule
  is: take the indent from the statement's FIRST line (`n.lineno`), insert after its LAST (`n.end_lineno`).
  That one rule also covers compound lines. Traps so far: multi-line ctor (B2.21), conditional try/except
  binding (B2.29), compound line / `col_offset` (B2.31), end-line indent (here). **This belongs in a tool,
  not in my head — next increment.**
- **A mutation passed, and it was data, not relief (second time).** Drawing the scale bar 10% too long
  passes BOTH goldens. Not because the bar is hidden — the session has `visible: true, length_um: 50` — but
  because the image golden's tolerances are GLOBAL: `TOL_MEAN = 1.0` is a mean over the whole panel and
  `TOL_FRAC_GT25 = 0.001` allows ~0.1% of pixels to differ strongly. A 6-px bar lengthened ~14 px moves ~84
  pixels, under both thresholds.
- **This qualifies a claim I have made repeatedly.** "The image golden guards it" is true for changes that
  move a large fraction of the panel — the view flip (B2.34) and BF levels (B2.33) mutations both failed it,
  correctly. It is NOT true for localized overlays: scale bar, small markers, one cell outline. Logged as a
  P3 item with the fix (per-overlay JSON fingerprint, as `zoom_lod` already does for ImageItems).
- `bar_length_px`'s maths IS unit-tested (`test_scale_bar.py`); its *drawing* is not.

**Risks / left open:**
- **NEXT INCREMENT (tooling): a `promote()` helper in `tools/refactor/`** that inserts `self._x = x` after
  the statement, using the first line's indent, handling multi-line constructors, compound lines and
  `try/except` bindings — with tests for all four traps. Four hand-rolled failures is enough evidence.
- Then `_restore_gates_and_overlays` itself (88 L). It restores the FL GATES; the `save_session` golden
  already pins `artifacts.gates` (every group's name/target/exclude/limit) and was blessed before, so it is
  the before/after. Verified in B2.35.

## 2026-07-10 — TOOLING: `promote.py` — the promotion inserter, correct by construction

**Landed:** `tools/refactor/promote.py` + `src/test_promote.py` (14 tests). Suite 690→704 passed; golden 27.
No production code changed (`targeting_window.py` byte-identical).

**Struggles / surprises:**
- **Four hand-rolled failures was the evidence.** Each promotion trap cost a debugging detour and two cost a
  revert: multi-line ctor (B2.21), conditional try/except (B2.29), compound line / `col_offset` (B2.31),
  end-line indent (B2.36). The single correct rule: **indent from the statement's FIRST line, insert after
  its LAST**, treating the enclosing `Try` as the statement when the binding is conditional. Same pattern as
  `body_identity.py`: fix at the cause once the third repeat appears.
- The tool **refuses** rather than guesses, and both refusals matter:
  * one-branch `try/except` binding → `self._x` undefined on the other path. `test_self_attrs_exist`
    structurally cannot catch that (it looks for a static assignment, and one exists). This is that guard's
    blind spot, now enforced upstream.
  * a rebound name → the identity seam silently detaches `self._x` from the local.
- **A phantom refusal, found by replaying the real file.** Without scoping, `_assign_nodes` searched the whole
  module, so a name bound once in `open()` but reused as an unrelated local elsewhere looked "rebound".
  Added `scope="open"`. **Replaying history against a new tool is the cheapest way to find its bugs** — and it
  found one immediately.
- **Validation = replay.** `promote.plan(src, name, scope="open")` independently reproduces **all 23**
  hand-written promotions in the real file, line for line, including every trap shape; and refuses `_row` /
  `done`, which really are rebound. That is a stronger check than any fixture I would have invented.

**Risks / left open:**
- `promote.py` is not yet wired into `convert_closure.py`; it is a separate step called before conversion.
  Fine for now — promotion and conversion are distinct decisions.
- **NEXT INCREMENT:** `_restore_gates_and_overlays` itself (88 L). It restores the FL GATES; the
  `save_session` golden already pins `artifacts.gates` (every group's name/target/exclude/limit) and was
  blessed before, so it is the before/after. Use `promote.apply_many(..., scope="open")` for its promotions.

## 2026-07-10 — PIVOT + P0 DONE: per-session embedding cache

**Landed:** `session_io.current_session_key()` + `read_session` records the opening session before any
per-session path is requested; `_results_embcache_path()` names the file by that key. Six tests. **First
substantive checklist tick (2→3).** Suite 704→710 passed; golden 27 passed. No `open()` change.

**Why the pivot.** Herb asked whether we were making major progress or grinding on unimportant things. The
honest answer: the last ~8 increments were display plumbing — body-identity-proved, guarded, near-zero risk.
The three real bugs found this session (337 GB leak, stale-UMAP cache key, the Unicode-minus stage
coordinate) were all discovered *off* the plan, and the P0 list had gone untouched. So: P0s first.

**Struggles / surprises:**
- **The roadmap's own suggestion was wrong, and saying so is part of the work.** It proposed moving the cache
  into the session scratch dir. That dir is deleted at process exit, and this cache exists precisely so a
  5–30 s UMAP fit survives until the same session is reopened. Keying the FILENAME preserves that and still
  makes cross-session reuse impossible. Recorded the reasoning in the code and the notebook.
- **Ordering is the whole bug.** `read_session` must record the opening session BEFORE it calls the injected
  `results_embcache_path()`, or the restored cache lands under the PREVIOUS session's key — which is exactly
  the defect being fixed, reintroduced one line later. Pinned by
  `test_read_session_records_the_session_before_placing_the_cache`.
- A test of mine failed and the code was right: session B never calls the path callable (its zip has no
  cache), so `paths["b"]` was never set. The assertion had to be on the file B *would* resolve to. **When a
  new test fails, ask which of the two is wrong.**
- The `save_session` golden already pinned `results_emb_path: <present>`, so it doubled as a free end-to-end
  guard that the scoped path is still found on save. Checked before writing the change, not after.

**Risks / left open:**
- Orphaned copies of the old shared `results_embeddings_cache.npz` remain on disk. Unreadable now; not
  deleted, because silently removing files this app cannot prove it created is the mistake the scratch-dir
  sweep was carefully designed to avoid.
- **NEXT INCREMENT:** the remaining P0 — a tiny synthetic session fixture, which unblocks running the
  transform/acquisition goldens in CI (today they only run with `RAMAN_GUI_GOLDEN=1`, the dual-review
  finding). Then P3 `PCA(random_state=…)`, a one-line fix feeding an exported cell label.

## 2026-07-10 — P0: enforce `validate()` at the FL join (the highest-consequence path)

**Landed:** `art.validate_or_raise(...)` at both `explore_window` art-build sites; 5 tests. Suite 710→715
passed; golden 27 passed. Subscripts 437 (unchanged). `open()` untouched. **Box NOT ticked** — see below.

**Struggles / surprises:**
- **The roadmap's premise was stale, and only reading the code showed it.** The item said "FL isn't re-keyed
  by cell id; make FL align to obs order by construction." Both builders already do: the BF+FL path derives
  ids and every FL column from ONE iteration over `cells`; the Raman path joins FL by cell id into the
  spectra row order (the comment there even says so). **Before doing "wide blast radius" work, read whether
  it is still needed.** What was actually missing was ENFORCEMENT — `validate_or_raise` was called at exactly
  one of three build sites.
- **`validate()` compares lengths and keys, not order.** A permuted FL column has the right length and keys
  and is accepted. I pinned that with `test_validate_does_NOT_catch_a_reordered_fl_channel` rather than let
  the choke-point be mistaken for more than it is. Catching a reordering needs id-keyed FL = the AnnData
  `obs` migration (P2). Rewrote the item to say exactly what remains; did NOT tick it.
- **Mutation in the running app, not in a fixture.** Dropped one FL row at the Raman join: structural guards
  green, session load raised `DataModelError (explore_window: Raman + FL join)`. That is the difference
  between "the check exists" and "the check fires".
- **The metrics guard caught my comments.** My first draft explained the invariant using the literal text
  `art["fl"]`; `test_stringly_subscripts_do_not_grow` counts `art[` in comments too. Reworded the prose
  instead of raising the ceiling — the guard was right, the ceiling is a budget, not a target.

**Risks / left open:**
- Reordering remains undetectable by construction-independent means until FL is id-keyed (P2/AnnData).
- Raising inside `_apply` (a worker callback) aborts the session load. That is the intended "loud failure",
  but a user sees a traceback rather than a dialog. If a real session ever trips it, wrap with a status-bar
  error. Not speculatively added.
- **NEXT INCREMENT (bigger ticket, per Herb):** the remaining P0 — a tiny synthetic session fixture so the
  transform/acquisition goldens run in CI (today they need `RAMAN_GUI_GOLDEN=1` + a private bundle). That
  single fixture also unblocks the coverage-overlay golden and the `_apply_scan_from_path` proof.

## 2026-07-10 — TOOLING: retarget the toolchain at all three god-methods

**Landed:** `depgraph.py --file=…`, `convert_closure.convert(..., path=…, anchor=…)`, builder-name
detection (`main` for napari_explorer). `src/test_convert_closure.py` (6 tests). Suite 715→721 passed;
golden 27 passed. No production code changed.

**Why this, and not the last P0.** The remaining P0 asks for a *committed synthetic session fixture*. That
collides with two standing constraints: Herb's "do NOT build a synthetic test session; use the real
Save_Session_21", and the repo's own "backs up source code only — raw data and generated outputs are not
tracked". Rather than quietly break either, took the other big-ticket item: **audit risk #1 is that THREE
god-methods exist and only one has been touched.** The toolchain — depgraph, convert_closure, promote,
body_identity — was pinned to `targeting_window` by two constants and a hardcoded class name.

**Struggles / surprises:**
- **An ordering bug in my own patch, of exactly the kind I fixed this morning.** `_build()` read `SRC` before
  `--file=` was parsed, so the flag would have analysed the DEFAULT module while printing results as though
  they were the requested one — silently wrong, never crashing. Same shape as `read_session` needing to
  record the session before anything asks for a per-session path. Fixed and commented as such.
- **A heredoc `str.replace` silently no-opped** (escaping of `"\n"` through bash + Python). Two of five edits
  didn't apply and the file still hardcoded the anchor. Caught only because I re-read the file afterwards.
  **`assert OLD in s` before every scripted replace** — the fourth time that habit has paid this session.
- The generalization is genuinely small: `explore_window.ExploreWindow.open` has the identical shape
  (class → `open()` at 4 spaces → closures at 8). `napari_explorer.main` is module-level, so `_build` now
  finds the builder by name anywhere rather than under a hardcoded class.
- **Regression-proved the default:** `depgraph.py` with no args prints the identical targeting_window ranking.
  Retargeting a tool is exactly where you silently break the old path.

**Risks / left open:**
- `promote.py` already takes `scope=`; it reads source text passed in, so it needs no retargeting.
- **NEXT INCREMENT:** `explore_window._parse_scan` is top-ranked (13.3) but carries a `REMOVE-LATER(2026-07-05)`
  marker saying the pilot area-scan pipeline was superseded by banded results, and listing exactly what to
  delete. Per the mission's dead-code rule: **verify it is truly unreferenced, then DELETE it as the
  increment** — do not convert dead code into a clean method. If it is still live, convert it.
- After that, `napari_explorer._build_ask_widget` (816 L, yield/cost 81.6) is the single largest prize.

## 2026-07-10 — FALSE TICK found; 57 GUI-path prints converted to graded logs

**Landed:** all 57 `print()`s on the GUI app path → graded `_logger` calls (37 debug / 2 info / 14 warning /
4 error), message text byte-identical per site. `RAMAN_LOG_LEVEL` override in `app_logging`. `_logger`
hoisted above `_t_mark` in napari_explorer. New guard `src/test_no_bare_prints.py`. Suite 721→737 passed;
golden 27 passed. Checklist 3→2 ticked (a box was UNTICKED, correctly).

**The finding.** `- [x] Adopt app_logging … convert the 182 print()s` was ticked. It was false: 128
library-path prints remained, and `app_logging`'s own docstring says it "does NOT mass-rewrite the existing
prints". The box bundled two jobs; only the `except: pass` half had been done. **A lying checklist outranks
any code change — the loop plans against it.** Rewrote the item to state exactly what is done and what is not.

**Struggles / surprises:**
- **The adversarial audit earned its keep.** Two reviewers, one hunting under-grading and one over-grading.
  The over-grading pass returned an empty list (respectable). The under-grading pass found ONE real defect:
  `[session] display restore skipped` looks cosmetic, but its `try` guards the SOLE restore of
  `subtract_background` — the flag controlling mean-blank subtraction across the entire analysis — behind
  ~34 throwing widget calls. I verified it in the source before accepting. debug → warning.
- **That correction exposed a REAL LATENT BUG, not just a level mistake.** A science flag is restored inside
  a display-only `try`, positioned after the calls that can throw. Making the log loud is a mitigation, not a
  fix. **NEXT INCREMENT: hoist the `subtract_background` restore out of that try (or give it its own), and
  guard it.**
- **Two hazards a naive sweep would have shipped**, both predicted and then REPRODUCED before fixing:
  (1) `_t_mark` is called at module level (line 90) before `_logger` is bound (line 104) → converting its
  print gives `NameError`, but *only* with `RAMAN_STARTUP_TIMING=1`, so no test here would ever see it.
  (2) The root level is INFO, so all 37 `debug` messages emit NOTHING — they would have silently vanished
  from `app_log.txt`. Added `RAMAN_LOG_LEVEL`. **Converting a print to `debug` is a deletion unless you
  check the level.**
- **My own applier had the bug its own guard caught.** `_byte_cols_to_text(line, 0, col_offset)` returned
  `b[:0]` — an empty prefix — so indentation was dropped. The `ast.parse` check inside the applier refused
  to write. Fixed the helper. (Also: `ast` col_offsets are UTF-8 BYTE offsets, which matters in files
  containing µ / — / ✓.)
- Adding `_logger` to `embedding_cache` shifted its line numbers by +4 and stale-lined the plan; the applier
  asserted plan-vs-disk and aborted. Re-anchored by ordinal. **Line numbers are not identifiers.**

**Risks / left open:**
- 90 library-path prints remain in dual-use pipeline modules, ratcheted so they cannot grow. They need care,
  not a sweep: `preprocess._process_one` may run in a multiprocessing worker (parent logging config does not
  propagate); `segment_mosaic.prog` / `stitch_montage.prog` are progress callbacks whose stdout IS the UX.
- 10 `except: pass` handlers remain (embedding_cache 2, segment_mosaic 2, results_snapshot 3, stitch_montage
  1, targeting_window 1, napari_explorer 1). Not audited this increment.
- The 37 `debug` gradings are argued, not proved. A message mis-graded cosmetic is invisible to any test.
  The 11 whose loss would hurt are pinned by name.


## 2026-07-10 — REVIEW-FINDING FIX: subtract_background hoisted out of the display try

**Landed:** `TargetingWindow._restore_display_settings` extracted (`_restore_display` 203→159 L);
`subtract_background` restored before the display `try`; `DisplayState` docstring corrected;
`src/test_display_restore.py` (4 tests). Suite 737→753 passed; golden 27 passed. `open()` = 3,596 (untouched).

**Struggles / surprises:**
- **The golden is BLIND to this bug, and I proved it rather than assuming.** It pins
  `subtract_background: false`, which is also the dataclass default, so a restore that never runs is
  fingerprint-identical to one that succeeds. With the bug reintroduced: `save_session` golden PASSED, three
  of four new tests failed. This is [[feedback_guards_check_bindings_not_values]] again — **a golden that
  pins a value equal to the default proves nothing about the code that sets it.**
- **The root cause was a docstring.** `DisplayState` said "Display-only state: never touches the data or the
  coordinate math" while carrying a preprocessing flag. That sentence is almost certainly why someone put the
  restore inside the display `try`. Fixed the docstring and annotated the field. **A wrong comment is a
  latent bug with a delay fuse.**
- **`caplog` cannot see this app's logs.** `app_logging` sets `propagate = False` on the `raman` logger, so
  records never reach the root logger pytest listens on — the warnings printed visibly to stdout while
  `caplog.records` stayed empty. Wrote a fixture attaching a handler to the real logger. Worth knowing for
  every future logging test.
- Testing the real method needed no Qt: `object.__new__(TargetingWindow)` with only `_state` and `_bc_vals`
  set means `self._fl_color_combo` raises AttributeError partway through — which IS the failure being
  guarded. The control assertion (`view_flip_h` absent) proves the try actually blew up.
- Decided NOT to silently default the flag when the display block is unparseable: that is the same defect
  wearing a different hat. It is left as-is and logged with its consequence named.

**Risks / left open:**
- **No audit of the other session sub-blocks** for analysis-affecting values hiding under display-ish names.
  `DisplayState` was found only because its docstring pointed at it. Worth a sweep: gates, layer_display,
  scale_bar, focal_bands.
- This bug was never observed in a real session (it needs a widget call to raise during load), so no recorded
  result is known to be affected. Recorded in the notebook.
- **NEXT:** either that sweep, or resume decomposition — `explore_window.open()` (2,047 L) via the retargeted
  toolchain. Its top-ranked leaf `_parse_scan` is LIVE (called at 1704, gated on `st["scan_path"]`), not
  dead: deleting it is a session-format decision for Herb, not mine.

## 2026-07-10 — P3: seed the Results PCA + surface its silent failures

**Landed:** `random_state=42` at both PCA sites (`results_snapshot`, `napari_explorer`) via `_SEED`; three
`except: pass` → `warning` in `compute_snapshot`; docstring corrected; 6 tests. Suite 753→759 passed; golden
27 passed. `open()` untouched (3,596). Checklist P3 ticked.

**Why this, found how.** Sweeping for the `subtract_background` failure shape (analysis value treated as
cosmetic — see [[project_subtract_background_restore_bug]]) I scanned every `try` whose handler is `debug`
or `pass` for writes into `_state`/`st`/`art`. The `debug` hits were false alarms once read (`_load_dlg` is
a dialog handle; `st["flatfield"]` in `_lod_update` is a detail-tile correction array on the STITCH PLAN,
read at exactly one place — NOT the flat-field checkbox that drives the readout recompute; verified by
grep, not by the name). But the `except: pass` scan surfaced `results_snapshot.compute_snapshot`: three
silent handlers around the actual science, and PCA unseeded right beside them. Same function as the
unticked P3, so: one coherent increment.

**Struggles / surprises:**
- **A small fixture would have proved nothing.** PCA is deterministic unseeded on a small matrix (sklearn
  picks an exact solver); the randomized solver only kicks in at scale. Measured the threshold, used 600×120,
  and added `test_the_fixture_is_large_enough_to_use_the_randomized_solver` that asserts an UNSEEDED PCA on
  that matrix diverges — so shrinking the fixture fails loudly instead of silently disarming the guard.
- **The docstring lied, again.** "deterministic (PCA + KMeans random_state=42)" — only KMeans was. Second
  false reproducibility/analysis docstring in two days. Worth a habit: when a docstring asserts determinism
  or "display-only", check it against the code.
- **My appended test helper `_big_art` first shadowed the file's existing `_art`**, breaking 4 older tests
  (name collision on append). Renamed. Append-to-test-file needs a unique-name check, like scripted replaces
  need `assert OLD in s`.
- The golden could not have caught the PCA bug: it pins `cluster_kmeans3`'s hash, which was unchanged by
  seeding because the old unseeded run happened to produce identical labels on this dataset. Green golden,
  real bug — the new unit tests are what actually guard it.

**Risks / left open:**
- Residual ~1e-15 (BLAS reduction order) → reproducible per-machine, not bit-exact cross-machine. Documented
  in code. Not pursued: needs a pinned BLAS thread count, a deployment concern.
- 7 `except: pass` handlers remain in app modules (embedding_cache 2, segment_mosaic 2, napari 1, stitch 1,
  targeting `_redraw_corners` 1). Triaged this pass: all cosmetic or torch/CUDA-optional. Not converted.
- **NEXT:** resume decomposition. `explore_window.open()` = 2,047 L via the retargeted toolchain; leaf
  `_parse_scan` is LIVE, so convert (don't delete). Or `napari_explorer._build_ask_widget` (816 L).

## 2026-07-10 — STEP 6: dual review of the correctness cluster (cache-scope … PCA seed)

**Landed:** two-persona review (dev + data-scientist) with adversarial per-finding verification, run as a
workflow. 6 findings, 5 CONFIRMED / 1 REFUTED. Fixed the MAJOR: replaced the two string-grep choke-point
tests with AST placement guards + corrected 3 overclaiming comments in explore_window. Suite 759; golden 27.
`open()` untouched.

**Findings (verified against source):**
- **MAJOR [FIXED] test_explore_window** — the two choke-point tests asserted only that
  `validate_or_raise("...")` STRING is present (`inspect.getsource`), not that it runs after the `art["fl"]`
  population. A regression moving the call above the population validates empty art and passes. The header
  comment also claimed the golden proves loud-failure on a mis-sized FL — it does not (golden data is
  aligned; my earlier drop-one-FL-row mutation was a one-off, not committed). Fix: AST placement guards
  (`test_*_validates_AFTER_populating_fl`), mutation-proved (move call up → red; old grep stayed green);
  comment corrected. **Recurring sin: [[feedback_check_the_artifact_you_cite]] — I cited a golden proof that
  no committed test performs.**
- **MINOR [FIXED-as-comment] explore_window choke-point comments** — claimed the guard catches "reorders".
  It does not: `validate()` checks length + key-set, not order (pinned by
  `test_validate_does_NOT_catch_a_reordered_fl_channel`). Comments corrected to say exactly what raises.
- **MINOR [LOGGED] explore_window Raman+FL join UX** — a DataModelError raised at line ~1924 runs on the
  main thread AFTER `_ex_hide_busy()` and after the `payload is Exception` red-status branch, so it escapes
  the QueuedConnection slot (async) or is logged generically (sync), NOT surfaced as the "refuse + explain"
  red status the DataModelError docstring promises. Aligned-by-construction so it can't fire on real data;
  divergent handling is a design gap. **NEXT-INCREMENT candidate:** route it through the same red-status
  path as the worker-side validate.
- **NIT [LOGGED] _SEED not shared** — `results_snapshot._SEED = 42`, but `napari_explorer` (910, 1020) and
  `embedding_cache` (91, 95) hardcode bare `42`, coordinated only by a comment. All 42 today. **NEXT:**
  hoist one shared constant + a test asserting the seeds match.
- **NIT [LOGGED] session_io stale key on failed load** — `_current_session_path = path` is set
  unconditionally at the TOP of `read_session`, before the zip opens. A corrupt-zip/missing-manifest
  failure leaves the key pointing at the FAILED session while the prior one is still live; a later
  embedding-cache read/write then uses the wrong key. Correctness preserved by the in-file fingerprint (a
  mismatched entry can't be served) → only wasted recompute + a wrong-named file. **I independently spotted
  this before the review; the DS persona found it too.** **NEXT:** move the assignment after the manifest
  parses (the injected cache-path callable isn't used until ~line 532), or restore-on-failure.
- **REFUTED session_io docstring** — "no _state mutation" is still true: `_state` is this codebase's
  specific app-state object, which read_session never touches; `_current_session_path` is a different global
  documented where it is defined. Correct refutation.

**Struggles / surprises:**
- **`git checkout -- explore_window.py` to revert a mutation also wiped my two comment fixes** in the same
  file. Caught it (grep for the new comment returned 0), re-applied. Lesson: don't `git checkout` a whole
  file mid-increment when it holds un-committed work beyond the mutation; revert the mutation surgically.
- The placement guard is honest about fact #3 (a real misaligned FL reaching the guard at runtime is still
  unpinned by a committed test) rather than papering over it. Closing it needs the FL-marry step extracted
  from the nested closure to a module-level helper — a small refactor, logged.

**Risks / left open:** three confirmed findings above deferred to their own increments (UX, _SEED, stale
key). None is a live miscompute. Fact #3 (runtime raise unpinned) tracked.

## 2026-07-10 — REVIEW-FIX 1/3: roll back the session key on a failed load

**Landed:** `read_session` → wrapper (owns `_current_session_path`, rolls back on exception) + verbatim
`_read_session_impl`. 3 tests in test_session_scratch.py. Suite 759→762; golden 27. `open()` untouched.

**Struggles / surprises:**
- **The robust fix would have re-indented 340 lines** (wrap the whole body in try/except-reraise). Avoided
  that noisy, error-prone diff by keeping the body as a separate `_read_session_impl` and adding a 22-line
  wrapper — same exception safety, ~15-line diff, body byte-identical. **When exception-safety needs a try
  around a huge block, extract the block into a helper instead of re-indenting it.**
- Chose restore-on-failure over the reviewer's lighter "move the assignment after the manifest parse": the
  latter only covers corrupt-zip/missing-manifest, while restore-on-failure covers a raise ANYWHERE in the
  341-line read (decode, sub-dataset parse, cache restore). Robust over fast.
- Pinned the SUCCESS direction too (`test_a_successful_load_advances_the_session_key`), not just the
  rollback — a rollback that also fired on success would be silently wrong, and only a both-directions test
  catches that.

**Risks / left open:**
- Two dual-review findings still open, each its own next increment:
  1. **Raman+FL DataModelError UX** — the join's `validate_or_raise` runs on the main thread after
     `_ex_hide_busy()` and after the `payload is Exception` red-status branch, so a raise escapes the
     QueuedConnection slot (async) or logs generically (sync) instead of the "refuse + explain" red status.
  2. **`_SEED` not shared** — results_snapshot has `_SEED=42`; napari_explorer + embedding_cache hardcode
     bare 42. Hoist one shared constant + assert-equal test.
- The broader "read_session succeeds but the APPLY half later fails" case still advances the key (apply is
  in targeting_window, out of read_session's scope). Not in this finding; noted.

## 2026-07-10 — REVIEW-FIX 2/3: one shared analysis seed (analysis_seed.ANALYSIS_SEED)

**Landed:** new `src/analysis_seed.py` (`ANALYSIS_SEED = 42`); results_snapshot/embedding_cache/napari
now import it (6 call sites). `src/test_analysis_seed.py` (8 tests). Suite 762→770; golden 27 (cluster_kmeans3
sha unchanged). `open()` untouched.

**Struggles / surprises:**
- **Where to put the constant.** Neither pure module (results_snapshot, embedding_cache) imports the other,
  and coupling one to the other for a seed would be arbitrary. A dedicated one-constant module is the honest
  single-source-of-truth and avoids a cycle. Not over-engineering — the constant is load-bearing for
  reproducibility across three modules.
- **In-method import in napari_explorer**, matching its existing lazy-import discipline (embedding_cache and
  results_snapshot are also imported in-method there), so startup cost is unchanged.
- **The "no bare literal" guard is a legitimate string/AST-absence test**, not the weak presence test I
  criticised in the FL choke-point fix: here the DEFECT is the literal's presence, so asserting its absence
  (+ that the shared symbol is imported) directly pins the fix. Mutation-proved both directions.
- The value-pin (`== 42`) doubles as a tripwire: changing the seed is a notebook-worthy re-labelling of every
  cluster, not a silent tweak, so the test forces that decision to be deliberate.

**Risks / left open:**
- One dual-review finding remains: **Raman+FL DataModelError UX** — the join's validate raises on the main
  thread after `_ex_hide_busy()` and after the `payload is Exception` red-status branch, so it escapes the
  QueuedConnection slot (async) / logs generically (sync) instead of the clean red-status "refuse + explain".
  Aligned-by-construction so it can't fire on real data; next increment.
- After that finding: resume decomposition (`explore_window.open()` 2,051 L via the retargeted toolchain, or
  `napari_explorer._build_ask_widget` 816 L).

## 2026-07-10 — REVIEW-FIX 3/3: integrity errors route to red status (cluster cleared)

**Landed:** both explore_window validate sites (`_build_cells` BF+FL, `_apply` Raman+FL) now catch
`DataModelError` → red `lbl_status`, matching the worker-side ingest path. Structural guard added to
test_explore_window.py. Suite 770→772; golden 27. `open()` untouched. **All 3 dual-review findings cleared.**

**Struggles / surprises:**
- The finding named only the async `_apply` site, but `_build_cells` (sync) had the identical escape. Fixed
  BOTH for consistency — the same "marry FL + validate" pattern, same `lbl_status`/`_rds` in scope. Leaving
  one would just be a new deferred finding.
- **Test bug: `ast` used in a helper but imported only inside a SIBLING helper** → NameError, not an
  assertion. The handlers WERE detected correctly (routing works); the test just couldn't inspect them.
  Fixed with a local import. Lesson: a helper that walks AST needs its own `import ast`; don't rely on a
  sibling's local import.
- The guard is structural (validate is inside a try catching DataModelError whose handler touches
  lbl_status), honest about not rendering-testing the red status — same class as the placement guard. The
  runtime-render proof still needs the FL-marry helper extraction (fact #3, tracked).

**Risks / left open:**
- **Dual-review cluster is now fully cleared** (stale-key rollback, shared seed, integrity-error routing).
- Fact #3 from the placement-guard increment still stands: no committed test drives a REAL misaligned FL
  through the runtime path (needs the marry step extracted to a module-level helper). Small refactor, logged.
- **NEXT ITERATION: resume decomposition.** `explore_window.open()` = 2,051 L via the retargeted toolchain
  (top leaf `_parse_scan` is LIVE → convert, not delete), or `napari_explorer._build_ask_widget` (816 L).

## 2026-07-10 — B2.37: _load_band_result closure → method (decomposition resumed)

**Landed:** `TargetingWindow._load_band_result` (was a 77 L closure in open()). `[body-identity PROVED]`.
open() 3,596→3,518; MAX_FN_LINES 3598→3519; subscripts 437 (flat). Suite 772; golden 27.

**Struggles / surprises:**
- **Science-touching + fixture-blocked + nondeterministic all at once.** This closure merges band spectra
  into `band_results` (science), is driven only by a live-acquisition button the golden never reaches, needs
  a real WITec export the repo doesn't carry, AND stamps `datetime.now()`. So the STEP-3 before/after golden
  is not achievable, and the mission's own nondeterministic fallback applies: rely on body-identity +
  dangling + self-attrs guards + the golden render of the app. Documented the calibration honestly in the
  notebook rather than fake a proof. This is why _load_band_result sat at the top of depgraph for many
  iterations — it was treated as fully blocked; body-identity is the path through.
- **MAX_FN_LINES off-by-one.** My ast `end_lineno-lineno+1` said 3518; the metrics test's own counter said
  3519. Set the ceiling to the TEST's number (it's the source of truth for its own ratchet), still a ratchet
  down from 3598. Lesson: ratchet to the guard's measurement, not a parallel one.
- convert_closure handled it cleanly (leaf, no closure-deps); the only rewrite beyond the `_state` seam was
  `cfg`→`self._cfg`. The button-handler closure `_on_load_band_result` stays a closure and now calls
  `self._load_band_result` (it closes over open's `self`).

**Risks / left open:**
- **Runtime merge behaviour of `_load_band_result` is unpinned by any committed test** (fixture-blocked +
  timestamp-nondeterministic). Body-identity covers the refactor; a real WITec per-band export would let a
  future scenario fingerprint the merged spectra (timestamp field excluded). Standing ask to Herb.
- `_apply_scan_from_path` (next depgraph target, 67 L) is the SAME kind of blocker (reads a real scan). After
  it: `_mk_row` (32 L, clean UI) and `_restore_gates_and_overlays` (88 L) are unblocked.
- **NEXT:** continue open() decomposition; prefer the unblocked targets (`_mk_row`, `_restore_gates_and_overlays`)
  so progress isn't gated on the fixture, and revisit the band/scan loaders when the fixture lands.

## 2026-07-10 — B2.38: _mk_row closure → method (unblocked UI target)

**Landed:** `TargetingWindow._mk_row` (was a 32 L closure). `[body-identity PROVED]`; 5 call sites rewired.
open() 3,518→3,485; MAX_FN_LINES 3519→3486; subscripts 437 (flat). Suite 772; golden 27.

**Struggles / surprises:**
- **Deliberately skipped the #1 depgraph target `_apply_scan_from_path`** — verified (not assumed) it's
  blocked: the golden session has no scan (`manifest["scan"]` null, SESSION_LOG:790 + the `neither runs on
  reopen` comment at targeting_window:3792), so it's neither golden-covered nor drivable without a real
  scan.csv fixture. Same class as B2.37's `_load_band_result`. Logged; took the next unblocked.
- **`_ld_resyncers` was already an instance attribute** (promoted at 6917, local kept for the other
  closures). depgraph flags it as "promote-to-attr", but the right action was a REWRITE
  (`rewrites={'_ld_resyncers':'self._ld_resyncers'}`), not a second promotion — the promote-list ≠
  rewrite-list distinction. convert_closure rewrote it (and `_state`) inside the two NESTED closures too,
  which is the case that's bitten the body-identity checker before; it passed cleanly this time.
- MAX_FN_LINES: test counter = ast+1 again (ast 3485 → ceiling 3486). Set to the guard's own number.

**Risks / left open:**
- Two fixture-blocked science targets remain at/near the top: `_apply_scan_from_path` (scan) and
  `_load_band_result` runtime (band merge) — both need a real WITec export from Herb; standing ask.
- **NEXT unblocked depgraph targets:** `_restore_gates_and_overlays` (88 L, gates — check golden coverage
  first, gates ARE in the save_session golden), `_export_remaining` (31 L), `_place_or_remove_blank` (44 L).
- No dual review yet for the B2.37/B2.38 decomposition mini-cluster; both are body-identity-proved mechanical
  conversions. Will review once a few more form a coherent cluster.

## 2026-07-10 — B2.39: _restore_gates_and_overlays closure → method (golden-covered gates)

**Landed:** `TargetingWindow._restore_gates_and_overlays` (was 88 L). 4 new widget promotions
(_chk_scalebar/_sb_um/_sb_thick/_sb_font) + _btn_excl_nonuc (already promoted) as rewrites.
`[body-identity PROVED]`. open() 3,485→3,400; MAX_FN_LINES 3486→3401; subscripts 437 (flat). Suite 772;
golden 27. RESEARCH_NOTEBOOK entry (gates = science-adjacent).

**Struggles / surprises:**
- **The opposite of B2.37's blocker: this science-adjacent path IS golden-covered.** Verified (not assumed)
  the real session carries gates, region_polys, include_polys, blank_px, scale_bar, layer_display AND
  nucleus_cell_status — all PRESENT in save_session_fingerprint.json — so every branch of the restorer runs
  during the golden, and the unchanged fingerprint (incl. artifacts.gates) is a genuine before/after. Checked
  the artifact before claiming coverage ([[feedback_check_the_artifact_you_cite]]).
- **4 promotions this time, not 0-1.** Placed each `self._X = X` immediately after the widget's single-line
  creation, keeping the local for the surrounding config lines (same object). self-attrs guard green.
- Clean leaf conversion; the 5-widget rewrite + _state seam applied throughout, body-identity passed.

**Risks / left open:**
- `_apply_scan_from_path` (67 L) remains the #1 depgraph target and is still fixture-blocked (no scan in the
  golden session). Standing ask to Herb for a real scan.csv / band export.
- **NEXT unblocked:** `_export_remaining` (31 L), `_place_or_remove_blank` (44 L), `_commit_cell_draw` (72 L),
  `_commit_nuc_draw` (98 L). Prefer golden-covered ones.
- **DUAL REVIEW due soon:** B2.37/B2.38/B2.39 form a decomposition cluster (3 conversions). Will run the
  STEP-6 two-persona review on this cluster next iteration before continuing.

## 2026-07-10 — STEP 6: dual review of B2.37–B2.39 + structural wiring guard

**Landed:** dual review (dev + data-scientist, adversarial verify) of the 3-conversion cluster. 2 findings,
both CONFIRMED, neither a defect in the converted code. Added `src/test_band_load_wiring.py` (5 AST tests)
as the actionable fix. Suite 772→777; production byte-identical (golden unaffected). `open()` 3,400 (flat).

**Findings:**
- **NIT [no change] `_restore_gates_and_overlays(bundle, manifest, names, path)`** — unused manifest/names/path
  are deliberate: all 11 `_restore_*` helpers share the uniform 4-arg dispatch signature (call sites
  6781-6791). Renaming to `_x` would desync this one from its siblings. Reviewer agreed; left as-is.
- **MINOR [fixed-structurally] `_load_band_result` band-merge wiring untested at runtime** — CONFIRMED and
  decisively: the band-loader golden drives the PLURAL `_load_band_results` (bulk, no seed=/reader=), and
  monkeypatches `merge_band_results` with a signature that can't even accept the singular method's kwargs,
  so it structurally cannot exercise `_load_band_result`. Only `merge_band_results` math is unit-tested.
  Gap is PRE-EXISTING (closure had it) + fixture-blocked + timestamp-nondeterministic. **Fix:** structural
  AST guard pinning seed-from-band_results, reader-reuse, measured_ids union, _set_band_results commit, and
  bands_collected record. Mutation-proved: seed=None → red, drop reader= → red, measured_ids overwrite → red.

**Struggles / surprises:**
- **Mutations rewrote CRLF→LF** via python write_text, so `git status` showed targeting_window.py modified
  even though `git diff` was empty (autocrlf normalizes). `git checkout --` cleared the cosmetic flag; the
  content was already identical to HEAD. Confirm with `git diff` (content), not `git status` (which counts
  line-ending touches), when a revert should be a no-op.
- The structural guard is honest about being weaker than behavioural: it pins WIRING (which calls/kwargs
  exist), not RESULTS. That still catches the three named regressions; the fixture-backed runtime scenario
  remains the real follow-up ([[project research fixture blocker]]).

**Risks / left open:**
- Cluster review CLEAN — no code defects. `_load_band_result` runtime still fixture-blocked; now structurally
  guarded instead of body-identity-only.
- **NEXT:** resume decomposition — next unblocked depgraph targets `_export_remaining` (31 L),
  `_place_or_remove_blank` (44 L), `_commit_cell_draw` (72 L).

## 2026-07-10 — B2.40: _restore_labels closure → method (golden-covered leaf of _apply_session)

**Landed:** `TargetingWindow._restore_labels` (was 15 L). ZERO promotions. `[body-identity PROVED]`.
open() 3,400→3,384; MAX_FN_LINES 3401→3385; subscripts 437 (flat). Suite 777; golden 27. Notebook entry
(labels = segmentation, science-relevant).

**Struggles / surprises:**
- **Two top depgraph targets skipped as blocked, verified not assumed.** `_apply_scan_from_path` (67 L) and
  `_export_remaining` (31 L) both need scan-derived state absent from the golden session (`manifest["scan"]`,
  `["point_list"]`, `["measured_ids"]` all null — checked the fingerprint). `_export_remaining` WRITES WITec
  acquisition targets and is DETERMINISTIC, so — unlike the timestamp-nondeterministic `_load_band_result` —
  it does not qualify for the body-identity-only pass; the mission wants a real before/after, which needs
  `measured_ids`. Both logged blocked on the standing `data/targeting/fixtures/` ask.
- **Pivot paid off:** the `_apply_session` cluster (435 L, 18 closures) is the biggest GOLDEN-COVERED
  decomposition opportunity — its `_restore_*` leaves run during the save_session golden's load. `_restore_labels`
  is the cleanest (15 L, 0 promotions) and restores real segmentation present in the session.
- Confirmed labels/nucleus_mask/nucleus_manual_mask/nucleus_cell_status all PRESENT in the golden fingerprint
  before claiming coverage.

**Risks / left open:**
- `_apply_scan_from_path`, `_export_remaining`, `_load_band_result` runtime — all fixture-blocked. Standing ask.
- **NEXT unblocked (golden-covered `_apply_session` leaves):** `_restore_params` (27 L, acq params —
  strongly golden-pinned), `_restore_landmarks` (23 L, pixel→stage — acquisition-critical), `_restore_stitch`
  (10 L), `_restore_fl` (23 L, FL image). Prefer these — they decompose the 435 L cluster AND are golden-proven.

## 2026-07-10 — B2.41: _restore_landmarks closure → method (acquisition-critical, golden-covered)

**Landed:** `TargetingWindow._restore_landmarks` (was 23 L). `_lmk` module → in-method import (not a
promotion). `[body-identity PROVED]`; no self._lmk leak. open() 3,384→3,360; MAX_FN_LINES 3385→3361;
subscripts 437 (flat). Suite 777; golden 27. Notebook entry (pixel↔stage = acquisition-critical).

**Struggles / surprises:**
- **The one "promotion" was a MODULE, not a widget.** depgraph flags `_lmk` as "promote-to-attr / import";
  symtable showed it free (open-local `import landmarks as _lmk`), so the right move is inject an in-method
  import, NEVER `self._lmk` (the B2.25 lesson: a module belongs in an import). convert_closure's `imports=`
  param did it; verified `grep self._lmk` is empty afterward.
- Clean golden-covered leaf; `landmarks` present in the fingerprint so the restore path really runs.

**Risks / left open:**
- Fixture-blocked trio unchanged (`_apply_scan_from_path`, `_export_remaining`, `_load_band_result` runtime).
- **NEXT golden-covered `_apply_session` leaves:** `_restore_params` (27 L, acq params — but need to confirm
  the params are golden-pinned), `_restore_stitch` (10 L), `_restore_fl` (23 L, has closure-deps
  `_apply_fl_loaded`/`_refresh_fl_status` so those leaves come FIRST), `_restore_bf` (dep `_apply_bf_loaded`).
  Note the leaf-first order: `_apply_fl_loaded`/`_apply_bf_loaded`/`_refresh_fl_status` must convert before
  their parents.
- **DUAL REVIEW:** B2.40/B2.41 (+ future restore leaves) form a "session-restore leaf" cluster; review after
  a few more.

## 2026-07-10 — B2.42: _restore_params closure → method (acq params, round-trip golden)

**Landed:** `TargetingWindow._restore_params` (was 27 L). 9 acq widgets ALREADY promoted → rewrite-only.
`[body-identity PROVED]`. open() 3,360→3,332; MAX_FN_LINES 3361→3333; subscripts 437 (flat). Suite 777;
golden 27. Notebook entry (acq params = acquisition-critical).

**Struggles / surprises:**
- **All 9 widgets already instance attributes** (self._accum_spin etc., from the save-session increment), so
  depgraph's "promote-to-attr" list was really a REWRITE list. Passed all 9 as rewrites; no new promotions.
  Fourth time the promote≠rewrite distinction mattered ([[project_phase_b_progress]]).
- **Round-trip golden is the strongest before/after available without the fixture:** save_session LOADS
  (running _restore_params to push saved params into the spins) then SAVES (reading them back), and the
  fingerprint pins all 6 acq params. Unchanged fingerprint = restore proven output-identical.
- Carried forward the honest caveat: the golden pins param VALUES; the distinct-value binding probe (added
  in the save-session dual review) is what guards widget-swaps. This conversion didn't touch bindings.

**Risks / left open:**
- Fixture-blocked trio unchanged.
- **NEXT golden-covered leaves:** `_restore_stitch` (10 L — check if the single-TIFF session even has a
  stitch plan; may early-return, weak coverage but body-identity still holds), `_restore_fl` (23 L, deps
  `_apply_fl_loaded`+`_refresh_fl_status` FIRST), `_restore_bf` (dep `_apply_bf_loaded`). Then the dep leaves
  `_apply_fl_loaded`, `_apply_bf_loaded`, `_refresh_fl_status`, `_fl_lut`, `_make_overview`, `_show_fl_image`.
- **DUAL REVIEW:** B2.40/B2.41/B2.42 (the session-restore-leaf cluster) — review due after 1-2 more.

## 2026-07-10 — FIXTURE UNBLOCKED: real WITec band export committed (P3 item ticked)

**Landed:** `data/targeting/fixtures/{band_09_result.csv (663 KB, 10 cells), point_list_band_09.csv, README.md}`
(force-added past `data/` gitignore) + `src/test_band_fixture.py` (6 real-data tests). P3 fixture item ticked
(3→4 checked). Suite 777→783. open() 3,332 (flat — no production change this iteration).

**Struggles / surprises:**
- **Herb provided the fixture mid-iteration** — pivoted off the in-flight `_refresh_fl_status` conversion
  (nothing committed) to use it, since it unblocks 3 parked high-value targets and a checklist item.
- **Both files are one format-family.** `_load_band_result` AND `_apply_scan_from_path` both read the WITec
  per-point SPECTRA export (the 18 MB Acquired_* file); the header carries `c{cell}_p{pt}--Spectrum--…`
  columns. The 30 KB point_list_* is the `point_list_path` (targets, `c{cell}_p{pt}, x, y`). So ONE spectra
  file serves as both "band-result" and "scan"; the point list is the third needed input.
- **Point list ↔ band export cell sets matched exactly** (283 each, 100% overlap) — different column ORDER
  (band export in acquisition order c6245…, point list c739…) initially looked like a mismatch; verified the
  SETS are identical before trusting them.
- **Downsampled, not synthesized.** Kept 10 real cells × all points × all 1024 wn, values unchanged; dropped
  whole columns only. `data/` is gitignored → `git add -f`. Documented provenance in the README so it can't
  be mistaken for fabricated ([[feedback_working_style]] no-fabricated-values).
- Real-data tests caught nothing wrong — the reader/merge behave correctly on real spectra — but they REPLACE
  synthetic-only coverage with real coverage of the exact functions `_load_band_result` calls.

**Risks / left open:**
- **NEXT (now unblocked):** (1) `_apply_scan_from_path` conversion with a real before/after (worktree +
  drive the scan-load button with this fixture); (2) `_load_band_result` runtime golden scenario (the dual
  review's ask — drive it with the fixture, fingerprint merged spectra excluding band_timestamps);
  (3) the coverage-overlay golden (load a session WITH this scan → coverage path runs). Each its own increment.
- Fixture cells (739…798) are real segmentation ids from Save_Session_21, so they should match the session's
  labels for the coverage/merge drives — verify when wiring those scenarios.

## 2026-07-10 — BUG FIX: scan-coverage couldn't read real WITec scans (stale cell_ regex)

**Landed:** `pointlist_results.scan_measured_cell_ids` + `point_list_cell_ids` (canonical parse_point_name);
`_apply_scan_from_path` rewired to use them. 6 real-fixture tests. open() 3,332→3,326; MAX_FN_LINES
3333→3327; subscripts 437 (flat). Suite 783→788; golden 27. RESEARCH_NOTEBOOK entry (acquisition-critical).

**Struggles / surprises:**
- **The real fixture immediately exposed a live bug.** `_apply_scan_from_path`'s inline `cell[_]?0*(\d+)`
  regex matches ONLY legacy `cell_{id}`; the app exports `c{id}_p{k}` and WITec returns it, so a REAL scan
  → 0 measured cells → coverage view aborts. It survived because the golden session has no scan (the exact
  gap the fixture was meant to close). This is why real fixtures matter: a synthetic `cell_739` file would
  have "passed" and hidden the bug forever.
- **The canonical parser already existed** (`parse_point_name`, used by the band loader) — the scan path
  just wasn't using it. Extracted two thin pure helpers so the parse is tested and shared.
- Deliberate BEHAVIOR CHANGE (not body-identity): output goes nothing→correct for c-format, unchanged for
  legacy. Proved by unit tests + a control (old regex returns empty on the real header) + legacy regression.
  Not golden-covered (no scan in the golden) → the unit tests ARE the guard.

**Risks / left open:**
- **`_export_remaining` has the IDENTICAL stale regex** (`re.match(r"\s*cell[_]?0*(\d+)", row[0])`) — it
  would never drop a measured cell from a `c{id}_p{k}` point list, so "export remaining" would export ALL
  points. Same fix (`point_list_cell_ids` / per-row parse_point_name). **NEXT INCREMENT.**
- The `_apply_scan_from_path` → method conversion + a coverage golden (drive the scan-load with the fixture)
  are now both unblocked; sequence after the `_export_remaining` fix.
- **DUAL REVIEW:** this fix + the fixture commit form an "acquisition-correctness" mini-cluster; review after
  the `_export_remaining` fix.

## 2026-07-10 — BUG FIX: _export_remaining re-exported measured cells (stale cell_ regex, sibling)

**Landed:** `pointlist_results.remaining_point_list_rows` (canonical parse); `_export_remaining` rewired.
3 real-fixture tests. open() 3,326→3,325; MAX_FN_LINES 3327→3326; subscripts 437 (flat). Suite 788→791;
golden 27. RESEARCH_NOTEBOOK entry (writes acquisition targets).

**Struggles / surprises:**
- The identical stale-regex bug logged last increment. On `c{id}_p{k}` point lists the filter matched
  nothing → dropped nothing → "export remaining" re-exported ALL points (including measured). A real
  acquisition would re-visit already-done cells. Same canonical-parser fix.
- Extracted a pure generator (`remaining_point_list_rows`) so the FILTER is testable without the QFileDialog
  — same pattern as the scan-coverage fix's helpers. Tested on the real fixture + control + all-kept.
- **Grep found a THIRD stale instance:** `explore_window._parse_scan:568` (`_re.search(r"cell[_]?0*(\d+)")`).
  It's the pilot AREA-scan parser, already carrying a REMOVE-LATER marker (superseded by banded results).
  Same bug class, but the right move is a delete-or-fix decision, not a blind repair — logged, not touched.

**Risks / left open:**
- **`explore_window._parse_scan` stale regex** — decide next: verify it's truly dead (the REMOVE-LATER note
  says the pilot scan pipeline is superseded) → DELETE per the mission's dead-code rule; else fix it with the
  canonical parser. Its top-of-explore-depgraph rank was already flagged as REMOVE-LATER.
- The acquisition parse-bug pair (scan-coverage + export-remaining) is now fixed; a coverage golden driving
  the scan-load with the fixture, and the `_apply_scan_from_path`/`_export_remaining` → method conversions,
  are the unblocked follow-ups.
- **DUAL REVIEW due:** the fixture commit + the two parse fixes form an "acquisition-correctness" cluster —
  review after the _parse_scan decision.

## 2026-07-10 — STEP 6: dual review of acquisition cluster; fixed the vacuous mean test

**Landed:** fixed the vacuous `test_each_cell_mean_equals_the_mean_of_its_points` + added 2 gate-prefix
helper tests. Test-only. Suite 791→793; golden unaffected (no production change). open() 3,325 (flat).

**Review findings (7 confirmed, 0 refuted):**
- **MAJOR [FIXED] vacuous mean test** — `read_pointlist_result` returns a DICT {name: spectrum}; the test
  iterated it expecting tuples → `spec` always None → `by_cell` empty → `assert_allclose` never ran. The one
  real-data check of "per-cell = mean of sub-points" verified nothing. Fixed with `.items()` + count guards;
  mutation-proved (mean→sum → red). **My own test, the exact [[feedback_check_the_artifact_you_cite]]
  hazard.** Lesson: assert the loop populated something before the real assertion, or it can skip silently.
- **MINOR [FIXED] gate-prefix helper coverage** — no helper-level test drove `{group}c{id}_p{k}`
  (FL-gated exports). Behaviour was already correct (verified independently: live_c739_p0 → 739, blanks not
  dropped by kind-namespacing); added 2 tests to lock it.
- **MAJOR [DEFERRED] `explore_window._parse_scan:568`** — the THIRD copy of the stale `cell[_]?0*` regex,
  live-reachable (scan_path set → _build scan branch when band_results is None). Fails VISIBLY (empty Raman
  view / "0 measured cells"), NOT silent corruption — id+spectrum appended together so no mis-binding. Both
  personas: don't leave as-is. **NEXT INCREMENT:** fix via parse_point_name (3-line swap, mirrors the
  scan-coverage fix), OR delete the pilot branch per its REMOVE-LATER note (needs Herb's call on whether any
  pilot session carries scan_path without band_results). Fix is cheaper/lower-risk → lean fix.
- **NIT [DEFERRED] encoding** — `read_pointlist_result` uses latin-1; the new helpers + _apply_scan_from_path
  header read use default (cp1252 on Windows). ASCII headers today so low risk; align on latin-1.
- **NIT/PARTIAL [DEFERRED] fixture gitignore** — `data/` is gitignored with no `!data/targeting/fixtures/`
  negation; the 3 files are tracked (force-added) but future edits/additions under data/ won't auto-track.
  Add a negation rule for robustness.

**Risks / left open:** three deferred findings above, each a small next increment. `_parse_scan` is the only
one touching production behaviour; the other two are hygiene.

## 2026-07-10 — Last stale regex fixed: _parse_scan → parse_area_scan (fail-loud on multi-point)

**Landed:** `pointlist_results.parse_area_scan` + `MultiPointScanError`; `explore_window._parse_scan` reduced
to a thin wrapper. 5 tests. Suite 793→796; golden 27. open() 3,325 (flat); subscripts 437.

**Struggles / surprises:**
- **A naive regex fix would have been WORSE than the bug.** _parse_scan assumes one spectrum per cell;
  c{id}_p{k} → duplicate ids → silently-wrong per-cell analysis. So the right fix is NOT "make the regex
  canonical" — it's parse canonically AND raise on the multi-point format this reader can't represent. Read
  the data flow before "fixing"; the obvious fix can be a worse bug.
- **Extracted the dead-ish reader to a pure function** so it's testable (the closure was untestable). This
  also makes the eventual deletion a one-function removal. Verified the nm→shift formula is byte-identical to
  the inline one (full float precision) → legacy area-scan output unchanged; only the multi-point failure
  mode changed (empty view → clear raise).
- Not golden-covered (golden session has no scan) → unit tests are the guard, incl. a real-fixture raise and
  a legacy synthetic parse. Mutation-proved the multi-point guard.

**Risks / left open:**
- **Acquisition parse-bug family is now fully closed** (scan-coverage, export-remaining, area-scan). No live
  stale `cell_` regex remains in src.
- **Deletion of the pilot scan path** (per REMOVE-LATER) still deferred: entangles with scan_path session
  save/restore that coverage now uses. Needs (a) an audit of what scan_path is used for post-coverage-fix,
  (b) Herb's call on legacy pilot sessions. Logged as a Herb decision, not an autonomous delete.
- Two smaller dual-review nits still open: latin-1 encoding consistency; data/ gitignore negation for the
  fixture. Cheap next increments.
- **NEXT:** resume open() decomposition (golden-covered _apply_session leaves: _restore_stitch/_restore_fl),
  or knock out the two hygiene nits. The acquisition cluster is fully reviewed + fixed.

## 2026-07-10 — B2.43: _refresh_fl_status closure → method (FL leaf, golden-covered)

**Landed:** `TargetingWindow._refresh_fl_status` (was 14 L). Promoted `lbl_fl_status` (kept local, 8 uses).
`[body-identity PROVED]`; 4 call sites rewired. open() 3,325→3,311; MAX_FN_LINES 3326→3312; subscripts 437
(flat). Suite 796; golden 27.

**Struggles / surprises:**
- Clean leaf; only novelty was the promotion (lbl_fl_status not previously an instance attr). FL is present
  in the golden session, so `_refresh_fl_status` runs on load → genuinely golden-covered (display-only).
- Resumed the golden-covered `_apply_session` FL-restore chain. `_refresh_fl_status` is a dep of
  `_apply_fl_loaded` and `_restore_fl`; converting it leaf-first unblocks those.

**Risks / left open:**
- **NEXT FL-chain leaves:** `_fl_lut` (6 L), `_make_overview` (9 L), then `_apply_fl_loaded` (has deps
  `_rebuild_fl_rows`/`_refresh_fl_status`[done]/`_show_fl_image`), `_restore_fl` (deps `_apply_fl_loaded` +
  `_refresh_fl_status`[done]). Convert deps before parents.
- Two dual-review hygiene nits still open (latin-1 encoding; data/ gitignore negation) — cheap.
- The coverage-golden P3 item (drive the scan-load with the fixture) is now UNBLOCKED but not yet built — a
  larger increment; the scan-coverage fix is currently guarded by unit tests only.
- Deletion of the pilot scan path: Herb decision (scan_path save/restore entanglement).

## 2026-07-10 — DELETION: pilot area-scan Explore analysis removed (Herb-authorised)

**Landed:** deleted `explore_window._parse_scan` + `_build` scan branch (~100 L) + `pointlist_results`.
`parse_area_scan`/`MultiPointScanError` + 3 tests. `_build` → 2 branches (band results / cell dot plot).
Zero dangling refs. Suite 796→793; golden 27; subscripts 437→422; open() 3,311 (flat). RESEARCH_NOTEBOOK entry.

**Struggles / surprises:**
- **Herb authorised the deletion + asked the multi-spectra-per-cell question in the same message** — and
  those are the SAME concern: the pilot reader was the only one-spectrum-per-cell component. Verified in code
  that `merge_band_results` handles variable sub-points per cell (per-cell mean + retained per-point in
  art["point_spectra"]) before answering + deleting.
- **Scoped the deletion carefully vs the stale REMOVE-LATER note.** The note said also delete scan_path
  save/restore + the scan-load action. But `_apply_scan_from_path` (scan COVERAGE) now uses scan_path and is
  a distinct live feature (I fixed it for c-format today). So KEPT coverage + scan_path; removed only the
  pilot Explore ANALYSIS. Noted to Herb; if coverage should also go, it's a follow-up.
- Deletion of dead code that was extracted-to-a-pure-function yesterday (parse_area_scan) — the extraction
  was a reasonable stepping stone under the info at the time (deletion not yet authorised); now subsumed.
  Net: cleaner codebase, one fewer dead path.
- Golden unaffected (band session takes the band branch; scan branch was never golden-exercised — consistent
  with it being dead for the current workflow).

**Risks / left open:**
- Coverage overlay + scan_path retained — flagged to Herb as a possible further removal.
- Two dual-review hygiene nits still open (latin-1 encoding; data/ gitignore negation).
- The coverage-golden P3 item (drive scan-load with the fixture) still unbuilt; scan-coverage guarded by unit
  tests only.
- **NEXT:** resume open() decomposition (FL chain: `_fl_lut`, `_make_overview`, then `_apply_fl_loaded`/
  `_restore_fl`), or the two hygiene nits.

## 2026-07-10 — Closed the two dual-review hygiene nits (encoding + gitignore)

**Landed:** `encoding="latin-1"` on the 3 default-encoding WITec reads; `.gitignore` nested-negation so the
fixtures track. Hygiene only; no science change. Suite 793; golden 27; open() 3,311 (flat); subscripts 422.

**Struggles / surprises:**
- **The obvious gitignore negation is silently broken.** `data/` + `!data/targeting/fixtures/` does NOT
  re-include the fixtures — git can't re-include a path whose PARENT dir is excluded. Verified with a probe
  file (still ignored). The working pattern un-ignores each level: `data/* → !data/targeting/ →
  data/targeting/* → !data/targeting/fixtures/`. Re-verified: probe inside fixtures/ tracks; data/other.csv
  and data/subdir/x.csv stay ignored. **Test a gitignore rule, don't assume it works.**
- Encoding change is behaviour-identical for ASCII (all current WITec files); the fixture tests read the
  fixture through the changed helpers and pass unchanged. Golden unaffected (the 3 reads aren't on the
  session-load path).

**Risks / left open:**
- Acquisition cluster fully resolved (fixture + 3 parse fixes + pilot deletion + these 2 nits, all reviewed).
- Coverage overlay + scan_path retained after the pilot deletion — flagged to Herb as a possible further
  removal (awaiting his call).
- Coverage-golden P3 item (drive scan-load with the fixture) still unbuilt; scan-coverage guarded by unit
  tests only.
- **NEXT:** resume open() decomposition — FL chain leaves `_fl_lut` (lift `_FL_COLORS` to module scope; `_np`
  is an in-method import), `_make_overview`, then `_apply_fl_loaded`/`_restore_fl`.

## 2026-07-10 — B2.44: _fl_lut → method + _FL_COLORS lifted to module scope

**Landed:** `TargetingWindow._fl_lut` (was 6 L); `_FL_COLORS` lifted to module scope. `[body-identity
PROVED]`; 3 call sites rewired. open() 3,311→3,302; MAX_FN_LINES 3312→3303; subscripts 422 (flat). Suite
793; golden 27.

**Struggles / surprises:**
- **A "promotion" that was really a LIFT.** depgraph flagged `_FL_COLORS` + `_np` as promote-to-attr. But
  `_FL_COLORS` is a PURE constant (colour map) → lift to module scope (STEP-2), not self.-promote; `_np` is
  a module → in-method import. Neither is a widget promotion. Removed the open-local `_FL_COLORS` so both
  users (the method + the FL-combo loop) resolve to the one module constant.
- Clean golden-covered leaf; FL is present in the session so the LUT is applied on render.

**Risks / left open:**
- **NEXT FL leaves:** `_make_overview` (9 L), then `_apply_fl_loaded` (deps `_rebuild_fl_rows`,
  `_refresh_fl_status`[done], `_show_fl_image`) and `_restore_fl` (deps `_apply_fl_loaded` +
  `_refresh_fl_status`[done]). Convert deps before parents.
- Coverage-overlay removal awaiting Herb's call; coverage-golden P3 item still unbuilt.
- No dual review pending yet (B2.43/B2.44 are 2 clean body-identity leaves; review after a few more or at the
  cluster boundary).

## 2026-07-10 — B2.45: _make_overview → method (display-only downsample)

**Landed:** `TargetingWindow._make_overview` (was 9 L). `_np` in-method import; no rewrites. `[body-identity
PROVED]`; 2 call sites rewired. open() 3,302→3,292; MAX_FN_LINES 3303→3294; subscripts 422 (flat). Suite 793;
golden 27.

**Struggles / surprises:**
- MAX_FN_LINES off-by: my ast counted 3292, the metrics test counts 3294 (the +N offset varies 1–2, not
  constant). Set the ceiling to the TEST's number, still a ratchet down. Reminder: ratchet to the guard's
  own measurement, never a parallel count.
- Trivial clean leaf (pure numpy downsample, no state/widgets). display-only per its docstring.

**Risks / left open:**
- **NEXT FL leaves:** `_apply_fl_loaded` (deps `_rebuild_fl_rows`, `_refresh_fl_status`[done], `_show_fl_image`)
  and `_restore_fl` (deps `_apply_fl_loaded` + `_refresh_fl_status`[done]). `_show_fl_image` now has only
  `_fl_lut`[done] + `_make_overview`[done] as deps → it's convertible next. Then `_rebuild_fl_rows`, then the
  parents.
- Coverage-overlay removal + coverage-golden still awaiting Herb / unbuilt.
- **DUAL REVIEW:** B2.43/44/45 (FL-chain leaves) + the deletion + the 2 nits form a cluster; review due after
  1-2 more FL conversions or now. Will run it at the FL-cluster boundary.

## 2026-07-10 — B2.46: _show_fl_image → method + MILESTONE (open() no longer the longest fn)

**Landed:** `TargetingWindow._show_fl_image` (was 24 L). Rewrite-only (3 widgets already promoted); `_np`
in-method. `[body-identity PROVED]`; 2 call sites rewired. open() 3,292→3,267; subscripts 422 (flat). Suite
793; golden 27.

**MILESTONE:** open() (3,267) is now SHORTER than napari_explorer.main() (3,294). Since B2.0 open() has gone
7,279→3,267 (55% reduced). The metrics ceiling now tracks main() (the longest), not open() — so shrinking
open() further won't lower MAX_FN_LINES. Updated the ceiling comment to say so.

**Struggles / surprises:**
- **My promotion-state grep had a leading-underscore bug** (`self\._$w` with w=`_fl_item` searched
  `self.__fl_item`, double underscore → false "not promoted"). `_fl_item` WAS already promoted at 4445.
  Verified the actual self-attr assignments before converting. **Verify the grep, not just its output.**
- The metrics "grew to 3294" looked like a regression but was the milestone: main() (untouched) is now the
  longest. Investigated (top-3 longest) rather than blindly bumping the ceiling.

**Risks / left open:**
- **STRATEGIC:** open() is decomposed below main(). The mission's STEP-1 ("if open() still large, depgraph")
  still applies (open() at 3,267 is far larger than normal methods), but the OTHER two god-methods
  (napari_explorer.main 3,294; explore_window.open 1,938) are now comparable/larger. Continue open() for now
  (the toolchain + golden are proven on it), but main() is the emerging top target — the toolchain is already
  retargetable (`--file=`, `convert(path=)`).
- **NEXT FL leaves:** `_rebuild_fl_rows`, then `_apply_fl_loaded` (deps now all done: _rebuild_fl_rows,
  _refresh_fl_status, _show_fl_image), then `_restore_fl`.
- Coverage-overlay removal + coverage-golden still pending Herb / unbuilt.
- **DUAL REVIEW** due after the FL cluster (B2.43–46 + deletion + nits).

## 2026-07-10 — B2.47: _rebuild_fl_rows → method (FL channel-rows UI)

**Landed:** `TargetingWindow._rebuild_fl_rows` (was 29 L). Promoted `_fl_rows_layout`; 6 Qt classes →
in-method import. `[body-identity PROVED]`; 1 call site rewired. open() 3,267→3,238; subscripts 422 (flat).
Suite 793; golden 27.

**Struggles / surprises:**
- Textbook conversion: layout promoted, Qt widget classes injected as an in-method import (not promotions —
  never hoist Qt, preserves lazy-import startup), `self._open_gate_dialog` already a method. body-identity
  clean incl. the nested gate-button lambda.

**Risks / left open:**
- **`_apply_fl_loaded` is now convertible** — all its deps done (`_rebuild_fl_rows`, `_refresh_fl_status`,
  `_show_fl_image`). Then `_restore_fl` (deps `_apply_fl_loaded` + `_refresh_fl_status`, both then done).
  These two close the FL-restore chain.
- open() 3,238, no longer the longest fn (main 3,292). Metrics ceiling tracks main now.
- Coverage-overlay removal + coverage-golden still pending Herb / unbuilt.
- **DUAL REVIEW** due after the FL cluster completes (B2.43–47 + the pilot deletion + the 2 nits).

## 2026-07-10 — B2.48: _apply_fl_loaded → method (FL loader, gate-integrity preserved)

**Landed:** `TargetingWindow._apply_fl_loaded` (was 41 L). Promoted `_btn_rotate_fl`/`_btn_compute_readouts`;
4 already promoted → rewrites. `[body-identity PROVED]`; 3 call sites rewired. open() 3,238→3,198; subscripts
422 (flat). Suite 793; golden 27. Notebook entry (FL-gate integrity).

**Struggles / surprises:**
- Carries real data-integrity logic (drop stale gates/readouts on a NEW FL, since plane→stain mapping may
  change; restore keeps its gates). Body-identity guarantees it's byte-unchanged — the relocation can't alter
  the plane-index-vs-stain guard.
- Golden-covered via `_restore_fl` → `_apply_fl_loaded(clear_readouts=False)` on session load; golden green.

**Risks / left open:**
- **`_restore_fl` is the LAST leaf of the FL-restore chain** (its deps `_apply_fl_loaded`[done] +
  `_refresh_fl_status`[done] are converted). Converting it completes the FL cluster.
- open() 3,198, still not the longest (main 3,292).
- **DUAL REVIEW** due right after `_restore_fl` — the FL cluster (B2.43–48) + the pilot deletion + the 2 nits.
- Coverage-overlay removal + coverage-golden still pending Herb / unbuilt.

## 2026-07-10 — B2.49: _restore_fl → method — FL-restore chain COMPLETE

**Landed:** `TargetingWindow._restore_fl` (was 23 L). Zero promotions. `[body-identity PROVED]`; 1 call site
rewired. open() 3,198→3,174; subscripts 422 (flat). Suite 793; golden 27. Notebook entry.

**FL-restore sub-cluster COMPLETE (B2.43–B2.49):** _refresh_fl_status, _fl_lut, _make_overview,
_show_fl_image, _rebuild_fl_rows, _apply_fl_loaded, _restore_fl — all closures → methods. open() 3,332→3,174
across the cluster.

**Struggles / surprises:**
- Trivial clean leaf (zero promotions; app_state import already in-method). Restores gates via
  clear_readouts=False so the plane-vs-stain guard doesn't fire on restore — byte-identical, golden-covered.

**Risks / left open:**
- **DUAL REVIEW DUE NEXT ITERATION** — the FL-restore cluster (B2.43–49) + the pilot-scan deletion + the 2
  hygiene nits form a completed cluster. Run the two-persona review before more decomposition.
- After review: next depgraph targets on open() (still 3,174, not the longest — main 3,292). Or pivot toward
  napari_explorer.main() (now the biggest god-method) via the retargeted toolchain.
- Coverage-overlay removal + coverage-golden still pending Herb / unbuilt.

## 2026-07-10 — DUAL REVIEW of the FL-restore cluster + pilot deletion → 1 regression fixed

**Review scope:** the FL-restore cluster (B2.43–B2.49) + the pilot area-scan deletion + the 2 hygiene nits
(range `09b0005^..34fadf0`). Persona A (senior dev, diff lens) + Persona B (data scientist, domain lens).
Result: **3 confirmed findings, 0 refuted** — findings #1 and #2 are the SAME bug seen from both lenses.

**Finding #1/#2 (MAJOR, FIXED this increment) — Explore re-entry wipes in-progress FL gating on scan-loaded
sessions.** The pilot deletion removed `art["built_from"] = scan` from `_build()`, but left
`_maybe_autobuild`'s scan branch comparing the scan PATH against `built_from` (which `_build_cells` only ever
writes as a cells CONTENT TOKEN). Path != token is structurally always true → every Explore re-entry re-ran
`_build_cells()` → cleared `_groups`/`_gated`/selection. Since the FL gate decides which cells reach the
WITec point list, this could silently reset the acquisition target set. Both personas confirmed with exact
line numbers and framed it as a git-diff regression.
  - **Fix:** removed the vestigial scan branch; scan-loaded sessions fall through to the idempotent
    cells-token guard (`built_from != cells_content_token(cells)`). Re-entry with unchanged cells is now a
    no-op. `scan_path` no longer drives any Explore build (only the Targeting coverage overlay).
  - **Guards (mutation-proven):** `test_maybe_autobuild_does_not_key_a_build_on_the_scan_path` (AST: no
    `scan_path` constant in the method — comment mentioning it is invisible to the AST walk) +
    `test_maybe_autobuild_guards_the_cell_build_on_the_content_token`. Re-injecting the scan line → RED;
    removed → GREEN. Full suite 795 + golden 27 green.
  - **Left unproven:** end-to-end runtime gate-preservation on a real scan-only re-entry — the golden session
    carries banded results, so `_maybe_autobuild` takes the band branch and returns before this code. The
    structural guards pin the invariant; no committed test drives the scan-only path with a live gate. Would
    need a headless scenario that seeds `mosaic_cells` + a gate, no `band_results`, then calls autobuild
    twice and asserts the gate survives.

**Finding #3 (MINOR, DEFERRED to its own increment) — `_apply_fl_loaded`'s `clear_readouts=True` gate-drop
branch is untested.** On genuinely-new FL it drops stale readouts + id-keyed gates (the plane→stain guard),
but no headless test seeds `_state["mosaic_cells"][i]["fl"]` + `_state["fl"]["gates"]`, calls
`_apply_fl_loaded(res, clear_readouts=True)`, and asserts both cleared while `clear_readouts=False` preserves
them. Next increment: add + mutation-prove that behavioral test.

## 2026-07-10 — Dual-review finding #3 CLOSED: `_apply_fl_loaded` gate-drop now tested

Added two headless behavioral tests to `test_targeting_window.py` driving the real
`TargetingWindow._apply_fl_loaded` with a MagicMock as `self` (real `_state`/`_bc_vals` dicts so mutations
are observable; downstream widget calls auto-stubbed → robust against future call additions). The gate-drop
block runs before any widget touch, so it executes for real:
- `clear_readouts=True` (genuinely-new FL) → asserts every cell's stale `"fl"` readout is dropped AND the
  carried-over `_state["fl"]["gates"]` is reset to `{}` (the plane-index→stain guard: an old gate silently
  re-applied to a different stain would acquire the wrong cells).
- `clear_readouts=False` (session restore) → asserts both readouts and gates are PRESERVED.
Distinct sentinel values (111/222; `{"stainA": …}`), not the post-clear defaults, so the tests pin bindings
not coincidences. **Two-sided mutation proof:** `if clear_readouts` → `if False` reddens only the "drops"
test; → `if True` reddens only the "keeps" test; restored → both green. Full suite 797; golden unaffected
(zero app-source change — app is byte-identical to `ebb42ea`, already 27-green this session). **All three
dual-review findings from the FL-restore cluster are now resolved.**

## 2026-07-10 — B2.50: `_on_rotate_fl` (interactive FL 90° rotate) → method

**Landed:** `TargetingWindow._on_rotate_fl` (was a 31-L `open()` closure). Top of the depgraph ranking
(yield/cost 15.5, leaf, 1 promotion). One promotion `_flc` → in-method `import fl_channels as _flc` (module
alias, not a self-attr) so the nested `_rotate_fl` worker still resolves it; `_state` → `self._state` seam.
`[body-identity PROVED]`; 1 call site rewired (`btn_rotate_fl.clicked.connect(self._on_rotate_fl)`).
open() 3,174→3,142; subscripts 422 (flat); MAX_FN_LINES 3294 (unchanged — main() still the longest).
Suite 797; golden 27. Notebook entry (FL alignment is science-adjacent → honest calibration note).

**Struggles / surprises:**
- Trivial clean leaf. The nested `_on_done`/`_rotate_fl` inner functions relocate verbatim; injecting the
  `_flc` import at method top means both inner closures resolve it from the enclosing method scope.
- Metric-count gotcha re-confirmed: my ad-hoc `_state\[` regex read 451, but the guard uses `\b_state\[`
  (word boundary), which excludes names ending in `_state[` (e.g. `_fl_state[`) → authoritative 422. Always
  compute the ratchet with the TEST's own regex, not an approximation.

**Risks / left open:**
- The rotate *action* is a button click, not golden-driven; body-identity is the guarantee, the golden
  covers only the FL render path it feeds. Acceptable per the display/interaction proof recipe.
- open() 3,142, still not the longest (main 3,292). Next depgraph leaves: `_apply_scan_from_path` (15.2,
  BLOCKED-ish — writes/reads acquisition coverage, needs the real before/after), `_load_fl_async` (12.5),
  `_export_remaining` (10.0, writes WITec targets — deterministic, needs real before/after fingerprint).
- This is a NEW cluster start (post the FL-restore cluster which was reviewed + closed). A fresh dual review
  is due once this FL-interaction mini-cluster accumulates a few increments.

## 2026-07-10 — B2.51: `_load_fl_async` + `_read_fl_arrays` (interactive FL loader) → methods

**Landed:** the 2-closure FL-load cluster, converted leaf-first. `_read_fl_arrays` (Qt-free: tiff read →
single-stain max-collapse → rotate → validate; no `_state`, no `self`) and `_load_fl_async` (worker-thread
wrapper). Promotions `_flc`/`_np` → in-method imports on the leaf. Both `[body-identity PROVED]`; call sites
rewired (3 for the leaf incl. a by-value `read_fl_arrays=self._read_fl_arrays` kwarg into the session-load
helper; 1 for the wrapper). open() 3,142→3,090; subscripts 422 (flat); MAX_FN_LINES 3294 (main still longest).
Suite 797; golden 27. Notebook entry.

**Struggles / surprises:**
- Clean cluster. Nice property: the leaf `_read_fl_arrays` IS golden-covered — restore loads FL
  synchronously via `_restore_fl` → `_load_fl_from_path` → `_read_fl_arrays`, so the golden's rendered FL
  actually runs this code (not render-of-a-stored-array). The async wrapper is button-only, body-identity.

**BLOCKER LOGGED — `_apply_scan_from_path` (depgraph top, yield/cost 15.2) deferred, not skipped for ease.**
It derives `_state["measured_ids"]` (acquisition coverage — feeds `_export_remaining`, i.e. which cells still
need acquiring), so per the STEP-3 recipe it needs the real before/after fingerprint + a permanent golden.
But it early-returns unless the session has BOTH `labels` and a `point_list_path`, and the golden session
(Save_Session_21) has point_list = null (confirmed in prior fingerprint checks). So it cannot be
before/after-proven or golden-guarded until a PAIRED fixture exists: a session bundle carrying labels + a
point list whose cell ids overlap a scan-result fixture. Building that pairing IS the unbuilt P3 item
(CODEBASE_HEALTH line 254, "the coverage/cell-fill/exclusion-overlay path is exercised by no golden"). Plan:
do the coverage-golden fixture+scenario as its own focused increment (it unblocks `_apply_scan_from_path`,
`_export_remaining`, and the P3 box together), THEN convert the two scan closures with the before/after proof.
Meanwhile the clean unblocked FL/display leaves (`_load_fl_async` done here; `_place_or_remove_blank`,
`_update_acq_estimate`, etc.) keep open() shrinking.

**Risks / left open:**
- open() 3,090, still not the longest (main 3,292). New FL-interaction mini-cluster now spans B2.50–B2.51;
  a dual review is due once it reaches a natural cluster boundary (a couple more increments) or before any
  completion claim.

## 2026-07-10 — Coverage GUI-golden built (unblocks `_apply_scan_from_path`; P3 line ~254 → `[~]`)

**Landed:** a `coverage` scenario in `gui_capture.py` + `test_scenario_coverage_fingerprint` +
`test_coverage_actually_ran_the_scan_classification` (guard-the-guard). Drives the REAL "Load Raman scan
file…" button with the committed band-09 fixture (point list set on the session, QFileDialog patched to the
spectra export), so `_apply_scan_from_path` → `_show_coverage_image`/`_render_cell_fills`/`_refresh_cov_counts`
run for real — previously exercised by no golden (session has no scan → label stuck at `(no scan loaded)`).
Blessed `src/gui_golden/coverage_fingerprint.json`; re-ran unblessed → guards; **mutation-proved** (corrupt
the blessed label → fingerprint test fails vs the freshly-rendered real output). Full suite 797; full golden
27→29. No production change (pure test/golden addition); open() unchanged 3,090; subscripts 422.

**Struggles / surprises:**
- The golden suite is DOUBLE-gated: `RAMAN_GUI_GOLDEN=1` (else the whole module skips) AND `RAMAN_GUI_BLESS=1`
  to (re)generate. First bless attempt with only BLESS ran in 0.03s and wrote nothing — need BOTH env vars.
- `GOLDEN_DIR` is `src/gui_golden/`, not repo-root `gui_golden/`. The blessed json is untracked → `git
  checkout --` can't restore it after a mutation test; re-bless (~30s subprocess) to restore.
- `state["point_list_path"] = plist` reaches the live closure: `targeting_shared["state"]` IS the `_state`
  the closure reads, and AppState supports `__setitem__` (the closure itself writes `_state["measured_ids"]`).
- Determinism confirmed real, not luck: `Segmented, not targeted: 5267` = the session's 5277 cells − 10
  targeted, computed against the real labels; stable across runs (fixed bundle + fixed fixture).

**Risks / left open:**
- `_rerender_coverage` (excluded-cells toggle) still uncovered → item kept `[~]`, not `[x]`.
- **NEXT INCREMENT:** now that the coverage path is golden-guarded, convert `_apply_scan_from_path` (depgraph
  top, 15.2) with the real before/after fingerprint (worktree at pre-change commit, run the coverage scenario
  on both, diff). Then `_export_remaining` (also writes acquisition targets) similarly.
- Cell-fill PIXELS are produced but not pixel-compared (cross-machine flakiness) — the numeric tally is the
  durable guard; the frame png only proves it rendered without crashing.

## 2026-07-10 — B2.52: `_apply_scan_from_path` (Raman coverage classifier) → method

**Landed:** the depgraph-top target (yield/cost 15.2), unblocked last increment by the `coverage` golden.
Rewrites: `_state` seam + the two ALREADY-PROMOTED plot items `_cells_item`/`_blanks_item` (pass as rewrites,
not re-promote — they're `self._cells_item`/`self._blanks_item` from open() creation sites 4886/4894); `_np`
→ in-method numpy import (os/pointlist_results already in-body). `[body-identity PROVED]`; 2 call sites rewired
(session restore 6836 + the button 7562). open() 3,090→3,028; subscripts 422 (flat); MAX_FN_LINES 3294 (main
still longest). Suite 797; golden 29.

**Verification — the real before/after, done right:** this derives `measured_ids` (→ `_export_remaining` →
acquisition point list), so it needs output-identity. The `coverage` golden's fingerprint was blessed one
commit earlier (`37a08f7`) on the PRE-change code; re-running it unblessed after this conversion re-derives
the classification via the real button and still matches — so the committed golden IS the "before" and its
passing is the byte-identical diff. Cleaner than a throwaway worktree (which would recompute the exact
fingerprint already committed). Body-identity + the pinned golden together.

**Struggles / surprises:**
- Clean once unblocked. Confirmed `_cells_item`/`_blanks_item` were already instance attrs (grep) BEFORE
  converting → rewrite not re-promote (the recurring trap). Other closures (6382/6764 etc.) still use the
  bare open()-locals, untouched — correct, the local still exists for them.

**Risks / left open:**
- open() 3,028, still not the longest (main 3,292). `_export_remaining` (depgraph 10.0) is the natural next
  acquisition-writer — it WRITES a point_list.csv (not just derives), so it needs the worktree before/after
  on the WRITTEN FILE (SHA-256), and its own gui_capture scenario+golden (the `coverage` one only covers the
  read/classify side). Then `_place_or_remove_blank` (8.8), `_click_landmark` (8.7).
- FL-interaction mini-cluster (B2.50–B2.51) + this coverage work: a dual review is due at the next natural
  cluster boundary.

## 2026-07-10 — B2.53: `_on_exclude_no_nucleus` (exclude no-nucleus cells) → method + behavioural test

**Landed:** depgraph-top leaf (yield/cost 12.5). `_state` seam + already-promoted `_nuc_status` label as a
rewrite; no imports (`_logger` stays module-global). `[body-identity PROVED]`; 1 call site rewired. ALSO added
two headless behavioural tests (the handler had none) driving the real method with a mock self over a real
`_state`: pins no-nucleus→excluded(reason=no_nucleus), has-nucleus→untouched, already-excluded→reason NOT
clobbered; + the all-have-nucleus no-op. Mutation-proved (status-match flip; drop the not-excluded guard).
open() 3,028→3,003; subscripts 422 (flat). Suite 797→799; golden 29.

**Struggles / surprises:**
- **Repeated the git-checkout hazard AGAIN:** ran the mutation block with `git checkout -- targeting_window.py`
  to restore between mutations — but the B2.53 conversion was UNCOMMITTED, so the checkout reverted it to the
  closure form and the "restored" run failed (method gone). Re-applied the conversion, then re-did the
  mutation proof with a `cp` backup/restore instead of git checkout. LESSON (third time this session): for
  in-place mutation testing on uncommitted work, back up with `cp` and restore from that — NEVER
  `git checkout --`, which restores HEAD and silently drops the increment.
- Data-integrity handler but a pure flag-set → body-identity is the correctness proof; the new unit tests
  guard future changes. Not golden-driven (button click); noted in the notebook calibration.

**Risks / left open:**
- open() 3,003, still not the longest (main 3,292). Next: `_export_remaining` (depgraph 10.0) — WRITES a
  point_list.csv, needs worktree before/after on the written file (SHA-256) + its own export golden.
- FL-interaction + coverage + this exclusion work: a dual review is due at the next cluster boundary.

## 2026-07-10 — `export_remaining` GUI-golden built (unblocks the `_export_remaining` conversion next)

**Landed:** an `export_remaining` scenario in `gui_capture.py` + `test_scenario_export_remaining_fingerprint`
+ `test_export_remaining_actually_filtered_measured_cells` (guard-the-guard). Drives the REAL "Export
remaining targets…" button with the band-09 fixture in a partial-acquisition state (3 of 10 cells measured →
26 real remaining rows for 7 cells), patching `QFileDialog.getSaveFileName` to an out path. Pins the WRITTEN
file's SHA-256 + row count + remaining cell ids. Blessed `src/gui_golden/export_remaining_fingerprint.json`
(n_rows 26, remaining {760,763,780,783,785,787,798}). No production change; guard-only. open() unchanged 3,003;
subscripts 422.

**Verification — mutation-tested against the real historical regression:** reverting the production filter
`remaining_point_list_rows` to "drop nothing" (the old `cell_{id}`-regex behaviour that re-exported measured
points) fails BOTH the SHA fingerprint test and the guard-the-guard (measured_leaked_into_output becomes
[739,740,746]); restoring makes them pass. Used a `cp` backup/restore for the production mutation — NOT
`git checkout` (the lesson from B2.53). This golden is now the pinned pre-change "before" for the conversion.

**Struggles / surprises:**
- With the full fixture scan (all 10 cells measured) "remaining" is EMPTY → a degenerate golden. Fixed by
  simulating partial acquisition (measured = a 3-cell subset), which also exercises the row filter for real.
- The button is gated by `_refresh_cov_counts` (n_remaining>0); rather than thread the whole cov-args state,
  set measured_ids directly + `btn.setEnabled(True)`. The handler re-checks its own preconditions, so the
  writer runs faithfully; the enable gate is owned/tested elsewhere. Noted in the notebook calibration.

**Risks / left open:**
- **NEXT INCREMENT:** convert `_export_remaining` (depgraph top) — `_state` seam + `central`→`self._central`
  (already an instance attr) + `QFileDialog` in-method import; body-identity, then re-run this golden unblessed
  as the before/after. That completes the acquisition-writer pair (classify=B2.52, export=next).
- open() 3,003, still not the longest (main 3,292). Dual review due at the next cluster boundary.

## 2026-07-10 — B2.54: `_export_remaining` (resume-collection point-list writer) → method

**Landed:** the depgraph-top acquisition-file writer, unblocked last increment by the `export_remaining`
golden. `_state` seam + `central`→`self._central` (already an instance attr, used by other converted methods)
as a rewrite; `QFileDialog` → in-method import. `[body-identity PROVED]`; 1 call site rewired (the button
connect). open() 3,003→2,972 (below 3,000 now); subscripts 422 (flat). Suite 799; golden 31.

**Verification — file-level before/after (SHA-256):** the `export_remaining` golden's fingerprint was blessed
one commit earlier (`69755a2`) on the PRE-change closure, pinning the SHA-256 of the written point list.
Re-running it unblessed after this conversion re-writes the file via the real button and still matches (sha,
n_rows=26, remaining ids) → the acquisition file is byte-identical. The committed golden is the durable
"before"; this is the strongest proof tier (byte hash of the actual written target file).

**Struggles / surprises:**
- Dry-run print crashed on cp1252: the method body has `✓`/`→` (U+2713/2192) in an f-string; the tokenize
  edit is fine, only the console print choked. `PYTHONIOENCODING=utf-8` for the dry-run; the real conversion
  writes utf-8 and prints no body, so it's unaffected. (Convert-tool DRY-RUN of any unicode-bearing body
  needs `PYTHONIOENCODING=utf-8` on Windows.)
- Bare-ref grep noise: `_export_remaining\b` also matches `btn_export_remaining`/`_btn_export_remaining`/
  `_on_export_remaining` (substring). Used `(^|[^a-zA-Z0-9_.])_export_remaining\b` to confirm only the `def`
  is bare.

**Risks / left open:**
- open() 2,972, still not the longest (main 3,292). Acquisition-writer pair (classify B2.52 + export B2.54)
  DONE and both golden-guarded at the file level.
- **DUAL REVIEW now due** — this closes a coherent cluster: the FL-interaction leaves (B2.50–B2.51), the
  coverage classify (B2.52) + its golden, the no-nucleus exclusion (B2.53), and the export writer (B2.54) +
  its golden. Run the two-persona review of `048bbe9^..HEAD` before the next decomposition.

## 2026-07-10 — DUAL REVIEW of the B2.50–B2.54 cluster (range 0786090..HEAD)

Two independent personas reviewed the FL-interaction leaves + acquisition-writer pair + 2 new goldens.
**Both verdicts: essentially clean, NO shipping bug, body-identity holds.** Persona B (data scientist)
INDEPENDENTLY REPRODUCED both goldens from the fixtures — export_remaining SHA-256 `69f8b27…`, 26 rows, first
row `c760_p0,229.9950,3948.3369`, and the coverage id sets — all match the committed JSON exactly. Persona A
(senior dev) confirmed every call-site rewired (incl. the 2 non-button ones: session-restore
`self._apply_scan_from_path`, and `read_fl_arrays=self._read_fl_arrays` into `read_session`), all promoted
attrs identity-stable (never rebound), in-method imports semantically inert. Determinism confirmed sound
(verbatim CSV text not reparsed floats; file-driven row order; LF bytes; sorted ids; no timestamps).

Both converged on ONE real theme: **method-WIRING is unguarded on the paths no golden drives.**

- **Finding 1 (Persona B, MINOR — highest value, science-relevant):** the FL read/rotate methods
  (`_read_fl_arrays`, `_load_fl_async`, `_on_rotate_fl`) run under body-identity ONLY. The fl_channels
  primitives are unit-tested and `_apply_fl_loaded` has a behavioral test, but the WIRING in `_read_fl_arrays`
  — collapse-BEFORE-rotate order, pre-collapse `plane_peaks` capture, single-stain MAX-projection — is pinned
  by nothing. Since that intensity is what the FL gate thresholds on (→ which cells get acquired), a future
  edit that reorders/drops a step (rotate-before-collapse, mean-instead-of-max) would change acquisition and
  no test would go red. → FIX THIS AS THE NEXT INCREMENT (behavioral test of `_read_fl_arrays`).
- **Finding 2 (Persona A, MINOR):** the two `_on_exclude_no_nucleus` tests use a MagicMock `self`, which
  auto-stubs any attr — so a wiring typo (`self._nuc_status` / `self._show_mosaic_cells` / `_rerender_coverage`
  / `_invalidate_sample_pts_cache`) would still pass; no golden drives this handler either. Both reviewers
  independently confirmed the attrs/methods all EXIST (no bug). → strengthen later (spy the mock calls, or a
  structural check the referenced attrs are real instance attributes).
- **Finding 3 (NIT, both):** `_load_fl_async` carries an unused `threading` import — pre-existing, preserved
  by body-identity. Opportunistic cleanup (would need its own body-identity waiver since the method's already
  a method now).
- **Finding 4 (Persona B, NIT):** the `coverage` golden is symmetric (`measured_ids == target_ids`, "10/10,
  Remaining 0") so alone it can't catch a measured↔target swap and never hits the Remaining>0 branch;
  mitigated by `export_remaining`'s asymmetric subset, so the PAIR is fine.

**Resolution:** Finding 1 is the real, science-relevant gap → fix next as its own verified increment.
Findings 2 & 4 are guard-strength refinements (no bug) → queue behind. Finding 3 is a trivial NIT.

## 2026-07-10 — Dual-review Finding 1 FIXED: behavioural guard for `_read_fl_arrays` (FL-load wiring)

Added 3 headless tests pinning the FL-load pipeline's wiring (the intensity that gates acquisition): multi-
plane collapse by per-pixel MAX (bulk 20 not mean 15), per-plane peaks captured PRE-collapse, rotation
applied, single-plane → no peaks. Called unbound (self=None; the method uses no state) with
`fl_channels.load_fl_stack` patched and the real collapse/rotate/validate. Mutation-proved via cp backup:
mean-instead-of-max reddens the max test, skip-rotate reddens the rotation test. Test-only; no production
change. open() unchanged 2,972; subscripts 422. Suite 799→802; golden unaffected (app byte-identical to
38e0b10, already 31 green).

**Review status:** Finding 1 (the science-relevant gap) CLOSED. Remaining from the review, queued (no bug,
guard-strength only): Finding 2 (`_on_exclude_no_nucleus` MagicMock-self can't catch a wiring typo — the
same limitation applies to these FL tests, mitigated because the FL methods DO have body-identity + primitive
tests + now behaviour; a real-instance or call-spy check would close it); Finding 4 (coverage golden is
symmetric measured==target — add a Remaining>0 case). Finding 3 (unused `threading` import) is a NIT.

## 2026-07-10 — B2.55: `_redraw_region_inprog` (region-polygon in-progress redraw) → method (leaf 1/3)

**Landed:** first leaf of the top depgraph cluster `_commit_region_polygon` (region-gate drawing). Display-only
helper. Promoted 3 shared drawing objects at creation (`_region_inprog` vertex buffer [kept local — shared by
~14 closures], `_region_draw_dots`, `_region_draw_line` [used only here]); `_state` seam. `[body-identity
PROVED]`; **16 call sites rewired** (invoked from every polygon interaction handler). open() 2,972→2,966;
subscripts 422 (flat). Suite 802; golden 31.

**Struggles / surprises:**
- Big fan-out: `_redraw_region_inprog` is called from 16 sites across many still-closures; the tool rewired
  all to `self.` and each caller already captures `self`, so no breakage. self-attrs-exist guard confirms the
  3 promotions.
- `_region_inprog` is a mutate-in-place dict shared by the whole polygon subsystem → promote + KEEP local
  (the pattern for shared buffers), so the not-yet-converted closures keep the same object.

**Risks / left open:**
- **Cluster leaves 2/3 remain:** `_append_region_log` (writes the exclusions_log.csv audit trail — an
  ACQUISITION/science path; needs its output guarded) and `_commit_region_polygon` (adds an exclude region →
  `_recompute_spatial_gates` re-gates cells → data integrity). The exclude_cell golden fingerprints the audit
  log for a manual click but NOT for a region-polygon action. Before converting `_commit_region_polygon`,
  consider a region-exclusion gui_capture scenario (drive the polygon-draw + double-click-close) so its
  gate/audit output is guarded like coverage/export were — OR confirm body-identity + the exclude_cell
  audit-log golden is enough. Log the decision when reached.
- open() 2,966, still not the longest (main 3,292).

## 2026-07-10 — B2.56: `_append_region_log` (region-gate audit-trail writer) → method + test (leaf 2/3)

**Landed:** second leaf of the region cluster. Clean leaf (0 promotions; helpers `_exclusions_log_path`/
`_exclusion_log_now`/`_exclusion_log_user` are module-level, `_ensure_exclusion_log` already a method).
`[body-identity PROVED]`; 4 call sites rewired. Added 2 behavioural tests (mock self + temp log, det helpers):
bbox-note row content/columns, and plain note when no verts; mutation-proved (disable bbox branch; shift note
column). open() 2,966→2,945; subscripts 422 (flat). Suite 802→804; golden 31.

**Struggles / surprises:**
- Clean. The audit writer is a provenance path with NO golden (region draws aren't golden-driven), so the new
  unit tests are the guard — same treatment as `_on_exclude_no_nucleus` (B2.53).

**Risks / left open:**
- **Cluster leaf 3/3: `_commit_region_polygon`** — the science parent. It appends to `_state["region_polys"]`,
  calls `self._recompute_spatial_gates()` (re-gates which cells are excluded) and `self._append_region_log`.
  Its deps (`_redraw_region_inprog` B2.55, `_append_region_log` B2.56) are now methods, so it's convertible.
  DECISION for next iteration: it re-gates cells (data integrity) but the conversion is body-identity and the
  gating math lives in `_recompute_spatial_gates` (unchanged, separately tested). A region-draw gui_capture
  scenario would be the strongest guard but is a big lift (drive polygon vertex-appends + double-click-close);
  weigh body-identity + a behavioural test of `_commit_region_polygon` (assert it appends the poly + calls
  recompute) vs. the full scenario. Log the choice when taken.
- open() 2,945, still not the longest (main 3,292).

## 2026-07-10 — B2.57: `_commit_region_polygon` (region-gate commit) → method + 3 tests — REGION CLUSTER DONE

**Landed:** the science parent (leaf 3/3). Now a clean leaf (deps already methods). `_region_inprog` rewrite
(promoted in B2.55) + `_state` seam. `[body-identity PROVED]`; 1 call site rewired. Added 3 behavioural tests
of THIS method's logic (the gating math is in `_recompute_spatial_gates`, unchanged/tested): valid ≥3-vert
polygon → appended + re-gates (spy) + logged; <3-vert → rejected (no record/regate/log); double-click
close-vertex dropped. Mutation-proved (weaken ≥3 guard → reject test red; disable de-dup → close-vertex test
red). open() 2,945→2,919; subscripts 422 (flat). Suite 804→807; golden 31.

**Struggles / surprises:**
- Mutation anchors matched TWICE → there is a **parallel `_commit_include_polygon`** (include-region) with the
  identical guard/de-dup shape. Used region-specific multi-line anchors (the "Region polygon needs…" message /
  the `self._region_inprog["verts"] = []` line) to isolate. The include-polygon trio
  (`_commit_include_polygon` + its redraw/log) is a near-identical FUTURE cluster — depgraph had it at 8.3.

**Risks / left open:**
- **REGION-GATE CLUSTER COMPLETE (B2.55–B2.57)** → a DUAL REVIEW is due next iteration before more decomposition
  (per STEP 6, after every cluster). Review range roughly `1a15112^^..HEAD` (the 3 region commits).
- open() 2,919, still not the longest (main 3,292). Next clusters: `_place_or_remove_blank` (8.8),
  `_click_landmark` (8.7), the include-polygon trio (8.3), `_commit_nuc_draw` (8.2).

## 2026-07-10 — DUAL REVIEW of the region-gate cluster (B2.55–B2.57, range 493c261..HEAD)

Two personas. **Both: conversion CLEAN, NO blocking findings, body-identity holds, tests non-vacuous.** Both
independently verified: all call sites self-qualified (16 redraw + 1 commit + 4 append; zero dangling), the 3
promotions bind the SAME object (kept as locals; `_region_inprog` only key-mutated, never rebound), and the
9-column audit row aligns with `exclusion_log.HEADER` (note→col 5, user→col 8). No float/ordering hazard
(bbox `:.0f` is cosmetic; stored `region_polys` verts keep full precision).

**ONE real finding (data-scientist, MINOR) — the region-gate path is guarded only in pieces:**
`_recompute_spatial_gates` (the actual per-cell exclude COMPOSITION — manual/no_nucleus precedence, the
include∧exclude combine, `excl_reason=region/outside_include` bookkeeping, idempotent re-include) has NO
direct test. My `_commit_region_polygon` test STUBS it (MagicMock), so it proves the connection FIRES but not
that re-gating excludes the RIGHT cells. Only the primitive `fl_channels.cells_in_polygon` is tested
(test_fl_channels.py). AND my test comment's "the gating math is in _recompute_spatial_gates (separately
tested)" is FALSE — the composition is untested ([[feedback_check_the_artifact_you_cite]]). Not a regression
(the method is untouched, diff is net-additive), but a precedence/sign edit would silently change the
excluded set — which drops cells from acquisition AND all analysis — with no test going red.
→ **NEXT INCREMENT: add a behavioural test of `_recompute_spatial_gates` (real cells + a real polygon,
assert the exact excluded set + excl_reason + precedence) AND correct the false comment.**

**NITs (queued, no bug):** (both) the `_append_region_log` tests mock `_ensure_exclusion_log` so pin row
content but not column-alignment vs HEADER — could let it write the real header and assert against
`exclusion_log.HEADER`. (senior dev) `_commit_include_polygon`/`_clear_include_polys` are genuine
near-duplicates of the region variants — a future consolidation (and the next depgraph cluster ~8.3 anyway).

## 2026-07-10 — Region-review finding FIXED: behavioural test for `_recompute_spatial_gates` composition

Added 2 tests pinning the per-cell exclude composition (the review's one real finding): region-over-include
precedence, outside-include rule, manual/no_nucleus persistence, stale-reason recompute, idempotent
re-include on gate clear. Controlled containment via the tested `cells_in_polygon` primitive. Also CORRECTED
the false "separately tested" comment in the B2.57 region-commit test to point at these. Mutation-proved
(drop the precedence skip → both red; flip the outside-include sign → composition red). Test+comment only;
no production change. open() unchanged 2,919; subscripts 422. Suite 807→809; golden unaffected.

**Region-gate cluster fully closed:** geometry primitive (test_fl_channels), composition (this), commit
wiring (B2.57), audit writer (B2.56) all tested. Review NITs still queued (no bug): audit-row column-alignment
vs HEADER; the `_commit_include_polygon` near-duplicate (next depgraph cluster ~8.3 anyway).

**Next:** back to decomposition — depgraph top (`_place_or_remove_blank` 8.8 / `_click_landmark` 8.7 / the
include-polygon trio 8.3). open() 2,919, still not the longest (main 3,292).

## 2026-07-10 — B2.58: `_draw_cell_selection` + `_resync_after_cell_edit` (cell-edit resync) → methods

**Landed:** the 2-closure cell-edit resync cluster (depgraph top, 11.0), leaf-first. `_draw_cell_selection`
(display; promoted `_cell_sel_item`, used only there) + `_resync_after_cell_edit` (orchestrator: rebuild
labels from outlines → invalidate cache → recompute gates → redraw). `_state` seam; `outlines_to_labels`
already in-method. Both `[body-identity PROVED]`; 5 call sites rewired (3 leaf + 2 parent). open() 2,919→2,885;
subscripts 422 (flat). Suite 809; golden 31.

**Struggles / surprises:**
- Clean. `_resync_after_cell_edit` is data-integrity-adjacent (rebuilds labels → FL readouts/coverage; reruns
  gate recompute) but pure orchestration → body-identity; its two science steps are covered separately
  (`outlines_to_labels` in test_fl_channels/test_cell_geometry; the gate recompute by the composition tests
  from the last increment). Not golden-driven (cell edits aren't in the golden) — noted in notebook.

**Risks / left open:**
- open() 2,885, still not the longest (main 3,292). Next depgraph: `_commit_include_polygon` (11.0 — the
  near-duplicate of the region commit the review flagged; my composition tests already cover its
  outside_include gating), `_commit_cell_draw` (10.7), `_commit_nuc_draw` (10.0).
- The cell-EDITING cluster (draw/redraw/delete cell + nucleus) is a broader family; when it completes a dual
  review is due.

## 2026-07-10 — B2.59: `_commit_include_polygon` (include-region commit) → method + 3 tests

**Landed:** depgraph-top (11.0). The near-twin of `_commit_region_polygon` (B2.57) the region review flagged
as duplication — now converted, closing that loop. Clean leaf; `_region_inprog` rewrite (shared buffer,
promoted in B2.55) + `_state` seam. `[body-identity PROVED]`; 1 call site rewired. Added 3 mutation-proved
behavioural tests mirroring the region-commit ones (valid ≥3-vert appends to include_polys + regates + logs
include_region_added; <3 rejected; double-click de-dup); the outside_include gating is already covered by the
composition tests. open() 2,885→2,862; subscripts 422 (flat). Suite 809→812; golden 31.

**Struggles / surprises:**
- Mutation anchors: the de-dup block is byte-identical to the region twin EXCEPT the include version carries a
  `# drop the double-click's extra pt` inline comment (region's doesn't), so that comment made the block
  unique. The `<3` guard was isolated by its "Include polygon needs…" message. (Same 2-occurrence hazard as
  B2.57 — always anchor mutations on a target-unique line.)

**Risks / left open:**
- open() 2,862, still not the longest (main 3,292). The include/region commit PAIR is now done + symmetrically
  tested; `_clear_include_polys`/`_clear_region_polys` (the clear handlers) remain as closures but are trivial.
  Next depgraph: `_commit_cell_draw` (10.3), `_commit_nuc_draw` (10.0), `_place_or_remove_blank` (8.8).
- The cell/nucleus-DRAW editing family is the next big vein; a dual review is due when it completes.

## 2026-07-10 — B2.60: `_commit_cell_draw` (manual cell-draw commit) → method + 3 tests

**Landed:** depgraph-top (10.3), cell-editing family. Commits a hand-drawn cell to mosaic_cells (add or
redraw). `_region_inprog` rewrite (shared buffer) + `_state` seam + `import cell_edit as _ce` in-method.
`[body-identity PROVED]`; 1 call site rewired. Added 3 mutation-proved behavioural tests using the REAL
cell_edit geometry: new draw appends a manual cell + selects it + resyncs; <3 rejected; redraw purpose edits
the selected cell in place. open() 2,862→2,830; subscripts 422 (flat). Suite 812→815; golden 31.

**Struggles / surprises:**
- `_ce` was a captured module (`import cell_edit as _ce` at open() level) → in-method import, not a self-attr
  promotion (depgraph lists modules as "promotions" but they become imports). Note: an unrelated
  `except Exception as _ce:` in another method shares the name — harmless, the closure's `_ce` is the module.
- Used the real cell_edit for the geometry (make_manual_cell/centroid/area are pure) so the test exercises the
  real cell creation, not a stub.

**Risks / left open:**
- open() 2,830, still not the longest (main 3,292). Cell-editing family continues: `_commit_nuc_draw` (10.0,
  5 closures — the nucleus-draw commit, bigger), `_place_or_remove_blank` (8.8), `_click_landmark` (8.7).
- The cell/nucleus manual-edit family (draw/redraw/delete cell + nucleus) is a broad vein; dual review due when
  it reaches a natural boundary.

## 2026-07-10 — B2.61: `_nuc_mask_shape` + `_draw_nuc_selection` (nucleus cluster leaves 1–2 of 5) → methods

**Landed:** the two INDEPENDENT leaves of the top cluster `_commit_nuc_draw` (10.0, 5 closures / 90 L).
`_nuc_mask_shape` (pure (H,W) helper) + `_draw_nuc_selection` (display: nucleus selection contour). Both:
`_state` seam + `import numpy as _np` in-method; `_draw_nuc_selection` also rewrites the already-promoted
`_nuc_sel_item`. Qt/skimage imports were already in-body. Both `[body-identity PROVED]`; 8 call sites rewired
(3+5). open() 2,830→2,800; subscripts 422 (flat). Suite 815; golden 31.

**Struggles / surprises:**
- Clean display/pure leaves. Injected `import numpy as _np` lands after the docstring, before the pre-existing
  in-body `from qtpy.QtGui import QPainterPath` — both stay in-method.

**Risks / left open:**
- **Cluster leaves 3–5 remain:** `_nuc_manual_store` (lazily creates the (H,W) bool hand-drawn nucleus mask —
  WRITES `_state["nucleus_manual_mask"]`, mildly science-adjacent), `_resync_after_nuc_edit` (deps
  `_draw_nuc_selection`, now a method), and `_commit_nuc_draw` (the 43-L parent that paints the drawn polygon
  into the manual nucleus mask + recomputes nucleus↔cell status → the science leaf; convert LAST with a
  behavioural test). Promotions still pending for the parent: `_np` (import), `_nue` (nucleus_edit module →
  import), `_region_inprog` (already promoted).
- open() 2,800, still not the longest (main 3,292).

## 2026-07-10 — B2.62: `_nuc_manual_store` + `_resync_after_nuc_edit` (nucleus leaves 3–4 of 5) → methods

**Landed:** the two now-unblocked leaves of the nucleus cluster. `_nuc_manual_store` (lazy alloc of the (H,W)
bool manual nucleus mask; `_state` seam + numpy in-method; its `_nuc_mask_shape` dep is now a method) +
`_resync_after_nuc_edit` (display/relabel orchestration; `_state` seam; its `_draw_nuc_selection` dep is now a
method). Both `[body-identity PROVED]`; 5 call sites rewired (3+2). open() 2,800→2,779; subscripts 422 (flat).
Suite 815; golden 31.

**Struggles / surprises:**
- Clean. `_nuc_manual_store` writes `_state["nucleus_manual_mask"]` but only lazy allocation (all-False mask);
  the actual nucleus painting is the parent's job → body-identity, behavioural test deferred to the parent.

**Risks / left open:**
- **Cluster leaf 5/5: `_commit_nuc_draw`** (43 L) — the SCIENCE parent. It paints the drawn polygon into the
  manual nucleus mask and recomputes nucleus↔cell status (which cells count as having a nucleus → drives the
  no-nucleus exclusion). Deps `_nuc_manual_store` + `_resync_after_nuc_edit` are now methods, so it's
  convertible next. Promotions still pending: `_np` (import), `_nue` (nucleus_edit module → import),
  `_region_inprog` (already promoted). Convert with a behavioural test (paints mask + recomputes status).
- Once `_commit_nuc_draw` lands, the whole cell/nucleus manual-EDIT family (B2.58–B2.62) is a completed
  cluster → DUAL REVIEW due.
- open() 2,779, still not the longest (main 3,292).

## 2026-07-10 — B2.63: `_commit_nuc_draw` (hand-drawn-nucleus commit) → method + 3 tests — NUCLEUS CLUSTER DONE

**Landed:** the science parent (leaf 5/5). Rasterizes the drawn polygon (`nucleus_edit.rasterize_polygon`) and
paints it into nucleus_mask + the manual mask; redraw removes the selected component first. `_region_inprog`
rewrite + `_state` seam + numpy/nucleus_edit in-method imports. `[body-identity PROVED]`; 1 call site rewired.
3 mutation-proved behavioural tests (real rasterizer): new draw paints exactly the poly into both masks +
resyncs; <3 rejected by its OWN guard; redraw removes selected first. open() 2,779→2,735; subscripts 422 (flat).
Suite 815→818; golden 31.

**Struggles / surprises:**
- The <3-guard reject test first passed the mutation (weaken <3 → still green): a 2-vertex input ALSO hits the
  empty-polygon backstop guard, so the reject OUTCOME is the same. Strengthened the test to assert the <3
  guard's OWN message (logged before rasterization) → now mutation-sensitive to the <3 guard specifically.
  Lesson: when two guards produce the same outcome for the same input, an outcome-only test can't distinguish
  them — pin the specific guard's side effect (its message/short-circuit).

**Risks / left open:**
- **MANUAL CELL/NUCLEUS-EDIT FAMILY COMPLETE (B2.58–B2.63):** `_resync_after_cell_edit`+`_draw_cell_selection`
  (B2.58), `_commit_cell_draw` (B2.60), and the nucleus quintet (B2.61 `_nuc_mask_shape`+`_draw_nuc_selection`,
  B2.62 `_nuc_manual_store`+`_resync_after_nuc_edit`, B2.63 `_commit_nuc_draw`). **DUAL REVIEW due next**
  (range roughly `ad32285..HEAD`, or the B2.58+ subset). Note B2.59 (include-polygon) sits in this range too.
- open() 2,735, still not the longest (main 3,292). Next: `_place_or_remove_blank` (8.8), `_click_landmark`
  (8.7), `_auto_pick_blanks` (7.2).

## 2026-07-10 — DUAL REVIEW of the manual cell/nucleus-edit family (B2.58–B2.63, range 2e485b5..HEAD)

Two personas. **Both: conversion CLEAN, body-identity holds, NO refactor regression.** Both independently
verified: all promoted objects are the SAME object the closures used (`_region_inprog` created once at :5241
and never rebound — every ~20 sites mutate `["verts"]` in place; the two plot items likewise), every call site
rewired (zero dangling), and the new MagicMock-self tests are non-vacuous (real cell_edit/nucleus_edit
geometry; accept vs reject distinguished; the <3-guard-vs-empty-polygon-backstop trap correctly closed via the
guard's message). No dtype/shape hazard in the nucleus mask math.

**ONE MAJOR finding (data scientist) — PRE-EXISTING functional bug, NOT a refactor regression, OUT OF LOOP
SCOPE → FLAGGED to Herb (task_365e4cfd), not fixed here.** The chain "draw nucleus → paint mask →
nucleus↔cell status → no-nucleus exclusion" is broken: `_state["nucleus_cell_status"]` is written ONLY by
segmentation (`coverage_two_pass` ~:2911) and session restore (~:4157). No nucleus-EDIT path recomputes it —
`_resync_after_nuc_edit` only repaints. So a cell auto-classified `"none"`, after the user hand-draws a nucleus
into it, KEEPS status `"none"`, and `_on_exclude_no_nucleus` (~:4576) will still exclude it → drops a
hand-annotated cell from acquisition + all analysis. Confirmed by grep. This is a SCIENTIFIC-BEHAVIOR change
(needs Herb's intended semantics + no-fabricated-domain-values) so it is out of the refactor+guard+review
scope; logged as a known issue in the notebook and spawned as a task for a separate session.

**MINOR (both, in-scope guard gap) → NEXT INCREMENT:** `_resync_after_cell_edit` + `_resync_after_nuc_edit`
run under body-identity ONLY (MagicMock-stubbed in every test). Their real work (label rebuild via
`outlines_to_labels`, `acquired_points_disp=None`, cache invalidation, and the `_recompute_spatial_gates()`
call that re-gates after an edit) has no behavioural guard. Add tests asserting these orchestrators call
recompute + rebuild labels; mutation-prove. Also `_nuc_manual_store`'s shape-mismatch realloc path is untested
(discards prior manual nuclei on a shape change).

**NITs (fixed/deferred):** stale `_nuc_sel_item` comment ("read by _apply_layer_display" — now also
`_draw_nuc_selection`) — FIXED in this commit. The four near-identical commit handlers (region/include/cell/
nucleus) duplicate the de-dup+clear+<3 preamble — deferred (factoring now would break the body-identity proof;
follow-up ticket).

## 2026-07-10 — Edit-family review MINOR FIXED: behavioural guards for the post-edit resync orchestrators

Added 4 tests for `_resync_after_cell_edit` + `_resync_after_nuc_edit` (previously stubbed in every test). Mock
self + real `_state`, `fl_channels.outlines_to_labels` patched to a spy: cell resync rebuilds `labels` from the
current outlines+BF shape, forces the relabel (`acquired_points_disp=None`), and calls `_recompute_spatial_gates`;
skips the rebuild without a BF but still re-gates; nuc resync repaints the overlay (skips when no mask) + forces
relabel. Mutation-proved (drop the gate recompute → cell tests red; skip the overlay → nuc test red). Test-only;
no production change. open() unchanged 2,735; subscripts 422. Suite 818→822; golden unaffected.

**Edit-family review status:** MINOR (resync guard gap) CLOSED. The MAJOR (nucleus edit doesn't refresh
`nucleus_cell_status`) stays FLAGGED (task_365e4cfd + notebook known-issue) — out of refactor scope, a
scientific-behaviour decision for Herb. NITs: stale comment fixed (e4cd6d8); the 4-way commit-handler
duplication deferred.

**Next:** back to decomposition — depgraph top: `_place_or_remove_blank` (8.8), `_click_landmark` (8.7),
`_auto_pick_blanks` (7.2). open() 2,735, still not the longest (main 3,292).

## 2026-07-10 — B2.64: `_mk_slider` (layer-display slider factory) → method

**Landed:** depgraph-top (9.5). A UI factory building a QSlider for a layer-display field, with nested
`_resync`/`_changed` closures that read/write `_state["layer_display"][layer][field]` and re-apply the display.
Display-only, no science. `_state` seam + `_ld_resyncers` rewrite (the resyncer list, already promoted at
:7261 "never rebound"); `_QSl`/`_QtS` already in-method. `[body-identity PROVED]`; 8 call sites rewired. open()
2,735→2,715; subscripts 422 (flat). Suite 822; golden 31 (the layer-display panel with these sliders IS
golden-rendered).

**Struggles / surprises:**
- Clean. The convert tool rewrites `_state`→`self._state` INSIDE the nested `_resync`/`_changed` closures too,
  and those capture the method's `self` — body-identity holds. `_ld_resyncers` is a mutate-in-place list
  shared across the panel; promote+rewrite (never rebound), so the still-closures that append to the bare
  local and the method's `self._ld_resyncers` are the same list.

**Risks / left open:**
- open() 2,715, still not the longest (main 3,292). Next depgraph: `_place_or_remove_blank` (8.8),
  `_click_landmark` (8.7), `_auto_pick_blanks` (7.2), `_mk_color_btn` (6.7 — likely another UI factory).

## 2026-07-10 — B2.65: `_place_or_remove_blank` + `_update_blank_count_label` → methods + 4 tests

**Landed:** depgraph-top 2-closure cluster (blank-spot placement), leaf-first. Blanks = background-reference
ACQUISITION targets (exported with the cell point list). Promoted `lbl_blank_count`; `plot`/`blank_spin`
rewrites (already promoted); `_state` seam; `blank_ids` already in-method. Both `[body-identity PROVED]`; 7
call sites rewired (6 leaf + 1 parent). Added 4 mutation-proved behavioural tests using the real `blank_ids`:
place-on-empty appends+ids, reject-on-cell, reject-at-cap, click-near-removes. open() 2,715→2,670; subscripts
422 (flat). Suite 822→826; golden 31.

**Struggles / surprises:**
- `_plot.viewPixelSize` under a MagicMock self: `float(MagicMock)` raises → the handler's own `except` falls
  back to vps=1.0 (thr=12px), which is deterministic → the remove test can rely on a fixed 12px tolerance.

**Risks / left open:**
- open() 2,670, still not the longest (main 3,292). Next depgraph: `_click_landmark` (8.7 — landmark
  registration, science-relevant: stage-coord calibration), `_auto_pick_blanks` (7.2), `_mk_color_btn` (6.7).
- A dual review of the acquisition-input handlers (blanks/landmarks) will be due when that group completes.

## 2026-07-10 — B2.66: `_blank_roi` + `_auto_pick_blanks` (automatic blank-picking) → methods + 3 tests

**Landed:** depgraph-top 2-closure cluster, leaf-first. `_blank_roi` (4-corner ROI mask; numpy in-method) +
`_auto_pick_blanks` (picks N blanks via `targeting.pick_blank_pixels` inside the ROI, REPLACES the target set
with fresh ids). `blank_spin` rewrite (already promoted); `_state` seam; targeting/blank_ids/skimage already
in-method. Both `[body-identity PROVED]`; 2 call sites rewired. Added 3 mutation-proved behavioural tests
(stub picker): valid run sets targets+ids; requires segmentation; requires Blanks>0. open() 2,670→2,632;
subscripts 422 (flat). Suite 826→829; golden 31.

**Struggles / surprises:**
- Guard-test picker: first used a call-counter that returned None → a broken guard iterating None raised a
  TypeError (error-based fail, messy). Switched to a spy returning a valid `[(1,1)]` so a broken guard fails
  as a CLEAN assertion (blank_px gets set → `not in state` fails). Lesson: a guard test's stubbed collaborator
  should return a VALID value so the broken-guard path fails on the assertion, not on a downstream crash.

**Risks / left open:**
- The BLANKS handler family (B2.65 place/remove + B2.66 auto-pick) is now decomposed + tested. Next depgraph:
  `_click_landmark` (8.7 — landmark registration, science: stage-coord calibration), `_read_bf_arrays` (6.7),
  `_mk_color_btn` (6.7).
- open() 2,632, still not the longest (main 3,292). A dual review of the blanks family is due soon.

## 2026-07-11 — FIX (user-directed): manual nucleus edit refreshes nucleus_cell_status (dual-review MAJOR)

Herb surfaced task_365e4cfd and confirmed the semantics, so this iteration fixed the MAJOR (out of the pure
refactor scope, but user-directed → in scope). New pure `nucleus_seg.status_from_mask(mask, labels, cell_ids,
prev_status)`: a cell has a nucleus iff the mask overlaps its footprint → no-overlap "none", overlap keeps a
prior nucleus label (auto/relaxed/manual) else "manual". `_resync_after_nuc_edit` now recomputes
nucleus_cell_status from the EDITED mask (the seeding probability map is gone by edit time). Tests: 4 pure
helper + 2 integration/end-to-end (a hand-drawn nucleus is no longer excluded; a genuinely-empty cell still
is). Mutation-proved (disable the recompute → both red). Subscripts 422 (flat — used an `_nm` local to net the
new write); open() unchanged (edited a method, not open()). Suite 829→835; golden 31.

**Struggles / surprises:**
- Not body-identity — a deliberate SCIENCE-behaviour change, so no before/after output-identity; guarded by
  the behavioural tests + mutation proof + notebook, per the review's "confirm semantics first" note.
- `coverage_two_pass` is probability-based (2-pass hi/lo); a manual edit only has the binary mask, so the new
  helper is overlap-based, NOT literally the same derivation — but it agrees on the only consequential axis
  ("none" vs has). Preserves auto/relaxed provenance for un-changed cells.

**Risks / left open:**
- The status vocabulary now includes "manual"; the post-segmentation report counts only auto/relaxed/none
  (display, runs before edits) so a "manual" cell isn't counted there — cosmetic, noted.
- Blanks family (B2.65–66) dual review still due. open() 2,632 (unchanged this iter), not the longest.

## 2026-07-11 — Fixed a flaky golden: object-dtype arrays were hashed by pointer, not content

Surfaced while verifying the nucleus fix: the save_session golden's `group` field (2044 identical empty
strings, dtype=object) drifted session-to-session for the SAME code (proved: reverting the nucleus fix did NOT
restore it; two same-session runs matched each other but not the golden). Root cause: `_save_session_fingerprint`'s
`_fp` hashed every ndarray via `memoryview(a).cast("B")` — for an OBJECT array that is the PyObject POINTER
bytes (the interned `""`'s address), which varies per process. Fix (`gui_capture.py`): object-dtype arrays now
hash their CONTENT (`json.dumps(a.tolist())`); numeric arrays unchanged. Re-blessed `save_session_fingerprint`;
re-ran unblessed in a fresh process → passes (now reproducible); full golden 31 green. NOT caused by the
nucleus fix. Lesson: never hash an object-dtype numpy array by its raw bytes — they're addresses, not values.

## 2026-07-11 — B2.67: `_click_landmark` (landmark-pixel placement) → method + 3 tests

**Landed:** depgraph-top (8.7). The click handler that records a landmark pixel for the image↔stage
registration fit (acquisition coordinate calibration). `_state` seam + `plot`→self._plot,
`_lm_row_widgets`→self._lm_row_widgets (both already promoted). `[body-identity PROVED]`; 1 call site rewired.
Added 3 mutation-proved behavioural tests (place-in-bounds; reject-out-of-bounds; double-click no-op). open()
2,632→2,605; subscripts 422 (flat). Suite 835→838; golden 31.

**Struggles / surprises:**
- MagicMock event: `event.double()` returns a truthy MagicMock by default → would trip the double-click guard;
  the test sets `ev.double = lambda: False` explicitly. Same for `mapSceneToView` (stubbed to a fixed
  view_pos with x()/y()).

**Risks / left open:**
- open() 2,605, still not the longest (main 3,292). The landmark cluster has more (`_next_landmark_to_place`
  is a method; `_add_landmark`/`_place_landmark_row`/`_lm_num` and the table builder remain closures). Next
  depgraph: `_select_nucleus_at` (8.5), `_read_bf_arrays` (6.7), `_mk_color_btn` (6.7).
- A dual review of the acquisition-input family (blanks B2.65–66 + landmarks) is due once landmarks complete.

## 2026-07-11 — B2.68: `_select_nucleus_at` (click-to-select a nucleus component) → method + 3 tests

**Landed:** depgraph-top (8.5). Sets `state["nucleus_sel_mask"]` — the component a subsequent Redraw/Delete
acts on — via `nucleus_edit.component_at`. `_state` seam + `nucleus_edit` in-method import. `[body-identity
PROVED]`; 1 call site rewired. 3 mutation-proved behavioural tests (select the clicked component; clear on
empty background; clear when no mask). open() 2,605→2,587; subscripts 422 (flat). Suite 838→841; golden 31.

**Struggles / surprises:**
- Clean. `component_at(mask, x, y)` is `(col, row)` indexed (`m[y, x]`); the test clicks (3,3) inside a
  [2:5,2:5] blob and asserts `sel[3,3]`.

**Risks / left open:**
- open() 2,587, still not the longest (main 3,292). Nucleus-edit family nearly done: `_on_delete_nucleus`
  (8.5), the draw/redraw/delete buttons remain. Next depgraph also has `_read_bf_arrays` (6.7), `_mk_color_btn`
  (6.7).
- Dual review of the acquisition-input + nucleus-select family due at a natural boundary.

## 2026-07-11 — B2.69: `_on_export_remaining` (batch "export all remaining bands") → method + 2 tests

**Landed:** depgraph-top (16.0, 0 promotions). The batch loop that writes every not-yet-collected/exported
band via `self._export_one_band` (the per-band writer, already golden-guarded by the `export_bands` scenario).
`_state` seam only; `_reveal_folder` is module-level (stays). `[body-identity PROVED]`; 1 call site rewired.
Added 2 mutation-proved behavioural tests of the SELECTION logic (writes only not-collected-not-exported;
requires a band plan). open() 2,587→2,571; subscripts 422 (flat). Suite 841→843; golden 31.

**Struggles / surprises:**
- Test needed `_state` to support BOTH dict subscripting AND `.analysis` (AppState is not a plain dict) → a
  tiny `dict` subclass with an `.analysis` attribute. And `_reveal_folder` (opens a file explorer) is patched
  to a no-op. Mutation B's `if bp is None:` anchor matched 3× (recurs in other band handlers) → re-anchored on
  the `_on_export_remaining`-unique log message.

**Risks / left open:**
- open() 2,571, still not the longest (main 3,292). Next depgraph: `_on_delete_nucleus` (8.5, finishes the
  nucleus-edit family), `_read_bf_arrays` (6.7), `_mk_color_btn` (6.7).
- Dual review of the acquisition-input + band-batch family due at a natural boundary.

## 2026-07-11 — B2.70: `_on_delete_nucleus` (delete the selected nucleus component) → method + 2 tests

**Landed:** depgraph-top (8.5, 1 promotion `_np`). Erases `nucleus_sel_mask` from both `nucleus_mask` (rebinds
a fresh copy with the region set False) and the manual store `_nuc_manual_store()`, clears the selection, then
`_resync_after_nuc_edit()` (which — since the 07-10 fix — recomputes `nucleus_cell_status` so a hand-deleted
nucleus correctly reverts its cell to "none"). `_state` seam + `import numpy as _np` in-method. `[body-identity
PROVED]`; 1 call site rewired. 2 mutation-proved behavioural tests (erases the region from both masks + clears
selection + resyncs; no-op when nothing selected). open() 2,571→2,553; subscripts 422 (flat). Suite 843→845;
golden 31. **This completes the nucleus-edit family** (draw B2.61–63, select B2.68, delete B2.70).

**Struggles / surprises:**
- Clean conversion. Mutation A anchored on the delete-unique `_nm[_selb] = False` (draw uses `_nm[_poly] =
  True`, so no collision); mutation B on the selection-guard line. Both reddened their own test; restore green.

**Risks / left open:**
- open() 2,553, still not the longest (main 3,292). Next depgraph: `_read_bf_arrays` (6.7), `_mk_color_btn`
  (6.7), then the landmark cluster (`_add_landmark`/`_place_landmark_row`/`_lm_num` + table builder remain).
- **Dual review now due** — the acquisition-input (blanks B2.65–66, landmark B2.67) + nucleus-select/delete
  (B2.68, B2.70) + band-batch (B2.69) increments form a natural cluster boundary since the B2.58–63 review.

## 2026-07-11 — DUAL REVIEW of the B2.64–B2.70 cluster (range `6d85eb8..HEAD`)

Two independent subagent personas reviewed all 9 unreviewed commits (B2.64–B2.70 + the two `fix()` commits
`c603192` gui-capture object-array hash, `d88582f` nucleus-status recompute). I own the synthesis.

**Both personas agree — the 7 conversions are body-identical and safe.** Verified independently: every
promoted-widget ref (`self._plot`/`self._blank_spin`/`self._lbl_blank_count`/`self._lm_row_widgets`) resolves
to an attribute assigned in `open()` before any handler fires; zero dangling bare-name refs; blank geometry
(`thr = max(8.0, 12.0*vps)`, row=y/col=x order, cap + `blank_ids` bookkeeping) unchanged; `_on_export_remaining`
selection filter (`not in done and not in exp`) exact; `status_from_mask` classification correct + idempotent on
an unedited mask (data-sci ran its 4 tests + confirmed no off-by-one: labels/cell_ids come from the same
`_ensure_blank_labels()`+`mosaic_cells` source as segmentation). Golden re-bless touched ONLY the `group`
object-array hash line → numeric-array hashes (still `memoryview`) untouched, fix correctly scoped.

**One real finding, both personas surfaced it (dev: sub-threshold "intentional"; data-sci: MAJOR + reproduced).
Reconciled → REAL, but a SCIENTIFIC-BEHAVIOR fork → FLAGGED for Herb, not auto-fixed (see below).**
`d88582f` closes the *annotate→exclude* order but NOT the reverse *exclude→annotate*: `_on_exclude_no_nucleus`
(`:4575`) only ever sets `excluded=True`, and `_recompute_spatial_gates` (`:411`) treats `excl_reason=="no_nucleus"`
as sticky ("win + persist") regardless of the live `nucleus_cell_status`. So: cell auto-classified `none` →
operator clicks "Exclude no-nucleus" → operator then hand-draws the missed nucleus → `nucleus_cell_status[c]`
flips to `"manual"` but the cell stays `{excluded:True, excl_reason:"no_nucleus"}` → still dropped from
acquisition + all analysis via the ingest choke-point. The existing 2 integration tests only cover the
annotate→exclude order, so they pass green over the hole. The operator CAN currently free it via two clicks of
the manual exclude-toggle (which re-tags `manual` first), so it is not unrecoverable — that is why the dev lens
scored it sub-threshold.
**Why flagged, not fixed this iteration:** (1) it changes which cells reach WITec acquisition — Herb's standing
instruction for the *twin* bug (task_365e4cfd) was "this is a SCIENTIFIC-BEHAVIOR change, confirm the intended
semantics first"; (2) the two personas disagreed on whether it is even a defect; (3) the fix touches the
gate-composition authority + the acquisition sample-pts cache propagation, where a wrong autonomous change
silently mis-populates the acquisition point list. The proposed fix (documented in the spawned task): make the
`no_nucleus` stickiness in `_recompute_spatial_gates` conditional on the cell's live status STILL being `none`
(positive has-nucleus evidence voids it → fall through to re-derive region/include), call
`_recompute_spatial_gates()` from `_resync_after_nuc_edit`, mirror the manual-toggle propagation
(`_invalidate_sample_pts_cache` + `acquired_points_disp`/`nucleus_point_disp` null + `_rerender_coverage`
+ `_refresh_cov_counts`), add an exclude→draw-order behavioural test, mutation-prove. Spawned a task chip so
Herb decides the semantics; recorded as a known-issue in [[project_mask_editing]].

**NIT (data-sci, deferred):** `gui_capture._fp` object-array branch uses `json.dumps(..., default=str)`; for the
dtypes actually present (str/None/int/float/np-scalar/datetime) it is fully reproducible, but a hypothetical
object array holding nested **ndarrays** would hit numpy's threshold-truncated repr → two arrays differing only
past the print threshold could collide. Not currently exercised (only the `group` string column is object-dtype)
and it is test-golden infra that never touches written acquisition data. Optional hardening: `raise` on a
nested-ndarray element rather than silently `str()` it. Left as-is; logged here.

## 2026-07-11 — B2.71: `_apply_band_row_highlight` (instant selected-band row tint) → method + 2 tests

**Landed:** depgraph-top (8.0). Pure display: restyles ONLY the row whose `band.index == selected_band` (no
list rebuild), the rest cleared to `""`. `_state` seam + `band_list`→`self._band_list` rewrite (already an
attr since the band-list build — a REWRITE, not a re-promotion; grep-confirmed before converting). No imports,
no new promotions. `[body-identity PROVED]`; 1 call site rewired (from `_select_band`, still a closure). Added
2 mutation-proved behavioural tests (only the selected row is tinted with `#cfe0ff`, others `""`; no-op without
a band plan). open() 2,553→2,536; subscripts 422 (flat). Suite 845→847; golden 31.

**Struggles / surprises:**
- The CLI `convert_closure.py <name>` only passes the default `_state` rewrite, so `band_list` would have been
  left dangling (NameError at method scope). Invoked `convert()` programmatically with the explicit
  `{'band_list': 'self._band_list'}` rewrite. Mock-self tests use `bl.item.side_effect = lambda i: i` so the
  "item" IS the row index → `itemWidget(i)` maps straight to the row widget, sidestepping MagicMock identity.

**Risks / left open:**
- open() 2,536, still not the longest (main 3,292). Next depgraph: `_read_bf_arrays` (6.7), `_mk_color_btn`
  (6.7), then larger clusters (`_load_session` 213 L / `_apply_session` 157 L / `_load_bf_async` 136 L).
- The sticky-exclusion data-integrity finding from the B2.64–B2.70 review remains FLAGGED to Herb
  (task_68617e91) — do not auto-fix; awaiting his semantics.

## 2026-07-11 — B2.72: `_read_bf_arrays` (Qt-free brightfield-read half) → method + 2 tests

**Landed:** depgraph-top (6.7, 2 in-method imports `_np`+`_imread`). The worker-thread-safe half of a BF load:
imread → float32 grayscale (RGB channel-mean accumulated in float32) → overview → 2/98-percentile contrast →
dict. No `_state` at all; `numpy`+`skimage.io.imread` → in-method imports; `self._make_overview` already a
method. `[body-identity PROVED]`; **3 references rewired incl. the by-value `read_bf_arrays=` hand-off** to the
async loader (now `self._read_bf_arrays`, symmetric with `self._read_fl_arrays`). 2 mutation-proved
deterministic tests (float32 channel-mean + 2/98 percentiles; 2D-cast + degenerate `+1.0` widen). open()
2,536→2,515; subscripts 422 (flat). Suite 847→849; golden 31. Science-adjacent → RESEARCH_NOTEBOOK entry added.

**Struggles / surprises:**
- The `if hi <= lo: hi = lo + 1.0` contrast-widen line recurs in **3** BF/FL/overview readers (the cross-cluster
  shared-line hazard) — the 2-line string anchor matched 3×, so mutation B was line-targeted (5137) to this
  method. Lesson reaffirmed: [[feedback_guards_check_bindings_not_values]] — when the pattern recurs, anchor by
  line, not string.
- Gate-run contention lesson: running the full non-golden suite AND the golden in PARALLEL earlier (B2.71) made
  both ~3× slower (each holds the full ~3.4 GB Qt/torch app) and buffered output for the whole run. Run the two
  gates SEQUENTIALLY, not in parallel.

**Risks / left open:**
- open() 2,515, still not the longest (main 3,292). Next depgraph: `_mk_color_btn` (6.7), then `_on_compute_bands`
  (26 L) / `_update_acq_estimate` (77 L) / the big `_load_session` (213 L) & `_apply_session` (157 L) clusters.

## 2026-07-11 — B2.73: `_mk_color_btn` (per-layer colour-picker button factory) → method + 2 tests

**Landed:** depgraph-top (6.7). Builds a swatch button whose click opens `QColorDialog` and writes the chosen
RGB back into `layer_display[layer][field]`, then re-applies the display; nests `_paint`/`_pick` (kept nested in
the method). `_state` seam + `_ld_resyncers`→`self._ld_resyncers` + `central`→`self._central` (both already
attrs = REWRITES). Qt imports already in-body. `[body-identity PROVED]`; **5 call sites rewired** (the 5 layer
colour buttons). 2 mutation-proved Qt-level tests (`btn.click()` → picked colour written back + display
re-applied; a cancelled/invalid dialog leaves the colour unchanged and does not re-apply). open() 2,515→2,494
(**under 2,500**); subscripts 422 (flat — the 3 `_state["layer_display"]` reads stay counted as `self._state[`).
Suite 849→851; golden 31.

**Struggles / surprises:**
- The `if col.isValid():` guard is inside the nested `_pick` (12-space indent, not 8) — the mutation anchor
  missed at 16 then 8 spaces before landing at 12. Nested-closure depth matters for indent-sensitive anchors.

**Risks / left open:**
- open() 2,494, still not the longest (main 3,292). The remaining depgraph leaves thin out; next are the small
  `_on_compute_bands` (26 L) / larger `_update_acq_estimate` (77 L) and then the big multi-closure clusters
  `_load_session` (~193 L, 9 closures) / `_apply_session` (~157 L, 7 closures) / `_load_bf_async` (136 L).
- B2.71/B2.72/B2.73 (band-highlight, BF-read, colour-btn) are unreviewed individual conversions — fold into the
  next dual-review cluster.

## 2026-07-11 — B2.74: `_on_compute_bands` (the "Compute bands" click handler) → method + 2 tests

**Landed:** depgraph-top (6.5). Orchestration only: confirm-recompute (revert the tolerance spinner on cancel)
→ busy indicator → `self._compute_band_plan()` (the untouched science) → status label + refresh band
list/overlay/preview. `_state` seam + 3 already-promoted widget rewrites (`band_tol_spin`/`chk_preview_pts`/
`lbl_fb_status`). `[body-identity PROVED]`; 2 refs rewired incl. the by-value `clicked.connect(...)` hand-off.
**Science proof: the existing `band_compute` golden pins `_compute_band_plan`'s output byte-for-byte (blessed
pre-change → re-run unblessed = the before/after diff); the science method itself is untouched.** Added 2
mutation-proved mock-self tests for the golden's blind spots (cancel reverts the spinner + does NOT recompute;
confirm surfaces the status note + refreshes). open() 2,494→2,468; subscripts 422 (flat). Suite 851→853;
golden 31. RESEARCH_NOTEBOOK entry added.

**Struggles / surprises:**
- The method body contains `→`/`⚠` glyphs → the tool's dry-run `print()` crashed on Windows cp1252 stdout
  (`UnicodeEncodeError`). It is a PRINT-only crash (the real conversion writes UTF-8 via `_write`); re-run the
  dry-run with `PYTHONIOENCODING=utf-8`. Mutation B avoided typing `⚠` by flipping `if ok`→`if not ok`.

**Risks / left open:**
- open() 2,468, still not the longest (main 3,292). Next: `_update_acq_estimate` (77 L, 2 closures) and the big
  multi-closure clusters `_load_session` (~193 L, 9) / `_apply_session` (~157 L, 7) / `_load_bf_async` (116 L, 3).
- Unreviewed since B2.64–B2.70: B2.71–B2.74 (band-highlight, BF-read, colour-btn, compute-bands handler). Due
  for a dual review at the next natural boundary.

## 2026-07-11 — DUAL REVIEW of the B2.71–B2.74 cluster (range `a52fcf6..HEAD`) + comment fix

Two independent subagent personas reviewed the 4 conversions (band-highlight, BF-read, colour-btn factory,
compute-bands handler). I own the synthesis.

**Both personas converge: NO BLOCKER / MAJOR / MINOR defects — all 4 conversions faithful.** Verified
independently: every reference (incl. the by-value `read_bf_arrays=self._read_bf_arrays` hand-off matching
`session_io.read_session`'s kw-only signature, and `clicked.connect(self._on_compute_bands)`) resolves; all
promoted widgets are assigned in `open()` before any read; `_mk_color_btn`'s nested `_paint`/`_pick` close over
the right `self`/`btn`/`layer`/`field`; `_read_bf_arrays` is genuinely Qt-free (worker-safe); the BF numerics
are byte-preserved (float32 channel-mean accumulator, 2D-cast, 2/98 percentile of the OVERVIEW, `+1.0` widen);
`_compute_band_plan` is NOT in the diff and its output is genuinely pinned by the `band_compute` golden (data-sci
confirmed `_scenario_compute_bands` drives the real button → `_assert_json_golden` fails on `got != want` vs the
committed fingerprint). Tests judged sound + non-tautological by both (the BF test's `ov` is DISTINCT from `img`
so a "percentile on full image" mutation is caught).

**One consensus finding, FIXED this increment (senior-dev MINOR conf-90, data-sci NIT):** stale comment at
`targeting_window.py:5185` `# defined later; resolved at call time` on `self._refresh_band_overlay()` — a
closure-era forward-reference note that is now factually wrong (the method is defined at line 1961, before this
one; methods have no forward-reference concern). Deleted the comment (behaviour-neutral) to match the adjacent
`_refresh_band_list()`.

**NITs dispositioned, no code churn (both agents sub-threshold):**
- `_read_bf_arrays` tests pin float32 *dtype* but not the in-accumulator *memory* property; a future
  `.mean(axis=-1).astype(float32)` would pass yet double peak transient on an ~800 Mpx mosaic. Already mitigated
  by the existing in-code comment that explicitly documents the float32-accumulator rationale and warns off the
  float64→cast form — the code comment IS the guard a test can't cheaply assert. Left as-is.
- `_on_compute_bands` test covers `ok=True` only, not the `⚠`+note (`ok=False`) display branch. Display-only, no
  science risk. Left as-is.
- Pre-existing / out-of-scope (data-sci): `img.mean(axis=-1)` averages a 4th (alpha) channel into grayscale for
  an RGBA BF input. Unchanged by this refactor; Herb's BF is grayscale/RGB so not a live risk. Noted only.
- No RESEARCH_NOTEBOOK entry for B2.71/B2.73 (senior-dev, below bar) — both pure display/UI, covered by
  CLAUDE.md's "skip the notebook only for trivial, non-scientific tweaks" carve-out. Intentional.

**Verification of the comment fix:** comment-only source edit → cannot alter any golden fingerprint (comments are
stripped by the tokenizer; every fingerprint is runtime-derived). Gated on syntax + dangling-globals + metrics +
full non-golden suite; the golden was 31-green at the parent `49c2f6e` and is provably unaffected, so not re-run.

## 2026-07-11 — B2.75: `_read_session` (thin session-bundle read delegator) → method

**Landed:** first LEAF of the `_load_session` cluster (9 closures; leaves = `_read_session`, `_restore_scan`,
`_restore_point_list`, `_do_reset_corners`, `_restore_stitch`). `_read_session` is a 5-line delegator to
`session_io.read_session(path, read_bf_arrays=self._read_bf_arrays, read_fl_arrays=self._read_fl_arrays, …)`.
`_sio`→in-method import; `_results_embcache_path`→`self._results_embcache_path` (open() alias of the attr);
`_exclusions_log_path` LEFT as-is (a module-level function, resolves globally — not a promotion). `[body-identity
PROVED]`; 2 call sites rewired (the `_load_session` worker lambda + the `_load_session_path` headless call); the
docstring mention correctly untouched (string literals aren't rewritten). **No dedicated test:** the delegation
+ its exact callable wiring are genuinely exercised end-to-end by the `save_session` golden's load path
(`load_path` op → `self._read_session`), which fingerprints the loaded BF/FL/gates — a wrong callable ⇒ wrong
fingerprint. open() 2,468→2,463; subscripts 422 (flat). Suite 853; golden 31.

**Struggles / surprises:**
- Clean. Confirmed the golden actually drives it: `targeting_session_ops["load_path"] = _load_session_path`
  which now calls `self._read_session`.

**Risks / left open:**
- open() 2,463. `_load_session` cluster continues: next leaves `_restore_scan`, `_restore_point_list`,
  `_do_reset_corners`, `_restore_stitch`; then `_restore_bf`→`_apply_bf_loaded`→`_apply_session`→`_load_session`.
  These restore leaves run during the `save_session` golden's load, so it is a real before/after for them.

## 2026-07-11 — B2.76: `_restore_scan` (session-restore of the Raman scan coverage) → method + 2 tests

**Landed:** `_load_session` leaf (7 L, no deps). Re-applies the coverage overlay via the separately
golden-covered `self._apply_scan_from_path` IFF `bundle.get("scan_path")`, swallowing apply errors so a bad scan
doesn't abort the whole session load. ZERO rewrites (no `_state`; `_apply_scan_from_path` already a method,
`_logger` a module global). `[body-identity PROVED]`; 1 call site rewired (from `_apply_session`). **The
save_session golden session has `scan_path=None` → the golden never reaches this branch**, so I added 2
mutation-proved mock-self tests for the conditional: applies the exact bundle scan_path; skips an empty/absent
one. open() 2,463→2,455; subscripts 422 (flat). Suite 853→855; golden 31.

**Struggles / surprises:**
- Test-2 mutation subtlety: `if True:`/removing-the-guard does NOT redden the no-scan-path test because
  `bundle["scan_path"]` then KeyErrors inside the try/except (call never happens). Reddened it instead with the
  truthy→`is not None` swap using an EMPTY-string scan_path (`"" is not None` → the buggy call fires).

**Risks / left open:**
- open() 2,455. `_load_session` leaves remaining: `_restore_point_list` (7 L, touches `_cells_item`/`_blanks_item`),
  `_do_reset_corners` (8 L), `_restore_stitch` (10 L); then `_restore_bf`→`_apply_bf_loaded`→`_apply_session`→
  `_load_session`.

## 2026-07-11 — B2.77: `_restore_point_list` (session-restore of the point-list path) → method + 2 tests

**Landed:** `_load_session` leaf (7 L). Restores `state["point_list_path"]` (path only — the gate workflow
redraws its own overlay) IFF `bundle.get("point_list_path")`, then clears the stale cell/blank dot overlays and
re-sizes dots. `_state` seam + `_cells_item`/`_blanks_item`→`self.` (already attrs). `[body-identity PROVED]`;
1 call site rewired (from `_apply_session`; the comment mention at :7234 untouched). **golden session has
`point_list_path=None` → golden clears the overlays but never reaches the path-restore branch**, so 2
mutation-proved tests pin it (restores the exact path + clears both overlays; skips an empty path but still
clears). open() 2,455→2,447; subscripts 422 (flat — the one `_state["point_list_path"]` write stays counted).
Suite 855→857; golden 31.

**Risks / left open:**
- open() 2,447. `_load_session` leaves remaining: `_do_reset_corners` (8 L), `_restore_stitch` (10 L); then
  `_restore_bf`→`_apply_bf_loaded`→`_apply_session`→`_load_session`.

## 2026-07-11 — B2.78: `_do_reset_corners` (reset to the 4 empty corner landmarks) → method + 1 test

**Landed:** `_load_session` leaf, a dep of `_apply_bf_loaded` (must precede it). Resets
`state["landmarks"]=default_corner_landmarks()`, clears `active_landmark`, refreshes the landmark table/corners/UI
— used on a fresh BF load (a session restore repopulates landmarks afterwards). `_state` seam +
`_lmk`→in-method `import landmarks as _lmk` (open() imported it at :5250). `[body-identity PROVED]`; 1 call site
rewired (from `_apply_bf_loaded`). **On the golden's session-restore path the defaults it sets are immediately
overwritten by the restored landmarks, so the golden doesn't strongly guard its effect** → added 1 test pinning
the reset (default landmarks + cleared selection + 3 refreshers). open() 2,447→2,438; subscripts 422 (flat —
2 `_state[` writes stay counted). Suite 857→858; golden 31.

**Struggles / surprises:**
- `self._state["active_landmark"] = None` recurs 4× (this + `_click_landmark` + others), so mutation-anchored on
  the target-UNIQUE `self._state["landmarks"] = _lmk.default_corner_landmarks()` (truncating it to `[:2]` reddens
  the test) — one clean RED proves the test is load-bearing.

**Risks / left open:**
- open() 2,438. `_load_session` leaves remaining: `_restore_stitch` (10 L); then the bigger `_restore_bf`
  (needs `_apply_bf_loaded`) → `_apply_bf_loaded` (88 L, needs `_do_reset_corners` ✓ now a method) →
  `_apply_session` → `_load_session`.

## 2026-07-11 — B2.79: `_restore_stitch` (session-restore of the stitched montage) → method + 2 tests

**Landed:** `_load_session` leaf (10 L). Restores `state["stitch"]` and re-enables level-of-detail zoom
(`_lod_update`, in a best-effort try/except) IFF `bundle.get("stitch")`, then logs the tile count. `_state` seam
only (`_lod_update`/`_log` already methods, `_logger` a module global). `[body-identity PROVED]`; 1 call site
rewired (from `_apply_session`). **The single-tiff BF migration means the golden session has no stitched montage
→ golden never reaches this branch**, so 2 mutation-proved tests pin it (restores the montage + enables LOD;
skips an empty/absent one). open() 2,438→2,427; subscripts 422 (flat). Suite 858→860; golden 31. **This
completes the SIMPLE (no-dep) leaves of the `_load_session` cluster** (`_read_session`, `_restore_scan`,
`_restore_point_list`, `_do_reset_corners`, `_restore_stitch` all done).

**Risks / left open:**
- open() 2,427. `_load_session` remaining are the bigger, deeper ones: `_restore_bf` (8 L, needs
  `_apply_bf_loaded`) → `_apply_bf_loaded` (~88 L, the big one; `_do_reset_corners` dep ✓ done) → `_apply_session`
  (~37 L) → `_load_session` (~31 L). Consider a dual review after `_apply_bf_loaded` (the large, BF-load-adjacent
  one) or once the whole `_load_session` cluster completes.
- The B2.75–B2.79 `_load_session` restore leaves are unreviewed — fold into the next cluster dual review.

## 2026-07-11 — B2.80: `_apply_bf_loaded` (main-thread half of a BF load) → method

**Landed:** the LARGEST closure of the `_load_session` cluster (80 L). Pushes the `_read_bf_arrays` dict into the
viewer + resets all FOV-dependent state (bf_img/levels/overview, B/C sliders, view fit, coverage/cell-fills/gate-
polys/FL/corners invalidation). `_state` seam + **15 already-attr rewrites** (`_bf_item`/`_bc_vals`/`_coverage_item`/
`_cell_fill_items`/`_lod_detail_region`/`_fl_item`/`sld_bright`/`sld_contrast`/`plot`/`_cells_item`/`_blanks_item`/
`_bf_detail`/`tgl_fl`/`lbl_next_corner`) + **2 NEW promotions** (`lbl_bf_filename`→`self._lbl_bf_filename`,
`_CORNER_LABELS`→`self._CORNER_LABELS`, at their creation sites, locals kept). 3 in-method imports (QRectF,
QPainterPath, os) stayed in-body. `[body-identity PROVED]`; 3 call sites rewired (2 BF loaders + `_restore_bf`).
open() 2,427→**2,348** (−79, biggest single-increment cut of this cluster); subscripts 422 (flat — the ~11
`_state[` writes stay counted). Suite 860 (no new tests); golden 31. Science-adjacent → RESEARCH_NOTEBOOK entry.

**Struggles / surprises:**
- 16 promotions from depgraph, but only 2 genuinely needed promoting (grep-classified: 14 already `self._X`).
  `_CORNER_LABELS` is an open() alias of `_lmk.CORNER_LABELS`; `lbl_bf_filename` an un-promoted QLabel.
- **No dedicated unit test** (deliberate): `_apply_bf_loaded` runs during the save_session golden's load (via
  `_restore_bf`), which fingerprints the loaded `bf_img`+levels → the science-relevant effect is genuinely
  guarded; its defensive resets (gates/corners/FL) are overwritten by the restore so rest on body-identity. A
  mock-self test over 16 collaborators would duplicate the golden for the guarded part and can't guard the
  overwritten part. Calibration recorded in the notebook.

**Risks / left open:**
- open() 2,348. `_load_session` remaining: `_restore_bf` (8 L, dep `_apply_bf_loaded` ✓ now done) →
  `_apply_session` (~37 L) → `_load_session` (~31 L). Then a dual review of the whole `_load_session` cluster
  (B2.75–B2.80 + the remaining) is due.

## 2026-07-11 — B2.81: `_restore_bf` (session-restore of the brightfield + orig name) → method + 2 tests

**Landed:** `_load_session` leaf (8 L, dep `_apply_bf_loaded` ✓ done). Applies the saved BF via
`self._apply_bf_loaded(bundle["bf"])` (call already `self.` from B2.80) and resolves the display filename from
`manifest["bright_field"].get("filename", stored_as)` → `state["bf_orig_name"]` + the label. `_state` seam +
`lbl_bf_filename`→`self._lbl_bf_filename` (promoted in B2.80). `[body-identity PROVED]`; 1 call site rewired
(from `_apply_session`). Added 2 mutation-proved tests for the manifest-name resolution the golden's manifest may
not distinguish (prefers the human "filename"; falls back to "stored_as"). open() 2,348→2,339; subscripts 422
(flat). Suite 860→862; golden 31.

**Risks / left open:**
- open() 2,339. `_load_session` remaining: `_apply_session` (~37 L, the restore ORCHESTRATOR that calls all the
  now-converted `_restore_*` leaves) → `_load_session` (~31 L, the file-dialog entry + worker). Then the whole
  `_load_session` cluster (B2.75–B2.81 + these two) completes → dual review due.

## 2026-07-11 — B2.82: `_apply_session` (main-thread session-restore ORCHESTRATOR) → method + 2 tests

**Landed:** the `_load_session` orchestrator (37 L). Surfaces load warnings/skipped, then calls the 11
`self._restore_*` leaves in the documented order (bf → landmarks → params → labels → point_list → scan → stitch
→ cells → gates_and_overlays → fl → display), then `_sio.commit_session_scratch()`. No `_state`; `_sio`→in-method
`import session_io as _sio`. `[body-identity PROVED]`; 2 call sites rewired (`_on_done` worker callback +
`_load_session_path`). Added 2 mutation-proved tests: the **exact restore ORDER + the scratch commit** (a reorder
can still land the same golden fingerprint, so the golden alone is weak here); warnings/skipped are surfaced.
open() 2,339→2,301 (−38); subscripts 422 (flat). Suite 862→864; golden 31.

**Struggles / surprises:**
- `import os as _os` (line 1 of the body) is UNUSED dead code (pre-existing) — kept by body-identity; flag for
  the cluster dual review to strip. Also the comment "see the `_restore_*` helpers defined just above" is now
  mildly stale (they're methods, not "just above"). Both cosmetic, not converted around.

**Risks / left open:**
- open() 2,301. `_load_session` remaining: just `_load_session` (~31 L, the interactive file-dialog entry that
  reads+decodes on a worker thread then calls `self._apply_session`). Converting it COMPLETES the `_load_session`
  cluster → **dual review of B2.75–B2.83 due** (incl. the dead `import os` + stale comment noted above).

## 2026-07-11 — B2.83: `_load_session` (interactive session-open entry) → method + 3 tests; CLUSTER COMPLETE

**Landed:** the last closure of the `_load_session` cluster (31 L, nested `_on_done`). File dialog → set
`_restoring` → `qt_worker.run_in_thread(lambda: self._read_session(path), _on_done)` → `_on_done` clears
`_restoring`, hides loading, `self._apply_session(res)` (with error handling). `_state` seam + `central`→
`self._central` + `QFileDialog`→in-method `from qtpy.QtWidgets import QFileDialog`. `[body-identity PROVED]`;
1 call site rewired (the by-value `_targeting_session_ops["load"] = _load_session` File-menu registration →
`self._load_session`). **NOT golden-covered** (the golden uses the headless `_load_session_path`), so 3
mutation-proved tests: the concurrency guard (refuse a 2nd load while `_restoring` — data-integrity), the happy
path (mark restoring + kick off the worker), the cancel no-op. open() 2,301→2,269 (−32); subscripts 422 (flat).
Suite 864→867; golden 31.

**🎉 The `_load_session` cluster is COMPLETE** — all 9 closures now methods: `_read_session` (B2.75),
`_restore_scan` (76), `_restore_point_list` (77), `_do_reset_corners` (78), `_restore_stitch` (79), `_restore_bf`
(81), `_apply_bf_loaded` (80), `_apply_session` (82), `_load_session` (83).

**Risks / left open:**
- open() 2,269 (from 7,279 at audit = 69% cut). **DUAL REVIEW of B2.75–B2.83 (the whole `_load_session`
  cluster) is now DUE** before the next cluster. Carry into it the 2 pre-existing cosmetic items flagged in
  B2.82: the unused `import os as _os` (and `threading` in `_load_session`) dead imports, and the stale
  "defined just above" comment in `_apply_session`.
- Next depgraph after the review: re-run to find the top remaining cluster (likely `_update_acq_estimate` 77 L
  or `_load_bf_async` 116 L, then `napari_explorer.main()` 3,292 — the true remaining god-method).

## 2026-07-11 — DUAL REVIEW of the `_load_session` cluster (B2.75–B2.83, range `ddadf66..HEAD`) + fixes

Two independent subagent personas reviewed the 9 conversions. Both converge: **all 9 are genuinely
body-identical and correct** — name-mappings right, the 2 new promotions (`lbl_bf_filename`, `_CORNER_LABELS`)
assigned before any read, call-site rewiring right (incl. the by-value `_targeting_session_ops["load"]=` and the
nested `_on_done` closure), the 11-leaf restore ORDER byte-preserved (data-sci mutation-tested my order-pin test:
swapping scan↔stitch → RED), and `commit_session_scratch` preserved. No BLOCKER/MAJOR *correctness* defects.

**TWO real test-COVERAGE gaps found (both personas), FIXED this increment:**
1. **`_apply_bf_loaded` — the cluster's biggest, science-critical conversion — had NO direct test, and my B2.80
   claim that "the golden fingerprints bf_img+levels" was FALSE** (data-sci verified `_save_session_fingerprint`
   pins the re-*saved* dict; the display manifest has `bc` but not `bf_base_levels`; the BF image goes through a
   volatile `<present>` path). Classic [[feedback_check_the_artifact_you_cite]] miss. FIX: added
   `test_apply_bf_loaded_sets_image_levels_and_invalidates_stale_state` (pins `bf_base_levels == (lo,hi)`,
   `setImage(..., autoLevels=False)`, `setRect` on ds>1, the new-FOV invalidations), mutation-proved (levels
   `(lo,hi)→(hi,lo)` reddens). CORRECTED the false claim in the RESEARCH_NOTEBOOK B2.80 entry + the memory header.
2. **`_load_session`'s nested `_on_done` callback was untested** (the 3 tests only asserted `run_in_thread` was
   called). FIX: `test_load_session_on_done_applies_a_bundle_or_reports_an_error` pulls `on_done` from
   `run.call_args` and exercises both branches (Exception → report + clear `_restoring`, no apply; bundle →
   apply), mutation-proved (defeating the `isinstance(res, Exception)` branch reddens it).

**MINOR/NIT fixes (both personas confirmed my B2.82-flagged items):**
- Removed the dead `import os as _os` from `_apply_session` and dead `threading` from `_load_session` (`_os` IS
  used there — kept); reworded the stale "defined just above" comment in `_apply_session`.
- Strengthened the commit assertion to `assert_called_once()` and added
  `test_apply_session_does_not_commit_scratch_when_a_restore_raises` (commit is skipped on a mid-restore failure
  — guards against orphaning the previous scratch, cf. the 337 GB leak), mutation-proved (an injected early
  commit reddens it).

**Dispositioned, no action:** the `bf_orig_name` double-write ordering (`_restore_bf` runs after
`_apply_bf_loaded`'s internal write) is preserved + pinned by `_apply_session`'s order test; a dedicated
integration test would need to un-mock `_apply_bf_loaded` — low value, noted only.

Source edits are dead-code/comment cleanups (no behaviour change) + test additions → the golden cannot change
(31-green at parent `87d4300`); still re-ran the full suite + golden to be safe. Suite 867→870; golden 31.

## 2026-07-11 — B2.84: `_load_bf_async` (interactive worker-thread BF load) → method + 3 tests

**Landed:** depgraph-top (yield 28.0 — 0 promotions, all captures already methods/attrs/in-body imports). The
TWIN of `_load_session`: concurrency guard (`_state["_bf_loading"]`) → `qt_worker.run_in_thread(lambda:
self._read_bf_arrays(path), _on_done)` → nested `_on_done` clears the flag, hides loading, `self._apply_bf_loaded`
(both already methods) with error handling. `_state` seam only. `[body-identity PROVED]`; 2 call sites rewired
(the by-value `central._on_drop = self._load_bf_async` drop-handler + a direct call). THEN removed the dead
`threading` import (unused, same as `_load_session` — a documented post-conversion cleanup, `_os` IS used). 3
mutation-proved tests mirroring `_load_session`: concurrency guard, worker kick-off, both `_on_done` branches.
open() 2,269→2,240 (−29); subscripts 422 (flat). Suite 870→873; golden 31.

**Risks / left open:**
- open() 2,240 (69% below audit). Next depgraph: `_load_fl_from_path` (14 L, 0 promotions — likely another thin
  loader twin), `_update_acq_estimate` (77 L, 2 closures), then the smaller `_toggle_*`/`_acq_*` leaves; the
  true remaining god-method is `napari_explorer.main()` (3,292). Consider retargeting the tool to `main()` /
  `explore_window.open()` once open()'s remaining closures are the small tail.

## 2026-07-11 — B2.85: DELETE the dead `_load_fl_from_path` closure (not a conversion)

**Landed:** depgraph-top listed `_load_fl_from_path` (14 L, yield 14.0) as a conversion target, but inspection
showed it is DEAD — a repo-wide grep found the name ONLY at its own def (zero call sites), and its docstring
("used by session restore") is STALE. Both live FL paths bypass it: interactive `_on_load_fl` → `_load_fl_async`;
session-restore `_restore_fl` → `_apply_fl_loaded(bundle["fl"])` directly (no path read). Superseded by the
session_io/E6 migration + async interactive load. Per the mission's dead-code rule, DELETED it (verified
unreferenced by grep + the dangling guard) rather than converting. open() 2,240→2,225 (−15); **subscripts
422→420** (the 2 `_state[` in the dead body) — ratcheted `MAX_SUBSCRIPTS` 422→420 to lock it. Suite 873 (no
change — nothing referenced it); golden 31 (the save_session scenario exercises the real `_restore_fl` FL path,
unchanged). RESEARCH_NOTEBOOK entry added (FL-adjacent).

**Struggles / surprises:**
- Verified it was safe to DELETE (not RESTORE-wiring): read both `_on_load_fl` (uses `_load_fl_async`) and
  `_restore_fl` (uses `_apply_fl_loaded` on the decoded bundle) to confirm neither depends on it — so it is a
  genuine orphan, not a broken caller. This is the mission's "delete OR restore wiring" fork resolved to delete.

**Risks / left open:**
- open() 2,225. Next depgraph: `_update_acq_estimate` (77 L, 2 closures), the `_toggle_*`/`_acq_*` small leaves;
  then `napari_explorer.main()` (3,292, the true remaining god-method) via the retargetable tool.

## 2026-07-11 — B2.86: `_acq_cell` (acquisition-estimate table-cell factory) → method (leaf of _update_acq_estimate)

**Landed:** first LEAF of the `_update_acq_estimate` cluster (2 closures). `_acq_cell(t,r,c,text,*,bold,right)`
is a trivial QTableWidgetItem factory (str(text) → optional bold/right-align → `t.setItem`). No `_state`;
`_QTWI` (QTableWidgetItem) + `Qt` → in-method imports (open() imported them at 6669/5452). `[body-identity
PROVED]`; 7 call sites rewired (all in `_update_acq_estimate`). No dedicated test (trivial UI factory, same as
`_mk_slider`/`_ctl_lbl`) — body-identity + the parent's future tests + the golden render cover it. open()
2,225→2,216; subscripts 420 (flat). Suite 873; golden 31.

**Risks / left open:**
- open() 2,216. Next: `_update_acq_estimate` itself (69 L, the parent — computes the per-band acquisition
  time/points estimate; acquisition-planning display, 8 remaining promotions incl. the acq spin boxes + tables).
  Give it behavioural tests (the estimate arithmetic is science-adjacent).

## 2026-07-11 — B2.87: `_update_acq_estimate` (acquisition-time estimate orchestrator) → method + 3 tests

**Landed:** the `_update_acq_estimate` parent (69 L). Reads the 3 acq spinners → `_acq_cells_and_bands` → the
`acquisition_time` module's arithmetic (`estimate`/`total_seconds`/`sensitivity`/`time_per_spot_s`/
`format_duration`, all UNTOUCHED + separately tested) → fills the per-band / whole-sample / sensitivity tables
via `self._acq_cell` (B2.86). `_state` seam (one `.get`) + 3 already-attr spinner rewrites + **5 NEW promotions**
(`lbl_acq_total`/`lbl_acq_bands_note`/`lbl_acq_sens_hdr`/`tbl_acq_bands`/`tbl_acq_sens`). `_at`+`_acq_fit_table`
stayed (in-body / module-level). `[body-identity PROVED]`; 4 refs rewired incl. the by-value registration
`_state["_update_acq_estimate"] = self._update_acq_estimate` (the string-key `.get()` retrievals at :1573/1618/
2081/4246/6615 are string literals → untouched, now return the bound method). Added 3 mutation-proved tests
pinning the ORCHESTRATION (integ<=0 guard; whole-sample arg ORDER `total_seconds(cells,ppc,integ,accum)` — swap
reddens; banded→`estimate()` branch). open() 2,216→**2,151** (−65); subscripts 420 (flat). Suite 873→876;
golden 31. Science-adjacent → RESEARCH_NOTEBOOK entry.

**Struggles / surprises:**
- The method wraps its whole body in `try/except: _logger.debug`, so a misconfigured mock that raises would be
  SWALLOWED → a false-green test. Guarded every test with a POSITIVE assertion (setText / assert_called_with) so
  an early crash fails the test. The by-value registration into `_state["_update_acq_estimate"]` + string-key
  retrieval is a clean example of the tool rewiring the store (`= self.NAME`) while leaving the string key alone.

**Risks / left open:**
- open() 2,151 (from 7,279 = 70.4% cut). The `_update_acq_estimate` cluster is COMPLETE (both closures done).
  Next depgraph: the small `_load_scan_file`/`_on_scalebar_moved`/`_toggle_*` leaves; then retarget the tool to
  `napari_explorer.main()` (3,292 — the true remaining god-method) or `explore_window.open()`.
- Unreviewed since the B2.75–B2.83 review: B2.84 (`_load_bf_async`), B2.85 (dead-code delete), B2.86/B2.87
  (`_acq_cell`/`_update_acq_estimate`). Fold into the next dual review at a cluster boundary.

## 2026-07-11 — DUAL REVIEW of the B2.84–B2.87 batch (range `002830b..HEAD`) + test-coverage fix

Two independent subagent personas reviewed the 4 increments. Both converge: **NO correctness defects** — all
body-identical + correct (the 5 `_update_acq_estimate` promotions assigned before any synchronous read; the
by-value `_state["_update_acq_estimate"]=` registration stores a bound method compatible with the zero-arg
string-key retrievals; the `_load_fl_from_path` deletion safe with FL loading intact via `_load_fl_async` /
`_apply_fl_loaded`; `_load_bf_async` correct + the dead-`threading` removal safe). Data-sci mutation-tested the
`total_seconds` arg-order test (swap → RED) and confirmed the try/except-that-logs does NOT defeat the tests.

**One real test-COVERAGE gap, both personas (senior-dev MAJOR conf-85, data-sci MINOR), FIXED this increment
(test-only — `targeting_window.py` byte-identical to `e426106`):** `_update_acq_estimate`'s per-band table-fill
loop was never exercised (the shared helper hard-codes `per_band=[]`), so the `acquisition_time.BandTime`
field→display-column mapping (`n_cells`→Cells col 2, `n_spots`→Spots col 3) was unguarded — correct today, but a
future column/field swap would pass silently. Also the sensitivity "current-row bold" branch and the
`time_per_spot_s`/`sensitivity` arg orders were unpinned. FIX: added
`test_update_acq_estimate_maps_band_fields_to_the_right_columns` (a real `per_band=[BandTime-like]`, asserts each
field→column + row count + visibility flips; mutation-proved — swapping n_cells↔n_spots reddens),
`test_update_acq_estimate_bolds_the_current_points_per_cell_row` (mutation-proved), and strengthened the
whole-sample test to pin `time_per_spot_s(integ,accum)` + `sensitivity(cells,sweep,integ,accum)` (swap reddens)
and `test_load_bf_async_starts_a_worker_read` to pin the worker fn calls `_read_bf_arrays(path)`.

**Dispositioned, no action:** the dead-`threading` removal (NIT — already noted in the B2.84 commit); two older
doc lines describing the pre-migration `_restore_fl`→`_load_fl_from_path` FL path (NIT — historical entries,
superseded by the B2.85 notebook entry, not load-bearing).

Test-only change → the golden cannot move (31-green at parent `e426106`, app source byte-identical); ran the
full non-golden suite. Suite 876→878.

## 2026-07-11 — B2.88: `_load_scan_file` (the "Load Raman scan file" dialog handler) → method + 2 tests

**Landed:** depgraph-top (15 L). Guards that cells (`labels`) + a `point_list_path` exist, then a file dialog →
`self._apply_scan_from_path(path)` (the coverage classifier, already a method + golden-covered by the `coverage`
scenario). `central`→`self._central`; `QFileDialog`→in-method import; no `_state[` (uses `.get`). `[body-identity
PROVED]`; 1 call site rewired (the `btn_load_scan.clicked.connect` by-value). THEN removed the dead
`import os as _os` (unused — 3rd loader with this same dead import). Added 2 mutation-proved tests: the guard (no
cells/point-list → no dialog + no apply — a data-integrity guard the `coverage` golden's happy path doesn't hit)
and the delegation (chosen scan → `_apply_scan_from_path`). open() 2,151→2,135 (−16); subscripts 420 (flat).
Suite 878→880; golden 31.

**Risks / left open:**
- open() 2,135 (from 7,279 = 70.7% cut). Remaining open() closures are the small tail: `_on_scalebar_moved`
  (14 L), `_toggle_err_circle`/`_toggle_laser_circle` (17-18 L), `_start_nuc_draw`, `_on_plot_mouse_clicked`, etc.
  Once that tail clears, RETARGET the tool (`convert_closure.convert(..., path=…)` / `depgraph --file=…`) to
  `napari_explorer.main()` (3,292 — the true remaining god-method) and `explore_window.open()` (~1,938).
- Unreviewed since the B2.84–B2.87 review: B2.88. Fold into the next dual review.

## 2026-07-11 — B2.89: `_on_scalebar_moved` (scale-bar drag handler) → method + 1 test

**Landed:** depgraph-top (14 L). On a scale-bar ROI drag, stores the new position (scaled by the stitch
`overview_factor` to map to full-res coords) + angle into `state["scale_bar"]` and repositions the label.
`_state` seam (`.get`/`.setdefault`, no `[`) + `_scalebar_roi`→`self.` (already attr) + `_sb`→in-method
`import scale_bar as _sb`. `[body-identity PROVED]`; 1 call site rewired (the `sigRegionChanged.connect`
by-value). The golden never DRAGS the ROI, so added 1 mutation-proved test pinning the overview-factor position
scaling (dropping `* fac` reddens it). open() 2,135→2,121 (−14); subscripts 420 (flat). Suite 880→881; golden 31.

**Risks / left open:**
- open() 2,121. Remaining tail: `_toggle_err_circle`/`_toggle_laser_circle` (17-18 L), `_start_nuc_draw`,
  `_on_plot_mouse_clicked`, `_on_toggle_test_defaults`, etc. — all small single-closure leaves. Then RETARGET to
  `napari_explorer.main()` (3,292) / `explore_window.open()`.
- Unreviewed: B2.88, B2.89. Fold into the next dual review.

## 2026-07-11 — B2.90: `_toggle_err_circle` (show/hide the landmark-fit error circle) → method + 2 tests

**Landed:** depgraph-top (18 L). Toggles a circle of diameter 2·`_fit_worst_px` (worst-case landmark-registration
error) centred in the current view; guards against showing it with no fit yet (logs + bounces the toggle off).
`_state` seam (`.get`) + `plot`/`_err_circle`→`self.` (already attrs) + **1 promotion** `btn_err_circle`→
`self._btn_err_circle`. `[body-identity PROVED]`; 1 call site rewired (the `toggled.connect` by-value). Golden
never clicks the toggle → 2 mutation-proved tests (no-fit guard bounces the toggle + shows nothing; diameter =
2·worst_px). open() 2,121→2,104 (−17); subscripts 420 (flat). Suite 881→883; golden 31.

**Struggles / surprises:**
- `self._err_circle.setSize([2*r,2*r], update=False)` recurs at a second (8-space-indent) site in another
  method; the mutation anchor matched 2× → re-anchored on the 12-space-indent copy inside `_toggle_err_circle`.
  [[feedback_guards_check_bindings_not_values]] — indent disambiguates recurring expressions.

**Risks / left open:**
- open() 2,104. Twin `_toggle_laser_circle` (17 L, same shape — laser-spot Airy-disk circle) is the obvious next.
  Then `_start_nuc_draw`, `_on_plot_mouse_clicked`, `_on_toggle_test_defaults` small leaves; then RETARGET to
  `napari_explorer.main()` (3,292). Unreviewed: B2.88, B2.89, B2.90.

## 2026-07-11 — B2.91: `_toggle_laser_circle` (show/hide the laser-spot Airy-disk circle) → method + 2 tests

**Landed:** the twin of B2.90 (17 L). Toggles a circle of diameter 2·`_laser_spot_radius_px()` (the physical
laser spot on the sample = 1.22·λ/NA in px); guards until a µm/px scale exists. NO `_state` at all;
`plot`/`_laser_circle`→`self.` (already attrs) + **1 promotion** `btn_laser_spot`→`self._btn_laser_spot`.
`[body-identity PROVED]`; 1 call site rewired (`toggled.connect`). 2 mutation-proved tests (no-scale guard;
diameter=2·radius, the size mutation indent-disambiguated from the twin site again). open() 2,104→2,087 (−17);
subscripts 420 (flat). Suite 883→885; golden 31.

**Risks / left open:**
- open() 2,087 (71.3% below audit). Remaining leaves: `_start_nuc_draw`, `_on_plot_mouse_clicked`,
  `_on_toggle_test_defaults`, `_acq_make_table`, `_toggle_include_mode`, `_on_laser_obj_changed`, etc. — all
  small. Then RETARGET `convert_closure`/`depgraph` to `napari_explorer.main()` (3,292) & `explore_window.open()`.
- Unreviewed: B2.88–B2.91. Dual review due soon.

## 2026-07-11 — DUAL REVIEW of the B2.88–B2.91 batch (range `72a6ac5..HEAD`) + guard-hardening

Two independent subagent personas reviewed the 4 small display/handler-leaf conversions. **Both converge: NO
correctness defects.** Senior-dev found nothing ≥80 confidence (distinct widget pairs — no err/laser cross-wiring;
promotions before read; the dead-`os` removal genuinely dead; call-site rewiring correct; tests correctly
attributed to the right circle/button objects with verified sizing math). Data-sci confirmed SAFE + verified the
laser physics is self-consistent (Airy DIAMETER `1.22·λ/NA`; `_laser_spot_radius_px` = d/2/µmpp = radius; `2·r`
in the toggle reconstructs the diameter in px — no factor-of-2 double-count despite the radius/diameter wording)
and that the scale-bar `× overview_factor` scaling + the `2·r` circle diameters are all genuinely pinned (not
tautologies).

**One legitimate test-hardening NIT (data-sci), FIXED (test-only — app source byte-identical to `2601d3e`):**
`test_load_scan_file_requires_cells_and_a_point_list` set BOTH `labels=None` AND `point_list_path=None`, so it
couldn't tell which half of the `labels is None or not plp` OR-guard fired — a dropped `not plp` clause would
survive. Added a `labels="L", point_list_path=None` case; mutation-proved (dropping `not plp` now reddens it).
[[feedback_verify_guards_by_mutation]] — an OR-guard needs a case that isolates each clause.

**NIT dispositioned, no action:** the B2.88 dead-`import os as _os` removal is a documented deliberate cleanup
(noted in that commit) — the `[body-identity PROVED]` was for the conversion; the dead-import strip was a
separate step. Not a hidden deviation.

Test-only change → the golden cannot move (31-green at parent `2601d3e`, app source byte-identical). Suite 885.

## 2026-07-11 — B2.92: `_on_delete_cell` (delete the edit-selected cell) → method + 2 tests

**Landed:** depgraph-top (11 L, 0 promotions). Finds the cell whose id == `cell_edit_selected`, removes it from
`mosaic_cells` (which drops its Raman from ALL analysis via the ingest choke-point) and clears the selection,
then `_resync_after_cell_edit` (rebuilds labels). `_state` seam only (`.get` + one `["cell_edit_selected"]=None`
subscript, stays counted). `[body-identity PROVED]`; 1 call site rewired (the `_btn_delete_cell.clicked.connect`
by-value). Data-integrity relevant → 2 mutation-proved tests (removes ONLY the selected cell + clears + resyncs;
no-op without a selection). open() 2,087→2,075 (−12); subscripts 420 (flat). Suite 885→887; golden 31.

**Struggles / surprises:**
- The `_tgt = next((c ... if int(c.get("id",-1)) == _sel), None)` selection idiom recurs at ≥3 sites (parallel
  cell/nucleus handlers) → the `== _sel`→`!= _sel` mutation was line-targeted to `_on_delete_cell` (line 5591).

**Risks / left open:**
- open() 2,075. Remaining leaves: `_handle_band_click` (19 L, 2 closures), `_on_load_fl`, `_start_nuc_draw`,
  `_on_plot_mouse_clicked`, `_on_toggle_test_defaults`, `_click_nucleus_edit`, etc. Then RETARGET to
  `napari_explorer.main()` (3,292). Unreviewed: B2.92.

## 2026-07-11 — B2.93: `_select_band` (highlight a band without exporting) → method (leaf of _handle_band_click)

**Landed:** first LEAF of the `_handle_band_click` cluster (2 closures). `_select_band(band_idx)` sets
`state["selected_band"]` then calls the already-converted `self._apply_band_row_highlight` (B2.71) +
`self._update_band_sel_edge` — instant highlight, no list rebuild/export. `_state` seam only, 0 promotions.
`[body-identity PROVED]`; 2 call sites rewired (a list-row click at :6226 + `_handle_band_click` at :7180). No
dedicated test (trivial 3-line setter+delegator to already-tested methods, like `_acq_cell`/`_mk_slider`) —
body-identity + the parent's future test + golden cover it. open() 2,075→2,066 (−9); subscripts 420 (flat).
Suite 887; golden 31.

**Risks / left open:**
- open() 2,066. Next: `_handle_band_click` itself (11 L, the parent — maps a BF click to a band + highlights;
  give it a behavioural test). Then the small `_on_load_fl`/`_click_cell_edit`/`_start_nuc_draw` leaves; then
  RETARGET to `napari_explorer.main()` (3,292). Unreviewed: B2.92, B2.93.

## 2026-07-11 — B2.94: `_handle_band_click` (map a BF click to a band highlight) → method + 2 tests

**Landed:** the `_handle_band_click` parent (11 L) — COMPLETES the cluster. Maps a BF pixel click to a band via
`self._band_index_at_pixel`; no band → log + return; else `self._select_band(bi)` (B2.93) + a "(no cells here)"
note from `state["band_plan"]["band_cells"]`. `_state.get` seam only, 0 promotions. `[body-identity PROVED]`; 1
call site rewired (the canvas click dispatcher). 2 mutation-proved tests (highlights the clicked band; no-op
outside any band). open() 2,066→2,054 (−12); subscripts 420 (flat). Suite 887→889; golden 31.

**Risks / left open:**
- open() 2,054 (71.8% below audit). Remaining small leaves: `_on_load_fl`, `_click_cell_edit`, `_start_nuc_draw`,
  `_on_plot_mouse_clicked`, `_on_toggle_test_defaults`, `_click_nucleus_edit`, `_acq_make_table`,
  `_toggle_include_mode`, `_on_laser_obj_changed`, etc. Then RETARGET `convert_closure`/`depgraph --file=` to
  `napari_explorer.main()` (3,292) & `explore_window.open()` (~1,938).
- Unreviewed: B2.92, B2.93, B2.94.

## 2026-07-11 — B2.95: `_on_load_fl` (the "Load FL" dialog handler) → method + 2 tests

**Landed:** depgraph-top (11 L). Guards on a brightfield being loaded (FL aligns to the BF FOV), then a file
dialog → `self._load_fl_async(path)` (B2.84). `_state.get` seam + `central`→`self._central` (already attr);
QFileDialog in-body. `[body-identity PROVED]`; 1 call site rewired (`btn_load_fl.clicked.connect`). FL gates
acquisition → 2 mutation-proved tests (no-BF guard blocks the dialog+load; a chosen file → `_load_fl_async`).
open() 2,054→2,042 (−12); subscripts 420 (flat). Suite 889→891; golden 31.

**Struggles / surprises:**
- The `if self._state.get("bf_img") is None: self._log("Load a brightfield image first.")` guard recurs (an FL
  handler pair), so the guard mutation was line-targeted (5626).

**Risks / left open:**
- open() 2,042 (72.0% below audit). Remaining small leaves: `_click_cell_edit` (2 closures), `_start_nuc_draw`,
  `_on_plot_mouse_clicked`, `_on_toggle_test_defaults`, `_click_nucleus_edit`, `_acq_make_table`, etc. Then
  RETARGET to `napari_explorer.main()` (3,292). Unreviewed: B2.92–B2.95.

## 2026-07-11 — DUAL REVIEW of the B2.92–B2.95 batch (`2e6f36b..HEAD`) + 3 test-hardening NITs fixed

**Reviewed** (two background personas): senior-dev (correctness/wiring) + data-scientist (data-integrity /
acquisition safety). Range `2e6f36b..HEAD` = B2.92 `_on_delete_cell`, B2.93 `_select_band`, B2.94
`_handle_band_click`, B2.95 `_on_load_fl`.

**Both converge — NO correctness defects.**
- **Seam soundness:** `self._state` (assigned once at `targeting_window.py:5711`) and `self._central` (once at
  `:5720`) are never reassigned, so the closure→method rebinding introduces no divergence between the former
  captured local and the attribute. All refs `self.`-qualified; dangling-globals guard green.
- **`_on_delete_cell` data-integrity (both lenses):** `next(... int(c.get("id"))==_sel)` + `.remove(_tgt)` removes
  exactly the id-matched cell, NOT by index. The only path reaching `.remove()` has `mosaic_cells` truthy, so
  `_cells or []` returns the *same* list object — the state dict's list is mutated in place (drops the cell's
  Raman from ALL analysis via ingest), not a detached copy. Empty/None short-circuit to early-return before any
  mutation, so aliasing is never a silent no-op. Selection cleared + `_resync_after_cell_edit()` in original order.
- **`_select_band`/`_handle_band_click` display-only:** touch only `_state["selected_band"]` + row-highlight/edge
  redraw; `band_plan`/`band_cells`/`bands_exported` untouched. No acquisition data mutated.
- **`_on_load_fl`:** BF guard + `_load_fl_async(path)` delegation byte-preserved; `central` == original.

**3 test-hardening NITs fixed (this increment, TEST-ONLY):**
1. `test_handle_band_click_highlights_the_clicked_band` now asserts `_band_index_at_pixel.assert_called_once_with(
   10.0, 20.0)` — a MagicMock swallowed an (x,y)→(y,x) positional swap; mutation-proved RED (Actual (20.0, 10.0)).
2. New `test_on_load_fl_noop_when_dialog_cancelled` — dialog returns `("","")` → no load; mutation-proved RED
   against an inverted `if path:` guard (which would feed `""` to the FL loader).
3. New `test_select_band_records_the_selection_and_redraws` — direct pin of the setter (int-coerces `"4"`→`4`) +
   both cheap redraws; mutation-proved RED against dropping `int(band_idx)` (`'4' == 4`).

**Verification calibration:** source byte-identical to the B2.95 commit (`git diff --quiet HEAD -- src/targeting_window.py`
after restoring the mutation backup) → the golden render is provably unchanged, so the 7.5-min gui-golden is
justifiably skipped; suite-only. Each of the 3 guards was mutation-proved to redden on the exact bug it guards
(backup→mutate source→run the one test→restore). Suite 891→893 (+2 new tests; the coord-order pin was an added
assertion to an existing test, not a new test); golden 31 (unchanged, by byte-identity argument).

## 2026-07-11 — B2.96: `_select_cell_at` (click-to-select a cell in edit mode) → method + 2 tests

**Landed:** the leaf of the `_click_cell_edit` cluster (9 L). Picks the cell under the click (`self._pick_cell`),
records its id (int-coerced) in `_state["cell_edit_selected"]`, redraws the selection overlay, and logs; an empty
click clears the selection. Pure `_state` seam — 0 promotions: depgraph flagged `plot`/`_region_inprog` as
promotions for the *cluster*, but this leaf touches neither, and both are already attrs (`self._plot` @5753,
`self._region_inprog` @5987, same objects, mutate-in-place) for when the parent `_click_cell_edit` converts next.
`[body-identity PROVED]`; 1 call site rewired (the `else` branch of the still-closure `_click_cell_edit`).

**Data-integrity note:** `cell_edit_selected` is the id `_on_delete_cell` (B2.92) reads to decide what to delete,
so the selection write is on the delete path. Pinned with 2 mutation-proved tests: records the int-coerced id
(RED when `int()` dropped: `'7'==7`), and clears a stale selection on an empty click (RED when the miss-branch
keeps the old value: `3 is None`).

**Verification calibration:** source-changing but deterministic, no WITec-target write / science compute →
body-identity PROVED + full suite + full golden (no worktree byte-proof needed). open() 2,042→2,032 (−10);
subscripts flat; MAX_FN_LINES unchanged (main() still the longest fn, untouched). Suite 893→895; golden 31.

**Risks / left open:**
- open() 2,032. Next: `_click_cell_edit` itself (the parent, 11 L — `plot`→`self._plot`, `_region_inprog`→
  `self._region_inprog`, `_state`, `_select_cell_at`→`self._select_cell_at`, all 4 REWRITES not promotions; it's
  event-driven UI → behavioural test on the draw-active vs select branches). That closes the cluster → DUAL REVIEW.
- Then the small leaves `_start_nuc_draw`, `_on_plot_mouse_clicked`, `_on_toggle_test_defaults`,
  `_click_nucleus_edit`, `_acq_make_table`, etc.; then RETARGET to `napari_explorer.main()` (3,294).

## 2026-07-11 — B2.97: `_click_cell_edit` (route a BF click in cell-edit mode) → method + 3 tests — CLUSTER COMPLETE

**Landed:** the parent of the `_click_cell_edit` cluster (11 L). Registered on the `CanvasClickDispatcher` as the
"cell_edit" handler; maps the scene click to view coords via `self._plot.plotItem.vb.mapSceneToView`, then routes
in three branches — a draw is active + double-click → `self._commit_cell_draw`; draw active + single click →
append `[x,y]` to `self._region_inprog["verts"]` + `self._redraw_region_inprog`; not drawing →
`self._select_cell_at` (the B2.96 leaf). Three REWRITES (`plot`→`self._plot`, `_state`→`self._state`,
`_region_inprog`→`self._region_inprog`), 0 new promotions — all targets already attrs (`_select_cell_at` was
already `self.`-qualified by B2.96's call-site rewire). `[body-identity PROVED]`; 1 **by-value** call site rewired
(`.register("cell_edit", …, self._click_cell_edit)` — the tool rewires by-value hand-offs, not just `NAME(`).

**Tests:** 3 branch tests via a shared `_mk_click_ns`/`_mk_click_event` helper (mock `self._plot` maps every click
to (5.0, 6.0)); both branch CONDITIONS mutation-proved — inverting `if cell_draw_active` reddens the select test
(`_select_cell_at` called 0×), inverting `if event.double()` reddens the commit test (`_commit_cell_draw` called 0×).

**Verification calibration:** deterministic UI routing, no WITec-target write / science compute → body-identity +
full suite + full golden. open() 2,032→2,020 (−12); subscripts flat; MAX_FN_LINES unchanged (main() longest).
Suite 895→898; golden 31.

**Cluster complete → STEP-6 DUAL REVIEW of the `_click_cell_edit` cluster (B2.96 + B2.97) is next.**

## 2026-07-11 — DUAL REVIEW of the `_click_cell_edit` cluster (B2.96 + B2.97, `bb0ff56..HEAD`) — CLEAN

**Method (Ultracode):** ran the review as a background WORKFLOW rather than two loose subagents — two personas
(senior-dev correctness/wiring; data-scientist data-integrity) reviewed in parallel, with an adversarial-refute
stage that fires on ANY finding (default is_real=false, ≥70 confidence to confirm). Both personas returned ZERO
findings, so the verify stage had nothing to check. Script:
`scratchpad/review_click_cell_edit_cluster.mjs`; 2 agents, 0 errors, ~173 s, 117k subagent tokens.

**Both personas converge — NO defects.** Independently verified against the actual code:
- **Seams sound & never reassigned.** `self._state` (@5735), `self._plot` (@5777), `self._region_inprog` (@6011)
  are each assigned exactly once inside open(), all BEFORE the dispatcher registers (@7315) and before any Qt
  click event can fire; none is ever rebound (`plot` bound once @5776; `_region_inprog` bound once @6010, every
  later use mutates the dict in place). So the method's `self._region_inprog["verts"].append(...)` shares the exact
  same buffer as the sibling polygon closures — object identity preserved.
- **By-value rewire correct.** `.register("cell_edit", …, self._click_cell_edit)` captures the bound method at
  registration; dispatch calls `handler(event)` positionally (canvas_click.py:46), matching the signature; the
  predicate lambda still closes over the same `_state`.
- **Delete-critical path preserved.** `_select_cell_at` writes the picked cell's int-coerced id to
  `self._state["cell_edit_selected"]` (@5639), exactly what `_on_delete_cell` reads (@5589); an empty click writes
  None so no stale id can leak into a later delete; nothing here perturbs the WITec point list, FL readouts, gates,
  or band plan.
- **Tests adequately pinned, not tautological.** The 5 new tests catch a dropped int-coercion ("7" vs 7), a missing
  clear-on-miss (3 vs None), all three routing branches, and an x/y swap (mapped 5.0/6.0 vs input 12.0/34.0).

**Outcome:** no real findings → no fix increment. Recorded as this docs-only increment. The `_click_cell_edit`
cluster is CLOSED and reviewed. Next: the small open() leaves (`_start_nuc_draw`, `_on_plot_mouse_clicked`,
`_on_toggle_test_defaults`, `_click_nucleus_edit`, `_acq_make_table`, `_toggle_include_mode`, …), then RETARGET to
`napari_explorer.main()` (3,294).

## 2026-07-11 — B2.98: `_clear_include_polys` (reset the include-region spatial gates) → method + 1 test

**Landed:** the "Clear include regions" button handler (10 L, depgraph top yield/cost 5.0). Empties
`_state["include_polys"]` and the in-progress polygon buffer, recomputes the spatial gates (all cells back in
scope, minus exclusions), redraws the three overlays, and writes an `include_region_cleared` row to the region
audit log. Two REWRITES (`_state`→`self._state`, `_region_inprog`→`self._region_inprog` — already an attr, same
mutate-in-place dict); 0 new promotions; every other callee already `self.`-qualified. `[body-identity PROVED]`;
1 by-value call site rewired (`btn_clear_includes.clicked.connect(self._clear_include_polys)`).

**Data-integrity note:** clearing include gates changes which cells are in acquisition scope (via
`_recompute_spatial_gates`, itself already composition-tested). Pinned with a behavioural test asserting the
`include_polys` clear, the in-progress-buffer reset, the recompute call, and the audit-log row. 2 mutations
proved: neutralizing the `include_polys` clear reddens the clear assert; dropping `_recompute_spatial_gates()`
reddens the recompute assert. The clear line `self._state["include_polys"] = []` has a TWIN at line 5289 (another
handler) → the mutation was LINE-TARGETED at 5662, not string-matched (else it would have hit two sites).

**Verification calibration:** deterministic, mutates gate STATE but writes no file / computes no science →
body-identity + full suite + full golden (no worktree byte-proof; that's only for WITec-target/file writers).
open() 2,020→2,009 (−11); subscripts flat; MAX_FN_LINES unchanged (main() longest). Suite 898→899; golden 31.

**Risks / left open:**
- open() 2,009 (72.4% below audit). Next depgraph leaves: `_start_nuc_draw`, `_on_plot_mouse_clicked`,
  `_on_toggle_test_defaults`, `_click_nucleus_edit`, `_start_cell_draw`, `_acq_make_table`, the mode toggles.
  Unreviewed since the cluster review: B2.98.

## 2026-07-11 — B2.99: `_start_nuc_draw` (enter nucleus-drawing mode) → method + 3 tests — open() < 2,000

**Landed:** the Draw/Redraw-nucleus button handler (12 L, depgraph top 4.0). Two guards (redraw needs a selected
nucleus; any draw needs a BF image via `_nuc_mask_shape`), then flips `nucleus_edit_mode`/`nuc_draw_active`/
`nuc_draw_purpose`, checks the edit checkbox, and resets `_region_inprog["verts"]`. **First conversion in several
increments that needed a genuine NEW promotion** (the last three were pure rewrites): `chk_nuc_edit`→
`self._chk_nuc_edit` — the widget is created @7631 and used by 4 other sites (a helper param, tooltip,
toggle-connect, layout add), so I added `self._chk_nuc_edit = chk_nuc_edit` at the creation site and KEPT the
local. Plus rewrites `_state`→`self._state`, `_region_inprog`→`self._region_inprog` (already an attr).
`[body-identity PROVED]`; 2 call sites rewired (the `_btn_draw_nuc`/`_btn_redraw_nuc` connect lambdas).

**Tests:** 3 — the happy-path activation, the redraw-requires-a-selection guard, and the requires-a-BF-image
guard. 2 mutations proved: inverting the redraw guard (`is None`→`is not None`) lets a redraw with no selection
enter draw mode → the redraw-guard test reddens; dropping `self._chk_nuc_edit.setChecked(True)` reddens the
activation test — which specifically proves the NEW promotion is actually exercised (the promoted widget isn't
dead). `test_self_attrs_exist` independently confirms the `self._chk_nuc_edit =` assignment exists.

**Verification calibration:** deterministic UI/state, no file write / science compute → body-identity + full suite
+ full golden (no worktree byte-proof). open() 2,009→1,997 (−12) — **under 2,000 for the first time, 72.6% below
the 7,279 audit baseline**; subscripts flat; MAX_FN_LINES unchanged (main() longest). Suite 899→902; golden 31.

**Risks / left open:**
- open() 1,997. Next leaves (each needs a real promotion, pre-scouted): `_on_plot_mouse_clicked` (promote
  `_click_dispatcher` + in-method `Qt`), `_start_cell_draw` (promote `chk_cell_edit`, twin of this), `_click_nucleus_edit`
  (twin of `_click_cell_edit`, all-rewrites), `_on_toggle_test_defaults` (lift `_STAGE_TEST_DEFAULTS` constant +
  promote a checkbox — stage-coord test data, read carefully). Unreviewed since the cluster review: B2.98, B2.99.

## 2026-07-11 — B2.100: `_start_cell_draw` (enter cell-drawing mode) → method + 2 tests

**Landed:** the Draw/Redraw-cell button handler (10 L), the direct twin of B2.99 for cells — one guard (redraw
needs a selected cell), then flips `cell_edit_mode`/`cell_draw_active`/`cell_draw_purpose`, checks the edit
checkbox, resets `_region_inprog["verts"]`. NEW promotion `chk_cell_edit`→`self._chk_cell_edit` (widget @7512,
used by 5 other sites → added `self._chk_cell_edit = chk_cell_edit` at the creation site, kept the local); plus
rewrites `_state`→`self._state`, `_region_inprog`→`self._region_inprog`. `[body-identity PROVED]`; 2 call sites
rewired (the `_btn_draw_cell`/`_btn_redraw_cell` connect lambdas).

**Tests:** 2 — activation + the redraw-requires-a-selection guard. 2 mutations proved (invert the redraw guard →
redraw-guard test reddens; drop `self._chk_cell_edit.setChecked(True)` → activation test reddens, proving the new
promotion is exercised). `test_self_attrs_exist` confirms the `self._chk_cell_edit =` assignment.

**Verification calibration:** deterministic UI/state, no file write / science compute → body-identity + full suite
+ full golden. open() 1,997→1,987 (−10); subscripts flat; MAX_FN_LINES unchanged. Suite 902→904; golden 31.

**Risks / left open:**
- open() 1,987 (72.7% below audit). **B2.98, B2.99, B2.100 are now accumulated unreviewed → run a STEP-6 DUAL
  REVIEW of this batch next** (B2.99+B2.100 are the draw-mode twins with a NEW widget promotion each — worth a
  review pass; B2.98 is the include-gate clear). Then `_on_plot_mouse_clicked` (promote `_click_dispatcher` +
  in-method `Qt`, handle the try/except import placement), `_click_nucleus_edit`, `_on_toggle_test_defaults`.

## 2026-07-11 — DUAL REVIEW of the B2.98–B2.100 batch (`f64cd76..HEAD`) — CLEAN

**Method (Ultracode):** review WORKFLOW — two personas (senior-dev correctness/wiring; data-scientist
data-integrity) in parallel, each prompted to focus on the two NEW widget promotions + the B2.98 acquisition-scope
change, with an adversarial-refute stage gated behind any finding. Both returned ZERO findings.
Script: `scratchpad/review_b98_b100_batch.mjs`; 2 agents, 0 errors, ~171 s, 123k subagent tokens.

**Both personas converge — NO defects.**
- **Both new widget promotions sound.** `self._chk_cell_edit` (@7514) and `self._chk_nuc_edit` (@7635) are each
  assigned exactly once at the QCheckBox creation site inside open(), BEFORE the tooltip/`toggled.connect`/layout
  wiring and before the button-connect lambdas that can fire the converted methods; never reassigned. So the
  promoted attribute IS the identical QCheckBox the sibling handlers (mutual-exclusion loops, toggle handlers) use
  — `setChecked(True)` toggles the real widget and fires the same `toggled` signal.
- **B2.98 clears the right key only.** Empties `self._state["include_polys"]` but NOT `region_polys`, so exclusion
  gates are preserved; `_recompute_spatial_gates` (@389) reads BOTH poly sets, so cells previously gated out by the
  include region correctly return to acquisition scope; the `include_region_cleared` audit row is written. The
  include-clear TWIN at 5288-5289 is the separate `_apply_bf_loaded` new-BF invalidation path — untouched by the
  diff, not confused; the exclude-region `_clear_region_polys` @7389 remains a local closure as intended.
- **Seams equivalent.** `_state`/`_region_inprog` are bound once to the same mutate-in-place `self._state`
  (@5773)/`self._region_inprog` (@6048-49) dicts the remaining closures share.
- **B2.99/B2.100 touch no science.** Only edit-mode flags + the in-progress polygon buffer; no point list, FL
  readouts, gates, or band plan perturbed → scope/membership cannot silently change.
- **Tests not under-pinned.** `assert_called_once_with(True)` on the specific promoted-widget mock attr reddens on a
  wrong-widget or dropped-setChecked mutation; each guard test reddens on inversion.

**Only note (below the bar):** both flagged a theoretical unpinned clear-BEFORE-recompute ORDERING in B2.98, but
agreed it cannot manifest given machine-proved body-identity, so neither raised it as a finding.

**Outcome:** no real findings → no fix increment. Recorded as this docs-only increment. B2.98–B2.100 reviewed.
Next: `_on_plot_mouse_clicked` (promote `_click_dispatcher` + in-method `Qt`; the body is best-effort try/except so
place the injected import carefully), then `_click_nucleus_edit`, `_on_toggle_test_defaults`, the mode toggles.

## 2026-07-11 — B2.101: `_on_plot_mouse_clicked` (route a BF canvas click to the dispatcher) → method + 3 tests

**Landed:** the single `sigMouseClicked` handler on the BF plot (11 L). Ignores non-left clicks, requires a BF
image, then hands the event to `self._click_dispatcher.dispatch(event)` (the `CanvasClickDispatcher` routes to the
active click mode). NEW promotion `_click_dispatcher`→`self._click_dispatcher` — the dispatcher is built by an
8-line chained `.register(...).set_default(...)` statement @7352; promoted AFTER the full statement (its only other
ref was inside this method). Rewrite `_state`→`self._state`. `[body-identity PROVED]`; 1 call site rewired
(`plot.scene().sigMouseClicked.connect(self._on_plot_mouse_clicked)`).

**The `Qt` import decision (the careful bit):** there is NO module-level `Qt` in targeting_window.py — `Qt` was a
free variable the closure captured from an open()-local `from qtpy.QtCore import Qt` (@5717). A method can't see
open()'s locals, so I injected an in-method `from qtpy.QtCore import Qt`. convert_closure places the injected
import after the docstring = just OUTSIDE the best-effort `try/except`. The mission memory says "move injected
imports inside the try when the fn is best-effort" — but here it's IMMATERIAL: `from qtpy.QtCore import Qt` only
rebinds a name qtpy already loaded at module import, so it cannot raise. Accepting the tool's placement keeps the
body-identity proof exact (the check expects the import there). Honest calibration: if qtpy could fail to import
this line, it would raise outside the try instead of being caught — but that can't happen in a running app.

**Tests:** 3 — dispatch-on-left-click, ignore-non-left, require-BF-image. The method does its own `from qtpy.QtCore
import Qt`, so the tests use the real `Qt.LeftButton`/`Qt.RightButton`. 2 mutations proved: inverting `!= Qt.LeftButton`
→ a left click returns early → dispatch test reddens; inverting `bf_img is None` → a no-BF click dispatches →
require-BF test reddens.

**Verification calibration:** deterministic click routing, no file write / science compute → body-identity + full
suite + full golden. open() 1,987→1,976 (−11); subscripts flat; MAX_FN_LINES unchanged. Suite 904→907; golden 31.

**Risks / left open:**
- open() 1,976 (72.9% below audit). Next: `_click_nucleus_edit` (twin of `_click_cell_edit`, all-rewrites),
  `_on_toggle_test_defaults` (lift `_STAGE_TEST_DEFAULTS` constant + checkbox promotion — STAGE-COORD test data,
  read carefully), the mode toggles (`_toggle_include_mode`/`_toggle_region_mode`/`_toggle_exclude_mode`/
  `_toggle_nuc_edit`/`_toggle_cell_edit`). Unreviewed since the B2.98-100 batch review: B2.101.

## 2026-07-11 — B2.102: `_click_nucleus_edit` (route a BF click in nucleus-edit mode) → method + 3 tests

**Landed:** the exact twin of `_click_cell_edit` (B2.97) for nuclei (11 L). Registered on the
`CanvasClickDispatcher` as the "nucleus_edit" handler; maps the scene click to view coords via `self._plot`, then
routes in three branches — nucleus draw active + double-click → `self._commit_nuc_draw`; draw active + single click
→ append `[x,y]` to `self._region_inprog["verts"]` + redraw; not drawing → `self._select_nucleus_at`. All-rewrites
(`plot`→`self._plot`, `_state`→`self._state`, `_region_inprog`→`self._region_inprog` — all already attrs), 0
promotions. `[body-identity PROVED]`; 1 by-value call site rewired (the `.register("nucleus_edit", …,
self._click_nucleus_edit)` dispatcher entry).

**Tests:** 3 branch tests via a nucleus-specific `_mk_nuc_click_ns` helper (reusing the `_mk_click_event` helper).
Both branch CONDITIONS mutation-proved — inverting `if nuc_draw_active` reddens the select test, inverting `if
event.double()` reddens the commit test. The `if event.double():` line is a twin of `_click_cell_edit`'s, so the
mutation was line-targeted @5717 (string-matching would hit two sites).

**Verification calibration:** deterministic UI routing, no file write / science compute → body-identity + full
suite + full golden. open() 1,976→1,964 (−12); subscripts flat; MAX_FN_LINES unchanged. Suite 907→910; golden 31.

**Risks / left open:**
- open() 1,964 (73.0% below audit). The cell/nucleus click+draw handler families are now BOTH fully converted.
  Next: `_on_toggle_test_defaults` (lift `_STAGE_TEST_DEFAULTS` + checkbox promotion — stage-coord test data),
  the mode toggles, `_acq_make_table`. Unreviewed since the B2.98-100 batch review: B2.101, B2.102.

## 2026-07-11 — DUAL REVIEW of the B2.101–B2.102 batch (`5c74e54..HEAD`) — CLEAN

**Method (Ultracode):** review WORKFLOW — senior-dev (correctness/wiring, tasked to stress-test the Qt-import
reasoning) + data-scientist (click-routing regressions), parallel, adversarial-verify gated behind any finding.
Both returned ZERO findings. Script `scratchpad/review_b101_b102_batch.mjs`; 2 agents, 0 errors, ~242 s.

**Both personas converge — NO defects.** Key validations:
- **The B2.101 `Qt`-import-outside-try calibration HOLDS (independently verified).** open() runs
  `from qtpy.QtCore import Qt` @5744; `sigMouseClicked.connect(self._on_plot_mouse_clicked)` is @7378 — strictly
  after, in the same open(). The handler fires ONLY via that signal, after open() returns to the event loop, so
  qtpy.QtCore is always in `sys.modules` by click-time → the in-method `from qtpy.QtCore import Qt` is a cached
  lookup+getattr that cannot realistically raise. The theoretical path where an ImportError would now escape the
  best-effort try is UNREACHABLE; behavior is identical to the original captured free var. (This confirms the
  honest-calibration note in the B2.101 entry was correct, not just plausible.)
- **`self._click_dispatcher`** (@7376) assigned once at the end of the builder statement, before the connect @7378
  and before the click-driven read @5709, never reassigned.
- **B2.102** all bare names resolve (`self._plot`=plot @5842, `self._state`=_state by identity @5800,
  `self._region_inprog`=_region_inprog @6076, all bound before the dispatcher builds/connects); the shared
  `_region_inprog` dict is only ever reset via `["verts"]=[]` (never rebound) so it stays the same object the
  sibling closures read → no half-drawn mask committed / wrong component selected.
- **No acquisition/science data perturbed** by either handler; all 6 new tests pinned + mutation-proven RED.

**Outcome:** no real findings → no fix increment. Recorded as this docs-only increment. B2.101–B2.102 reviewed.
Next: `_on_toggle_test_defaults` (lift the pure `_STAGE_TEST_DEFAULTS` constant — 4 hardcoded stage-coord tuples,
used ONLY by this closure — to module scope + promote `chk_test_defaults`; it writes landmark `stage` test coords,
so pin a behavioural test), then the mode toggles and `_acq_make_table`.

## 2026-07-11 — B2.103: `_on_toggle_test_defaults` (fill/clear landmark stage coords from a dev fixture) → method + 2 tests

**Landed:** the "Fill test defaults (temp)" checkbox handler (11 L). Reads `self._chk_test_defaults.isChecked()`
(NOT the passed `_checked` arg) and either fills each landmark's `["stage"]` from `_STAGE_TEST_DEFAULTS` (as
`[float(x), float(y)]`, for `i < len(lms)`) or clears them to None, then `_rebuild_landmark_table` +
`_refresh_fit_accuracy`. **First constant-lift increment in a while:** `_STAGE_TEST_DEFAULTS` (4 hardcoded
BL/TL/TR/BR stage-coord µm tuples, a pure literal used ONLY by this closure) lifted to module scope @59 (with a
doc comment) and the open()-local def removed — the method's `_STAGE_TEST_DEFAULTS` reference is AST-unchanged and
now resolves to the module global (so convert_closure needs NO rewrite for it; body-identity holds). NEW promotion
`chk_test_defaults`→`self._chk_test_defaults` (used by `toggled.connect`/`addRow` → kept the local); rewrite
`_state`→`self._state`. `[body-identity PROVED]`; 1 call site rewired (`chk_test_defaults.toggled.connect`).

**Data note:** this writes landmark `["stage"]` coordinates, which feed the image↔stage affine registration used
for the WITec targets — BUT only hardcoded TEST/placeholder values behind a "(temp)" dev checkbox, and the
conversion is byte-identical so nothing about the real registration changes. No RESEARCH_NOTEBOOK entry (no
science computation changed); flagged for the next dual review since it touches the stage-registration path.

**Tests:** 2 — fill-when-checked (asserts each landmark i gets `_STAGE_TEST_DEFAULTS[i]` as `[float(x),float(y)]`,
pinned POSITIONALLY against the real module constant so it survives a value change) + clear-when-unchecked. 2
mutations proved: invert `isChecked()` → a checked toggle clears instead of fills → fill test reddens; swap the
coord order `[float(xd),float(yd)]`→`[float(yd),float(xd)]` → fill test reddens.

**Verification calibration:** deterministic, writes only test-fixture landmark coords, no file write / no changed
science → body-identity + full suite + full golden. open() 1,964→1,946 (−18); subscripts flat; MAX_FN_LINES
unchanged. Suite 910→912; golden 31.

**Risks / left open:**
- open() 1,946 (73.3% below audit). Next: the mode toggles (`_toggle_include_mode`/`_toggle_region_mode`/
  `_toggle_exclude_mode`/`_toggle_nuc_edit`/`_toggle_cell_edit` — 3-6 promotions each, check which are already
  attrs) and `_acq_make_table`. Unreviewed: B2.103 (touches the stage-registration path — review it).

## 2026-07-11 — DUAL REVIEW of B2.103 (`8983e9d..HEAD`) — CLEAN

**Method (Ultracode):** solo review WORKFLOW (B2.103 touches the stage-registration path, so worth reviewing before
piling on the mode-toggle cluster) — senior-dev (constant-lift correctness) + data-scientist (stage-coord
value-preservation), parallel, adversarial-verify gated. Both ZERO findings. Script `scratchpad/review_b103.mjs`;
2 agents, 0 errors, ~158 s.

**Both personas converge — NO defects.** Key validations of the two sensitive parts:
- **Constant lift is byte-identical & clean.** `_STAGE_TEST_DEFAULTS` is defined exactly once at module scope @59
  (AST-confirmed single assignment) with values byte-identical to the removed open()-local (BL −531.7,−1506.4 /
  TL −531.6,288.2 / TR 1263.0,287.9 / BR 1263.0,−1506.4); the open()-local def is fully removed; grep finds only
  the module def + the 2 method uses + test refs; NO other open() code referenced the old local, so nothing
  silently rebinds. Read-only constant.
- **Stage-coord write path is value-preserving (the load-bearing check).** The FILL is byte-for-byte:
  `lms[i]["stage"] = [float(xd), float(yd)]` with `(xd,yd)` from `enumerate(_STAGE_TEST_DEFAULTS)`, gated `i <
  len(lms)` — coordinate ORDER (x then y), the float cast, and the guarded index set unchanged, so no
  transpose/round/reorder can reach a downstream WITec target. CLEAR sets the same indices to None.
- **Cannot auto-fire.** The handler fires ONLY on the `toggled` signal; NO `setChecked(...)` on this checkbox
  exists anywhere → it cannot fire on a normal load and clobber real stage coords during setup.
- **Seam sound.** `self._state = _state` (@5823) aliases the same AppState object the closure mutated; the
  `self._chk_test_defaults` promotion (@6634) precedes `toggled.connect` (@6636) and is never reassigned. Both
  mutations (isChecked invert, coord swap) redden.

**Outcome:** no real findings → no fix increment. Recorded as this docs-only increment. B2.103 reviewed clean.
Next: the mode-toggle cluster (`_toggle_exclude_mode` first — 3 checkbox promotions; then include/region/nuc/cell),
then `_acq_make_table`.

## 2026-07-11 — B2.104: DELETE the dead synchronous `_load_bf` closure

**Landed:** deleted `_load_bf(path)` — the synchronous BF loader (`_read_bf_arrays` → `_apply_bf_loaded` with error
logging). depgraph ranked it top (yield/cost 9.0, 0 promotions) as a convertible closure, but depgraph doesn't
detect deadness — a dead-code check did. The E9 migration (comment @7318) moved BF/FL loading to
`qt_worker.run_in_thread`, and the drop handler is patched to `self._load_bf_async` (@7313), so the synchronous
`_load_bf` was orphaned. **Exhaustive verification before deleting:** `grep -rn "_load_bf\b"` across all of src
found ONLY 3 comments + the def; no `_load_bf(` call, no `= _load_bf` by-value pass, no quoted `"_load_bf"`
string/getattr, no cross-module reference. A closure can only be referenced by its exact textual name, so this is
conclusive. (Its docstring CLAIMED "used by session restore / programmatic callers" — stale; session restore uses
`_apply_bf_loaded`/`_restore_bf` directly.)

**Cleanup:** removed the 9-line def and de-dangled the 3 comments that named it — `_load_bf`→`_load_bf_async` (the
drop-handler patch note), `_load_bf`→`_read_bf_arrays` (the mosaic-overview cross-ref, which is where the overview
is actually computed), and "AFTER calling _load_bf"→"AFTER the BF load" (the stitch-order note); plus a one-line
note at the E9 comment recording the removal.

**Verification calibration:** deleting UNREACHABLE code cannot change runtime behavior, so body-identity of the
live code is trivially preserved. The full suite + full golden are the PROOF the deletion was safe: if any path
had used `_load_bf`, they would break — they stay green, confirming deadness. dangling-globals guard clean (would
have caught a missed reference). open() 1,946→1,937 (−9); subscripts flat; MAX_FN_LINES unchanged. Suite 912
(unchanged — a deletion, no new tests); golden 31.

**Risks / left open:**
- open() 1,937 (73.4% below audit). Next depgraph leaves: `_on_show_bands_toggled`, `_clear_region_polys`,
  `_on_ppc_changed` (each 1 promotion), then the mode-toggle cluster + `_acq_make_table`. Unreviewed: B2.104
  (a deletion — the gates already prove it safe, low review value, but batch it with the next couple).

## 2026-07-11 — B2.105: `_clear_region_polys` (reset the exclude-region spatial gates) → method + 1 test

**Landed:** the exclude-gate twin of B2.98's `_clear_include_polys` (9 L). Empties `_state["region_polys"]`
(keeping the include gates — the log message says "manual + include gates kept"), resets the in-progress buffer,
recomputes the spatial gates, redraws the region overlay + mosaic cells, and writes an `exclude_region_cleared`
audit row. All-rewrites (`_state`→`self._state`, `_region_inprog`→`self._region_inprog` already an attr), 0
promotions. `[body-identity PROVED]`; 1 call site rewired (`btn_clear_regions.clicked.connect`).

**Data-integrity note:** clearing the exclude gates changes which cells are in acquisition scope (via
`_recompute_spatial_gates`). Pinned with a behavioural test asserting the `region_polys` clear, the buffer reset,
the recompute call, and the `exclude_region_cleared` audit label. 2 mutations proved: neutralize the clear →
clear assert reddens; drop `_recompute_spatial_gates()` → recompute assert reddens. The clear line
`self._state["region_polys"] = []` has a TWIN @5298 (another handler) → the mutation was LINE-TARGETED at 5750.

**Verification calibration:** deterministic, mutates gate STATE but writes no file / computes no science →
body-identity + full suite + full golden. open() 1,937→1,927 (−10); subscripts flat; MAX_FN_LINES unchanged.
Suite 912→913; golden 31. The include/exclude gate-clear PAIR is now both converted (B2.98 + B2.105).

**Risks / left open:**
- open() 1,927 (73.5% below audit). Next: `_on_show_bands_toggled`, `_on_ppc_changed` (each 1 promotion), then the
  mode-toggle cluster + `_acq_make_table`. Unreviewed: B2.104 (deletion), B2.105 — batch-review them next.

## 2026-07-11 — DUAL REVIEW of the B2.104–B2.105 batch (`3722e62..HEAD`) — 1 REAL NIT found + FIXED

**Method (Ultracode):** review WORKFLOW with an explicit READ-ONLY instruction (the B2.103 shared-tree hazard
lesson — no in-place mutation of the tracked file). senior-dev + data-scientist parallel, adversarial-verify gated.
Working tree stayed clean this time. Script `scratchpad/review_b104_b105_batch.mjs`; 3 agents (2 review + 1
verify), 0 errors, ~305 s.

**Correctness: CLEAN.** Senior-dev independently re-confirmed `_load_bf` (B2.104) is dead by whole-repo grep (no
call/by-value/string/cross-module ref; every live ref is the distinct `_load_bf_async`) and validated the 3
reworded comments against the actual code (`_restore_stitch` re-sets stitch after `_apply_bf_loaded`; drop handler
= `_load_bf_async`; overview = `_read_bf_arrays`). Both confirmed B2.105's seams (`self._state`/`self._region_inprog`
are the same shared mutate-in-place dicts), wiring, and faithful-twin correctness (clears `region_polys` not
`include_polys`, correct `exclude_region_cleared` label).

**1 REAL data-integrity NIT (found by the data-scientist lens, adversarially UPHELD @ conf 80) — FIXED.** The
gate-clear tests advertised "keeping the other gates" but never PINNED it: they seeded only their own gate and
never asserted the sibling survived. Because the mocked `_recompute_spatial_gates` doesn't touch `_state`, a
regressed body that ALSO did `self._state["<other>_polys"] = []` would pass all existing asserts. The verifier
confirmed the domain impact against `_recompute_spatial_gates` (@399-429): it reads `include_polys` and excludes
cells "outside all" of them, so silently clearing them flips out-of-include cells back to `excluded=False` →
back into acquisition scope / the WITec point list. **The gap was in BOTH twins — B2.98's include test AND
B2.105's region test** (a pre-existing gap I faithfully reproduced when I twinned the test).

**Fix (this increment, TEST-ONLY — `src/targeting_window.py` byte-identical to HEAD → golden provably unchanged,
suite-only):** each test now seeds the OTHER gate as a distinct sentinel and asserts it is UNTOUCHED after the
clear. Both cross-gate guards mutation-proved: injecting `self._state["region_polys"]=[]` into `_clear_include_polys`
reddens the include test's new sentinel assert; injecting `self._state["include_polys"]=[]` into
`_clear_region_polys` reddens the region test's. Suite 913 (2 tests hardened, none added); golden 31 (byte-identity).

**Lesson reinforced:** the data-scientist lens checks the DOMAIN INVARIANT (include/exclude independence), which
the dev lens and the body-identity proof both miss — the conversion was byte-perfect, but the *test* under-pinned
the invariant the handler exists to protect. See [[feedback_dual_review_finds_preexisting_bugs]].

**Risks / left open:**
- open() 1,927 (73.5% below audit). Next: `_on_show_bands_toggled`, `_on_ppc_changed` (each 1 promotion), then
  the mode-toggle cluster + `_acq_make_table`. B2.104/B2.105 now reviewed (1 NIT fixed).

## 2026-07-11 — B2.107: `_on_show_bands_toggled` (show/hide the focal-band overlay) → method + 2 tests

**Landed:** the "Show bands on image" checkbox handler (9 L). Unchecked → `_refresh_band_overlay()` (cheap hide),
return; checked → `_show_loading("Rendering focal bands …")` → `_refresh_band_overlay()` (rebuilds the grid) →
`_hide_loading()` in a `finally`. All-rewrites: `chk_show_bands`→`self._chk_show_bands` — depgraph flagged it as a
promotion but it's ALREADY an attr (assigned @6331, read at 4 other sites: display-manifest save @2253, restore
@3796-98, `_refresh_band_overlay` @1972), so a rewrite not a new promotion (grep `self\._chk_show_bands\s*=`
confirmed). No `_state`. `[body-identity PROVED]`; 1 call site rewired (`chk_show_bands.toggled.connect`).

**Tests:** 2 — the cheap hide path (unchecked → refresh, NO spinner) and the spinner-wrapped render path (checked →
`_show_loading` + `_refresh_band_overlay` + `_hide_loading` in the finally). 2 mutations proved: inverting the
`if not …isChecked()` guard makes an unchecked toggle take the spinner path → the no-spinner assert reddens;
dropping the finally's `_hide_loading()` → the checked test's hide-in-finally assert reddens.

**Verification calibration:** display-only, no file write / no science → body-identity + full suite + full golden.
open() 1,927→1,918 (−9); subscripts flat; MAX_FN_LINES unchanged. Suite 913→915; golden 31.

**Risks / left open:**
- open() 1,918 (73.6% below audit). Next: `_on_ppc_changed` (points-per-cell handler, 1 promotion), `_on_tol_changed`
  (seen adjacent @6394), then the mode-toggle cluster + `_acq_make_table`. Unreviewed: B2.107.

## 2026-07-11 — B2.108: `_on_ppc_changed` (points-per-cell spin handler) → method + 2 tests

**Landed:** the points/cell spin-box `valueChanged` handler (8 L). Updates the sample-point preview ONLY when the
preview checkbox is on, and ALWAYS recomputes the acquisition-time estimate — which it re-fetches from
`_state["_update_acq_estimate"]` as a stored by-value callable (`_acb = self._state.get(...)`; `if _acb: _acb()`).
All-rewrites: `_state`→`self._state` (default), `chk_preview_pts`→`self._chk_preview_pts` (already an attr @6864,
read at 3 other sites → a rewrite not a promotion). The `"_update_acq_estimate"` STRING literal was correctly NOT
rewritten (convert_closure rewrites NAME tokens, not string contents — confirmed in the dry-run). `[body-identity
PROVED]`; 1 call site rewired (`pts_per_cell_spin.valueChanged.connect`).

**Tests:** 2 — previewing (checkbox on → `_update_sample_preview` + estimate) and not-previewing (checkbox off →
NO preview, estimate still runs). The estimate callable is seeded as a MagicMock into `_state`, so the test also
exercises the by-value-callable retrieval. 2 mutations proved: inverting the `isChecked` guard makes an off-checkbox
run the preview → the skips-preview assert reddens; dropping `_acb()` → the always-estimate assert reddens.

**Verification calibration:** deterministic, no file write / no science → body-identity + full suite + full golden.
open() 1,918→1,910 (−8); subscripts flat; MAX_FN_LINES unchanged. Suite 915→917; golden 31.

**Risks / left open:**
- open() 1,910 (73.8% below audit). Next: `_on_tol_changed` (band-tolerance handler @6394, likely a twin of this),
  then the mode-toggle cluster + `_acq_make_table`. Unreviewed: B2.107, B2.108 — batch-review next.

## 2026-07-11 — DUAL REVIEW of the B2.107–B2.108 batch (`600a9b6..HEAD`) — CORRECTNESS CLEAN; 1 optional NIT applied

**Method (Ultracode):** review WORKFLOW (READ-ONLY prompt — the tree stayed clean). senior-dev + data-scientist
parallel, adversarial-verify gated. Script `scratchpad/review_b107_b108_batch.mjs`; 3 agents, 0 errors, ~283 s.

**Correctness: CLEAN.** Confirmed: `self._chk_show_bands` (@6350) and `self._chk_preview_pts` (@6873) are each
assigned once, before their connects (6402/6882) and any user interaction, never reassigned; `self._state = _state`
(@5853) is the same dict the registrant writes `_state["_update_acq_estimate"] = self._update_acq_estimate` (@6995)
into, and the handler reads back (@5775) — the string literal is byte-identical at both sites. **Data-scientist
(the load-bearing check):** B2.108's acq-estimate `_acb(); if _acb: _acb()` sits OUTSIDE the preview-checkbox guard,
so the estimate recomputes on EVERY points/cell change exactly as the original; only `_update_sample_preview()` is
(correctly) preview-gated; the pre-registration edge returns None under `if _acb:` (no crash, no lost update). B2.107
is purely display (no band_plan/point-list/gate writes).

**1 NIT (senior-dev), verifier-REJECTED (is_real=false, conf 73) but APPLIED anyway (cheap + true):** the
checked-path test asserted `_hide_loading.called` but didn't exercise the finally's EXCEPTION path — a happy-path
assert would survive moving `_hide_loading` out of the finally to a trailing call. The verifier ruled it
not-a-defect for this body-identical diff (the conversion can't introduce that mutation). But the observation is
factually true and the finally exists precisely for exception-safety, so I applied the hardening (test-only,
`src/targeting_window.py` byte-identical → golden unchanged): new
`test_on_show_bands_toggled_hides_the_spinner_even_if_render_raises` sets `_refresh_band_overlay.side_effect =
RuntimeError` and asserts `_hide_loading` still runs. **Mutation-proved the coverage it adds:** with `_hide_loading`
moved out of the finally, the happy-path test SURVIVES (green) while the new exception-path test REDDENS — exactly
the gap the NIT named. Also softened the happy-path comment ("hidden after the render" vs "in the finally").
Suite 917→918; golden 31 (byte-identity).

**Risks / left open:**
- open() 1,910 (73.8% below audit). Next: `_on_tol_changed` (band-tolerance handler @6394, likely a twin of
  B2.108), then the mode-toggle cluster + `_acq_make_table`. B2.107/B2.108 now reviewed.

## 2026-07-11 — B2.109: `_on_tol_changed` (band-tolerance spin handler) → method + 1 test

**Landed:** the band-tolerance spin-box `valueChanged` handler (a trivial 1-call delegator, 4 L incl. comment). A
tolerance change always changes the band layout, so it just calls `self._on_compute_bands()` (B2.74), which
recomputes the band plan and drops the per-band lifecycle state. 0 rewrites (no `_state`), 0 promotions.
`[body-identity PROVED]`; 1 call site rewired (`band_tol_spin.valueChanged.connect`).

**Test:** unlike the `_select_band` trivial-delegator precedent (which skipped a test), this one triggers band
RECOMPUTATION (acquisition-relevant), so I pinned the delegation with a 1-assert test; mutation-proved (dropping
the `_on_compute_bands()` call → the test reddens).

**Verification calibration:** deterministic delegation to an already-tested/converted method, no new logic →
body-identity + full suite + full golden. open() 1,910→1,906 (−4); subscripts flat; MAX_FN_LINES unchanged.
Suite 918→919; golden 31.

**Risks / left open:**
- open() 1,906 (73.8% below audit). Next: the mode-toggle cluster (`_toggle_exclude_mode`/`_toggle_region_mode`/
  `_toggle_include_mode`/`_toggle_nuc_edit`/`_toggle_cell_edit` — share a mutual-exclusion checkbox set; check which
  are already attrs) + `_acq_make_table`. Unreviewed: B2.109 (trivial delegator — low review value).

## 2026-07-11 — B2.110: `_toggle_exclude_mode` (enter/leave exclude click-mode) → method + 2 tests — starts the mode-toggle cluster

**Landed:** the exclude click-mode toggle (9 L). The BF click modes are MUTUALLY EXCLUSIVE — turning exclude mode
ON sets `_state["exclude_mode"] = bool(on)` and unchecks the region/blank/include mode checkboxes so only one click
mode is active; OFF just clears the flag. **THREE NEW promotions** — `chk_region_mode`/`chk_blank_mode`/
`chk_include_mode`→`self._chk_*_mode` (the shared mutual-exclusion set; NONE previously an attr — grep confirmed
0 assigns). Interesting: those checkboxes are CREATED @7018/7043/7071, which is AFTER the handler def @7007, so the
closure captured them as LATE-BINDING free vars (fine — the handler only fires on a toggle, long after open()
builds them); the promotions I added at each creation site run during open() before any toggle. Rewrite
`_state`→`self._state`; the connected `chk_exclude_mode` isn't referenced in the body. `[body-identity PROVED]`;
1 call site rewired (`chk_exclude_mode.toggled.connect`).

**Tests:** 2 — ON (flag True + all 3 siblings `setChecked(False)`) and OFF (flag False, siblings untouched). 2
mutations proved: inverting `if on` makes an OFF toggle clear the siblings → the OFF test's don't-touch-siblings
assert reddens; dropping `self._chk_include_mode.setChecked(False)` → the ON test's include assert reddens.

**Verification calibration:** deterministic mode flag + UI mutual-exclusion, no file write / no science →
body-identity + full suite + full golden. open() 1,906→1,900 (−6); subscripts flat; MAX_FN_LINES unchanged.
Suite 919→921; golden 31.

**Risks / left open:**
- open() 1,900 (73.9% below audit). The mode-toggle cluster continues: `_toggle_region_mode`/`_toggle_include_mode`
  (now `chk_region_mode`/`chk_blank_mode`/`chk_include_mode` are attrs → those become rewrites; they'll add
  `chk_exclude_mode` as the one remaining new promotion), `_toggle_blank_mode`, `_toggle_nuc_edit`,
  `_toggle_cell_edit`, then `_acq_make_table`. Unreviewed: B2.109, B2.110 — batch-review after a couple more.

## 2026-07-11 — B2.111: `_toggle_region_mode` (enter/leave exclude-region draw-mode) → method + 2 tests

**Landed:** the exclude-region draw-mode toggle (11 L). ON sets `_state["region_poly_mode"] = bool(on)` and
unchecks the exclude/blank/include sibling modes; OFF clears the flag AND resets the in-progress polygon buffer
(`_region_inprog["verts"] = []`) + `_redraw_region_inprog()`. As predicted, only ONE new promotion was needed —
`chk_exclude_mode`→`self._chk_exclude_mode` (@7011, not yet an attr); the siblings `chk_blank_mode`/
`chk_include_mode` and `_region_inprog` are already attrs (from B2.110 / earlier) → rewrites. Rewrite
`_state`→`self._state`. `[body-identity PROVED]`; 1 call site rewired (`chk_region_mode.toggled.connect`). Now ALL
four mode checkboxes (`chk_exclude_mode`/`chk_region_mode`/`chk_blank_mode`/`chk_include_mode`) are promoted, so the
remaining mode toggles are pure rewrites.

**Tests:** 2 — ON (flag + 3 siblings `setChecked(False)`) and OFF (flag cleared + polygon buffer reset + redraw +
siblings untouched). 2 mutations proved: inverting `if on` makes OFF run the on-branch (no buffer reset, siblings
touched) → the OFF test reddens; dropping the else's `_region_inprog["verts"]=[]` → the OFF buffer-reset assert
reddens.

**Verification calibration:** deterministic mode flag + UI mutual-exclusion + buffer reset, no file write / no
science → body-identity + full suite + full golden. open() 1,900→1,890 (−10); subscripts flat; MAX_FN_LINES
unchanged. Suite 921→923; golden 31.

**Risks / left open:**
- open() 1,890 (74.0% below audit). Remaining mode toggles are now pure rewrites: `_toggle_include_mode`,
  `_toggle_blank_mode`, `_toggle_nuc_edit`, `_toggle_cell_edit`; then `_acq_make_table`. Unreviewed: B2.109, B2.110,
  B2.111 — batch-review next.

## 2026-07-11 — DUAL REVIEW of the B2.109–B2.111 batch (`834d932..HEAD`) — CORRECTNESS CLEAN

**Method (Ultracode):** review WORKFLOW (READ-ONLY prompt — tree stayed clean). senior-dev + data-scientist
parallel, adversarial-verify gated. Script `scratchpad/review_b109_b111_batch.mjs`; 3 agents, 0 errors, ~271 s.

**Correctness: CLEAN.** Both personas confirmed:
- **The 4 new `self._chk_*_mode` promotions** (exclude/region/blank/include @7024/7033/7048/7077) are each assigned
  exactly once at the widget creation site, are the SAME objects the sibling handlers reference (so
  `setChecked(False)` unchecks the real widget + fires its real toggled handler). **Create-before-fire is safe**
  because the boxes start unchecked, so the in-handler `setChecked(False)` calls emit NO `toggled` signal during
  construction — no cascade fires before every promotion lands. `_state`/`_region_inprog` are the same aliased
  dicts the still-closure include/blank handlers mutate.
- **Flags not swapped (data-scientist):** `_toggle_exclude_mode` writes `_state["exclude_mode"]`,
  `_toggle_region_mode` writes `_state["region_poly_mode"]` — exactly matching the click-router keys @7386-7389
  (`exclude_mode`→`_click_exclude`, `region_poly_mode`→`_click_region_poly`), so no BF click can be mis-routed to
  exclude/keep the wrong cell. Each ON unchecks exactly the other 3 seg-mode siblings → two seg-mode click modes
  can never be simultaneously active. B2.109's delegation still triggers the band-plan recompute.

**1 NIT, verifier-REJECTED (is_real=false, conf 90), NO fix:** the seg-mode handlers uncheck only the 3 seg-mode
siblings, NOT the wider-family click modes (band_click/cell_edit/nuc_edit) — so band_click+exclude can both be
checked. Factually true, but **byte-identical to the original closures (PRE-EXISTING, not introduced by this diff)**,
and the `CanvasClickDispatcher` routes a click to the highest-PRIORITY active mode (E15: edit > polygons >
exclude/blank/band > landmark), so click handling is NOT ambiguous — it's a cosmetic checkbox-state quirk, not a
data-integrity/routing bug. Out of scope for a conversion review; NOT flagged as a task (deterministic routing =
no functional impact); recorded here for awareness only.

**Outcome:** no real findings → no fix increment. Recorded as this docs-only increment. B2.109–B2.111 reviewed
clean. Next: the remaining mode toggles (`_toggle_include_mode`, `_toggle_blank_mode`, `_toggle_nuc_edit`,
`_toggle_cell_edit` — now pure rewrites) + `_acq_make_table`.

## 2026-07-11 — B2.112: `_toggle_include_mode` (enter/leave include-region draw-mode) → method + 2 tests

**Landed:** the include-region draw-mode toggle (12 L), the twin of B2.111 for the INCLUDE gates. ON sets
`_state["include_poly_mode"] = bool(on)` + unchecks the exclude/region/blank siblings; OFF clears the flag +
resets `_region_inprog["verts"]` + redraws. **PURE REWRITE** — all 4 depgraph "promotions"
(`_region_inprog`/`chk_blank_mode`/`chk_exclude_mode`/`chk_region_mode`) are already attrs (from B2.110/B2.111),
so 0 new promotions; rewrite `_state`→`self._state` + the 4 seams. `[body-identity PROVED]`; 1 call site rewired
(`chk_include_mode.toggled.connect`).

**Tests:** 2 (ON mutual-exclusion; OFF flag-clear + buffer reset + redraw + siblings untouched), 2 mutations proved
(invert `if on` → OFF test reddens; drop the else's `_region_inprog["verts"]=[]` → OFF buffer-reset assert reddens).

**Verification calibration:** deterministic mode flag + UI mutual-exclusion + buffer reset → body-identity + full
suite + full golden. open() 1,890→1,878 (−12); subscripts flat; MAX_FN_LINES unchanged. Suite 923→925; golden 31.

**Risks / left open:**
- open() 1,878 (74.2% below audit). Remaining mode toggles: `_toggle_blank_mode`, `_toggle_nuc_edit`,
  `_toggle_cell_edit` (pure rewrites); then `_acq_make_table`. Unreviewed: B2.112.

## 2026-07-11 — B2.113: `_toggle_blank_mode` (enter/leave place-blank click-mode) → method + 2 tests

**Landed:** the place-blank click-mode toggle (8 L), the twin of `_toggle_exclude_mode` (blank mode places points,
draws no polygon → NO OFF buffer-reset branch). ON sets `_state["blank_pick_mode"] = bool(on)` + unchecks the
exclude/region/include siblings; OFF just clears the flag. PURE REWRITE — all 3 sibling checkboxes are already
attrs, 0 promotions; rewrite `_state`→`self._state` + the 3 sibling seams. `[body-identity PROVED]`; 1 call site
rewired (`chk_blank_mode.toggled.connect`).

**Tests:** 2 (ON flag + 3 siblings `setChecked(False)`; OFF flag cleared + siblings untouched), 2 mutations proved
(invert `if on` → OFF test reddens; drop `self._chk_include_mode.setChecked(False)` → ON test reddens).

**Verification calibration:** deterministic mode flag + UI mutual-exclusion → body-identity + full suite + full
golden. open() 1,878→1,870 (−8); subscripts flat; MAX_FN_LINES unchanged. Suite 925→927; golden 31.

**Risks / left open:**
- open() 1,870 (74.3% below audit). Remaining mode toggles: `_toggle_nuc_edit`, `_toggle_cell_edit` (may have more
  siblings — nuc/cell-edit are in the wider click-mode family); then `_acq_make_table`. Unreviewed: B2.112, B2.113.

## 2026-07-11 — B2.114: `_toggle_nuc_edit` (enter/leave nucleus-edit mode) → method + 2 tests

**Landed:** the nucleus-edit mode toggle (15 L) — a WIDER-FAMILY edit mode. ON sets
`_state["nucleus_edit_mode"] = bool(on)` and unchecks ALL 5 conflicting modes (the 4 seg-modes exclude/region/
include/blank PLUS `chk_cell_edit`) via a `for _m in (...)` loop wrapped in `try/except` that logs failures through
the `_logger` module global. OFF tears down the edit state: `nuc_draw_active=False`, `nucleus_sel_mask=None`,
`_region_inprog["verts"]=[]`, `_redraw_region_inprog()`, `_draw_nuc_selection()`. **PURE REWRITE** — all 6 depgraph
"promotions" (`_region_inprog` + the 5 checkboxes, incl. `chk_cell_edit` promoted back in B2.100) are already
attrs, 0 new promotions; the `_logger` module global is correctly NOT rewritten (convert_closure rewrites only the
listed names; `_logger` isn't a closure free var). `[body-identity PROVED]`; 1 call site rewired
(`chk_nuc_edit.toggled.connect`). Confirms the earlier review's "wider-family edit modes DO uncheck the seg-modes"
observation.

**Tests:** 2 — ON (flag + unchecks the exclude sibling AND `chk_cell_edit`, the wider-family one) and OFF (the full
teardown: nucleus_edit_mode/nuc_draw_active False, nucleus_sel_mask None, buffer reset, both redraws, siblings
untouched). 2 mutations proved: inverting `if on` makes OFF uncheck-siblings instead of tearing down → the OFF test
reddens; dropping `self._state["nucleus_sel_mask"]=None` → the OFF sel-mask assert reddens.

**Verification calibration:** deterministic mode flag + mutual-exclusion + edit-state teardown, no file write / no
science → body-identity + full suite + full golden. open() 1,870→1,855 (−15); subscripts flat; MAX_FN_LINES
unchanged. Suite 927→929; golden 31.

**Risks / left open:**
- open() 1,855 (74.5% below audit). Last mode toggle: `_toggle_cell_edit` (twin of this for cells); then
  `_acq_make_table`, then the remaining open() leaves, then RETARGET to `napari_explorer.main()` (3,294).
  Unreviewed: B2.112, B2.113, B2.114 — batch-review next.

## 2026-07-11 — B2.115: `_toggle_cell_edit` (enter/leave cell-edit mode) → method + 2 tests — COMPLETES the mode-toggle cluster

**Landed:** the cell-edit mode toggle (15 L), the exact twin of `_toggle_nuc_edit` for cells and the LAST of the 6
mode toggles. ON sets `_state["cell_edit_mode"] = bool(on)` + unchecks the 4 seg-modes + `chk_nuc_edit` via the
same `for`-loop/`try`/`_logger` idiom. OFF tears down: `cell_draw_active=False`, `cell_edit_selected=None`,
`_region_inprog["verts"]=[]`, `_redraw_region_inprog()`, `_draw_cell_selection()`. PURE REWRITE — all 6 depgraph
"promotions" already attrs (incl. `chk_nuc_edit` promoted in B2.99), 0 new promotions; `_logger` not rewritten.
`[body-identity PROVED]`; 1 call site rewired (`chk_cell_edit.toggled.connect`).

**Data-integrity note:** OFF clears `_state["cell_edit_selected"]` — the exact id `_on_delete_cell` (B2.92) reads to
decide what to delete — so a stale selection can't survive leaving edit mode. Pinned explicitly in the OFF test and
mutation-proved (dropping the clear reddens the selection assert).

**Tests:** 2 (ON clears all edit siblings incl. `chk_nuc_edit`; OFF full teardown). 2 mutations proved (invert
`if on` → OFF test reddens; drop `cell_edit_selected=None` → OFF selection-clear assert reddens).

**Verification calibration:** deterministic mode flag + mutual-exclusion + edit-state teardown → body-identity +
full suite + full golden. open() 1,855→1,840 (−15); subscripts flat; MAX_FN_LINES unchanged. Suite 929→931;
golden 31. **The entire mode-toggle cluster (B2.110–B2.115: exclude/region/include/blank/nuc-edit/cell-edit) is
now converted.**

**Risks / left open:**
- open() 1,840 (74.7% below audit). Next: `_acq_make_table`, then the remaining open() leaves (grep depgraph), then
  RETARGET to `napari_explorer.main()` (3,294) & `explore_window.open()` (~1,938). Unreviewed: B2.112, B2.113,
  B2.114, B2.115 — batch-review next (2 include/blank/nuc/cell toggles + the edit-mode teardowns).

## 2026-07-11 — DUAL REVIEW of the B2.112–B2.115 mode-toggle batch (`d3475a2..HEAD`) — CORRECTNESS CLEAN; 1 NIT fixed

**Method (Ultracode):** review WORKFLOW (READ-ONLY prompt — tree clean). senior-dev + data-scientist parallel,
adversarial-verify gated. Script `scratchpad/review_b112_b115_batch.mjs`; 4 agents, 0 errors, ~329 s.

**Correctness: CLEAN.** Both personas confirmed: every `self._chk_*` rewrite resolves to a promoted attr (@7078/
7087/7102/7119/7558/7664); `_logger` is a genuine module global (@36 `_logger = _get_logger("targeting")`) hit only
in the except path; the mutual-exclusion sets are byte-preserved and match the twin pattern (seg-modes uncheck the
other 3 seg-modes; edit-modes uncheck the 4 seg-modes + the twin edit box, none unchecks itself); OFF teardowns
byte-preserved (include resets buffer; blank has no else; nuc/cell clear their draw/selection state); no early-fire
hazard; call sites rewired. **Data-scientist:** flags not swapped — `include_poly_mode`/`blank_pick_mode`/
`nucleus_edit_mode`/`cell_edit_mode` match the click-router keys (@7418-23); B2.115 OFF clears `cell_edit_selected`
so `_on_delete_cell` (which does `int(id)==None` → always False → deletes nothing) can't delete the wrong cell;
redraws not swapped; and unchecking a checked edit box emits `toggled(False)` → runs the twin's OFF teardown.

**1 REAL test-coverage NIT (senior-dev, adversarially UPHELD conf 95) — FIXED:** the two EDIT-mode ON tests
(`test_toggle_nuc_edit_on_*`, `test_toggle_cell_edit_on_*`) asserted only 2 of the 5 siblings the loop unchecks
(exclude + the edit sibling), so a mutation dropping region/include/blank from the loop tuple would SURVIVE
(MagicMock auto-creates the unasserted attrs — the verifier confirmed empirically). Contrast: the include/blank ON
tests already assert all 3 seg siblings. **Fix (this increment, TEST-ONLY, source byte-identical → golden
unchanged):** both edit-mode ON tests now `assert_called_once_with(False)` on ALL 5 siblings; mutation-proved —
dropping `chk_region_mode` from the nuc-edit loop now reddens (it survived before). Suite 931 (2 tests hardened,
none added).

**2nd NIT (data-scientist), NO fix:** the seg→edit asymmetric mutual exclusion (seg-modes don't uncheck the edit
modes) — the SAME pre-existing quirk flagged in the B2.109-111 review; byte-identical to the originals, harmless
because `CanvasClickDispatcher` dispatches in strict priority order (cell_edit > nucleus_edit > region_poly >
include_poly > exclude > blank) so exactly one handler fires. Out of scope; noted for awareness only.

**Lesson reinforced:** a subset assert on a fan-out (loop over N widgets) under-pins it — MagicMock swallows the
unasserted members, so a dropped loop member survives. Pin EVERY member of a mutual-exclusion / fan-out set. See
[[feedback_guards_check_bindings_not_values]].

**Risks / left open:**
- open() 1,840 (74.7% below audit). The mode-toggle cluster (B2.110–B2.115) is DONE + reviewed. Next:
  `_acq_make_table`, remaining open() leaves, then RETARGET to `napari_explorer.main()` (3,294).

## 2026-07-11 — B2.116: `_on_load_bands` (the "Load band result files" dialog handler) → method + 2 tests

**Landed:** the "Load band result files" button handler (7 L, depgraph top 7.0). Opens a multi-select
`QFileDialog.getOpenFileNames` (in-body import) for WITec band-result CSVs and, if any chosen, calls
`self._log(self._load_band_results(files))` — `_load_band_results` ingests them into the analysis. Trivial
delegator: 0 rewrites (no `_state`, the QFileDialog import is already in-body), 0 promotions. `[body-identity
PROVED]`; 1 call site rewired (`btn_load_bands.clicked.connect`).

**Acquisition note:** this feeds band results into the analysis, so it's acquisition-relevant even though it just
delegates. Pinned with 2 tests: delegates the exact chosen paths to `_load_band_results`; a cancelled dialog (empty
list) is a no-op. 2 mutations proved: inverting `if files` makes a cancel call `_load_band_results([])` → the cancel
test reddens; passing `[]` instead of `files` → the delegation-arg test reddens (asserts
`assert_called_once_with([...])`).

**Verification calibration:** deterministic delegation to an already-existing loader, no new logic → body-identity
+ full suite + full golden. open() 1,840→1,833 (−7); subscripts flat; MAX_FN_LINES unchanged. Suite 931→933;
golden 31.

**Risks / left open:**
- open() 1,833 (74.8% below audit). Next depgraph leaves (both 7.0, 0 promotions): `_on_load_band_result`,
  `_load_session_path`, then `_acq_make_table`. Unreviewed: B2.116.

## 2026-07-11 — B2.117: `_on_load_band_result` (single-file "Load a band result" dialog handler) → method + 2 tests

**Landed:** the single-file band-result loader button handler (7 L) — the singular twin of B2.116 `_on_load_bands`.
Opens a single-file `QFileDialog.getOpenFileName` (in-body import) and, if a path is chosen, calls
`self._log("[bands] " + self._load_band_result(_f))` (`_load_band_result` ingests one file and returns a status
string that is prefixed + logged). Trivial delegator: 0 rewrites (no `_state`), 0 promotions. `[body-identity
PROVED]`; 1 call site rewired (`btn_load_band_result.clicked.connect`).

**Tests:** 2 (delegates the exact chosen path — the loader's return is set to a str since it is concatenated;
cancel/empty-path → no-op). 2 mutations proved: inverting `if _f` calls the loader on cancel → the cancel test
reddens; passing `""` instead of `_f` → the delegation-arg test reddens.

**Verification calibration:** deterministic delegation to an already-existing single-file loader → body-identity +
full suite + full golden. open() 1,833→1,826 (−7); subscripts flat; MAX_FN_LINES unchanged. Suite 933→935; golden 31.

**Risks / left open:**
- open() 1,826 (74.9% below audit). Next: `_load_session_path` (7.0, 0 promotions), then `_acq_make_table`, then
  the remaining leaves; then RETARGET to `napari_explorer.main()` (3,294). Unreviewed: B2.116, B2.117.

## 2026-07-11 — B2.118: `_load_session_path` (non-interactive synchronous session load) → method + 1 test

**Landed:** the scripting/harness session loader (5 L + docstring). Reads a session bundle via `_read_session`
(B2.75), applies it via `_apply_session` (B2.82) on the calling thread, and RETURNS the decoded bundle. Registered
by-value in `_targeting_session_ops["load_path"]` — the SAME hook the golden GUI-capture harness uses to load its
fixture session, so the golden's load scenarios directly exercise this method (a real before/after). Trivial
delegator: 0 rewrites (no `_state`), 0 promotions. `[body-identity PROVED]`; 1 by-value call site rewired (the
ops-dict assignment `_targeting_session_ops["load_path"] = self._load_session_path`).

**Test:** 1 — pins read→apply→return: `_read_session` called with the path, `_apply_session` called with EXACTLY
the read bundle, and the same bundle returned. Mutation-proved: applying `None` instead of the read bundle reddens
the apply assert.

**Verification calibration:** deterministic session-load delegation to two already-converted methods; ALSO
golden-exercised (the capture harness calls it), so body-identity + full suite + full golden all cover it. open()
1,826→1,818 (−8); subscripts flat; MAX_FN_LINES unchanged. Suite 935→936; golden 31.

**Risks / left open:**
- open() 1,818 (75.0% below audit — three-quarters cut). Next: `_acq_make_table` (15 L, 4 promotions — check
  which are attrs), the remaining open() leaves (`_on_open_bf`, `_on_laser_obj_changed`, `_click_region_poly`,
  `_click_include_poly`, `_toggle_band_click`, `_on_browse_csv`, …), then RETARGET to `napari_explorer.main()`
  (3,294). Unreviewed: B2.116, B2.117, B2.118 — batch-review next (3 trivial loaders).

## 2026-07-11 — DUAL REVIEW of the B2.116–B2.118 loader batch (`5180811..HEAD`) — CORRECTNESS CLEAN; 1 NIT fixed

**Method (Ultracode):** review WORKFLOW (READ-ONLY prompt — tree clean). senior-dev + data-scientist parallel,
adversarial-verify gated. Script `scratchpad/review_b116_b118_batch.mjs`; 3 agents, 0 errors, ~370 s.

**Correctness: CLEAN.** Both personas confirmed all 3 delegators byte-identical to the base-commit closures (only
the `self` param + 4-space dedent differ): in-body `QFileDialog` imports preserved; the singular handler's
`"[bands] "` prefix preserved; `_load_session_path`'s read→apply→return order preserved. Every self.-callee exists
(`_log`, `_load_band_results`, `_load_band_result`, `_read_session`, `_apply_session`); both `clicked.connect` sites
AND the by-value `_targeting_session_ops["load_path"]` registration rewired to bound methods, and the
`gui_capture.py:1103 load_path(session_path)` consumer is satisfied identically by a bound method. Data-scientist:
exact paths/bundle passed untouched (list order preserved, no truncation/dedup), cancel guards block empty inputs,
`_load_session_path` applies EXACTLY the read bundle (not stale/None) and returns it.

**1 confirmed cosmetic NIT (senior-dev, is_real=true conf 80, mutation-verified by the reviewer) — FIXED:**
`test_on_load_band_result_loads_the_chosen_file` pinned only the delegation arg, never the `"[bands] "` prefix
passed to `_log`, so a future edit dropping the prefix would pass silently (MagicMock swallows the `_log` call —
the reviewer ran a prefix-dropped mutant and the test still passed). **Fix (this increment, TEST-ONLY, source
byte-identical → golden unchanged):** the test now `assert_called_once_with("[bands] loaded 1 band")` on `_log`;
mutation-proved (dropping the prefix in `_on_load_band_result` now reddens). Cosmetic (a log-line distinguisher),
but a confirmed gap and a 1-line fix. Suite 936 (1 test hardened, none added).

**Note:** this is the SAME family as the edit-mode-loop NIT (B2.112-115 review) — a MagicMock silently absorbs any
call whose args aren't asserted, so "delegation is called" ≠ "delegation is called with the right value/format".
See [[feedback_guards_check_bindings_not_values]].

**Risks / left open:**
- open() 1,818 (75.0% below audit). B2.116–B2.118 reviewed. Next: `_acq_make_table`, remaining open() leaves, then
  RETARGET to `napari_explorer.main()` (3,294).

## 2026-07-11 — B2.119: `_acq_make_table` (build a compact read-only results table) → method + 1 test; + dead-import cleanup

**Landed:** the acquisition-panel table factory (15 L). A PURE Qt factory — it doesn't reference `self`; it builds
a `QTableWidget(0, len(headers))`, sets the header labels, hides the vertical header, makes it read-only
(`NoEditTriggers`) + non-selectable (`NoSelection`), disables the vertical scrollbar, and resizes columns to
content. It captured 4 Qt aliases (`Qt`, `_QAIV`, `_QHV`, `_QTW`) from open()'s scope → these become 4 INJECTED
in-method imports (they're Qt import aliases, not widgets or `_state`, so NOT promotions). `[body-identity PROVED]`;
2 call sites rewired (`tbl_acq_bands`/`tbl_acq_sens = self._acq_make_table([...])`).

**Dead-import cleanup (part of the increment):** giving the method its own imports orphaned the open()-level
multi-import `from qtpy.QtWidgets import (QTableWidget as _QTW, QTableWidgetItem as _QTWI, QHeaderView as _QHV,
QAbstractItemView as _QAIV)` — all 4 aliases are now used ONLY inside converted methods that carry their own
imports (`_QTWI` was orphaned earlier by B2.86 `_acq_cell`; `_QTW`/`_QHV`/`_QAIV` by this increment). Removed it;
verified safe by grep (no open()-level refs) + the dangling-globals guard. Same pattern as the dead-`import os as
_os`/`threading` removals in B2.82-84.

**Test:** 1 — builds a real `QTableWidget` (via the `_app` Qt fixture) with 3 headers and asserts columns=3, the 3
header labels, and rows=0. 2 mutations proved: dropping `setHorizontalHeaderLabels(headers)` → the header-labels
assert reddens; hardcoding `_QTW(0, 0)` → the column-count assert reddens.

**Verification calibration:** deterministic Qt widget factory, no `self`/state/science → body-identity + full suite
+ full golden (the golden renders the acquisition panel, which builds these tables). open() 1,818→1,799 (−19);
subscripts flat; MAX_FN_LINES unchanged. Suite 936→937; golden 31.

**Risks / left open:**
- open() 1,799 (75.3% below audit — under 1,800). Next depgraph leaves: `_on_open_bf`, `_on_laser_obj_changed`,
  `_click_region_poly`, `_click_include_poly`, `_toggle_band_click`, `_on_browse_csv`; then RETARGET to
  `napari_explorer.main()` (3,294). Unreviewed: B2.119.

## 2026-07-11 — B2.120: `_add_landmark` (append a new empty registration landmark) → method + 1 test

**Landed:** the "Add landmark" button handler (6 L). Appends an EMPTY placeholder landmark
(`{"label": f"P{n+1}", "pixel": None, "stage": None, "z": None}`) to `_state["landmarks"]`, rebuilds the landmark
table, and arms the NEW landmark (index `len-1`) so the next BF click sets its pixel coordinate. Only
`_state`→`self._state`, 0 promotions. `[body-identity PROVED]`; 1 call site rewired (`_btn_add_lm.clicked.connect`).

**Science note:** landmarks feed the image↔stage affine registration that maps cell pixels to stage coordinates
for the WITec targets — BUT this handler only adds an empty placeholder (pixel/stage/z all None, filled later by
`_arm_landmark`+`_click_landmark`), and the conversion is byte-identical, so no registration math changes. No
RESEARCH_NOTEBOOK entry. Pinned with 1 test: the placeholder shape + the 1-based `P{n+1}` label + `rebuild_table`
+ arming the new index. 2 mutations proved: label `P{n}` (off-by-one) → the label assert reddens; arm `len`
instead of `len-1` (arms a non-existent index) → the armed-index assert reddens.

**Verification calibration:** deterministic list-append + UI refresh, no science computed → body-identity + full
suite + full golden. open() 1,799→1,792 (−7); subscripts flat; MAX_FN_LINES unchanged. Suite 937→938; golden 31.

**Risks / left open:**
- open() 1,792 (75.4% below audit). Next: `_quick_add_corners`, `_resync_excl`, `_on_open_bf`,
  `_on_laser_obj_changed`, the `_click_region_poly`/`_click_include_poly` twins, `_toggle_band_click`; then
  RETARGET to `napari_explorer.main()` (3,294). Unreviewed: B2.119, B2.120 — batch-review after a couple more.

## 2026-07-11 — B2.121: `_on_excl_vis` (toggle the excluded-cells overlay visibility) → method + 1 test

**Landed:** the "show excluded cells" checkbox handler (5 L). Display-only: flips
`_state["layer_display"]["excluded_cells"]["visible"] = bool(on)` and calls `_apply_layer_display()`. The purple
manual-excluded fill path is always built, so `_apply_layer_display` just toggles its visibility — no coverage
rebuild. Only `_state`→`self._state`, 0 promotions. `[body-identity PROVED]`; 1 call site rewired
(`_chk_excl.toggled.connect`).

**Test:** 1 — flips the nested `visible` flag to match the toggle arg and re-applies the layer display. 2 mutations
proved: inverting `bool(on)` → the visible-flag assert reddens; dropping `_apply_layer_display()` → the re-apply
assert reddens.

**Verification calibration:** display-only overlay-visibility toggle, no file write / no science → body-identity +
full suite + full golden. open() 1,792→1,787 (−5); subscripts flat; MAX_FN_LINES unchanged. Suite 938→939; golden 31.

**Risks / left open:**
- open() 1,787 (75.4% below audit). Next: `_on_band_row_clicked`, `_quick_add_corners`, `_resync_excl`,
  `_on_open_bf`, `_on_laser_obj_changed`, `_click_region_poly`/`_click_include_poly`, `_toggle_band_click`; then
  RETARGET to `napari_explorer.main()` (3,294). Unreviewed: B2.119, B2.120, B2.121 — batch-review next.

## 2026-07-11 — DUAL REVIEW of the B2.119–B2.121 batch (`ca2ac20..HEAD`) — CORRECTNESS CLEAN; 2 NITs fixed

**Method (Ultracode):** review WORKFLOW (READ-ONLY prompt — tree clean). senior-dev + data-scientist parallel,
adversarial-verify gated. Script `scratchpad/review_b119_b121_batch.mjs`; 4 agents, 0 errors, ~330 s.

**Correctness: CLEAN.** Confirmed:
- **B2.119 dead-import removal SAFE** — whole-file grep: `_QTW`/`_QHV`/`_QAIV` appear ONLY inside `_acq_make_table`
  (which carries its own imports), `_QTWI` ONLY inside `_acq_cell` (its own import). The removed open()-level 4-way
  import was already partially dead (`_QTWI` since B2.86) and is now fully dead → no open()-scope NameError. The 4
  injected in-method imports match the body's aliases exactly (incl. `Qt`).
- **B2.120** placeholder is EMPTY (pixel/stage/z all None — no fabricated coords enter the registration set); the
  1-based `P{n+1}` label + armed index `len-1` are byte-preserved; the click path is correct end-to-end
  (`_arm_landmark`→`next_landmark_to_place` returns the armed index iff pixel is None → `_click_landmark` writes
  that landmark's pixel).
- **B2.121 visibility ≠ membership (the load-bearing check):** it writes ONLY
  `_state["layer_display"]["excluded_cells"]["visible"]` and calls `_apply_layer_display`, which only calls display
  setters and NEVER writes `c["excluded"]`. Exclusion MEMBERSHIP lives in `c["excluded"]`, read by every point-list
  filter + the `analysis_ingest` `excluded_ids` choke-point → toggling the overlay cannot change which cells are
  excluded from the point list or analysis.
- `self._state = _state` assigned once (@5994), never reassigned → the method and surviving closures share one
  AppState object; the closure→method distinction has zero behavioral effect.

**2 confirmed test-coverage NITs (senior-dev) — FIXED:** same family as the `[bands]`-prefix / edit-mode-loop NITs
(the test pins the happy quantities but not the specific behavior the conversion preserves). (1)
`test_acq_make_table` asserted columns/headers/rows but NOT the read-only (`NoEditTriggers`) / no-selection
(`NoSelection`) config — the table's STATED PURPOSE; a mutation making it editable would pass silently (verifier
conf 85). (2) `test_on_excl_vis` passed a real `bool`, so the `bool(on)` coercion was unexercised. **Fix (this
increment, TEST-ONLY, source byte-identical → golden unchanged):** the acq test now asserts
`editTriggers()==NoEditTriggers` + `selectionMode()==NoSelection`; the excl test now also passes `1` and asserts
`is True`. Both mutation-proved (`NoEditTriggers`→`AllEditTriggers` reddens; dropping `bool()` reddens). Suite 939
(2 tests hardened, none added).

**Risks / left open:**
- open() 1,787 (75.4% below audit). B2.119–B2.121 reviewed. Next: `_on_band_row_clicked`, `_quick_add_corners`,
  `_resync_excl`, `_on_open_bf`, `_on_laser_obj_changed`, `_click_region_poly`/`_click_include_poly`,
  `_toggle_band_click`; then RETARGET to `napari_explorer.main()` (3,294).

## 2026-07-11 — B2.122: `_on_band_row_clicked` (highlight the band for the clicked list row) → method + 2 tests

**Landed:** the band-list `itemClicked` handler (8 L). A row click HIGHLIGHTS that band only (export is the per-row
Export button): reads `band_plan`, and if the current row is in bounds calls `self._select_band(bands[row].index)`
— note it selects by the band's own `.index`, not the raw row. No band plan → early return. All-rewrites
(`_state`→`self._state`, `band_list`→`self._band_list` already an attr — 5 other uses, a rewrite not a promotion),
0 promotions. `[body-identity PROVED]`; 1 call site rewired (`band_list.itemClicked.connect`).

**Tests:** 2 — the row→band.index mapping (3 bands, click row 1 whose band has `.index=7` → `_select_band(7)`, so
the row-vs-index distinction is pinned) and the no-band-plan no-op. 2 mutations proved: dropping `.index` (select
the band object instead of its index) → the highlight test reddens; removing the `if _bp is None: return` early
return → the no-op test reddens.

**Verification calibration:** deterministic display highlight, no file write / no science → body-identity + full
suite + full golden. open() 1,787→1,779 (−8); subscripts flat; MAX_FN_LINES unchanged. Suite 939→941; golden 31.

**Risks / left open:**
- open() 1,779 (75.6% below audit). Next: `_quick_add_corners`, `_resync_excl`, `_click_exclude`, `_on_open_bf`,
  `_on_laser_obj_changed`, `_click_region_poly`/`_click_include_poly`, `_toggle_band_click`; then RETARGET to
  `napari_explorer.main()` (3,294). Unreviewed: B2.122.

## 2026-07-11 — B2.123: `_quick_add_corners` (replace landmarks with the default corner set) → method + 2 tests

**Landed:** the "quick add corners" convenience button handler (6 L). Replaces `_state["landmarks"]` with
`_lmk.default_corner_landmarks()` (a fixed set of corner placeholders from the `landmarks` module), clears
`active_landmark`, refreshes the landmark table + corner overlay + fit accuracy, and — only if a BF image is loaded
— arms the first corner (`_arm_landmark(0)`) for the next click. Rewrite `_state`→`self._state` + injected in-method
`import landmarks as _lmk` (a module alias, like the many other `_lmk` in-method imports in converted methods, not
a promotion). `[body-identity PROVED]`; 1 call site rewired (`_btn_quick_corners.clicked.connect`).

**Science note:** landmark-adjacent (feeds the image↔stage registration), but byte-identical — it calls the same
`default_corner_landmarks()`, so no coordinate values change. No RESEARCH_NOTEBOOK entry. 2 tests: replaces with
the REAL module defaults (asserted against `landmarks.default_corner_landmarks()`, not fabricated) + clears active +
refreshes + arms corner 0 (BF present); and the no-BF path does NOT arm. 2 mutations proved: not clearing
`active_landmark` → the clear assert reddens; inverting the `bf_img is not None` arm guard → BOTH tests redden
(no-arm-with-BF, arm-without-BF).

**Verification calibration:** deterministic list-replace + UI refresh, no science computed → body-identity + full
suite + full golden. open() 1,779→1,772 (−7); subscripts flat; MAX_FN_LINES unchanged. Suite 941→943; golden 31.

**Risks / left open:**
- open() 1,772 (75.7% below audit). Next: `_resync_excl`, `_click_exclude`, `_on_open_bf`, `_on_laser_obj_changed`,
  `_click_region_poly`/`_click_include_poly`, `_toggle_band_click`; then RETARGET to `napari_explorer.main()`
  (3,294). Unreviewed: B2.122, B2.123 — batch-review next.

## 2026-07-11 — DUAL REVIEW of the B2.122–B2.123 batch (`165b8b1..HEAD`) — CLEAN

**Method (Ultracode):** review WORKFLOW (READ-ONLY prompt — tree clean). senior-dev + data-scientist parallel,
adversarial-verify gated. Both ZERO findings. Script `scratchpad/review_b122_b123_batch.mjs`; 2 agents, 0 errors,
~160 s.

**Both personas converge — NO defects.**
- **B2.123 registration-safety (the load-bearing check):** installs EXACTLY `landmarks.default_corner_landmarks()`
  (verified in landmarks.py:55-58 — returns a FRESH list of the full 4-corner set, every coord placeholder-only
  `{"label":lbl,"pixel":None,"stage":None,"z":None}` over CORNER_LABELS): no fabricated/edited coordinates, no
  partial list, new list+dicts each call (no aliasing). `active_landmark=None` so no stale index survives; arms
  corner 0 ONLY with a BF (no-BF → no-op, active stays None). Seams sound: `self._state` IS the same AppState the
  closure used (aliased @6012, published to `_targeting_shared["state"]`), so the replaced landmark list is exactly
  what the downstream affine fit reads; injected `import landmarks as _lmk` resolves to the same cached module as
  open()'s original binding. **Noted (by-design, NOT a regression):** it's a DESTRUCTIVE reset — prior corners are
  discarded — identical to the original closure.
- **B2.122 highlight-only:** `_select_band` sets `self._state["selected_band"]` (a DISPLAY selection) + row-highlight
  + edge redraw; it does NOT touch band export, cells, exclusion, or acquisition data. `self._band_list` (= the
  local @6529, before the connect @6546) is the same widget; the None guard + `0<=row<len(bands)` bounds are
  preserved; selects by band `.index` not the raw row.
- Both call sites rewired; no dangling bare-closure refs (only a doc comment @2041); all 4 tests redden on the
  stated mutations (distinct row-1 vs .index-7 catches a row/index swap).

**Outcome:** no real findings → no fix increment. Recorded as this docs-only increment. B2.122–B2.123 reviewed
clean. Next: `_resync_excl`, `_click_exclude`, `_on_open_bf`, `_on_laser_obj_changed`, `_click_region_poly`/
`_click_include_poly`, `_toggle_band_click`; then RETARGET to `napari_explorer.main()` (3,294).

## 2026-07-11 — B2.124: `_resync_excl` (sync the excluded-cells checkbox to display state) → method + 1 test

**Landed:** a layer-display resyncer (5 L) registered by-value in `_ld_resyncers` (the list of callbacks invoked
when the display state changes). Sets the excluded-cells checkbox to match
`_state["layer_display"]["excluded_cells"]["visible"]`, with `blockSignals(True)` … `blockSignals(False)` around the
`setChecked` so the resync does NOT re-fire `_on_excl_vis` (the toggle handler). NEW promotion `_chk_excl`→
`self._chk_excl` (created @7544, used by the setup rows AND this handler → added `self._chk_excl = _chk_excl` at the
creation site, kept the local). Rewrite `_state`→`self._state`. `[body-identity PROVED]`; 1 by-value call site
rewired (`_ld_resyncers.append(self._resync_excl)`).

**Test:** 1 — `setChecked` called once with the state's `visible` flag, and `blockSignals` called `[True, False]`
around it (via `assert_has_calls`). 2 mutations proved: inverting the `bool(...)` value → the setChecked assert
reddens; dropping `blockSignals(True)` → the block-order `assert_has_calls([True, False])` reddens.

**Verification calibration:** display-state ↔ checkbox sync, no file write / no science → body-identity + full
suite + full golden. open() 1,772→1,768 (−4); subscripts flat; MAX_FN_LINES unchanged. Suite 943→944; golden 31.

**Risks / left open:**
- open() 1,768 (75.8% below audit). Next: the click-dispatcher leaves `_click_exclude`/`_click_blank`/`_click_band`
  (twins of the converted `_click_cell_edit`/`_click_region_poly`?), `_on_open_bf`, `_on_laser_obj_changed`,
  `_toggle_band_click`; then RETARGET to `napari_explorer.main()` (3,294). Unreviewed: B2.124.

## 2026-07-11 — B2.125: `_click_exclude` (exclude the cell at a BF click) → method + 2 tests

**Landed:** the exclude click-mode handler (5 L), registered on the `CanvasClickDispatcher` as the "exclude" entry.
Ignores double-clicks (`if event.double(): return`); a single click maps the scene pos to view coords via
`self._plot` and calls `self._toggle_cell_exclusion(float(x), float(y))`. All-rewrites (`plot`→`self._plot` already
an attr), 0 promotions; no `_state`. `[body-identity PROVED]`; 1 by-value call site rewired (the
`.register("exclude", …, self._click_exclude)` dispatcher entry).

**Data-integrity note:** `_toggle_cell_exclusion` toggles a cell's exclusion, and excluding a cell drops its Raman
from ALL analysis via the `analysis_ingest` choke-point ([[project_exclude_data_integrity]]). This handler only
routes the click to that method (which does the actual membership change) and the conversion is byte-identical, so
the exclusion semantics are unchanged. Pinned with 2 tests: a single click forwards the mapped (x, y) to
`_toggle_cell_exclusion`; a double-click is ignored. 2 mutations proved: inverting the double guard makes a single
click a no-op AND a double click toggle (both tests redden); swapping x/y → the single-click test reddens (called
with (6.0, 5.0)).

**Verification calibration:** deterministic click routing to an already-tested toggle, no science computed here →
body-identity + full suite + full golden. open() 1,768→1,762 (−6); subscripts flat; MAX_FN_LINES unchanged.
Suite 944→946; golden 31.

**Risks / left open:**
- open() 1,762 (75.8% below audit). Next: `_click_blank`, `_click_band` (twins of this), `_on_open_bf`,
  `_on_laser_obj_changed`, `_toggle_band_click`; then RETARGET to `napari_explorer.main()` (3,294). Unreviewed:
  B2.124, B2.125 — batch-review next.

## 2026-07-11 — DUAL REVIEW of the B2.124–B2.125 batch (`d696de0..HEAD`) — CORRECTNESS CLEAN; 1 ordering NIT fixed

**Method (Ultracode):** review WORKFLOW (READ-ONLY prompt — tree clean). senior-dev + data-scientist parallel,
adversarial-verify gated. Script `scratchpad/review_b124_b125_batch.mjs`; 3 agents, 0 errors, ~287 s.

**Correctness: CLEAN.**
- **B2.125 exclusion-safety (data-scientist, load-bearing):** byte-identical except the `plot`→`self._plot` seam
  (same ViewBox object @6066-67); forwards `float(_vp.x())` as x, `float(_vp.y())` as y to `_toggle_cell_exclusion`
  in the CORRECT order with NO swap/offset/scaling (the distinct 5.0/6.0 test coords would break on a swap);
  double-clicks are ignored BEFORE any toggle → a stray double can't toggle the wrong cell; the handler has no side
  effect beyond that call, so the conversion cannot change which cell is excluded.
- **B2.124** display-only: reads `["excluded_cells"]["visible"]` (the visibility flag, NOT any per-cell
  excluded/excl_reason MEMBERSHIP field); the `self._chk_excl` promotion is assigned once @7552 before any resyncer
  fires (`_ld_resyncers` is iterated only by `_resync_layer_panel` on restore); both call sites rewired.

**1 confirmed ordering NIT (senior-dev, is_real=true conf 90, mutation-verified) — FIXED:** `test_resync_excl`
asserted `blockSignals(True)`/`blockSignals(False)` are PRESENT (`assert_has_calls` on the blockSignals child mock)
+ `setChecked(False)`, but NOT that `setChecked` runs BETWEEN them. Because `assert_has_calls` on ONE child mock
only orders THAT mock's calls (and `setChecked` is a SIBLING child mock), a reorder — `setChecked` before
`blockSignals(True)` — stayed green. That ordering is the invariant the seam protects (block BEFORE setChecked, else
Qt's `toggled` re-fires `_on_excl_vis` during the resync). **Fix (this increment, TEST-ONLY, source byte-identical →
golden unchanged):** assert the full interleaved sequence on the PARENT widget mock:
`ns._chk_excl.mock_calls == [call.blockSignals(True), call.setChecked(False), call.blockSignals(False)]`.
Mutation-proved: reordering `setChecked` before the block now reddens (it survived the presence-only assert).

**Lesson (new variant):** `assert_has_calls` on a single child mock pins THAT mock's call order but NOT the
interleaving with SIBLING method calls on the same object — for cross-method ordering (block→set→unblock), assert
the PARENT mock's `mock_calls`. See [[feedback_guards_check_bindings_not_values]].

**Risks / left open:**
- open() 1,762 (75.8% below audit). B2.124–B2.125 reviewed. Next: `_click_blank`, `_click_band`, `_on_open_bf`,
  `_on_laser_obj_changed`, `_toggle_band_click`; then RETARGET to `napari_explorer.main()` (3,294).

## 2026-07-11 — B2.126: `_click_blank` (place/remove a blank point at a BF click) → method + 2 tests

**Landed:** the blank-pick click-mode handler (5 L), the exact twin of B2.125 `_click_exclude`. Ignores
double-clicks; a single click maps the scene pos to view coords via `self._plot` and calls
`self._place_or_remove_blank(float(x), float(y))` (blanks = background-reference acquisition targets exported with
the cell point list). All-rewrites (`plot`→`self._plot` already an attr), 0 promotions, no `_state`.
`[body-identity PROVED]`; 1 by-value call site rewired (the `.register("blank", …, self._click_blank)` dispatcher
entry). 2 tests (single click → `_place_or_remove_blank(5.0, 6.0)`; double-click ignored); 2 mutations proved
(invert the double guard → both tests redden; swap x/y → single-click test reddens).

**Verification calibration:** deterministic click routing, no science computed here → body-identity + full suite +
full golden. open() 1,762→1,756 (−6); subscripts flat; MAX_FN_LINES unchanged. Suite 946→948; golden 31.

**Risks / left open:**
- open() 1,756 (75.9% below audit). Next: `_click_band` (twin), `_on_open_bf`, `_on_laser_obj_changed`,
  `_toggle_band_click`; then RETARGET to `napari_explorer.main()` (3,294). Unreviewed: B2.126.

## 2026-07-11 — B2.127: `_click_band` (route a BF click to the band handler) → method + 2 tests

**Landed:** the band click-mode handler (5 L), the third twin of `_click_exclude`/`_click_blank`. Ignores
double-clicks; a single click maps the scene pos to view coords via `self._plot` and calls
`self._handle_band_click(float(x), float(y))` (B2.94, highlights the band at the click). All-rewrites
(`plot`→`self._plot` already an attr), 0 promotions, no `_state`. `[body-identity PROVED]`; 1 by-value call site
rewired (the `.register("band", …, self._click_band)` dispatcher entry). 2 tests (single click →
`_handle_band_click(5.0, 6.0)`; double-click ignored); 2 mutations proved (invert double guard → both redden;
swap x/y → single-click test reddens).

**Dispatcher-family status (VERIFIED by grep, not assumed — "check the artifact you cite"):** 5 of the 7
`CanvasClickDispatcher` handlers are now methods (`_click_cell_edit`/`_click_nucleus_edit`/`_click_exclude`/
`_click_blank`/`_click_band`); `_click_region_poly` + `_click_include_poly` are STILL closures (they're the polygon
draw-mode click handlers — likely append to `_region_inprog["verts"]` + commit on double, so a richer body than
these single-line delegators).

**Verification calibration:** deterministic click routing, no science computed here → body-identity + full suite +
full golden. open() 1,756→1,750 (−6); subscripts flat; MAX_FN_LINES unchanged. Suite 948→950; golden 31.

**Risks / left open:**
- open() 1,750 (76.0% below audit — three-quarters-plus). Next: `_click_region_poly`/`_click_include_poly`
  (polygon draw handlers), `_on_open_bf`, `_on_laser_obj_changed`, `_toggle_band_click`; then RETARGET to
  `napari_explorer.main()` (3,294). Unreviewed: B2.126, B2.127 — batch-review next.

## 2026-07-11 — DUAL REVIEW of the B2.126–B2.127 batch (`2578a56..HEAD`) — CLEAN

**Method (Ultracode):** review WORKFLOW (READ-ONLY prompt — tree clean). senior-dev + data-scientist parallel,
adversarial-verify gated. Both ZERO findings. Script `scratchpad/review_b126_b127_batch.mjs`; 2 agents, 0 errors,
~128 s.

**Both personas converge — NO defects.**
- **Byte-identity & identity seam:** both methods are character-for-character identical to their closures apart
  from `plot`→`self._plot`, which is a no-op — `plot = _pg_setup.PlotWidget(); self._plot = plot` (@6080-81) bind
  the SAME object, so `mapSceneToView` resolves identically.
- **Correct non-swapped targets:** `_click_blank`→`self._place_or_remove_blank`, `_click_band`→`self._handle_band_click`;
  both targets exist (@4945, @5621) and agree on the (x, y) signature. Distinct 5.0/6.0 probes catch a transpose.
- **No cross-wiring:** the dispatcher predicates read the right flags (`blank_pick_mode` @5820, `band_click_mode`
  @6545); a blank click cannot run the band handler or place a blank at the wrong coord, and vice versa.
- Double-clicks ignored before any action; both `.register(...)` entries rewired to bound methods; no dangling
  closure refs; 4 tests mutation-verified RED by the reviewer.

**Out-of-scope note (senior-dev, PRE-EXISTING across all handlers, NO action):** the unit tests exercise the
methods DIRECTLY with a mock self, not the dispatcher `.register()` wiring — so a hypothetical swap of two
`register(...)` lines wouldn't be unit-caught. The wiring is correct by inspection, and the golden renders the
targeting panel. Not introduced by this diff; a whole-dispatcher integration test is a possible future hardening
but out of scope for a body-identity conversion review.

**Outcome:** no real findings → no fix increment. Recorded as this docs-only increment. B2.126–B2.127 reviewed
clean. Next: `_click_region_poly`/`_click_include_poly` (polygon draw handlers — richer bodies), `_on_open_bf`,
`_on_laser_obj_changed`, `_toggle_band_click`; then RETARGET to `napari_explorer.main()` (3,294).

## 2026-07-11 — B2.128: `_click_region_poly` (draw the exclude-region polygon) → method + 2 tests

**Landed:** the region-polygon draw click handler (7 L). Maps the scene pos to view coords via `self._plot`, then:
double-click → `self._commit_region_polygon(x, y)` (finishes the polygon, which re-gates cells → data-integrity);
single click → append `[x, y]` to `self._region_inprog["verts"]` + `self._redraw_region_inprog()`. All-rewrites
(`plot`→`self._plot`, `_region_inprog`→`self._region_inprog` both already attrs), 0 promotions, no `_state`.
`[body-identity PROVED]`; 1 by-value call site rewired (the `.register("region_poly", …, self._click_region_poly)`
dispatcher entry).

**Tests:** 2 — commit-on-double-click (`_commit_region_polygon(5.0, 6.0)`, no vertex appended) and
append-vertex-on-single-click (`_region_inprog["verts"] == [[5.0, 6.0]]` + redraw). 2 mutations proved: inverting
`if event.double()` makes a single click commit and a double append (both tests redden); swapping x/y in the append
→ the single-click test's `[[5.0, 6.0]]` assert reddens.

**Verification calibration:** deterministic draw routing (the actual commit re-gating is in the already-tested
`_commit_region_polygon`), no science computed here → body-identity + full suite + full golden. open() 1,750→1,742
(−8); subscripts flat; MAX_FN_LINES unchanged. Suite 950→952; golden 31.

**Risks / left open:**
- open() 1,742 (76.1% below audit). Next: `_click_include_poly` (the last dispatcher handler, twin of this),
  `_on_open_bf`, `_on_laser_obj_changed`, `_toggle_band_click`; then RETARGET to `napari_explorer.main()` (3,294).
  Unreviewed: B2.128.

## 2026-07-11 — B2.129: `_click_include_poly` (draw the include-region polygon) → method + 2 tests — dispatcher family COMPLETE

**Landed:** the include-polygon draw handler (7 L), the exact twin of B2.128 `_click_region_poly` for the INCLUDE
gates. Double-click → `self._commit_include_polygon(x, y)`; single click → append `[x, y]` to
`self._region_inprog["verts"]` + redraw. All-rewrites (`plot`→`self._plot`, `_region_inprog`→`self._region_inprog`
both already attrs), 0 promotions, no `_state`. `[body-identity PROVED]`; 1 by-value call site rewired (the
`.register("include_poly", …, self._click_include_poly)` dispatcher entry).

**Tests:** 2 — commit-on-double (asserts `_commit_include_polygon(5.0, 6.0)` AND that `_commit_region_polygon` is
NOT called — pins that include-mode commits the INCLUDE polygon, not the region one) and append-vertex-on-single.
2 mutations proved: invert `if event.double()` → both redden; swap x/y in the append → single-click test reddens.

**Milestone — ALL 7 `CanvasClickDispatcher` handlers converted (grep-VERIFIED, not assumed):** `_click_cell_edit`
(B2.97), `_click_nucleus_edit` (B2.102), `_click_exclude` (B2.125), `_click_blank` (B2.126), `_click_band` (B2.127),
`_click_region_poly` (B2.128), `_click_include_poly` (B2.129). Confirmed method=1 for each + zero remaining bare
`def _click_` closures at open()-level.

**Verification calibration:** deterministic draw routing (commit re-gating is in the already-tested
`_commit_include_polygon`), no science computed here → body-identity + full suite + full golden. open() 1,742→1,734
(−8); subscripts flat; MAX_FN_LINES unchanged. Suite 952→954; golden 31.

**Risks / left open:**
- open() 1,734 (76.2% below audit). Next: `_on_open_bf`, `_on_laser_obj_changed`, `_toggle_band_click`, and the
  remaining leaves; then RETARGET to `napari_explorer.main()` (3,294).

**DUAL REVIEW (B2.128 + B2.129 batch, `74d28dd..HEAD`) — CLEAN (0 confirmed).** Senior-dev + data-scientist,
adversarial-verify gate. Both personas confirmed the twin polygon-draw handlers are faithful body-identity moves
preserving all three gate-integrity invariants: (1) no gate inversion — region→`_commit_region_polygon` (EXCLUDE),
include→`_commit_include_polygon` (INCLUDE), dispatcher predicates match with no name/handler swap; (2) no vertex
corruption — both read `_vp.x()/_vp.y()` and append `[x, y]` in order (double-click passes `(dx, dy)` only to drop
the duplicate close-point); (3) the shared `self._region_inprog` buffer is one object (assigned once @6333) that
both draw handlers append to in place and both `_commit_*` read/reset. Seams `plot`→`self._plot` (@6099) /
`_region_inprog`→`self._region_inprog` (@6333) established in open() before dispatcher wiring. 1 NIT raised
(region double-click test lacks the symmetric `assert not _commit_include_polygon.called` its include twin has) →
**adversarially REFUTED** (is_real=false, conf 82): the realistic swap-INSTEAD bug is already caught by
`assert_called_once_with(5.0, 6.0)` (region mock never called) + `verts == []`; the mirror assertion only fires on
a double-commit the 6-line `if double: commit / else: append` body has no path to produce. Cosmetic symmetry only —
not fixed (out of scope, guards nothing a plausible mutation exploits).

## 2026-07-11 — B2.130: `_clear_blanks` (the "Clear blanks" button handler) → method + 1 test

**Landed:** the "Clear blanks" click handler (4 L body). A pure leaf per depgraph (`closure-deps=[]`, 0 promotions,
top yield/cost 5.0). Empties both blank lists — `_state["blank_px"] = []`, `_state["blank_ids"] = []` — while
deliberately KEEPING `blank_seq` monotonic (the id counter never resets, so re-added blanks keep unique ids), then
`self._refresh_blank_overlay(); self._update_blank_count_label(); self._log(...)`. Only the default
`_state`→`self._state` seam (no promotions, no captured aliases). `[body-identity PROVED]`; 1 by-value call site
rewired (`btn_clear_blanks.clicked.connect(_clear_blanks)` → `self._clear_blanks`). The `clicked` signal emits a
`checked` bool that PySide6's arity-adapter drops for the zero-extra-arg bound method — behavior-identical.

**Tests:** 1 — `test_clear_blanks_empties_both_lists_but_keeps_the_sequence`, seeded with DISTINCT values (2 px,
ids `[7, 9]`, seq 3) so a wrong-key or reset mutation can't hide behind equal values. Asserts both lists emptied,
`blank_seq` unchanged at 3, and both refreshers called. 2 mutations proved RED (both restored byte-identical):
delete the `blank_ids` clear → the blank_ids assertion reddens (proves it clears BOTH lists, not just px); inject
`self._state["blank_seq"] = 0` → the monotonic assertion reddens (proves the "do not reset" invariant is guarded).

**Verification calibration:** no science computed, no WITec targets written here (this only clears state + refreshes
an overlay; the blank-target export is elsewhere) → body-identity + full suite + full golden. open() 1,734→1,728
(−6); subscripts flat (392); MAX_FN_LINES unchanged. Suite 954→955; golden 31.

**Risks / left open:**
- open() 1,728 (76.3% below audit). Next leaves: `_clear_all_landmarks` (yield 4.0), then the small
  promote-1/2 handlers (`_on_open_bf`, `_on_laser_obj_changed`, `_hrow`, `_ctl_lbl`, `_toggle_band_click`); then
  RETARGET the tooling to `napari_explorer.main()` (3,294 — the true remaining god-method). Unreviewed: B2.130.

## 2026-07-11 — B2.131: `_clear_all_landmarks` (the "Reset corners" button handler) → method + 1 test

**Landed:** the "Reset corners" click handler (3 L body), the exact twin of B2.130 `_clear_blanks` but for the
landmark registration. A pure leaf per depgraph (`closure-deps=[]`, 0 promotions, yield 4.0). Empties
`_state["landmarks"] = []` + clears `_state["active_landmark"] = None`, then
`self._rebuild_landmark_table(); self._redraw_corners(); self._refresh_fit_accuracy()`. Only the default
`_state`→`self._state` seam. `[body-identity PROVED]`; 1 by-value call site rewired
(`btn_reset_corners.clicked.connect(_clear_all_landmarks)` → `self._clear_all_landmarks`).

**Tests:** 1 — `test_clear_all_landmarks_empties_the_registration_and_refreshes_the_fit`, seeded with DISTINCT
values (a populated landmark dict + `active_landmark = 3`) so a wrong-key/reset mutation can't hide behind equal
values. Asserts both lists cleared and all three refreshers called. 2 mutations proved RED (both restored
byte-identical; anchors LINE-TARGETED past twins — the `active_landmark = None` clear appears 6× and the
`rebuild;redraw;fit` triple 3× across the file): neutralize line 5992 (`active_landmark` clear) → the
active-landmark assertion reddens; drop `_refresh_fit_accuracy()` from line 5993 → the fit-accuracy assertion
reddens (leaving table+corners green — a distinct-assertion mutation).

**Verification calibration:** no science computed / no WITec targets written here (this resets the landmark list +
refreshes the display; the affine fit lives in the already-tested `_refresh_fit_accuracy`/fit sites it CALLS) →
body-identity + full suite + full golden. Landmarks drive the stage↔pixel registration, so the fit-accuracy
refresh is load-bearing (a stale accuracy readout after a reset would mislead the operator) — pinned by mutation B.
open() 1,728→1,723 (−5); subscripts flat (392); MAX_FN_LINES unchanged. Suite 955→956; golden 31.

**Risks / left open:**
- open() 1,723 (76.3% below audit). Next: the small promote-1/2 handlers (`_on_open_bf`, `_on_laser_obj_changed`,
  `_hrow`, `_ctl_lbl`, `_toggle_band_click`, `_on_browse_csv`, `_reset_bc`); then RETARGET the tooling to
  `napari_explorer.main()` (3,294). Unreviewed: B2.130, B2.131 — batch-review next (both trivial clear-handler leaves).

## 2026-07-11 — DUAL REVIEW (B2.130 + B2.131 batch) + B2.132 review-hardening (test-only)

**Review (`d9a2ca6~1..HEAD`, senior-dev + data-scientist + adversarial-verify).** Both clear-handler conversions
CONFIRMED data-integrity clean: the `_state`→`self._state` seam is a true alias (open() does `self._state = _state`
on the SAME AppState object), no cross-contamination (blanks handler touches only `blank_px`/`blank_ids`; landmarks
handler only `landmarks`/`active_landmark`), keeping `blank_seq` monotonic is load-bearing (per `blank_ids.py` the
per-band exports snapshot blank ids and the merge dedups first-wins on `(kind, id)` — resetting the counter would
let a re-added blank collide with an id still referenced in a prior band's export and silently DROP a background
spectrum at merge), and `_refresh_fit_accuracy()` recomputes the affine on-demand so the transform can't go stale.
4 findings raised; adversarial-verify **confirmed 2 NITs** (fixed here) and **refuted 2**:

- **CONFIRMED NIT (conf 92):** `_clear_blanks`' `self._log("Cleared blank spots.")` was unasserted → a dropped-log
  mutation would slip through. **Fixed:** added `ns._log.assert_called_once_with("Cleared blank spots.")`.
- **CONFIRMED NIT (conf 72):** neither clear test pinned cross-independence (blanks test didn't assert landmarks
  untouched, and vice-versa) — echoes the earlier include/exclude gate-clear NIT. **Fixed:** each test now seeds the
  SIBLING family's keys and asserts they survive the clear.
- **REFUTED (is_real=false, conf 72):** button labeled `"Clear all"` vs my "Reset corners" docstring — cosmetic, but
  a real doc inaccuracy I wrote. **Corrected** the test comment to "the landmark-reset button (`btn_reset_corners`,
  visible label 'Clear all')".
- **REFUTED but FLAGGED (data-scientist MINOR, is_real=false because PRE-EXISTING, not in this diff):** after a
  landmark reset, `_refresh_fit_accuracy`'s <3-complete-landmarks early-return leaves `_state["_fit_worst_px"]` and
  `_state["um_per_px"]` STALE; `_toggle_err_circle` gates on `_fit_worst_px` (not landmark count), so the registration
  error-circle can be drawn from the DELETED fit's precision while the text says "need ≥3". Out of refactor scope +
  a scientific-behavior decision → **flagged to Herb (task_48230369), NOT auto-fixed.**

**B2.132 (this increment) — test-only review-hardening.** 3 new assertions across the two existing clear tests
(log-audit on `_clear_blanks`; blanks→landmarks and landmarks→blanks cross-independence). 3 mutations proved RED
(all restored byte-identical): drop the `_log` → audit assertion reddens; make `_clear_blanks` also clear
`landmarks` → its cross-independence assertion reddens (test line 706); make `_clear_all_landmarks` also clear
`blank_px` → its cross-independence assertion reddens (test line 2136). **`src/targeting_window.py` byte-identical
to HEAD** (`git diff --quiet HEAD -- src/targeting_window.py`) → golden PROVABLY unchanged → suite-only gate (per
the test-only recipe). Suite 956 (assertions added to existing tests, no new test); golden unchanged at 31.

## 2026-07-11 — B2.133: scale-bar display controls (4 handlers) → methods, converted as ONE cluster

**Landed:** the four scale-bar display setters — `_on_sb_vis` (visible, `bool`), `_on_sb_len` (length_um, `float`),
`_on_sb_thick` (thickness, `int`), `_on_sb_font` (font_size, `int`). Each is a 2-line body: cast the incoming
widget value, write the one `_state["scale_bar"][key]`, then `self._refresh_scale_bar()`. All pure leaves per
depgraph (`closure-deps=[]`, 0 promotions); only the default `_state`→`self._state` seam. Each `[body-identity
PROVED]`; 4 by-value `.connect(...)` call sites rewired (`_chk_scalebar.toggled` / `_sb_um`/`_sb_thick`/`_sb_font`
`.valueChanged`).

**Expert call — converted as ONE increment, not four.** These four are structurally identical, trivial,
display-only setters with no promotions and no cross-deps; each conversion is independently body-identity-proved
regardless of grouping, so splitting into four commits would quadruple the gate cost (~40 min of suite+golden) for
zero added safety, and one commit reads more clearly as "the scale-bar controls are now methods." This contrasts
the mode-toggle cluster (B2.110–115), which was one-per-increment because each toggle had DISTINCT widget
promotions and a distinct OFF-branch teardown worth its own review anchor. Documented here per the autonomous
expert-call discipline.

**Test:** 1 table-driven test (`test_scale_bar_setters_write_only_their_own_key_with_the_right_cast`) iterating the
four cases. Per handler it pins: (a) the RIGHT key gets the value; (b) the CAST, via `type(x) is T` and inputs
chosen to change under the cast (`1→True`, `5→5.0` int→float, `3.9→3`, `12.9→12`) — note `type() is bool` catches a
dropped `bool()` that `==` would miss (`1 == True`); (c) the other three keys keep distinct string sentinels (no
wrong-key write); (d) the overlay refresh fires. 4 mutations proved RED (harness restored byte-identical): wrong-key
(thick writes font_size), dropped `float()`, dropped `bool()`, dropped `_refresh_scale_bar()`.

**Verification calibration:** display-only overlay (scale-bar rendering; no acquisition/science) → body-identity +
full suite + full golden. open() 1,723→1,708 (−15); subscripts flat (392); MAX_FN_LINES unchanged. Suite 956→957;
golden 31.

**Risks / left open:**
- open() 1,708 (76.5% below audit). Next small leaves: `_on_open_bf`, `_on_laser_obj_changed`, `_hrow`, `_ctl_lbl`,
  `_toggle_band_click`, `_on_browse_csv`, `_reset_bc`, `_toggle_nuclei`/`_toggle_outlines` (the display-layer
  toggles). Then RETARGET the tooling to `napari_explorer.main()` (3,294). Unreviewed: B2.133 — review with the next
  batch.

## 2026-07-11 — B2.134: `_on_open_bf` (the "Open BF" file-dialog handler) → method + 2 tests

**Landed:** the brightfield-open click handler (7 L). Opens a `QFileDialog.getOpenFileName` for the BF mosaic;
`if path:` → `self._load_bf_async(path)`; a cancelled dialog (empty path) is a no-op. First conversion this run to
use the **Python `convert()` API** rather than the CLI, because it has two non-`_state` seams: (a)
`central`→`self._central` — a REWRITE (already `self._central = central` @6098, the same DropWidget object), NOT a
new promotion; (b) an injected in-method `from qtpy.QtWidgets import QFileDialog` (the file's standard idiom — 5
existing in-method copies), which the body-identity check is told about via `imports=[...]`. `[body-identity
PROVED]`; 1 by-value `.connect(...)` rewired.

**Tests:** 2, modelled on the `_on_load_fl` twin (same in-method-QFileDialog monkeypatch on `qtpy.QtWidgets`):
chosen-file → `_load_bf_async.assert_called_once_with("/x/bf.tif")`; cancel (empty path) → `not
_load_bf_async.called`. 2 mutations proved RED (restored byte-identical): invert `if path:`→`if not path:` → BOTH
branch tests redden; `if path:`→`if True:` (always-load) → only the cancel test reddens (isolating that the cancel
test independently guards against feeding `""` to the BF loader).

**Verification calibration:** file-dialog delegation only — no science computed here (the heavy BF read + apply is
in the already-tested `_load_bf_async`, and this handler just routes a chosen path to it) → body-identity + full
suite + full golden. open() 1,708→1,700 (−8; crosses under 1,700); subscripts flat (392); MAX_FN_LINES unchanged.
Suite 957→959; golden 31.

**Risks / left open:**
- open() 1,700 (76.7% below audit). Next: `_on_laser_obj_changed` (needs a genuine `laser_obj_combo` promotion +
  `na_edit` rewrite), `_hrow`, `_ctl_lbl`, `_toggle_band_click`, `_on_browse_csv`, `_reset_bc`, the display-layer
  toggles. Then RETARGET to `napari_explorer.main()` (3,294). Unreviewed: B2.133, B2.134 — batch-review next.

## 2026-07-11 — DUAL REVIEW (B2.133 + B2.134 batch) — essentially CLEAN + B2.135 (1-line whitespace fix)

**Review (`c79f4e5~1..HEAD`, senior-dev + data-scientist + adversarial-verify).** Both increments confirmed
faithful. **Data-scientist key confirmations:** (1) every `_state["scale_bar"]` key is COSMETIC — traced all reads;
`length_um` is the DRAWN bar length converted to pixels via `scale_bar.bar_length_px(length_um, pixel_size_um)`, and
the CALIBRATION is the separate `_pxsz_spin` pixel size (@3956), NOT `length_um`; no acquisition/measurement path
reads any scale_bar value. (2) For `_on_open_bf`, `_load_bf_async` does `path = str(path)` with NO empty-path guard
of its own, so the preserved `if path:` guard is the SOLE, load-bearing protection against feeding `""` to the BF
loader — pinned by the cancel test. Seams confirmed set at the top of open() before any handler can fire
(`self._state`@6099, `self._central`@6108). **1 finding, confirmed but trivial:**

- **NIT (conf 88), whitespace:** only ONE blank line between `_on_sb_font` and `_on_open_bf` where the cluster's
  other method boundaries use two (B2.134 inserted into B2.133's trailing single blank). The verifier noted the
  finding's "(PEP8)" rationale is INVERTED (PEP8/black actually want ONE blank between methods) — so this is a
  LOCAL-convention consistency nit, not a standards issue. **Fixed anyway (B2.135)** for in-file consistency.

**B2.135 (this increment) — whitespace-only.** Added one blank line before `def _on_open_bf` to match the file's
2-blank-line method convention. **Proved AST-identical to HEAD** (`ast.dump(parse(HEAD)) == ast.dump(parse(now))`;
the only byte diff is one `+` blank line) → the compiled behaviour is provably unchanged → golden PROVABLY
unaffected → suite-only gate (a stronger proof than byte-identity: identical AST ⇒ identical render). Suite 959;
golden unchanged at 31.

## 2026-07-11 — B2.136: `_on_laser_obj_changed` (objective picker → NA field + laser-spot refresh) → method

**Landed:** the objective-selection handler (7 L). Reads the selected objective's preset NA from
`self._laser_obj_combo.currentData()`; if not None, writes it into the `na_edit` field formatted `f"{float(na):.2f}"`
with `blockSignals(True/False)` around the write (so the field's own `editingFinished` doesn't re-fire); then
`self._refresh_laser_label(); self._update_laser_circle()`. Two seams via the Python `convert()` API: a genuine NEW
promotion `self._laser_obj_combo = laser_obj_combo` (added @creation, local KEPT — used by 6 setup lines + the
`.currentIndexChanged.connect` lambda) and a `na_edit`→`self._na_edit` rewrite (already an attr @6926). `[body-
identity PROVED]`; 1 by-value call site rewired — note it's INSIDE the registration lambda
(`lambda *_: _on_laser_obj_changed()` → `lambda *_: self._on_laser_obj_changed()`), which convert_closure rewires
correctly by tokenizing the NAME regardless of context.

**Tests:** 2, both reading `self._laser_obj_combo` so they EXERCISE the promotion (per the promotion-liveness
lesson). NA-present (currentData → 1.234) → `setText.assert_called_once_with("1.23")` (pins the 2-decimal format) +
`blockSignals.assert_has_calls([call(True), call(False)])` + both refreshers; None → no `setText` (no `float(None)`
crash), still refreshes. 3 mutations proved RED (restored byte-identical): drop `:.2f` → the format assertion
reddens (Expected "1.23", Actual "1.234"); drop `_update_laser_circle()` → both redden; invert `if na is not None:`
→ both redden. **Mutation-anchor lesson re-learned:** the first `:.2f`-drop attempt used an 8-space indent but that
line lives inside the `if` block (12 spaces) → it reddened as an IndentationError (wrong reason); re-ran at the
correct indent to prove the assertion genuinely catches the FORMAT. Line-targeted mutations must preserve nesting.

**Verification calibration:** the handler only COPIES a preset NA into the field + refreshes; the diffraction-limited
spot-size computation (1.22·λ/NA) is unchanged in the already-tested `_update_laser_circle` (no science recomputed
here) → body-identity + full suite + full golden. open() 1,700→1,693 (−7); subscripts flat (392); MAX_FN_LINES
unchanged. Suite 959→961; golden 31.

**Risks / left open:**
- open() 1,693 (76.7% below audit). Next: `_hrow`, `_ctl_lbl`, `_toggle_band_click`, `_on_browse_csv`, `_reset_bc`,
  the display-layer toggles (`_toggle_nuclei`/`_toggle_outlines`/`_on_bc_slider`). Then RETARGET to
  `napari_explorer.main()` (3,294). Unreviewed: B2.136 — batch-review with the next increment.

## 2026-07-11 — B4.1: `napari_explorer.main()` decomposition BEGUN (RETARGET) — 2 pure leaves → module scope

**Context / pivot:** Herb chose to start the largest remaining god-method, `napari_explorer.main()` (3,292 lines),
ahead of finishing `open()`'s last ~12 tiny leaves and ahead of the two flagged data-integrity fixes (task_68617e91
sticky-exclusion, task_48230369 stale fit-state — both remain parked chips). New increment series **B4** (B2 =
targeting_window.open(); B4 = napari_explorer.main()).

**The structural difference that shapes everything:** `main()` is a **top-level `def main():`**, NOT a class method.
`targeting_window.TargetingWindow.open()` and `explore_window.ExploreWindow.open()` are class methods, so their
closures became `self._method` with a `self._state` seam. `main()` has no `self` and no single shared `_state`
dict (it has `viewer`, `_explore_source`, and a few small local dicts). So the `convert_closure` tool
(closure→`self.method`, 8-space class-method shape) does NOT apply. The tool's own docstring anticipates a class
wrap ("a class whose open()/main() builder nests the closures"), which for the ENTANGLED panel-builders is the
likely path — but that's a design fork (controller-class wrap vs. helper-module extraction) to settle later.

**What this increment does (the safe opener, exactly how Phase B itself began at B2.0 — "lift self-contained leaf
helpers to module scope"):** two closures that `symtable` proves capture ZERO free variables — `_color_for_cid`
(reads only its `ctx` arg) and `_silhouette_indicator_html` (only its `score` arg + module-global `np`) — moved to
module scope right before `def main()`. Because they capture nothing local, all call sites (bare `NAME(...)`) keep
resolving to the same name at module scope → **no call-site rewiring**. Extraction via a scripted move
(`scratchpad/extract_leaves_b41.py`) with an **AST body-identity proof modulo docstring whitespace**: dedenting a
nested fn shifts its docstring's internal indentation (a behaviour-neutral Constant-value change), so the proof
compares the non-docstring body AST for exact equality AND the docstrings after `inspect.cleandoc` — both held.

**Tests:** new `test_napari_explorer_helpers.py` (mirrors `test_targeting_window_helpers.py`), 12 characterization
tests now possible because these are module functions: the Kaufman-&-Rousseeuw silhouette thresholds pinned with
their exact STRICT `>` boundaries (0.7→Reasonable not Strong, etc.) + the group/selection color priority
(group_a > group_b > selected > default). 2 mutations proved RED (restored byte-identical): `>0.7`→`>=0.7` reddens
the strict-boundary test; group-A color alpha `200`→`201` reddens the color test.

**Verification calibration:** the GUI golden BOOTS the real `main()` (`gui_capture.py:1133` → `napari_explorer.main()`
with `napari.run()` patched out), so `main()` changes ARE golden-covered → body-identity + full suite + full golden.
**main() 3,292→3,254** (this-guard count 3,294→3,256). `MAX_FN_LINES` ratcheted **3,294→3,256** — the FIRST drop
since main() overtook open() at B2.46 (the ratchet is finally moving on the true longest function again); tightness
re-proved (3,255 fails). Subscripts flat (moving code within one file doesn't change the count). Suite 961→973;
golden 31.

**Risks / left open:**
- main() 3,254 (down from 3,292). Next pure leaves to lift (symtable-check each first): `_placeholder`,
  `_embedding_cache_path`, `_results_embcache_path`, `_results_token` and other small zero-capture helpers. The
  ENTANGLED panel-builders (`_build_ask_widget`, `_build_group_stats_widget`, `_build_pca`, `_build_clustering_widget`,
  …) need the class-wrap-vs-helper-module design decision FIRST. Unreviewed: B4.1 — review with the next B4 increment.

## 2026-07-11 — DATA-INTEGRITY FIX (out-of-band, PI-approved): sticky-exclusion reverse-order (task_68617e91)

Not a refactor increment — the fix of the silent data-loss finding the B2.64–B2.70 dual review flagged (and that
the check-in review re-confirmed). exclude-no-nucleus → then hand-draw a nucleus left the cell excluded and dropped
from acquisition + all analysis. Fix: `_recompute_spatial_gates` makes the `no_nucleus` exclusion conditional on
live `nucleus_cell_status` (positive nucleus evidence voids it; manual excludes untouched; re-inclusion routed
through the gate recompute so region/include still apply), and `_resync_after_nuc_edit` re-derives gates + mirrors
the manual-exclude propagation + audits each freed cell (`restored_no_nucleus`). Reverse-order regression test;
BOTH halves mutation-proved; forward-order test still green. Full record + methodological decisions (auto-re-include
semantics, no auto-exclusion, retroactive caveat) in **RESEARCH_NOTEBOOK.md**. Subscript ceiling raised 420→421 ON
PURPOSE (one deliberate point-cache null, per the guard's own contract). Full suite + full golden. Ships alongside
the new GitHub Actions fast-suite CI (commit a7d0f02, green: 972 passed on Linux). task_68617e91 CLOSED; the
landmark stale-fit finding (task_48230369) is the remaining approved fix, next.
