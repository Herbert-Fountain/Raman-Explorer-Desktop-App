# Multi-round focal bands — design

**Date:** 2026-07-18
**Status:** approved direction; spec for review before implementation planning
**Builds on:** the focal-band-completion fix (branch `fix/focal-band-completion`) — measured-cell
completion (`focal_bands.band_collection_status`) and per-cell collection-Z (`cell_collect_z`).

## 1. Problem

Acquisition proceeds in **rounds**: the operator returns to the same glued coverslip on later dates and
measures **new** cells (a cell is never re-hit — re-measuring would record laser dose, not storage time).
Cross-round science compares populations across time plus per-round backgrounds.

Each round the coverslip is **re-mounted and re-registered**, so the focus surface — and therefore every
focal band's set-Z, boundaries, and index numbering — is genuinely different from the previous round. The
gated cell set also differs (only unmeasured cells are candidates). So "band 3" in round 1 is not the same
physical Z-slice as "band 3" in round 2, and any state keyed on a band index is meaningless across rounds.

This is the same failure mode as the just-fixed bug (band completion keyed to a bare band index that a
`z0` shift renumbers), one level up: across rounds the shift is guaranteed, not incidental.

## 2. Principle

> **Focal bands are per-round, ephemeral acquisition scaffolding. The durable, cross-round-safe record
> lives on the CELLS — each measured cell carries its round and the focus-Z it was collected at. Never key
> durable state, or cross-round comparison, on a band index.**

Because a cell is measured in exactly one round and never re-hit, the cell id is a collision-free key
across rounds. Bands are only a per-round refocus-grouping; we do not try to align them across mounts
(the coverslip physically sits differently each time — alignment would be fighting physics).

## 3. Design

### 3a. Candidate-only band scoping (the approved decision)

When computing the band plan for a round, use **only that round's candidate (unmeasured) cells** — exclude
cells measured in committed earlier rounds (the same `acquisition_session.candidate_cells` filter the
export already applies) — so:

- `z0` and the band partition are over the cells this round will actually measure;
- earlier-round cells remain shown (steel-blue "measured in an earlier round") but do not enter the plan
  or clutter the completion view;
- on the first round (no committed sessions) the candidate set is everything → behaviour is unchanged.

Concretely: `_gated_cells_for_banding` (which today uses all non-excluded, in-hull, gated cells) applies
`candidate_cells(cells, acquisition_sessions)` before banding, matching `_plan_targets`. Within the
current draft round, its own in-progress measurements are NOT excluded (the draft isn't a committed
session), so the plan is stable for the whole round.

### 3b. Per-cell provenance is the cross-round key (mostly already in place)

Two flat, cell-keyed dicts, joined, are the whole answer:

- `cell_round` — `{cell_id: round_id}` (already exists via `MergedResult.cell_round` / round provenance).
- `cell_collect_z` — `{cell_id: set_z_um}`, the focus-Z the cell was collected at (added in the
  focal-band-completion fix).

Join → *"cell X was measured in round 2 at focus Z = 18.6 µm."* New-cells-each-round means these
accumulate across rounds with zero collision, and both are persisted. **No band identity is involved in
any cross-round question.** This spec's only new work here is to verify both survive a round commit and a
save/reload for the multi-round case (single-round is already covered).

### 3c. Round-scope the transient band-index lifecycle state

`bands_collected` / `band_npts` / `band_timestamps` are band-index-keyed and thus meaningless across
rounds. Reset them when a new round begins, so a round starts clean and its band list is built from that
round's plan. Completion + the band fill already derive from measured cells (post-fix), so nothing
load-bearing depends on these being carried across rounds; the reset is for correctness of the transient
per-band info (points/cell, timestamp) and to prevent a prior round's indices from bleeding into the new
plan's list.

The reset hook is the point a new draft round is created (the "Append Acquisition" / draft-round flow).

### 3d. Snapshot each round's band geometry into its `acquisition_session` record

The one genuinely new artifact. On committing a round, write a compact, JSON-native focal-band snapshot
into that round's `acquisition_session` record so the round's focal geometry is faithfully reconstructable
later, independent of any recompute:

```
acquisition_session["focal_band_plan"] = {
  "tolerance_um": 2.0,
  "band_width_um": 4.0,
  "z0_um": 2.645,
  "surface": { "frame": "bf_pixel", "kind": "plane", "coeffs": [a, b, c] },  # the round's fitted surface
  "n_bands": 20,
  "bands": [ { "index": 4, "set_z_um": 20.6, "n_cells": 345 }, ... ]          # set-Z per band this round
}
```

This is small (O(n_bands), not O(n_cells)). Combined with `cell_collect_z` (the per-cell Z) and
`cell_round`, it lets you reconstruct exactly which focus-Z each cell was collected at in each round, and
audit the round's focal plan — without ever re-deriving it from a mutable, mount-dependent recompute.
This is the direct generalization of the bug's lesson: write the geometry down when you have it.

### 3e. Two display modes (a consequence of 3a + 3d)

Candidate-only scoping means the band list serves two situations, which must be distinguished:

- **Planning** (there ARE candidate cells — a round in progress, or a new round just started):
  show the freshly-computed candidate-only plan.
- **Review** (no candidate cells left — reopening a fully-collected well): recompute yields nothing, so
  show the LAST committed round's `focal_band_plan` snapshot (3d) read-only, with its cells' measured
  status — instead of a blank list. This is why the snapshot is load-bearing, not just nice-to-have: it is
  the only faithful source for a past round's bands once its cells are no longer candidates.

The exact switch (candidate plan present → planning; else newest snapshot → review) is an implementation
detail; the design requirement is only that a completed round's bands remain reviewable from stored data,
never re-derived.

## 4. What changes (files, high level — details in the implementation plan)

- `targeting/targeting_acquisition.py`
  - `_gated_cells_for_banding`: apply `candidate_cells` before banding (3a).
  - the new-round / draft-creation path: reset `bands_collected` / `band_npts` / `band_timestamps` (3c).
  - the round-commit path: build + attach the `focal_band_plan` snapshot to the session record (3d).
- `core/acquisition_session.py` (or wherever the committed-round record is assembled): carry the
  `focal_band_plan` field through commit + into `acquisition_sessions`.
- `imaging/focal_bands.py` (or `height_map.py`): a small pure helper to summarize the fitted surface to
  plane coeffs + the band set-Z list (3d), unit-tested.
- `targeting/targeting_session.py`: ensure `cell_collect_z` + the per-round `focal_band_plan` round-trip
  through save/restore (3b, 3d). `acquisition_sessions` already persists.

No change to any spectrum, coordinate transform, or the pixel→stage math.

## 5. Backward compatibility

- First round / legacy single-round sessions: `candidate_cells` returns everything → band plan unchanged.
- Old sessions without `cell_collect_z` / `focal_band_plan`: read as empty/absent; the display falls back
  to measured-cell completion (already the case). No migration required; nothing is rewritten.
- The transient-state reset only fires when a NEW round is started, so existing sessions are untouched
  until the operator begins a round.

## 6. Testing

- Pure: `band_collection_status` (done); the surface→plane-coeffs + set-Z summary helper; a candidate-cell
  banding scenario where round-2 `z0` differs from round-1 and the per-round plans are independent.
- Provenance: a two-round fixture — cells from round 1 and round 2 each carry their own `cell_round` +
  `cell_collect_z`; assert the join reconstructs per-cell (round, Z) with no collision, and that a round
  commit + save/reload preserves both and the per-round `focal_band_plan`.
- Integration (headless gui_capture): start a second round on a real session, confirm the band plan is
  scoped to candidate cells, the transient state reset, and the round-2 snapshot attached on commit.

## 7. Non-goals (YAGNI)

- No attempt to align or renumber bands across rounds (physically not meaningful across re-mounts).
- No re-measuring of earlier-round cells (out of scope by the round semantics).
- No change to the storage-QC / cross-round statistics themselves — this spec only makes the focal-band
  provenance they can draw on correct and per-round-safe.
