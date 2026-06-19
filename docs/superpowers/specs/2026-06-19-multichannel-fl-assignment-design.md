# Design: Multichannel fluorescence assignment & cell labelling

**Status:** Draft for review · **Date:** 2026-06-19

## 1. Goal

Turn the Targeting Setup BF cells into a **curated, labelled per-cell dataset** by
optionally overlaying a **single multichannel fluorescence (FL) acquisition** taken
at the **same field of view** as the brightfield. The FL channels add per-cell
labels (e.g. a nuclear marker, a live/dead stain) that can both **drive selective
WITec targeting** and form an **analysis dataset**. The system must be **fully
generic** — channel names, what they stain, processing modes, gate thresholds,
group names, and which groups get targeted are all user-configured; nothing is
hardcoded to specific stains (live/dead, p16, nuclei are *examples*, not types).

## 2. Scope

**In:** BF-only path (already works); loading one multichannel FL tiff (same FOV,
no registration); per-channel object segmentation + assignment to parent cells;
per-channel intensity readout + interactive gating into named groups; a validity
gate; a per-cell dataset export; per-group WITec point-list export.

**Out (for now):** image registration (FL is same-FOV by construction); multiple
*separate* FL acquisitions needing alignment; cross-channel group combinatorics
beyond per-channel groups (see Open Decisions).

## 3. Inputs

- **Brightfield tiff** (required) → Cellpose cells with outlines = `mosaic_cells`
  (existing: `{id, x, y, area_px, outline, excluded}`). These cells are the
  spatial frame and the parents for assignment.
- **Multichannel FL tiff** (optional) — a single file with N channel planes,
  acquired at the **same time / same FOV** as the BF, so every channel shares the
  BF's exact pixel grid (cell px == FL px) and **no registration is needed**.
  Loaded via `tifffile` → an `(N, H, W)` stack.
  - **Dimension gate:** the FL frame size **must equal** the BF size (H, W). If it
    differs (e.g. BF 2000×2000, FL 1500×1500) the FL is **rejected** with a clear
    message — they are not the same field.
  - **Orientation:** almost always the same as the BF, but the app offers a
    **rotate-by-90° control** for the FL stack to correct a rotated export
    (applied to the whole stack before processing; a 90°/270° turn swaps H/W,
    which must still match the BF).
- If no FL tiff is provided, the curated BF cells *are* the dataset (BF-only path).

## 4. Channel configuration (data model + UI)

After loading the FL tiff, the app lists its N channels. For **each** channel the
user sets:

| Field | Values | Applies to |
|-------|--------|-----------|
| `name` / structure | free text (e.g. "p16", "viability", "Hoechst") | all |
| `mode` | `object` \| `intensity` | all |
| `diameter` | px, 0=auto | object mode (Cellpose) |
| `exclude_unmatched` ("required") | true \| false | object mode |
| gate | threshold line(s) → named groups | intensity mode |
| `excluded_groups` | subset of the gate's groups (often none) | intensity mode |

**Exclusion is per-channel and configurable** (see §5c): an object channel can be
set to exclude cells with no object; an intensity channel can mark zero or more of
its groups as excluding. A channel can also be purely descriptive (exclude nothing)
— its result just labels the cell for later selection.

Stored as a per-sample config (in-memory; persisted in the session and the
dataset's sidecar so a run is reproducible). Proposed: an interactive **"Fluorescence
channels"** section in Targeting Setup (below "Segment cells"), one row per channel.

## 5. Pipeline

```
BF tiff ──► Cellpose ──► cells (outlines)         [existing]
                              │
FL tiff ──► split N channels ─┤
                              ├─ object channel  ─► Cellpose ─► objects ─► assign to
                              │                                  parent cell (centroid
                              │                                  inside outline); orphans
                              │                                  excluded, never reassigned
                              └─ intensity channel ─► per-cell mean intensity (pixels
                                                       inside outline) ─► interactive
                                                       gate ─► named groups per cell
                              │
                              ▼
                   validity gate ─► valid cells (+ objects + readouts + groups)
                              │
                   ┌──────────┴───────────┐
                   ▼                      ▼
           dataset.csv (per cell)   WITec point list(s) for the
                                    user-selected group(s)/valid cells
```

### 5a. Object channels (mode 1)
Segment the channel plane with the existing Cellpose engine (`segment_mosaic`,
`make_array_reader`), per-channel diameter. For each resulting object compute its
centroid, then **assign it to the BF cell whose `outline` polygon contains that
centroid** — reusing the exact point-in-polygon hit-test built for click-to-exclude
(`matplotlib.path.Path.contains_point`, bbox-prefiltered). A cell may receive
**zero, one, or several** objects of a given channel. An object whose centroid is
in **no** cell is an **orphan**: left unassigned, excluded from the dataset, and
**never reassigned to a nearest cell** (Req 5).

Per cell, per object channel, store: the assigned object count (and object
centroids/areas for the objects table).

### 5b. Intensity channels (mode 2)
For each cell, compute a **per-cell readout** = mean intensity of the channel over
the pixels inside the cell's outline (rasterize the polygon to a mask within the
cell bbox). No objects are produced. The user then sets an **interactive gate**:
the app plots a histogram of the per-cell readout across all cells; the user drags
one or more threshold lines to carve **named groups** (1 line → 2 groups, more →
more), reusing the Explore gating/Group-A-B pattern. Each cell gets a **group
label** for that channel. The user may optionally mark some groups as **excluding**
(§5c) — cells in those groups leave the dataset — or leave all groups purely
descriptive and choose targets later.

### 5c. Validity gate — flexible, per-channel (Req 5–7)
Exclusion is **configurable per channel**, so any FL channel *can* drop cells or
just label them, as the experiment needs. A cell is **valid** iff **all** hold:
1. it is **not manually excluded** (the purple click-to-exclude), AND
2. for every **object** channel set `exclude_unmatched` ("required"), it has
   **≥1 assigned object**, AND
3. for every **intensity** channel, its group for this cell is **not** in that
   channel's `excluded_groups`.

Channels with no exclusion configured (optional object channels; intensity channels
with no excluded groups) never remove cells — they just record a count / group.
Only **valid** cells, with their assigned objects, readouts, and group labels, are
written to the dataset (Req 7). Orphan objects are always dropped and never
reassigned (Req 5). BF-only: every non-manually-excluded cell is valid.

This covers both of your cases with one mechanism: **Hoechst** → mark the
"no-nucleus" result as excluding, so cells without a nucleus are dropped;
**live/dead** → exclude nothing and simply target the "alive" group (or both) at
export time.

## 6. Outputs

**Dataset** (`dataset.csv`, one row per **valid** cell) — a "wide" table whose
columns adapt to the configured channels:
- `cell_id, x_px, y_px, area_px` (+ optional `outline` JSON for morphology)
- per object channel `<name>`: `<name>_n_objects`
- per intensity channel `<name>`: `<name>_mean`, `<name>_group`
- a sidecar `channels.json` records the channel config (names, modes,
  required/optional, gate thresholds, group names) for reproducibility.
- *(Optional, see Open Decisions)* a separate `objects.csv` — one row per assigned
  object: `object_id, channel, x_px, y_px, area_px, parent_cell_id` (+ an
  `orphans.csv` of unassigned objects, for the audit trail).

**WITec targeting** — from the **valid** cells, the user **selects which to target**:
- default: all valid cells;
- with intensity groups: pick one or more groups (per channel). Each selection
  writes a WITec point list via the existing `TargetPoint` / `write_point_list_csv`.
  The user can request **one combined list** or **separate lists per group** (e.g.
  `point_list_alive.csv`, `point_list_dead.csv`). The group is encoded in the
  `TargetPoint.name` (alphanumeric+underscore, WITec-safe, e.g. `alive_cell_0042`).

## 7. Generality principles

- Channels are described by user-set `name` + `mode`; the app never branches on
  "is this live/dead / p16 / nuclei". Required/optional, gate thresholds, group
  names, and target selection are all data, not code.
- Any number of object and intensity channels; any number of groups per gate.
- BF-only and "BF + channels" are the same pipeline with the FL stages empty.

## 8. Reuse map (existing code)

| Need | Reuse |
|------|-------|
| Object → cell assignment (centroid-in-outline) | the click-to-exclude hit-test (`matplotlib.path`, bbox-prefiltered) |
| Object / cell segmentation | `segment_mosaic` + `make_array_reader` + `make_cellpose_runner` |
| Per-cell value → interactive gate → named groups | Explore scatter/histogram gate + Group A/B (`_DraggablePolygonGate`, `group_*_cell_ids`, `_refresh_groups`) |
| WITec export | `targeting.TargetPoint` + `pointlist_export.write_point_list_csv` |
| Multichannel tiff load | `tifffile.imread` → `(N,H,W)` |
| Cell frame (outlines + manual exclusion) | `mosaic_cells` + the exclusion feature |

## 9. Edge cases

- **Orphans:** object centroid in no cell → excluded, never reassigned; logged to
  `orphans.csv`.
- **Cell with 0 / 1 / many objects:** all valid for optional channels; for required
  channels, 0 → cell excluded.
- **Re-segmenting BF** renumbers cells → FL assignments/readouts/groups are
  invalidated and must be recomputed (warn, like the exclusion warning).
- **Channel count mismatch** (FL tiff channels ≠ configured): surface clearly.
- **Multiple intensity channels:** each has its own gate and group label; targeting
  selection can reference any one channel's groups (combinations: Open Decisions).

## 10. Decisions (resolved in review)

1. **Objects table:** ship `objects.csv` + `orphans.csv` in v1. ✓
2. **Cross-channel group logic:** per-channel groups for v1; combining groups across
   channels ("alive AND p16+") is a likely later addition. The data model keeps one
   group label per channel, so it won't need rework to add combinations. ✓
3. **Per-group WITec output:** the user picks which group(s) to export and whether to
   write **separate files per group, one combined list, or both**. ✓
4. **Readout statistic:** per-cell **mean** intensity (others can be added later). ✓
5. **FL/BF dimensions must match** (else reject the FL); a **90° rotate** control
   corrects orientation. ✓ *(from review)*
6. **Exclusion is per-channel configurable** (object `exclude_unmatched`; intensity
   `excluded_groups`) rather than tied to channel mode, so any channel can drop
   cells or just label them. ✓ *(refined from review)*

## 11. Phased implementation (build order, from this spec)

- **Phase 0 — Foundation:** load multichannel FL tiff (same FOV), the channel-config
  panel + data model, per-cell intensity readout (mean within outline). No gating
  yet — just compute + display a readout per channel.
- **Phase 1 — Intensity gating:** interactive histogram gate → named groups;
  per-group selection → WITec point list(s). (Delivers the live/dead example.)
- **Phase 2 — Object channels:** per-channel Cellpose segmentation, centroid-in-
  outline assignment, orphan handling, required/optional validity gate.
- **Phase 3 — Dataset export:** unified `dataset.csv` (+ `channels.json`, optional
  `objects.csv`/`orphans.csv`), reflecting validity + groups.

Each phase is its own implement → test → review → confirm cycle, like the
segmentation-review work.
