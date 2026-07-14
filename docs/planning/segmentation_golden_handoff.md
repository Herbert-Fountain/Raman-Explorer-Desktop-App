# Handoff: add GUI-golden coverage for the two segmentation paths (cellpose + nucleus)

Copy the block below into a fresh session. Self-contained.

---

## TASK

Add GUI-golden scenarios that drive the two cell/nucleus **segmentation** buttons, which currently have NO
runtime golden coverage (flagged during the threading-standardization validation). Branch `main` (HEAD is the
async-doc-cleanup commit `83045ab`; source under `src/raman/`). Two paths, both on the Targeting-Setup panel:

- **Cell segmentation (cellpose)** — the "Segment cells" button → `TargetingWindow._on_segment_mosaic`
  (`src/raman/targeting/targeting_segmentation.py:134`). Runs on the MAIN thread via
  `segment_mosaic_iter(...)` + `QApplication.processEvents()` pumped between tiles (a determinate progress
  loop). NOT a `run_task` path.
- **Nucleus segmentation (aiSEGcell)** — the "Segment nuclei" button → `_on_segment_nuclei`
  (`:468`). This IS the `run_task` worker path: `run_task(_work, on_done=_on_done, on_progress=_on_prog,
  name="nucleus-seg")` (`:576`), where `_work(task)` calls `nucleus_seg.segment_nuclei_prob(bf, ckpt,
  progress=lambda f: task.report(f))` and `_on_done` applies the mask on the main thread.

**Goal:** exercise + pin the WIRING of both — button click → (worker) → progress updates → result applied on
the MAIN thread → overlay populated → trigger re-enabled. NOT the ML output (that's the segmenters' job, and
it's non-deterministic). The nucleus scenario specifically gives the `run_task` threading path real runtime
coverage; the pure compute is already unit-tested (`test_qt_worker.py`, `test_nucleus_seg.py`).

## THE CHALLENGE → inject a fast deterministic FAKE segmenter

Both segmenters are heavy ML inference: cellpose pulls in **PyTorch**, aiSEGcell needs a **~158 MB checkpoint
download**. They are **non-deterministic** (mask pixels vary) and often **absent in CI**. So a real-model
golden is the wrong tool — it wouldn't run headless/CI and you couldn't fingerprint the output. Instead,
inject a tiny deterministic fake at the segmenter boundary INSIDE the scenario (which runs in the golden's
clean subprocess), so: no torch/aiSEGcell import, deterministic → fingerprintable, fast, and — because the
golden runs PRODUCTION-LIKE (real daemon threads, `RAMAN_SYNC_COMPUTE` unset) — the nucleus path genuinely
exercises `run_task` end-to-end (worker → `task.report` progress marshaled to the main thread → `on_done`
applies on the main thread).

**Fake boundaries (monkeypatch via `setattr` in the scenario, BEFORE clicking the button):**
- Cellpose: `raman.imaging.segment_mosaic.make_cellpose_runner(diameter=0.0)` → return `(fake_run_seg, False)`
  where `fake_run_seg(block_img)` returns a small labeled int mask fast (no model). This is what
  `_on_segment_mosaic` calls (`:257`/`:314`), so patching it avoids the cellpose import entirely.
- Nucleus: `raman.imaging.nucleus_seg.segment_nuclei_prob(bf, ckpt, progress=None)` → call
  `progress(0.25); …; progress(1.0)` (to exercise `on_progress` marshaling) then return a fixed float prob
  mask; `nucleus_seg.aisegcell_available` → `lambda: True` (else the handler bails with an install hint); and
  `nucleus_seg.download_checkpoint` → a no-op (so `_work` doesn't try to fetch 158 MB).

Make the fake masks small but VALID downstream: ≥1–2 labeled regions with plausible geometry so the handler's
apply path (centroids, mosaic_cells, overlay) doesn't crash. Fixed content → deterministic golden.

## HARNESS (how the golden works — reuse the existing machinery)

- `src/raman/app/gui_capture.py`: each scenario is `def _scenario_X(objs, out_dir, settle_ms, cap): …` — it
  drives the real app (find a widget via the `gp` helper, click it), waits with
  `gp.settle(max(settle_ms, N))` (pumps the event loop so a `run_task` worker's `on_done` / the cellpose
  iter finishes before you assert — see `_scenario_save_session`'s `max(settle_ms, 3000)` "dispatches to a
  worker thread"), and captures frames via `cap("<name>")`. Register the two new functions in the `_SCENARIOS`
  dict (`~:1059`). Good templates: `_scenario_run_pipeline` and `_scenario_compute_readouts` (both find a
  button on Targeting Setup, click it, settle, capture).
- `src/test_gui_golden.py`: add a `_rendered_segment_cells` / `_rendered_segment_nuclei` fixture (calls
  `_capture(..., "segment_cells")`) + a `test_scenario_segment_*` that asserts the image/tree/json goldens,
  mirroring the existing per-scenario pairs. Regenerate goldens with `RAMAN_GUI_BLESS=1`. The golden runs only
  under `RAMAN_GUI_GOLDEN=1` (skipped in the fast suite).
- The session bundle (`data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`) loads with a BF image on
  Targeting Setup, so the segment buttons have their input already.

## SCENARIO SHAPE (per path)

```
def _scenario_segment_nuclei(objs, out_dir, settle_ms, cap):
    from raman.imaging import nucleus_seg as _nuc
    import numpy as _np
    _nuc.aisegcell_available = lambda: True
    _nuc.download_checkpoint = lambda *a, **k: None
    def _fake_prob(bf, ckpt, progress=None):
        if progress:
            for f in (0.25, 0.5, 0.75, 1.0): progress(f)     # drives task.report -> on_progress on main
        prob = _np.zeros(bf.shape[:2], _np.float32)
        prob[10:25, 10:25] = 0.9; prob[40:55, 40:55] = 0.9   # 2 deterministic "nuclei"
        return prob
    _nuc.segment_nuclei_prob = _fake_prob
    # switch to Targeting Setup (if not already) -> find the "Segment nuclei" QPushButton -> click ->
    gp.settle(max(settle_ms, 2000))    # real daemon thread: let run_task's on_done apply on the main thread
    cap("segment_nuclei")
    # assert: the nucleus overlay item is populated / _state["nuc_mask"] set / button re-enabled
```
Cellpose is analogous with `make_cellpose_runner` and the "Segment cells" button; its progress is the iter
loop, so a modest `settle` suffices.

## WHAT TO ASSERT / PIN

The deterministic fake gives a FIXED result, so pin the reaction, not the ML: the nucleus/cell OVERLAY is
populated (the mask applied), a stable count/centroids fingerprint (via the existing json-fingerprint golden
machinery), and the trigger button is re-enabled afterward. For nucleus specifically, that the overlay updated
proves `run_task`'s `on_done` ran ON THE MAIN THREAD after a real worker; that progress advanced proves
`on_progress` marshaled. Prefer the json/tree fingerprint over a pixel image where the overlay rendering may
carry tiny cross-machine noise (see how `save_session_fingerprint` pins rounded/hashed values).

## VERIFICATION

1. `RAMAN_GUI_BLESS=1 RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py -k "segment"` to generate, then
   `RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py -k "segment"` twice to confirm the new goldens are
   **deterministic** (pass on a clean re-run — no flakiness from the real daemon thread; bump the `settle` if
   the first assert races the worker).
2. Full golden (`RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py`) — now 31 → **33** scenarios, all green.
3. **CI-safety:** confirm the scenarios run with neither cellpose/torch NOR aiSEGcell installed — the fake must
   fully bypass them. Grep that the fake is `setattr` BEFORE the click and that no real segmenter import is
   triggered (the handler imports cellpose *inside* `make_cellpose_runner`, which you've replaced).
4. Fast suite unaffected (`pytest src -q --ignore=src/test_gui_golden.py`) — the golden is gated by
   `RAMAN_GUI_GOLDEN=1`.
5. Update the NOTE in `src/test_gui_golden.py` (~:62) that currently says "no scenario clicks Segment cells /
   Segment nuclei … covered by the qt_worker unit tests, not here" — now they ARE covered here.

## CONVENTIONS

- No science/quantitative change → **skip `RESEARCH_NOTEBOOK.md`**. Add a `docs/CODEBASE_HEALTH.md` line that
  the two segmentation paths now have golden wiring coverage via an injected fake segmenter.
- Keep it a pure test addition — do NOT modify the segmentation handlers (if a clean injection needs a seam,
  a module-level function boundary already exists — patch that, don't refactor the handler).
- Conventional-commit subject; end body with `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`; push to
  `Herbert-Fountain/Raman-Explorer-Desktop-App` when the golden (incl. the 2 new) + fast suite are green.

## SUGGESTED STEP ORDER

1. Write `_scenario_segment_nuclei` (the `run_task` path — the higher-value one) + register it; bless + verify
   deterministic across re-runs.
2. Write `_scenario_segment_cells` (cellpose iter path) similarly.
3. Add the `_rendered_*` fixtures + `test_scenario_*` asserts; bless; full golden 31→33.
4. Update the stale NOTE at test_gui_golden.py:62 + the health-doc line. Commit; push when green.
