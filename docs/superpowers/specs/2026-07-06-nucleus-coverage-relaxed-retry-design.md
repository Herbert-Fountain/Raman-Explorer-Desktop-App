# Nucleus coverage via relaxed retry (Sub-project C, part 1) — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-06
**Status:** Design approved (Herb, 2026-07-06).
**Part of:** the manual mask-editing feature (A display controls → B cell editing → C nucleus
editing). This is **C part 1: nucleus coverage**. **C part 2** (click-to-exclude / redraw an
individual bad nucleus) is a separate follow-up, sketched at the end.

## Motivation

aiSEGcell misses a nucleus in a substantial fraction of cells (even at best settings ~37% of
cells got none; the current image reads 0.6% nuclear). Herb's direction: for each cell where
the model found no nucleus, **have the model try once more at a more sensitive (relaxed)
threshold, restricted to that cell**; if it still finds nothing, **flag the cell so it can be
excluded before imaging.** No fabrication — the relaxed pass uses the model's own lower-
confidence output, and cells with genuinely no signal are marked, not invented.

## The key idea: two-pass thresholding on one inference

aiSEGcell outputs a per-pixel **probability**; today we keep only pixels ≥ 0.5 and discard the
rest. Instead we keep the probability map from that single inference and threshold twice:

1. **Pass 1** — nucleus = `prob ≥ hi` (hi = 0.5, as now).
2. **Coverage check** — for each cell footprint, is there ≥1 nucleus pixel?
3. **Pass 2 (relaxed)** — for cells that came up empty, additionally accept `prob ≥ lo`
   (lo = 0.3) **only within that cell's footprint**; union into the mask, tag those cells
   "relaxed."
4. Cells **still** empty after pass 2 → tagged **"none"** (no nucleus found).

This is one model run (no re-inference), and pass 2 is the model's own lower-confidence
prediction — honest, not synthetic.

## Non-goals (C part 1)

- No manual drawing of a nucleus, and no click-to-exclude an individual bad nucleus — that is
  **C part 2** (needs per-nucleus instance identity).
- No change to the nuclear-vs-cytoplasm statistics beyond the improved mask feeding them.
- The relaxed thresholds are fixed defaults (0.5 / 0.3); a UI control for them is optional/later.

## Architecture — four units

### 1. Probability-returning segmentation (`src/nucleus_seg.py`)

Expose the probability map from the model wrapper so the two-pass logic can re-threshold it.

```python
def segment_nuclei_prob(img, checkpoint, device=None, tile=1024, overlap=128,
                        lo=0.5, hi=99.5, progress=None) -> np.ndarray:
    """Same tiling/inference as segment_nuclei_bf, but returns the full-res FLOAT
    nucleus probability map (0..1), not a thresholded mask. Import-guarded
    (aiSEGcell/torch inside). Used by the coverage two-pass."""
```

`segment_nuclei_bf` is refactored to call `segment_nuclei_prob` and threshold at 0.5, so the
tiling/inference code lives in one place. A `stitch_prob(tiles, coords, shape)` helper
(pure, tested) assembles per-tile probability tiles by **max** on overlaps (a nucleus predicted
in either overlapping tile keeps its higher confidence), mirroring `stitch`'s OR.

Memory note: the full-res probability map is large (float32 ≈ H·W·4 bytes). It is transient —
built in the worker, consumed by the two-pass, then discarded (only the final bool mask +
per-cell status are kept). The plan may store it as float16 to halve peak memory.

### 2. Coverage two-pass (pure, unit-tested — `src/nucleus_seg.py`)

```python
def coverage_two_pass(prob, labels, cell_ids, hi=0.5, lo=0.3):
    """Two-pass nucleus mask + per-cell coverage status.

    prob   : (H, W) float probability map.
    labels : (H, W) int cell-footprint label mask (0 = background, else cell id).
    cell_ids : iterable of int cell ids to evaluate.

    Pass 1: mask = prob >= hi. Pass 2: for cells with no pass-1 pixel, add
    (prob >= lo) & (labels == cell) . Returns (mask, status) where status is
    {cell_id: 'auto' | 'relaxed' | 'none'} (auto = found at hi; relaxed = only at
    lo; none = nothing even at lo). Uses scipy.ndimage for the per-cell reduction.
    """
```

This is the testable core. Tests plant a synthetic `prob`/`labels`: a cell with a high-conf
blob → "auto"; a cell whose blob only reaches `lo` → "relaxed" and its pixels appear in the
mask; a cell with no signal → "none" and no pixels; the mask is the union of both passes.

### 3. Segmentation worker + coverage report (`src/napari_explorer.py`)

`_on_segment_nuclei`'s worker changes to:
1. `prob = segment_nuclei_prob(bf, ckpt, …)` (on the worker thread).
2. On the main thread: `labels = _ensure_blank_labels()` (cell footprint);
   `cell_ids = [c["id"] for c in mosaic_cells]`.
3. `mask, status = coverage_two_pass(prob, labels, cell_ids)`.
4. Store `_state["nucleus_mask"] = mask`, `_state["nucleus_cell_status"] = status`,
   draw the overlay, and log the **coverage report**:
   *"Nuclei: A of M cells found (R recovered by relaxed retry); N cells have none."*

(The two-pass runs only on a fresh **Segment nuclei** click — a previously-saved bool mask
discarded its probabilities, so re-run segmentation to apply relaxed retry.)

### 4. "Exclude cells with no nucleus" action (`src/napari_explorer.py`)

A button in the nucleus section — **"Exclude cells with no nucleus"** — enabled once a coverage
status exists. It marks every cell with status `"none"` as excluded (`excl_reason="no_nucleus"`),
reusing the existing exclusion machinery (the cells drop out of targeting/export just like
manual excludes). `_recompute_spatial_gates` is updated to **preserve** `no_nucleus` exclusions
(alongside `manual`) so a later gate change doesn't silently re-include them. The status label
reports how many were excluded. (This directly serves "exclude those cells before we go about
imaging.")

### 5. Persistence

`_state["nucleus_cell_status"]` is written to the session as `nucleus_cell_status.json`
(`{cell_id: status}`) — the accountability record of which nuclei were auto-detected vs
recovered by relaxed retry vs absent — and restored on load (same pattern as the other small
JSON artifacts). The nucleus mask already persists (`nucleus_mask.npz`).

## Data flow

```
Segment nuclei click
  → segment_nuclei_prob (worker) → prob map
  → labels = cell footprint ; cell_ids
  → coverage_two_pass(prob, labels, cell_ids) → (mask, {cell_id: auto/relaxed/none})
  → _state["nucleus_mask"], _state["nucleus_cell_status"] ; overlay ; coverage report
  → [optional] "Exclude cells with no nucleus" → excl_reason="no_nucleus"
session save/load ← nucleus_mask.npz + nucleus_cell_status.json
```

## Error handling / edge cases

- **No cells segmented** → coverage two-pass has no `cell_ids`; the run just produces the pass-1
  mask and reports 0 cells (no crash).
- **aiSEGcell/scipy missing** → segmentation button already dependency-gated; `coverage_two_pass`
  needs scipy (already a dependency).
- **labels unavailable** (no outlines) → skip the two-pass, fall back to the single-threshold
  mask, and log that coverage could not be computed.
- **Relaxed pass still finds nothing** → cell tagged "none"; nothing added to the mask.
- Re-running segmentation recomputes status from scratch; the "exclude no-nucleus" action is
  idempotent (re-marking already-excluded cells is a no-op).

## Testing

- **`src/test_nucleus_seg.py` additions** (pure): `stitch_prob` (max on overlaps; round-trips a
  known prob map); `coverage_two_pass` (auto / relaxed / none classification; mask = union of
  passes; relaxed pixels confined to their cell footprint; empty `cell_ids` → empty status).
- **GUI:** `py_compile` + static scope checks on the worker/handler closures; manual smoke test
  (Segment nuclei → coverage report shows auto/relaxed/none counts; more cells now have a
  nucleus; "Exclude cells with no nucleus" removes the empties; save/reopen keeps the status).

## File structure

- Modify `src/nucleus_seg.py` — `segment_nuclei_prob`, `stitch_prob`, `coverage_two_pass`;
  refactor `segment_nuclei_bf` onto `segment_nuclei_prob`.
- Modify `src/test_nucleus_seg.py` — `stitch_prob` + `coverage_two_pass` tests.
- Modify `src/napari_explorer.py` — worker two-pass + coverage report; "Exclude cells with no
  nucleus" button; `_recompute_spatial_gates` preserves `no_nucleus`; save/read/apply
  `nucleus_cell_status.json`.

## C part 2 (separate spec, later)

Give nuclei per-instance identity (label the mask's connected components) so the user can
**click a bad nucleus to exclude it** (with an accidental-delete safeguard, like cell exclusion)
and **draw/redraw** an individual nucleus, each tagged manual in the provenance record. That
representation change and its editing UI are their own spec.
