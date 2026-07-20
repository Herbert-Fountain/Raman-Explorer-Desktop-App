# Handoff prompt — canonical staleness signature (full-purity)

> Paste the block below into a fresh Claude Code session in this repo. It's self-contained.

---

Implement the **canonical staleness signature (full-purity version)** for the Raman Explorer app — the
correctness foundation for persistent result caching.

**Context.** This is a napari/PySide6 single-cell Raman + fluorescence desktop app (Python 3.14, `src/raman/`
package). Phase-0 (the per-cell data-model spine) shipped to `main`; Phase-1 **M1** (the Experiment/Well
container) and **M2** (the contamination-safe active-well swap) are on branch **`feat/phase1-container`** (full
fast suite ~2056 green). The next goal is to make well-switching feel instant by **persisting + reloading**
expensive derived results (the built/preprocessed analysis art, UMAP/t-SNE embeddings) instead of recomputing
them (measured swap-in ≈ 12.6 s today). That is only SAFE with a **complete, canonical staleness fingerprint**
so a cached result is reused **only** when its inputs are unchanged and **recomputed — never shown stale** —
after any exclude / re-segment / recalibrate / preprocessing change.

**Authoritative design (read it first).** `docs/superpowers/specs/2026-07-20-canonical-staleness-signature-design.md`
— especially the **"Full-purity: the build recipe object (ADOPTED)"** section. This design was 2-persona
design-reviewed against the code; the review verified that the built art depends on a **complete input set**
that a naive fingerprint misses: `band_results` content, `excluded_ids`, the preprocess config **including
crop_enabled/crop_range**, the background flag, round-view/FL scope, **per-cell FL values** (joined from
`mosaic_cells`, NOT `band_results`), **per-cell geometry** (area_px/xs/ys), the **`labels` mask**, and
**`um_per_px`** (which scales cell area). Every one must be in the fingerprint or a reload shows a stale figure.

**Your task — the full-purity form (completeness by construction, not by a hand-kept checklist):**
1. Define a **frozen `BuildRecipe` dataclass** (Qt-free, beside `analysis_ingest`) holding **every** input the
   art build consumes — the design's complete list = the recipe's fields — assembled at the single ingest
   call-site (`explore_window._compute`, the one place that today reaches into `_state`/`mosaic_cells`/widgets
   for these).
2. Refactor **`build_art_from_merged` to read ONLY from the recipe** (route the explore `_compute` glue — the
   FL join, `um_per_px`, `labels` — into the recipe *before* the build, not around it). The build must not read
   any global / `_state` / widget value not carried by the recipe.
3. Make the fingerprint = **`recipe.signature()`** — a canonical, **structured, mode-tagged** hash (an explicit
   `"band"`/`"cells"` mode tag; NOT `|`-joined strings), composed from **pre-stored cheap tokens**: hash the
   expensive `band_content` + `labels` **once at the ingest event** and store them; the per-compare signature
   recombines those + the cheap scalars — **never re-hash the spectra/point matrix on each Explore entry**.
   Wire it as the single `built_from` on **both** the band and cells paths, honoring the **setter == comparer
   symmetry** invariant (both sides call the ONE helper with the SAME inputs — today the setter reads a worker
   snapshot while a live comparer reads `_state`; that asymmetry must be removed or it loops). Use the CONTENT
   hash, not the live generation counter (the counter isn't stable across reload, so it can't be a persistent
   cache key).
4. Add a **drift-guard test** that fails if `build_art_from_merged` reads any input outside its `BuildRecipe`
   parameter (an AST/symtable check, mirroring `src/test_no_dangling_globals.py`), so the refactor can't
   silently regress to reaching outside the recipe.
5. **Tests** (mutation-verify each guard goes RED without its fix): the signature MOVES on each of
   {band-content, exclude, preprocess incl. crop, bg, round-view, FL-values, geometry, labels, um_per_px}
   change; is STABLE across irrelevant changes (e.g. a pure FL channel-name rename — key FL on the stable
   `cid`, not the display name); no cross-scheme collision; setter == comparer.

**Discipline.** Use the superpowers skills (brainstorming only if scope is unclear; writing-plans → then
subagent-driven-development or executing-plans; test-driven-development; requesting-code-review before merge).
Work on a **fresh branch off `feat/phase1-container`** (e.g. `feat/staleness-signature`). **A parallel session
is working on Phase 2 (the Experiment tab UI) off the same branch** — avoid conflicts by staying on the
**build-path** files (`analysis_ingest.py`, `explore_window.py`'s build/`_compute` path, and a new recipe
module + tests) and NOT touching app UI / mode-wiring (`app/mode_wiring.py`, `app/napari_explorer.py` main) /
any new panel file. Before merging, run the full fast suite (`python -m pytest src -q`) **and** the offscreen
GUI boot-check (`python -m raman.app.gui_capture --session <a Save_Session_*.zip> --scenario coverage --out
<dir>` on the native platform).

**Why this matters / definition of done.** This touches the **shared analysis path**, so (a) verify completing
`built_from` does not cause a rebuild loop or storm (setter == comparer), and (b) the input set is complete — a
missed input is a **silent stale scientific figure**, the exact failure this exists to prevent. Done = the
`BuildRecipe` + `recipe.signature()` + the drift-guard + the MOVES/STABLE tests are green and mutation-verified,
the build reads only from the recipe, and the full suite + boot-check pass. (Do NOT build the caching itself yet
— persisting the art keyed by this signature + the reload in `well_swap._materialize_destination` is the *next*
step; this task delivers the safe key it will use.)

---
