# Handoff: migrate the flat `src/` into a real `raman/` package tree

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

Copy the block below into a fresh session. Self-contained.

---

## TASK

Convert the flat `src/` layout (84 top-level modules + ~84 co-located `test_*.py`, imported by bare name)
into a real namespaced package **`raman/`** with sub-packages `raman/{core,session,imaging,analysis,targeting,app}/`
and a mirrored `tests/` tree. Branch `main` (latest work committed + pushed; HEAD is the metric-guard commit
`4236c77`). This is a **behavior-preserving reorganization** — no functional or scientific change.

**Honest framing (say it back to the user, don't oversell):** this is *tidiness + enforceable layering +
namespacing*, NOT a robustness or science fix. It is HIGH-SURFACE (touches ~170 files) and HIGH-RISK because
imports and persisted-class paths touch everything. Value is medium. If the user seems lukewarm mid-way,
surface that the flat layout works fine and this is optional polish. Do it carefully and fully verified, or
not at all — a half-migrated tree (some modules moved, some bare imports left) is worse than the status quo.

## ⚠️ THE SHARP EDGE — persisted class module-paths (READ FIRST)

`joblib`/`pickle` store a class by its **module-qualified name**. `src/preprocess.py` does
`joblib.dump(RamanPreprocessor())` / `joblib.load(...)` (preprocess.py ~394-397, and ~462 explicitly warns
"joblib.load() can't resolve the class on reload"). If `preprocess.py` moves to `raman/imaging/preprocess.py`,
the stored name changes `preprocess.RamanPreprocessor` → `raman.imaging.preprocess.RamanPreprocessor`, and
**any existing artifact or session that persisted it fails to unpickle** — including possibly the golden
session `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`.

BEFORE moving anything, AUDIT every persistence path:
- `grep -rnE "pickle|joblib|cloudpickle|dill|np.save.*allow_pickle|\.dump\(|\.dumps\(" src/*.py` (non-test).
- Check `session_io.py`, `session_zarr.py`, `session_incremental.py`, `preprocess.py`, `embedding_cache.py`,
  `results_snapshot.py` — anything that writes an object graph to disk.
- For EACH class persisted by qualified name, adopt ONE compat strategy and TEST it:
  (a) keep a thin top-level shim module (e.g. a `src/raman/_compat/preprocess.py` or a registered
      `copyreg`/`__reduce__` / a persistent-load `find_class` hook) that maps the OLD path to the new class, OR
  (b) confirm (by loading the real Save_Session_21 + any real `.joblib`) that NOTHING in a live artifact
      references the moved path, so it is safe.
- **Acceptance gate:** the GUI golden (which boots the real app on Save_Session_21) MUST still pass, AND you
  MUST additionally load Save_Session_21 through the app path and confirm the analysis art rebuilds — this is
  the test that catches a broken persisted path. If old sessions can't load, the migration is NOT done.

## TARGET LAYOUT (provisional — VALIDATE against the import graph, see Approach)

```
src/raman/__init__.py
src/raman/core/      app_logging app_config app_state crash_logging analysis_seed provenance
                     exclusion_log blank_ids sample_pts_cache scale_bar qt_worker canvas_click acquisition_time
src/raman/session/   raman_io raman_dataset session_io session_zarr session_incremental
                     bands pointlist_results pointlist_export
src/raman/imaging/   background preprocess segmentation segment_mosaic cell_extraction cell_geometry
                     cell_sampling cell_edit cell_fill cells cut_out_roi nucleus_seg nucleus_points
                     nucleus_edit focus_surface focal_bands landmark_fit landmarks register_landmarks
                     registration stitch_montage
src/raman/analysis/  analysis_ingest analysis_panel group_stats group_stats_panel correlation gating
                     clustering_panel embedding_cache embed_precompute embed_signals heatmap_panel
                     heatmap_sort ask_panel ask_summary help_panel results_snapshot results_window
                     diff_display point_provenance fl_channels group_fl
src/raman/targeting/ targeting targeting_window targeting_common targeting_acquisition targeting_segmentation
                     targeting_registration targeting_gating targeting_display targeting_session
                     targeting_geometry targeted_acquisition witec_driver witec_ui_driver acquire_cli
src/raman/app/       napari_explorer app_shell central_swapper explore_window bridges drop_widget
                     scatter_selection layer_display gui_capture gui_probe
tests/               (mirror: tests/analysis/test_group_stats.py, etc.)  — OR keep co-located, see Approach
```
The full current module list is `pyproject.toml`'s `py-modules` array. Placement must respect the DEPENDENCY
DAG (imports point DOWN: app → targeting/analysis → imaging → session → core). Some assignments above are
guesses (`scale_bar`/`canvas_click`/`fl_channels`/`group_fl` are debatable) — the import graph decides.

## APPROACH (scripted + verified; do NOT hand-edit 170 files)

1. **Build the import graph FIRST.** Parse every `src/*.py` with `ast`; for each module list the intra-repo
   modules it imports. Compute a layering; place each module in the lowest package consistent with "imports
   point down." REPORT any import CYCLE or upward edge (analysis→app etc.) — those are pre-existing coupling
   the package boundary exposes; surface them, don't silently break them (a cycle may force two modules into
   the same package). This graph IS the authority for the mapping; adjust the provisional layout to match it.
2. **Move files with `git mv`** into `src/raman/<pkg>/` (preserves history). Add `src/raman/__init__.py` and
   one `__init__.py` per sub-package (empty is fine).
3. **Rewrite imports with a SCRIPT (alias-preserving = minimal surface).** Build `MODULE→package` from step 1.
   Then across ALL `src/raman/**/*.py` AND tests:
   - `import X`            → `from raman.<pkg> import X`   (keeps the in-body name `X.foo` unchanged)
   - `import X as Y`       → `from raman.<pkg> import X as Y`
   - `from X import a, b`  → `from raman.<pkg>.X import a, b`
   Only for X in the intra-repo module set. Prefer ABSOLUTE imports (`raman.analysis.group_stats`), not
   relative — clearer, less fragile. Because only import LINES change (not usages), every function body stays
   byte-identical. Keep a mechanical record so you can diff.
4. **Update packaging + entry points:**
   - `pyproject.toml`: replace `py-modules` + `package-dir={"":"src"}` with `packages=["raman", ...]` (or
     `[tool.setuptools.packages.find] where=["src"]`); update `[project.scripts]` (the `raman-explorer` entry
     → `raman.app.napari_explorer:main`); `[tool.pytest.ini_options] testpaths` → `tests` (or wherever tests land).
   - `conftest.py` (the `sys.path.insert(0,'src')` — src is now the package root; keep `src` on the path so
     `import raman...` resolves, or install `-e .`).
   - `gui_capture.py` (`import napari_explorer` → `from raman.app import napari_explorer`), and its
     `if __name__` / `python -m` usage → `python -m raman.app.gui_capture`.
   - Launch scripts at repo root: `Launch Raman Explorer.bat` / `.vbs` (run `python src/napari_explorer.py` →
     `python -m raman.app.napari_explorer` or a console-script), `Install Desktop Shortcut.bat`, `deploy/*`.
   - `.github/workflows/*.yml` (any `pytest src` / path refs), and `tools/*` scripts that `sys.path.insert('src')`
     or import bare module names (there are ~17 tools).
   - The metric guard `src/test_codebase_metrics.py` `_src_modules()` globs `src/*.py` — update to walk
     `src/raman/**/*.py`; the dangling-globals guard `test_no_dangling_globals.py` similarly.
5. **Tests:** decide co-located-under-`raman/` vs a top-level `tests/` mirror. A `tests/` mirror is the
   conventional end-state but means test imports become `from raman.analysis.group_stats import ...` and
   pytest discovery/rootdir config changes. Co-locating under `raman/` is a smaller diff. Either way, update
   `testpaths` + conftest.
6. **Data/config paths are RELATIVE to repo root and DON'T move** (`data/`, `configs/`, `docs/`). Confirm no
   code computes a path relative to a module's `__file__` that the move would break (grep `__file__`).

## VERIFICATION (in order — the golden is the load-bearing gate here)

1. `python -c "import raman"` then import EVERY submodule (walk the tree) — catches a missed rewrite / bad path.
2. `pytest tests/test_no_dangling_globals.py` (moved) — the symtable guard still passes.
3. `pytest tests/test_codebase_metrics.py` — after updating its globs.
4. `pytest <testpath> -q -p no:cacheprovider --ignore=<golden>` — full fast suite (~1071 tests, run in
   background; ~135s). Any ImportError = a missed/wrong rewrite.
5. **`RAMAN_GUI_GOLDEN=1 pytest <golden> -q`** — the 31-scenario GUI golden boots the REAL app on
   Save_Session_21 (~8 min). THIS is what proves the app still launches through the new module paths AND that
   session load (incl. any persisted class) still works. Non-negotiable gate.
6. **Explicit old-session load** — beyond the golden, load Save_Session_21 through the app/session path and
   assert the analysis art rebuilds, to specifically catch a broken persisted class path (the sharp edge).
7. **Adversarial `Workflow`** (this refactor's real safety net): lenses for (a) import-graph correctness / no
   layering violation silently introduced, (b) every bare intra-repo import was rewritten (grep for any
   surviving `^import <bare>` / `^from <bare> import` where bare is a repo module), (c) persistence-path
   compat — enumerate every pickled/joblib'd class and confirm its qualified name is preserved or shimmed.
   On prior refactors this class of workflow caught a UI-freeze regression the suite AND golden both passed —
   treat findings as real, re-run after fixes.

## CONVENTIONS / GOTCHAS

- `git mv` (not delete+add) so history follows the files.
- This is effectively a BIG-BANG (cross-imports make per-package increments hard — moving one package's
  modules breaks every bare import to them until the global rewrite runs). So: do the move + scripted rewrite
  as one atomic change, verified as a whole. Keep the rewrite SCRIPT in `tools/` for reproducibility + review.
- Watch for `importlib.import_module("<bare>")` / `__import__` / getattr-by-name dispatch and any module name
  in a STRING (config keys, `[project.scripts]`, plugin/entry-point names, `qt_worker` thread targets).
- The float32 embedding-cache invariant + all the stats live in these modules but are pure code motion — no
  behavior touched. Don't "improve" anything while moving; keep the diff mechanical.
- Skip the `RESEARCH_NOTEBOOK.md` entry (non-scientific). Add a `docs/CODEBASE_HEALTH.md` note recording the
  new layout + that the flat-`src/` smell is resolved.
- Commit style: conventional-commit subject; end body with
  `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`. Push to backup remote
  `Herbert-Fountain/Raman-Explorer-Desktop-App` (branch `main`) only when ALL gates above are green.

## SUGGESTED STEP ORDER

1. Persistence audit (the sharp edge) + decide the compat strategy. If a live artifact pins a moved path and
   no clean shim exists, STOP and tell the user before proceeding.
2. Build the import graph; finalize MODULE→package; report cycles/upward edges.
3. Write `tools/pkg_migrate.py` (git mv plan + import-rewrite). Dry-run it; review the diff.
4. Execute; add `__init__.py`s; update pyproject/conftest/entry-points/launch scripts/CI/tools/guards.
5. Verify: import-all → dangling guard → suite → GUI golden → explicit old-session load → adversarial workflow.
6. Ratchet nothing (no fn sizes change); commit atomically; push when green.
