# Handoff: move the long analysis compute off the UI thread

Copy the block below into a fresh session. Self-contained.

---

## TASK

Make the app stay responsive during analysis: move the **synchronous per-wavenumber statistics** (permutation
tests, sensitivity sweep, Spearman correlation) off the Qt main thread so clicking "Run" in the Group-Stats /
Ask tabs no longer freezes/greys-out the window for the seconds a large `n_perm` takes. Branch `main` (HEAD is
the package-migration fix `481d0fb`; source now lives under `src/raman/`). This is a **responsiveness change,
behavior-preserving** — the computed numbers must be byte-identical (the compute is seeded); only WHERE the
work runs changes. Higher user-facing value than the recent reorg work, and lower-risk (localized to a few
handlers, reusing proven infra).

## WHAT ALREADY RUNS OFF-THREAD (don't touch; these are your templates)

The app already backgrounds heavy work via `raman.core.qt_worker.run_in_thread` and raw threads:
- UMAP/t-SNE **embedding precompute** (`raman/app/napari_explorer.py::_precompute_embeddings`) — background fit
  + token guard + "Computing…" placeholder + on-disk cache. The Clustering tab shows progress and never blocks.
- FL rotate / FL load / BF load (`raman/targeting/targeting_display.py` — `_fl_rot_sig`, `_fl_load_sig`,
  `_bf_load_sig` via `qt_worker.run_in_thread`), cellpose segmentation
  (`raman/targeting/targeting_segmentation.py`), session BF/FL decode (`raman/session/session_io.py`), Save
  Session (dispatches to a worker thread).

## WHAT STILL BLOCKS (the freeze sources — your targets)

All are pure, Qt-free numpy compute invoked SYNCHRONOUSLY from a button handler on the main thread:
- **Group Stats tab** — `raman/analysis/group_stats_panel.py`, the Run handler: `permutation_test` (~L194),
  the co-primary raw `permutation_test` (~L232), and `sensitivity` (~L237, the heaviest — it re-runs the test
  per preprocessing variant). `n_perm` is user-set up to ~10k.
- **Ask tab** — `raman/analysis/ask_panel.py`: Compare `permutation_test` (~L172 preprocessed, ~L198 raw);
  Correlate `spearman_perm` (~L347, ~L376 raw); Nuclear-vs-Cytoplasm `paired_permutation_test` (~L509).
- **Lower priority / optional** — interactive PCA `fit_transform` (`clustering_panel.py` ~L257) and the
  results snapshot PCA (`results_snapshot.py` ~L75). PCA is usually sub-second; do these only if they're a
  felt hitch. UMAP/t-SNE are already async — leave them.

The COMPUTE modules (`group_stats`, `correlation`) are pure numpy with no Qt and no shared mutable state, so
they are safe to run on a worker thread as-is. Only the RESULT DISPLAY (plots, labels, the saved `_last`
payload) touches Qt and MUST stay on the main thread.

## THE PRIMITIVE (reuse it; do not write new threading)

`raman.core.qt_worker.run_in_thread(fn, on_done, *, name=None)` — runs `fn()` on a daemon thread and delivers
its return value **or the Exception it raised** to `on_done` on the main thread via a queued signal; returns a
signals object. **GOTCHA (documented in qt_worker.py): you MUST keep a reference to the returned object until
`on_done` fires** — a GC'd signals object silently drops the callback. Store it on `self` / the panel state
(see `targeting_display.py` storing `self._state["_fl_rot_sig"]`).

## REFACTOR SHAPE (apply per Run handler; keep the compute + display code otherwise verbatim)

```
def _run():                                   # the button handler, on the main thread
    <read ALL widget inputs here: spec/ids/wn, mask, n_perm, alpha, direction, group names>   # main thread only
    <validate; if invalid, status.setText(...) and return>
    tok = self._run_token = self._run_token + 1        # monotonically increasing; stale-result guard
    run_btn.setEnabled(False); status.setText("Computing…")   # re-entrancy guard + feedback
    def _compute():                            # WORKER THREAD — pure compute ONLY, no widgets
        return _gsx.permutation_test(X, mask_b, n_perm=n_perm, alpha=alpha, seed=0)   # (+ raw / sensitivity)
    def _on_done(result):                      # MAIN THREAD — safe to touch widgets
        run_btn.setEnabled(True)
        if tok != self._run_token:  return     # a newer run superseded this one — drop stale result
        if isinstance(result, Exception):
            status.setText(f"Compute failed: {result}"); return
        <the EXISTING display code goes here VERBATIM: draw diff/mean plots, set labels, set self._last["payload"]>
    self._stats_sig = _qw.run_in_thread(_compute, _on_done, name="group-stats")   # STORE the sig (keep-alive)
```

Everything inside `_compute` is what used to run inline; everything in `_on_done` (after the token check) is the
existing post-compute display block moved verbatim. The `seed=0` is unchanged, so results are identical.

## CRITICAL DESIGN POINTS

- **Stale-result guard (required).** A per-panel monotonically-increasing `_run_token`; capture it when a run
  starts, compare in `_on_done`, drop mismatches. Without it, a slow earlier run can clobber a fast later one
  (the user changed params and re-ran). Mirror `_embed_precompute`'s token pattern.
- **Widget reads on the MAIN thread, before spawning.** Never read a spinbox/combo/`ctx.get_data()` inside
  `_compute`. Snapshot everything the worker needs into locals first.
- **Exception path.** `run_in_thread` delivers a raised Exception AS the result — `_on_done` must branch on
  `isinstance(result, Exception)` and surface it (status label), never crash.
- **Re-entrancy.** Disable Run while in flight; re-enable in `_on_done` (both success and error). Optional:
  a cancel/supersede is handled for free by the token guard (stale results are dropped).
- **`_last` payload (Ask).** Set it in `_on_done`, not the worker (it's read by Save on the main thread).
- **Determinism preserved.** The compute is seeded and pure; moving it to a thread does not change any number.
  Prove it (see Verification) — this is the whole "behavior-preserving" claim.

## HARNESS / TEST IMPLICATIONS

- **No existing GUI golden scenario drives the stats Run button** (all scenarios are Targeting-Setup), so this
  change breaks NO current golden. If you ADD a Results/stats scenario, wait for the worker the way the
  save-session scenario does: `gp.settle(max(settle_ms, N))` pumps the event loop so the queued `on_done`
  fires before you assert (see `gui_capture.py` `_scenario_save_session`: "the save dispatches to a worker
  thread").
- **Add a synchronous test seam** so tests are deterministic and race-free: have `run_in_thread` honor an env
  flag / module switch (e.g. `RAMAN_SYNC_COMPUTE=1`, or a `qt_worker.set_synchronous(True)` used by conftest)
  that runs `fn()` inline and calls `on_done` directly on the current thread. Then any panel test — and the
  golden — is deterministic without sleeping. Keep it OFF in production. This is the single most important
  test-reliability step; do it first.
- The pure-compute unit tests (`test_group_stats.py`, `test_correlation.py`) call the compute functions
  directly, NOT through the panel, so they are unaffected.

## VERIFICATION

1. **Numbers identical.** Drive one Run handler with the synchronous seam ON vs a direct inline call and assert
   the result objects are byte-identical (`fwer_sig`/`fdr_sig`/`p_raw`/`delta`/`effect_size`). Threading must
   not perturb a seeded pure computation.
2. Full fast suite (`pytest src -q --ignore=src/test_gui_golden.py`, ~135s, background).
3. GUI golden (`RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py`, ~8 min) — unchanged since no scenario drives
   stats; confirms nothing else regressed.
4. **Responsiveness (the actual goal).** The offscreen harness can't fully "feel" a freeze, but at minimum:
   with the seam OFF, drive a large-`n_perm` Run and confirm (a) the window stays event-processing (e.g. a
   second widget still responds / `QApplication.processEvents` returns promptly) and (b) `on_done` fires with
   the result and no deadlock. Consider a small offscreen probe that asserts the main thread is not blocked
   while the worker runs.
5. **Adversarial `Workflow`** (this refactor's real net — background threading is exactly where races hide):
   lenses for (a) any widget/`ctx`/`self._state` access from inside `_compute` (must be none), (b) the
   stale-result token guard is correct (a superseded run can't clobber the current display or `_last`), (c)
   the returned signals object is stored (no GC-dropped callback), (d) the exception branch, (e) determinism.
   Re-run after fixes.

## CONVENTIONS

- No science numbers change → **skip the `RESEARCH_NOTEBOOK.md` entry** (a one-line note at most). Do add a
  `docs/CODEBASE_HEALTH.md` line recording that the analysis compute is now off-thread.
- Keep the compute + display code otherwise verbatim; the ONLY change is the threading wrapper + token guard +
  button state. Minimal, mechanical.
- Conventional-commit subject; end the body with `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
  Push to backup remote `Herbert-Fountain/Raman-Explorer-Desktop-App` (branch `main`) when suite + golden +
  adversarial are green. Commit per-panel if you like (group_stats first, then ask), each verified.

## SUGGESTED STEP ORDER

1. Add the `RAMAN_SYNC_COMPUTE` synchronous seam to `qt_worker.run_in_thread` + wire conftest to enable it in
   tests. Prove it works (a trivial run_in_thread call runs inline under the flag).
2. Convert `group_stats_panel` Run (permutation + raw + sensitivity) — the simplest single handler. Verify
   numbers-identical + suite + a manual responsiveness probe.
3. Convert the three `ask_panel` handlers (Compare, Correlate, Nuc-vs-Cyt).
4. (Optional) interactive PCA if it's a felt hitch.
5. Full suite + golden + adversarial workflow; commit; push.
