# Design: per-color fluorescence channels (Blue / Green / Red), each loaded from its own tiff

**Status:** Approved by Herb 2026-09-14 (panel + four decisions below, chosen in session) · **Date:** 2026-09-14
**Branch:** `feat/multi-coverslip-slide` (build on a feature branch cut from it)
**Amends:** `2026-06-19-multichannel-fl-assignment-design.md` §2 (separate FL acquisitions were out of
scope — now in scope, per color) and `2026-07-08-fl-channel-stable-id-design.md` (identity was "plane
index of one FL stack" — now "fixed color slot").

## 1. Goal

The Targeting Setup panel **Load Fluorescence Channel Image** accepts exactly one fluorescence tiff, which
the loader collapses to one plane. Herb now acquires stains as **separate per-color files** (real example,
2026-09-14, in `Downloads`: `LaminB1_Blue.tif`, `LaminB1_Green.tif`, `LaminB1_Red.tif` with bright field
`20260914113038.tif`, all 1485×1981). The panel must offer **a separate Add Tiff File button per color**,
and every downstream step — overlay, per-cell readouts, flat-field, gating, WITec target export, session
save/open — must treat each color as its own channel without one color's actions disturbing another's.

### Measured facts about the real files (2026-09-14, tifffile)

| File | Shape / dtype | Signal |
|---|---|---|
| `20260914113038.tif` (BF) | (1485,1981,3) uint16, photometric RGB | bright field |
| `LaminB1_Blue.tif` | (1485,1981,3) uint16, RGB | B plane only (R, G all zero) |
| `LaminB1_Green.tif` | (1485,1981,3) uint16, RGB | G plane only |
| `LaminB1_Red.tif` | (1485,1981,3) **uint8**, RGB, tiled | R (max 131, sum 5.4e7); **G max 8 (sum 4.97e4), B max 9 (sum 2.29e4)** |

Consequences: channels can have **different dtypes**; a per-color RGB export carries its stain in **its own
color plane**; the other planes can be **non-zero** (Red: 0.09% of R's summed signal), so the current
per-pixel max-merge would add those counts into Red's background.

## 2. Decisions (Herb, 2026-09-14)

1. **Three fixed color rows — Blue, Green, Red.** Each row has its own Add Tiff File and Remove. Any row may
   stay empty.
2. **Rotation and horizontal/vertical alignment offset are per color.** An "Aligning channel" dropdown
   selects which color the rotate/offset/reset controls act on.
3. **WITec target export uses ONE chosen color's gate at a time** ("Gate used for targeting" dropdown in the
   Export WITec Coordinates group). Other colors' gates are remembered but do not select or exclude cells.
   This preserves today's single-gate export semantics and avoids cross-channel duplicates/overwrites
   (a probe of `plan_gated_targets` with two gated same-named channels produced colliding file suffixes and
   a doubly-targeted cell).
4. **An RGB file loaded into a color row uses that row's color plane** (Blue→B, Green→G, Red→R) instead of
   the per-pixel max over planes. Grayscale files are used as-is. Old sessions keep the max-merge so their
   stored numbers reproduce. (Method change → research-notebook entry.)
5. **Scope: Targeting Setup first.** This build covers the single-well/session path plus whatever
   downstream code would otherwise drop or mix colors. Experiment-level per-color files (well setup
   picker, shared-capture records keyed per color, Compare Wells / plate-gate channel picker) are a
   follow-up build (§12).

## 3. Operator-visible design

### 3.1 Load Fluorescence Channel Images panel (left column, directly under the bright field group)

```
Load Fluorescence Channel Images
 Blue    [ Add Tiff File ]
         LaminB1_Blue.tif                       [ Remove ]
         Stain name [ EdU        ]  [ Intensity ▼ ]  [ Gate ]
 Green   [ Replace Tiff File ]
         LaminB1_Green.tif                      [ Remove ]
         Stain name [ LaminB1    ]  [ Intensity ▼ ]  [ Gate ]
 Red     [ Add Tiff File ]
         (no file loaded)
 ───────────────────────────────────────────────────────
 Aligning channel                         [ Green ▼ ]
 [ Rotate Fluorescence Image 90° ]
 Horizontal alignment offset (pixels)     [ 3 ]
 Vertical alignment offset (pixels)       [ -2 ]
 [ Reset Fluorescence Alignment ]
 [ ] Apply Flatfield Correction
     Method: [ Smooth Polynomial ▼ ]
 [ Compute Per-Cell Readouts ]
 Readouts: Blue ✓ · Green out of date · Red not loaded
```

- Group title becomes **"Load Fluorescence Channel Images"**.
- Per row: a color label, the load button (**"Add Tiff File"**; **"Replace Tiff File"** once loaded), the
  filename (gray "(no file loaded)" when empty) with **Remove** (hidden when empty), and — only when loaded —
  the stain-name field, mode combo and Gate button. Buttons get stable `objectName`s
  (`btn_fl_add_blue`, `btn_fl_remove_green`, …) so harnesses never click by ambiguous label (the bright
  field group also has "Add Tiff File" and "Remove").
- A color restored from a session whose file could not be read (a **metadata-only** channel, §6.2) shows
  its stain name and, in orange, "File not found — add it again"; its readouts and gate are kept until the
  operator re-adds or removes it.
- **Replace on a row that has readouts or a gate** asks for confirmation ("Replacing Green discards its
  per-cell readouts and gate"). Remove asks the same when there is something to discard.
- **While any file is loading, every Add/Replace button is disabled** (single-flight for memory) — no
  silently refused click.
- The alignment block acts on the **Aligning channel** (loaded colors only; disabled when none loaded).
  Selecting a color shows its stored rotation/offset in the spinboxes without firing a nudge.
- The readout status line reports **per color**: ✓ computed · "out of date" (the color's rotation or offset
  changed since its readouts were computed) · "not computed" · "not loaded".
- Label style per Herb's rules: spelled out, first letter capitalized, labeled inputs in a form layout.

### 3.2 Display group

- The single **"Fluorescence 1"** toggle becomes one checkable toggle per color — **"Blue Fluorescence"**,
  **"Green Fluorescence"**, **"Red Fluorescence"** — disabled until that color is loaded.
- The **"Fluorescence Color"** dropdown is removed: a row's color is its display color
  (`_FL_COLORS["blue"|"green"|"red"]`, the existing LUTs).
- **"Fluorescence Opacity"** stays as one slider for all colors.
- The Brightness/Contrast **"Adjusting"** dropdown lists Bright Field plus each color; each keeps its own
  brightness/contrast (the 2026-06-23 "never cross-applied" rule, extended per color).
- Each color is its own overview + zoom-detail pyqtgraph `ImageItem` pair, default SourceOver compositing
  with the existing intensity-alpha LUT, stacked Blue (bottom) → Green → Red (top) at fractional Z inside
  the FL band (overview 2.0/2.1/2.2, detail 3.0/3.1/3.2; band overlay stays 4, outlines 5). Additive modes
  are rejected: they wash out on the white plot background and bright BF. Overlap occlusion is mitigated
  by the per-color toggles (documented, not solved).

### 3.3 Export WITec Coordinates group

- New **"Gate used for targeting"** dropdown above the preview: "No Fluorescence Gate" plus each color that
  has a gate (e.g. "Green (LaminB1)"). The preview states which gate is used, and says in orange
  "No fluorescence gate — all eligible cells will be targeted" when none is selected.
- If the selected color's gate is removed (Remove/Replace of that color), the selection falls back to
  "No Fluorescence Gate" **and** the log + preview say so in orange — never a silent switch to another
  color's gate.
- If the selected color's readouts are out of date, the preview warns in orange.

## 4. Data model

### 4.1 Channel identity = fixed slot

```
SLOTS = (("0", "blue", "Blue"), ("1", "green", "Green"), ("2", "red", "Red"))   # cid, key, label
```

- The **cid is fixed per color in every well and session**: Blue `"0"`, Green `"1"`, Red `"2"` — decimal
  strings, preserving stable-id correction #1 (JSON round-trip, `partition(":")` label parsing, `int(cid)`
  consumers). Removing a color never renumbers the others.
- A color's cid is reused when a new file is loaded into the same row, so **Replace/Remove must clear that
  cid's derived data exactly and completely** (§5.3). Tests use distinct per-color sentinel values so a
  wrong or incomplete clear is visible.
- Slot key/label are metadata; code never branches on stain identity (2026-06-19 §7).

### 4.2 Runtime state `_state["fl"]`

```python
_state["fl"] = {
    "channels": {                     # persisted-shape records, one per LOADED OR METADATA-ONLY color
        "1": {"cid": "1", "slot": "green",
              "plane": ndarray(H, W) | None,     # runtime only; None = file missing (metadata-only)
              "path": str | None, "orig_name": str | None,
              "name": str, "mode": "intensity" | "object",
              "rot": int, "offset": [dx, dy],
              "collapse": "plane" | "max",       # how the file became one plane (§5.1)
              "base_levels": (lo, hi) | None,    # runtime only (was the routed fl_base_levels)
              "capture_field": dict | None},     # runtime only (was state["fl_capture_field"])
    },
    "gates": {cid: gate},             # unchanged shape, cid-keyed
    "gate_channel": cid | None,       # decision 3
    "readout_flatfield": {cid: prov}, # prov gains "rot" and "offset" used at compute time
}
```

Qt widget references no longer live in state (today `_state["fl"]["channels"]` is a list of row widgets
that Explore reads names from); they move to `self._fl_row_widgets`, and names are read from the channel
records.

- **No `(N,H,W)` stack.** Planes stay separate 2-D arrays (dtypes may differ; stacking would double peak
  memory). A small pure accessor module (`raman.imaging.fl_slots`) owns `SLOTS`, `loaded_cids(fl)`,
  `plane(fl, cid)`, `channel(fl, cid)`, `clear_channel(fl, cells, cid)`, `select_slot_plane(...)` and the
  v3 migration, so call sites use accessors instead of new `_state[...]` subscripts
  (`MAX_SUBSCRIPTS` is at its 438 ceiling).
- **Names and mode live in state**, written on `textEdited`/`currentIndexChanged` (fixes stable-id
  correction #3, which was never implemented: nothing wrote `_state["fl"]["channel_names"]`).
- `capture_field` moving into the channel record fixes a verified leak: `state["fl_capture_field"]` is an
  un-routed `_extra` key that `reset_well_state` never clears, so the previous crop well's illumination
  model was applied to the next well's readouts while provenance said `scope='capture'`.
- `FLState` (app_state.py) becomes the persisted per-channel model: `channels: dict[cid, FLChannelState]`
  (`name, mode, rot, offset, orig_name, collapse, slot`), `gates`, `gate_channel`. The removed top-level
  `rot`/`offset`/`orig_name`/`channel_names`/`fl_base_levels` fields and their routing/tests are updated
  deliberately.

## 5. Behavior

### 5.1 Loading one color (Qt-free reader, worker thread)

`_read_fl_channel(path, bf_hw, rot, slot, roi=None, parent_hw=None) -> dict`:

1. Read the tiff and whether its photometric interpretation is RGB.
2. **Select one plane FIRST** (before any resample, so a ⅓-res RGB file never allocates three BF-size
   planes):
   - 2-D → use it.
   - 3/4-sample **RGB** → the slot's plane (R=0, G=1, B=2; alpha ignored). **Refuse** if the slot plane's
     summed signal is < 1 % of the strongest plane's ("The signal in this file is in the green plane, but
     this is the Red row — load it into the Green row"). If another plane carries ≥ 1 % of the slot plane's
     signal, load but warn in orange that it may be a multi-stain composite and only the slot's plane is
     used. Per-plane sums are logged.
     *Threshold rationale:* the largest cross-plane leakage measured in real per-color exports is 0.09 %
     (LaminB1_Red), and the Keyence G scan-line is ~5 orders of magnitude below the stain plane; 1 % sits
     >10× above measured leakage and far below any real stain. It only gates acceptance and warnings — it
     never changes a value.
   - Any other multi-plane layout (non-RGB 3-sample, 2 or ≥5 planes) → refuse: "load one channel per row".
3. Same-field resample (`resample_fl_to_bf`) on the single plane (bit-identical to today's per-plane cubic
   resize of that plane), with the existing orange "verify the pair" warning, per color.
4. Multi-well crop (`roi`): fit the capture-scoped model on **this color's** parent plane, crop; rotation
   with a roi stays refused.
5. Rotate by the color's `rot`, validate against the BF size.

Legacy max-merge (`collapse="max"`, via the existing `_read_fl_arrays`) is kept for legacy inputs only:
(a) re-deriving a channel migrated from a v3 session, so its stored readouts reproduce exactly, and (b) a
never-saved experiment well whose source/capture has only the legacy single `fl` file, which loads into
the Blue row (lead's decision 2026-09-14: the plane rule would refuse such a file when its signal is not in
B and block opening existing wells). Only per-color files use the plane rule. `view_repair` mirrors the
per-channel rule it finds in the manifest.

### 5.2 Applying a load (GUI thread)

`_apply_fl_channel_loaded(res, cid, *, restoring=False)`:

- Guard: apply only if the bright field and the row's load generation are the ones the load started from
  (a late result after a BF swap, well swap or Remove is dropped with a log line).
- New interactive load/replace of `cid`: `clear_channel(cid)` (§5.3), then store the plane/path/orig_name/
  collapse/capture_field. **Other colors are untouched** (readouts, gates, names, B/C, alignment).
- Initial rotation of a newly added color = the rotation shared by the already-loaded colors if they agree,
  else 0 (logged). It is decided when the load **starts** (the reader rotates on the worker thread). A
  replaced color keeps its own previous rotation. Initial offset = [0, 0].
- Render that color, enable its toggle (checked), rebuild only that row, refresh status/indicator.

### 5.3 Exact per-color clearing (Replace, Remove, restore reset)

`clear_channel(fl, cells, cid)` drops, together: every cell's `c["fl"][cid]` and `c["fl_raw"][cid]`,
`readout_flatfield[cid]`, `gates[cid]`, the channel record (plane, capture_field, levels), and resets
`gate_channel` to None if it was `cid`. It clears the color's two ImageItems (asserting the rendered
`.image` is None afterwards, not just the store) and its B/C values.

This also fixes a verified existing defect: today's Remove drops only `readout_flatfield`, leaving per-cell
readouts and the gate in place (contradicting its tooltip and the 2026-08-05 notebook entry), so a later
save persisted corrected values with no provenance.

### 5.4 Rotate / align

- Rotate acts on the Aligning channel's plane only (worker thread), increments that color's `rot`, marks
  the session dirty, and marks that color's readouts **out of date** (they are not deleted, consistent
  with the nudge rule).
- A nudge updates that color's `offset` and **only moves its two ImageItems (`setRect`)** — it no longer
  rebuilds the overview and percentiles (measured ~0.27–0.75 s per 120 Mpx per click on the GUI thread,
  extrapolating to seconds on a whole slide). Readouts are not recomputed (2026-08-06 rule), and the color
  is marked out of date.
- The 2026-08-06 sign convention is unchanged per color: displayed shift (dx, dy); readouts sample at
  (x−dx, y−dy); the flat-field lookup stays at the **unshifted** centroid.

### 5.5 Per-cell readouts

`_on_compute_readouts` loops the loaded colors whose mode is Intensity, calling
`compute_readouts_dual(cells, plane, flatfield_on, cell_mask, method, field=channel.capture_field,
offset=channel.offset)`. The flat-field checkbox and method stay global; each color's model is fitted on its
own plane (already true for image scope; now also for capture scope). Provenance per cid gains the `rot`
and `offset` used, which drives "out of date". It stays on the main thread (a worker version segfaulted)
and keeps calling `_ensure_blank_labels()` itself (static guard). A failure on one color is reported per
color; the indicator never shows ✓ for a color that failed.

### 5.6 Gating

- The Targeting **Gate** dialog writes `gates[cid]` (other colors preserved, as today), now also preserves a
  group `limit` set in Explore, calls `_mark_dirty()` (it did not), and sets `gate_channel = cid`.
- **Explore's gate writer** writes only `gates[cid]` for the displayed color (today it replaces the whole
  dict, wiping other colors' gates). Only an **operator action** sets `gate_channel`: releasing a dragged
  threshold, OK in the Gate dialog, or the export dropdown. The automatic median line Explore places when
  no gate is saved may create `gates[cid]` but **never sets or changes `gate_channel`** — so opening
  Explore can't silently put a gate the operator never set in charge of laser targeting, or move targeting
  to another stain. *Deliberate behavior change:* today that automatic median gate was applied by the
  export; now the export preview shows "No fluorescence gate" until the operator chooses one. Legacy
  sessions with a saved gate get `gate_channel` from migration (§6.2), so their export is unchanged.
- Explore's channel combo keeps its selected cid across rebuilds (today it resets to the first channel).
- Export (`_plan_targets`, the band path `_gated_cells_for_banding`, the preview) passes only
  `{gate_channel: gates[gate_channel]}` to `plan_gated_targets`/`resolve_gates`.

### 5.7 Segment on fluorescence

When "Segment on:" is Fluorescence or Both, a **"Fluorescence channel"** dropdown (loaded colors) picks the
plane (today: `stack[0]`). That color's offset is applied (the plane is shifted into the bright-field
frame) — today's code ignores the offset, so a nudged FL was segmented in the wrong frame.

## 6. Sessions (schema v4)

### 6.1 Save

Manifest `"fluorescence_channels"`: one entry per channel record (including metadata-only ones):
`{cid, slot, filename (orig_name), stored_as: "fluorescence_<slot><ext>" | null, sha256, rot, offset,
name, mode, collapse, shape: [H, W], readout_flatfield}`; plus `"fl_gate_channel"`. `fl_gates.json` and the
cid-keyed `mosaic_cells.csv` `fl`/`fl_raw` columns are unchanged. Display: `display.fl_channels:
{cid: {"visible", "bc"}}`, `display.fl_opacity`. The three schema constants
(`targeting_common._SESSION_SCHEMA_VERSION`, `session_io._KNOWN_SCHEMA_VERSION`,
`slide_bundle._SCHEMA_VERSION`) move to 4 together. No legacy `"fluorescence"` block is written.

- The manifest filename is the **original** name (today a reopened-then-saved session recorded the scratch
  temp name).
- FL (and BF) members are **hashed and copied in chunks** instead of read whole into RAM
  (`write_session_zip` holds every embedded file's bytes today; three FL files multiply that).

### 6.2 Open

- v4: each channel entry is decoded **sequentially** (bounded memory) with its own rot/collapse/slot. Names,
  mode, offset, readouts, gates and provenance are restored **whether or not the file decodes**; a file
  that fails leaves a metadata-only channel and a loud orange message naming the color and telling the
  operator to re-add the file. Readouts and gates are never dropped. `migrate_fl_identity` is **not** run
  on v4 (it drops/merges non-contiguous cids).
- v3 and older (`migrate_v3_fluorescence`, pure + unit-tested):
  1. Run today's `migrate_fl_identity` with the v3 names (name-keyed pre-2026-07-08 sessions), treating an
     empty `channel_names` with a present fluorescence block as one unnamed channel (fixes slide-cut
     bundles, which write `channel_names: []`, dropping their readouts on reopen).
  2. Place the single channel in the row matching the saved `display.fl_color` if it is blue/green/red,
     else Blue (logged).
  3. Re-key `"0"` → that slot's cid in readouts, raw readouts, gates and provenance; carry `rot`, `offset`,
     `orig_name`, name, `bc.fl`, `fl_visible`; `collapse="max"`; `gate_channel` = that cid if a gate exists.
- Restore stays clear-then-restore and in the pinned order; every per-channel restore write is
  unconditional (the carry-over guard), with behavioral carry-over tests because alias writes evade the
  AST guard.

## 7. Downstream code that must not drop or mix colors (this build)

| Area | Change |
|---|---|
| `well_swap._build_fresh` | Load a never-saved well's FL per color: a capture/source `fl_channels: {cid: path}` if present (plane rule), else the legacy single `fl` path → Blue row by the legacy max-merge (logged). Read every color before applying any (atomic). `fl-load` worker naming/classification kept. |
| `napari_explorer.save_slide_wells` + `slide_bundle` | Crop **each** loaded color's plane per coverslip; well bundles embed one member per color with names (v4 manifest); per-cid provenance. The capture record keeps legacy `fl` and gains optional `fl_channels` (forward-compatible; consumed by the follow-up build). |
| `well_view.write_view_record` | `fl_image` (C,h,w) built from the loaded colors in cid order (per-plane decimation, never an N×H×W full-res stack); records `fl_channels` cids **and names**; records which cid the flat `fl`/`fl_raw` column is. |
| `well_compare` / Compare Wells | Comparability warns when compared wells' flat column is a different color (channel picker is the follow-up build). |
| `view_repair._bundle_fl_stack`, `figure_board.load_full_panel` | Read v4 per-color members with their own collapse rule; keep reading v3 `fluorescence.tif`. |
| Explore / Results | §5.6 gate writer + combo; art path already cid→name and channel-count-agnostic. |
| `gui_capture` volatile paths | Mask per-channel scratch names so fingerprints stay deterministic. |

## 8. Existing defects fixed because this change touches them

1. `fl_capture_field` leaks across wells (§4.2).
2. Remove keeps per-cell readouts and gates (§5.3).
3. Zoomed-in blank FL: after a load/nudge/rotate while zoomed in on a downsampled BF, `_show_fl_image`
   clears the detail and `_lod_update_single` returns early (box still covers the view), so no FL is drawn
   until the view leaves the box (verified headlessly). Per-color add/remove/nudge would hit it constantly.
4. Nudge rebuilds the whole overview on every spinbox click (§5.4).
5. Explore's writer wipes other channels' gates; Explore combo resets to the first channel (§5.6).
6. Gate dialog doesn't mark dirty and drops `limit` (§5.6).
7. Channel names exist only in widgets; mode never persisted (§4.2, §6).
8. Readouts/gates dropped on reopen when `channel_names` is empty or the FL fails to decode (§6.2).
9. Reopened-then-saved sessions record the scratch temp filename (§6.1).
10. Segment-on-FL ignores the alignment offset (§5.7).

Not fixed here (recorded): `test_no_conditional_state_restore` is already red at HEAD on `um_per_px`
(`_apply_bf_loaded`, unrelated); the capture-scoped flat-field fit uses method `local` with no cell mask
regardless of the UI setting (a quantitative question for its own entry); `perplexity_animation_panel` and
`calibration/session_probe` default to the first channel without naming it.

## 9. Memory

Per resident color: one BF-size 2-D plane in its native dtype (Keyence whole slide ~1.5 GB uint16; the
LaminB1 files ~3–6 MB). Plane selection before resampling cuts each ⅓-res RGB load transient ~3×. Loads are
single-flight; session open decodes colors sequentially; save streams members. A real-size flow run
measures RSS (per the "test on the real file" rule) with three synthetic distinct-content colors at the
Antimycin slide size (9569×27100).

## 10. Verification

- **Pure unit tests** (TDD): `select_slot_plane` (each slot, grayscale, RGBA, refusal, composite warning,
  non-RGB refusal, bit-identity of plane-then-resample vs resample-then-plane), `clear_channel` (distinct
  sentinel values per color; other colors bit-unchanged), `migrate_v3_fluorescence` (each legacy color,
  magenta→Blue, name-keyed v3, empty `channel_names`, gates → `gate_channel`), gate-channel export
  filtering, v4 manifest round-trip incl. metadata-only channel.
- **Headless window tests** against a **real AppState** and real per-color containers (a MagicMock `self`
  iterates nothing): load Blue→Green→Red with distinct values, remove Green, assert Blue/Red readouts,
  gates, offsets and rendered `ImageItem.image` unchanged and Green's all gone; rotate/nudge marks only that
  color out of date; late-result guard.
- **Mutation-test** each new guard (revert one statement → red).
- **Static/metric guards:** `test_codebase_metrics` (MAX_SUBSCRIPTS 438, MAX_FN_LINES 803),
  `targeting_surface.py` stubs + `test_targeting_surface`, `test_save_state` dirty handlers,
  `test_no_conditional_state_restore`, `test_well_swap` worker classification, `test_ui_titlecase`.
- **gui_flows `fl_channels` flow** (real click path, patched `QFileDialog`, objectName-scoped buttons) using
  Herb's real LaminB1 files: add each color, verify rendered items and rows, set offsets on one color,
  compute readouts (distinct per color), gate Green, pick it for targeting, preview, Remove Blue, save,
  reopen, verify everything per color. Plus a refusal case (Blue file into the Red row).
- **Real-size run** of the flow (RSS budget) and a `gui_capture` boot after the construction change.
- **Adversarial review workflow** on the implementation (dev lens + data-science lens).
- Fast file-level pytest commands only; no workflow agent runs the full suite.

## 11. Research notebook

One dated entry covering: per-color channels and fixed slot identity; RGB plane selection replacing the
max-merge for new loads (with the measured LaminB1 numbers and the 1 % threshold rationale; legacy sessions
unchanged); per-color rotation/offset (the 2026-08-06 conventions kept per color); per-color capture-scoped
flat-field and the fixed cross-well leak; one-color targeting gate; Remove now clears readouts; schema v4
and legacy migration. Then `python tools/notebook_toc.py`.

## 12. Follow-up build (not in this one)

Experiment well setup with per-color file pickers; `captures[cap]["fl_channels"]` as the authoritative
per-color capture record with per-color capture-scoped models; Compare Wells / plate gate / figure board
channel picker keyed by cid; per-color imaging round (`fl_round`) for stat-5 gate scoping; combined
multi-color targeting (AND/OR) if ever wanted.

## 13. Build order (each step leaves the fast suite green)

1. Pure foundation: `fl_slots` (SLOTS, plane selection, clear, accessors, v3 migration) + tests.
2. State model + per-color load/apply/replace/remove/rotate/nudge + readouts + gating/export (display
   wired minimally per color).
3. Panel UI + Display group + per-color rendering + zoomed-in blank fix + nudge `setRect`.
4. Sessions v4 save/open + legacy migration + streaming members.
5. Downstream: well swap, slide wells + bundles, view records, view repair, figure board, Explore,
   segment-on-FL channel.
6. Verification: gui_flows flow (real files + real size), gui_capture boot, adversarial review, notebook.
