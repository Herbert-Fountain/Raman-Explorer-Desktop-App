# Handoff: standardize background threading onto one Task abstraction (+ get analysis compute off the UI thread)

Copy the block below into a fresh session. Self-contained.

---

## TASK

The app does background work five different ways. Consolidate them onto **one small `Task` abstraction** in
`raman.core.qt_worker`, and use it to fix the remaining UI freeze: the synchronous per-wavenumber statistics
(permutation tests, sensitivity, Spearman correlation) still run on the Qt main thread. Two goals, one effort:
(1) **responsiveness** — clicking "Run" in Group-Stats / Ask must not freeze the window; (2) **standardization**
— every background job goes through the same primitive, with progress, cancellation, main-thread result
marshaling, keep-alive-by-construction, and a synchronous test mode. Branch `main` (HEAD is the package fix
`481d0fb`; source is under `src/raman/`). **Behavior-preserving** — no computed number changes (compute is
seeded); only *where/how* work is scheduled changes.

Honest framing: user-facing robustness (no grey-out mid-analysis) PLUS killing four bespoke threading patterns
and a repeated GC footgun. Real value. But threading changes are where races hide, so the adversarial-workflow
net is mandatory, and existing WORKING async sites must be migrated carefully (new code first, then migrate).

## CURRENT STATE — the inventory (measured; trust but re-verify)

- **The one good primitive:** `qt_worker.run_in_thread(fn, on_done)` — daemon thread + single `done` signal
  delivering the result **or the raised Exception** to `on_done` on the main thread. Used at 4 sites
  (`targeting_display.py` FL-rotate / FL-load / BF-load, `targeting_session.py` restore) — all correctly store
  the returned signals object (the required keep-alive). Limits: single `done` only, no progress, no cancel,
  the keep-alive is the caller's responsibility (a footgun), no sync mode.
- **Four bespoke `_XSignals(QObject)` classes that route AROUND the helper:**
  - `analysis/embed_signals.py::_EmbedPrecomputeSignals` — `done = Signal(str)`; the UMAP/t-SNE precompute
    (`napari_explorer.py::_precompute_embeddings`) also carries its own token/status/in-flight dict. **Single
    done + a hand-rolled stale-guard.**
  - `app/explore_window.py::_ExBuildSignals` (~L36) — `done = Signal(object)` (payload or Exception); driven by
    a thread (~L1522 `sig.done.emit(_compute())`). **Basically run_in_thread rolled by hand.**
  - `targeting/targeting_window.py::_NucSegSignals` (~L1229) — `progress = Signal(float)` + `done`. **Needs
    progress.**
  - `targeting/targeting_segmentation.py` cellpose thread (~L570-586) — `sig.progress` + `sig.done` emitted
    across a tiled run. **Needs progress.**
- **Raw `threading.Thread` (3 real):** `_prewarm_analysis_imports` (fire-and-forget), session BF/FL decode
  (parallel + `.join()`), cellpose (above). The fire-and-forget + parallel-join ones are legitimately different
  shapes — the Task API should support them or they can stay as documented exceptions.
- **11 `QApplication.processEvents()` calls — classify each:**
  - **KILL** (pump-then-block on a synchronous compute): `ask_panel.py:170,345`, `group_stats_panel.py:192`
    (each `setOverrideCursor(Wait) + processEvents()` right before the blocking test). Removed when the compute
    goes off-thread.
  - **FOLD into the Task/busy convention** ("paint the busy dialog/placeholder before the worker starts"):
    `explore_window.py:294`, `targeting_window.py:129`, `clustering_panel.py:589,593`. The busy helper should
    own the "show progress UI, then schedule" sequence.
  - **KEEP** (repaint/startup machinery, not compute): `napari_explorer.py:478,547` (full-repaint + splash),
    and re-check `targeting_segmentation.py:312,330` (progress-loop pump — likely replaced by the Task's
    progress marshaling, but confirm).
- No standardized cancellation; stale-result handling exists only in the embedding precompute (a token dict).

## TARGET — the `Task` API (extend qt_worker; do NOT rewrite to QThread)

Keep the "Python daemon thread + queued Qt signal" model (it's already here and fine). Grow it into:

```
def run_task(fn, *, on_done=None, on_error=None, on_progress=None, owner=None, name=None, group=None) -> Task
```
- `fn` runs on a daemon thread. It may take an optional handle (`fn(task)` or `fn(progress=..., is_cancelled=...)`)
  so it can `task.report(frac)` and check `task.cancelled`. Keep the current "return value OR raised Exception"
  contract; route exceptions to `on_error` if given, else to `on_done` (as today) — pick one and document it.
- `on_done(result)`, `on_progress(frac)`, `on_error(exc)` are delivered on the MAIN thread via QueuedConnection.
- **Keep-alive by construction:** the `Task` registers itself in a module-level live-set (or against `owner`)
  on start and removes itself after the terminal callback — so callers CANNOT cause the GC-dropped-callback
  bug. This removes the footgun that every current caller has to remember.
- **Cancellation:** `task.cancel()` sets a flag `fn` can honor; a cancelled task suppresses its `on_done`.
- **Stale-result / generation guard as a first-class feature:** `group=<key>` (e.g. "group-stats") auto-cancels
  the previous in-flight task in the same group when a new one starts — so "user re-ran with new params"
  drops the stale result WITHOUT every handler hand-rolling a token. (This subsumes the embedding precompute's
  token dict.)
- **Synchronous mode for tests:** a global switch (`qt_worker.set_synchronous(True)`, honored via env
  `RAMAN_SYNC_COMPUTE=1`) makes `run_task` execute `fn` inline and fire the callbacks directly on the current
  thread — deterministic tests with no sleeping/racing. conftest turns it on. OFF in production.
- A tiny **busy convention**: `with busy(trigger_widget, status_label, "Computing…"):` disables the trigger +
  shows status; or `run_task(..., busy=(button, status, "Computing…"))` so responsiveness feedback is uniform
  and the "paint before schedule" processEvents sites are subsumed. Re-enable on ANY terminal callback.

`run_in_thread` stays as a thin shim over `run_task` (or is removed after callers migrate) so nothing breaks
mid-migration.

## MIGRATION PLAN (new code first, then migrate working sites one at a time)

1. **Build `run_task` + `Task` + sync-mode + `busy`**, with unit tests (sync-mode inline; keep-alive registry;
   group-cancel drops the stale result; progress/error marshaling). This is all NEW code — low risk.
2. **Stats (the freeze, first real client):** `group_stats_panel` Run (permutation + raw + sensitivity), then
   `ask_panel` Compare / Correlate / Nuc-vs-Cyt. Per handler: read ALL widget inputs on the main thread →
   `run_task(_compute, on_done=_display, busy=(run_btn,status,"Computing…"), group="group-stats")`; `_compute`
   is the existing pure compute VERBATIM (`seed=0` unchanged); `_display` is the existing post-compute block
   VERBATIM (draw plots, labels, set `self._last["payload"]`) — now on the main thread via `on_done`. Delete
   the `setOverrideCursor + processEvents` pump. Group-cancel handles re-runs.
3. **Migrate the 2 single-`done` sites** onto `run_task` (mechanical): `explore_window` band-build
   (`_ExBuildSignals`) and the embedding precompute (`_EmbedPrecomputeSignals`) — the precompute's token dict
   becomes `group="embed-<method>"`; keep its on-disk cache + "Computing…" placeholder behavior identical.
4. **Migrate the 2 progress sites** (careful — golden-covered): nucleus segmentation (`_NucSegSignals`) and
   cellpose (`targeting_segmentation`) → `run_task(..., on_progress=...)`, driving their existing progress
   dialogs. Delete their bespoke signals classes.
5. **Sweep `processEvents`:** the KILL set goes with step 2; the FOLD set moves into `busy`/the Task; leave the
   KEEP set (napari repaint/splash). Re-check `targeting_segmentation:312,330`.
6. Delete `embed_signals.py` / the 3 inline signals classes once their sites are migrated. Fold the
   parallel-join session decode + fire-and-forget prewarm into `run_task` if clean, else document them as
   intentional exceptions.

## DESIGN POINTS

- **Widget/`ctx`/`self._state` reads happen on the MAIN thread before scheduling.** `fn` touches NO Qt and no
  shared mutable UI state — only pure compute on snapshotted locals. Display happens in `on_done`.
- **Determinism preserved:** seeded pure compute; threading changes no number. Prove it.
- **Exception path:** every task's error reaches `on_error`/`on_done` and is surfaced (status label), never
  crashes a worker.
- **Group-cancel correctness:** starting task B in a group cancels A; A's `on_done` must be suppressed so it
  can't clobber B's display or `self._last`.
- Keep compute + display code otherwise VERBATIM — the only changes are the scheduling wrapper, busy state,
  and deleting the pump.

## VERIFICATION

1. **`run_task` unit tests** (sync-mode inline; keep-alive registry holds a ref until the terminal callback;
   `group` cancels the prior in-flight and its `on_done` is suppressed; progress + error marshal to the main
   thread). Mutation-check the group-cancel guard (a superseded task must not fire `on_done`).
2. **Numbers identical:** drive one stats handler with sync-mode ON vs a direct inline call; assert
   `fwer_sig`/`fdr_sig`/`p_raw`/`delta`/`effect_size` byte-identical.
3. Full fast suite (`pytest src -q --ignore=src/test_gui_golden.py`, ~135s, background).
4. **GUI golden** (`RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py`, ~8 min) — CRITICAL here: it already
   drives the migrated async sites (FL/BF load, embeddings via Results/Clustering, cellpose via segmentation,
   Save Session). Those must still pass. It waits for workers via `gp.settle(max(settle_ms, N))` (see
   `_scenario_save_session`); add/raise settles where a migrated site needs it. No scenario drives the stats
   Run button, so the stats change alone breaks nothing.
5. **Responsiveness probe:** with sync-mode OFF, drive a large-`n_perm` run and confirm the main thread keeps
   processing events (a second widget still responds) and `on_done` fires with no deadlock.
6. **Adversarial `Workflow`** (mandatory for threading): lenses for — any Qt/`ctx`/`self._state` access inside
   any `fn`; keep-alive registry actually holds the ref; group-cancel suppresses stale `on_done` (no clobber of
   display/`_last`); `on_error` reached on every raise; determinism; and that the migrated existing sites
   (embeddings token→group, cellpose/nucleus progress, explore build) preserve their exact prior behavior.
   Re-run after fixes.

## CONVENTIONS

- No science numbers change → **skip `RESEARCH_NOTEBOOK.md`** (a one-line note at most). Add a
  `docs/CODEBASE_HEALTH.md` entry recording the unified Task scheme (and that it retired 4 bespoke signals
  classes + the pump-then-block `processEvents` + the GC footgun).
- Commit in the step order above (Task API first, then stats, then each migration) — each independently
  verified; a half-migration where some sites use `run_task` and others the old classes is fine at any commit
  boundary because `run_in_thread` stays as a shim until the end.
- Conventional-commit subjects; end bodies with `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`; push
  to `Herbert-Fountain/Raman-Explorer-Desktop-App` (branch `main`) when suite + golden + adversarial are green.

## SUGGESTED STEP ORDER

1. `run_task`/`Task`/`busy` + sync-mode + unit tests + conftest wiring.
2. Stats handlers (group_stats first, then ask) — kill their pump; group-cancel for re-runs.
3. Migrate the 2 single-done sites (explore-build, embed-precompute).
4. Migrate the 2 progress sites (nucleus-seg, cellpose).
5. processEvents sweep + delete the bespoke signals classes.
6. Full suite + golden + adversarial workflow; commit per step; push when green.
