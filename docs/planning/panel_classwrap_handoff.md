# Handoff: class-wrap the two closure-heavy panel builders

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

Copy the block below into a fresh session. It is self-contained.

---

## TASK

Convert two large closure-heavy panel-builder functions into small controller **classes**, one at a time,
**`build_clustering_widget` first** (the smaller proof-of-approach), then **`build_ask_widget`**. This is a
behavior-preserving refactor — no functional or scientific change. Work on branch `main` (already has the
latest work; last commit `c230cb9`).

- `src/clustering_panel.py` — `build_clustering_widget` is lines **14–566 (553 lines)**, the Results/Analysis
  "Clustering" tab (PCA/UMAP/t-SNE + K-means/HDBSCAN overlay + scree/loadings).
- `src/ask_panel.py` — `build_ask_widget` is lines **12–801 (790 lines)**, the "Ask" tab (compare two groups /
  correlate with a variable / nuclear-vs-cytoplasm).

**Why:** these are the last two "god functions." The other two god-methods (`targeting_window.open`,
`explore_window.open`) are already methods on controller classes, so closure→method is the consistent pattern.
`docs/CODEBASE_HEALTH.md` flags these panel builders explicitly as a "controller-class wrap OR helper-module
extraction — a design call." The design call is made: **controller-class wrap**. Honest framing: the compute
is already in pure, tested modules (`group_stats`, `correlation`), so this is *reorganization + testability*,
not a science/robustness fix — do it cleanly, don't over-engineer.

## APPROACH — capture-binding preamble (LOW RISK; the codebase already uses it)

Do NOT rewrite closure bodies. For each closure `_X` promoted to a method:

```python
def _X(self, <original params>):
    # preamble: re-bind this method's free vars as SAME-NAMED locals from self,
    # so the body below is byte-for-byte VERBATIM.
    _dep = self._dep
    _sibling_method = self._sibling_method
    ctx = self.ctx
    ... <VERBATIM original body, dedented> ...
```

- Injected keyword-only deps → stored as `self._dep` in `__init__`, re-bound in each method's preamble.
- Sibling closures that a method calls → become `self._method`, re-bound in the preamble.
- `ctx` and shared widget/state (e.g. `inner_tabs`) → `self.ctx` / `self._inner_tabs`, re-bound.
- Nested-nested closures (`_on_dot_clicked` in `_embedding_widget`, `_apply`/`_set_visibility` in
  `_add_clustering_overlay`) **stay nested** inside their parent method — they capture the parent's locals,
  which the preamble supplies. Do not promote them.
- The main assembly body (the non-`def` statements) becomes the tail of `__init__` (or a `self._build()`
  method), also with a preamble binding the method names + deps it uses; it ends by storing the root widget
  on `self.root`.
- `build_clustering_widget(ctx=None, *, ...deps)` becomes a thin factory:
  `return _ClusteringPanel(ctx, **deps).root`. Keeps the caller (the AnalysisPanel injection) unchanged.

Because every body is verbatim, the ONLY thing that can go wrong is a missed `self.`-binding in a preamble —
which the dangling-globals guard catches (see below). Consider writing a small AST transformer in `tools/`
that does the mechanical wrap (extract each direct nested `def`, dedent, add `self` + preamble); it is more
reliable and repeatable than hand-editing 553/790 lines, and keeps it re-runnable.

## STRUCTURAL ANALYSIS (already done — trust but re-verify with symtable)

### `build_clustering_widget` — 13 injected keyword-only deps + `ctx`:
`_cache_load_embedding, _cache_save_embedding, _cluster_palette, _embed_precompute, _embed_refresh,
_embedding_fit, _embedding_params_str, _label_css, _results_tab_state, _tick_font, _color_for_cid,
_silhouette_indicator_html, _apply_selection_to_scatter`

Direct nested defs → methods (lines/free-var count): `_add_clustering_overlay` 155L/4, `_embedding_widget`
109L/5, `_build_pca` 46L/5, `_make_loadings_widget` 43L/2, `_build_tsne` 31L/7, `_build_umap` 30L/7,
`_analysis_plot_polish` 29L/1, `_make_scree_widget` 19L/2, `_placeholder` 4L/0. Small body-level closures
(can stay nested in the assembly OR become methods): `_swap` 6L, `_build_now` 8L, `_maybe_build` 14L,
`_on_embed_done` 13L, `_on_inner_changed` 3L. 17 shared names total; most are the closures themselves (→
methods) + the injected deps (→ self attrs). Genuine mutable state passed in: `_embed_precompute`,
`_embed_refresh`, `_results_tab_state` (dicts — binding as `x = self._x` shares the same object, correct).
GOOD NEWS: all Qt widgets are imported at MODULE scope (top of clustering_panel.py), so methods use them
freely — no local-import threading needed.

### `build_ask_widget` — MORE entangled (do second):
7 heavy closures: `_ask_run_compare` 176L/24-free, `_ask_run_correlate` 142L/23, `_ask_save` 140L/5,
`_ask_run_nuc_cyt` 57L/14, `_ask_refresh` 38L/6, `_on_template` 28L/13, plus small `_ask_variable_values`
15L/1, `_run` 8L/4, `_group_counts` 6L/0, `_gs_corr_sig` 5L/0. **26 shared self-attrs**; the most-shared:
`status`(5 closures), `header`/`mean_plot`/`diff_plot`/`save_btn`/`_explore_source`/`_targeting_bridge`/
`_last`(4 each). WATCH OUT: some Qt/helpers are LOCAL imports inside `build_ask_widget` (e.g. `QApplication`,
`_gsx`, `_gs_sig_mask`, `_draw_diff_on`) — a promoted method needs its own import or a self-binding; the
dangling guard will flag any that are missed.

## VERIFICATION HARNESS (run in this order)

1. `python -c "import sys; sys.path.insert(0,'src'); import clustering_panel"` — import (catches syntax).
2. `python -m pytest src/test_no_dangling_globals.py -q` — **THE key guard**: a symtable scan that flags any
   name used as a global that isn't module-defined/builtin (i.e. a missed `self.`-binding → latent NameError).
   Run BEFORE and AFTER every closure→method conversion.
3. `python -m pytest src/test_codebase_metrics.py -q` — `MAX_FN_LINES` (currently **929** in
   `src/test_codebase_metrics.py`) + `MAX_SUBSCRIPTS`; ratchet `MAX_FN_LINES` DOWN once the longest function
   drops (after wrapping, the longest clustering fn should be ~160L not 553L).
4. `python -m pytest src -q -p no:cacheprovider --ignore=src/test_gui_golden.py` — fast suite (~1071 tests,
   ~135s; run in background, it exceeds the 2-min default). Includes `test_clustering*`, `test_explore_window`,
   `test_results_window`.
5. `RAMAN_GUI_GOLDEN=1 python -m pytest src/test_gui_golden.py -q` — the 31-scenario GUI golden: boots the real
   app on `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip` offscreen (~8 min). The Results-mode
   scenarios exercise the Clustering tab. NOTE: the golden's a11y-tree goldens include widget-class `__name__`;
   if you rename the panel's root widget class the tree golden may need re-blessing (`RAMAN_GUI_BLESS=1`). Batch
   several conversions per golden run — it is the slow gate.
6. **Adversarial workflow** (ultracode / the `Workflow` tool): after the wrap, fan out skeptics to verify
   behavior-preservation — one per promoted method checking its preamble binds every free var + body is
   verbatim, plus a holistic "any bare local now unresolved?" lens. On the float32 change this class of
   workflow caught a real regression that the suite AND golden both passed — treat its findings as real until
   refuted, and re-run after fixes.
7. **Mutation-check** any NEW guard you add: prove it goes RED on the bug it guards, else it can certify a
   wrong fix.

## CONVENTIONS / GOTCHAS

- **CLAUDE.md** requires a `RESEARCH_NOTEBOOK.md` entry for *scientific* changes only. This refactor is
  non-scientific (no quantitative path touched) — skip the notebook, or a one-line note at most.
- The a11y tree golden keys on widget class `__name__` (incl. leading underscore) — keep exact names when
  moving classes.
- Don't break the float32 embedding-cache invariant: the spectra are stored float32 and every embedding-cache
  path (the Results serving lambda + `_precompute_embeddings`) widens to float64 so the cache keys can't
  diverge into a blocking main-thread refit. The clustering tab consumes `ctx.get_data()` (already float64).
- Line endings: the repo warns LF→CRLF on some files; harmless, ignore.
- Commit style: conventional-commits subject; end the body with
  `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`. Commit + push when green (backup remote
  `Herbert-Fountain/Raman-Explorer-Desktop-App`, branch `main`).
- Work incrementally, commit working checkpoints; the wrap is committable at any point where import + dangling
  guard + fast suite are green (un-promoted closures can stay nested in `__init__` meanwhile).

## SUGGESTED STEP ORDER (clustering first)

1. Read `src/clustering_panel.py` fully. Re-run the symtable free-var analysis to confirm the maps above.
2. (Recommended) write `tools/wrap_clustering_panel.py` — an AST transformer that emits the class; iterate on
   it until import + dangling guard pass. OR hand-build the class with verbatim-body + preamble methods.
3. `_ClusteringPanel.__init__(self, ctx=None, *, ...deps)`: store `self.ctx` + each dep as `self._dep`; build
   the assembly (with preamble); set `self.root`. Factory returns `.root`.
4. Verify: import → dangling guard → fast suite (background) → golden → adversarial workflow.
5. Ratchet `MAX_FN_LINES`, commit, push.
6. Repeat for `build_ask_widget` (heavier: 26 shared, watch the LOCAL imports).
