# How Raman Explorer loads, combines, displays and saves multichannel images

Key: app_overlays. Date of reading: 2026-11-03. Repo head: `7d08626` (2026-10-27), local clone at
`C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project`. All paths below are relative to `src\raman\` unless they
start otherwise. Evidence labels: **[read]** read in code, **[measured]** run on real or synthetic files, **[inferred]** my
reasoning, not run.

Scripts and raw output, all in this folder:
`inspect_rexp.py`, `inspect_members.py` (+ `inspect_members_output.txt`: every saved experiment), `inspect_slide_legacy.py`,
`measure_entry_points.py` (+ `measure_small_output.txt`, `measure_big_output.txt`), `prototype_well_planes.py`
(+ `prototype_real_output.txt`, `prototype_part2_output.txt`, `prototype_synthetic_output.txt`), `check_edge_cases.py`
(+ `check_edge_cases_output.txt`), `preview_pHDF_A1_nooffset_vs_offset.png`.

---

## 1. Short answers

- **A well holds one bright field plus at most three fluorescence planes.** Slots are fixed: Blue `"0"`, Green `"1"`, Red `"2"`.
- **A colour is a property of the slot, never of the file.** There is no colour field in a manifest, and no user colour choice.
- **There is no numpy multichannel composite.** The Targeting canvas is Qt painting pyqtgraph items, SourceOver (alpha), stacked
  Blue under Green under Red. The only numpy composite in the app does one colour (`analysis\cell_spectra_panel.py:637`).
- **There is no gamma anywhere in the display path, and no stored min or max.** Saved: brightness, contrast and opacity per
  image. The lo/hi window is recomputed on every load.
- **Nothing the operator does changes a pixel on disk.** Originals are embedded byte for byte, or kept byte for byte in
  `captures/`. Alignment offsets are display and sampling only.
- **Full-resolution planes are in the experiment, not referenced by outside paths**, once a well is saved. They are STORED in the
  zip and uncompressed tiled TIFF inside it, so a window can be read in place in milliseconds.
- **The existing full-resolution reader is close to what the tab needs but has four gaps** (section 8): no offset, one colour per
  call, drops a confirmed canvas, and hides a missing kept colour as "no fluorescence".
- **Across every saved experiment on disk, every colour entry is Blue (42 of 42). None has Green or Red. The newest experiment,
  Lyophilized, has no fluorescence at all and no scale.**

---

## 2. How many meanings "overlay" has

At least eight in the code, plus one from outside. The word appears 276 times in 43 non-test files (grep count). "The overlay",
said alone, nearly always means number 1.

| # | Meaning | Where drawn | Items or code | z | Controls | Saved how |
|---|---|---|---|---|---|---|
| 1 | Fluorescence over bright field | Targeting Setup canvas only | `_fl_items`, `_fl_details`, `targeting\targeting_window.py:2188-2219` | 2.0/2.1/2.2 overview, 3.0/3.1/3.2 detail | Show checkbox per file, Display group (Channel, Opacity, Brightness, Contrast) `targeting_window.py:2565-2675` | `manifest.display.fl_channels` |
| 2 | Cell masks: status fills | Targeting | `_cell_fill_items` vector paths `targeting_window.py:959-969`; old raster `_coverage_item` is never shown `targeting_display.py:330` | 5 | Display Layers "Cell Area Fill", "Excluded Cells" | `layer_display.json`, geometry in `labels.npz` / `mosaic_cells.csv` |
| 3 | Cell outlines and centroids | Targeting | `_mosaic_outlines_item` etc. `targeting_window.py:2087-2144`; `_mosaic_cells_item` :2063 | 5, 6 | Display Layers | same |
| 4 | Nucleus overlay | Targeting | vector `_nucleus_outline_item` :2295, manual :2302, selection :2308; raster `_nucleus_overlay_item` hidden `targeting_display.py:373` | 7, 9, 10 | Display Layers | `nucleus_mask.npz`, `nucleus_manual_mask.npz` |
| 5 | Raman points | Targeting (and QC images) | `_nucleus_points_item` :2078, `_sample_pts_item` :2071, target dots `_cells_item` :2238; PNGs from `targeting\point_layout.py:899`, `imaging\cell_path_points.py:859` | 6-8 | Display Layers `raman_points` | manifest and `band_results.npz` |
| 6 | "Band overlay" on Targeting is a **focal Z-band** fill, not a Raman band | Targeting | `_band_overlay_item` `targeting_window.py:979`, `targeting\targeting_acquisition.py:3127` | 4 | "Show bands" tick | recomputed from `display.focal_bands_computed` |
| 7 | Raman band maps (the real chemical maps) | Explore, Results | `_ex_cov` `app\explore_window.py:3380`: `_draw_cell_heat` :1500, `_draw_point_heat` :1568 | 5 | Explore heat controls | derived from `band_results.npz` |
| 8 | Figure and legacy composites | Export or old code | Figure Board gate rings `session\figure_board.py:575`; `imaging\stitch_montage.py:509` `make_overlay` (blue = max(BF, DAPI)); `imaging\registration.py:183` `make_alpha_overlay` | n/a | n/a | n/a |
| 9 | Keyence `_Overlay.tif` | Outside the app | Instrument export: R==G bright field, stain added into B | n/a | **No code handles this layout.** grep for `B - R`, `_Overlay.tif`, `Overlay_fullres` finds nothing in `src\raman` | n/a |

Explore has **no fluorescence image item**. It draws the bright field `_ex_bf` plus `_ex_cov` (`explore_window.py:3370-3383`). It
reads a plane only for the saturation share (`explore_window.py:886-934`). [read]

The six "Display Layers" keys are `cell_fills, excluded_cells, cell_outlines, cell_centroids, nucleus_overlay, raman_points`
(`core\layer_display.py:9`). The 2026-07-06 plan describes five; `excluded_cells` was added later. Those layers are annotation
layers. Image channels are not in that panel.

---

## 3. Channels: how many, names, colour

Runtime shape is the AppState `"fl"` entry (`imaging\fl_slots.py:6-9`):
`{"channels": {cid: record}, "gates": {cid: gate}, "gate_channel": cid|None, "readout_flatfield": {cid: prov}}`.

| Slot | cid | key | Row label | RGB-file plane read | Colour from `FL_COLORS` | z overview/detail |
|---|---|---|---|---|---|---|
| Blue | `"0"` | `blue` | Blue | index 2 | (40, 90, 255) | 2.0 / 3.0 |
| Green | `"1"` | `green` | Green | index 1 | (0, 220, 0) | 2.1 / 3.1 |
| Red | `"2"` | `red` | Red | index 0 | (255, 40, 40) | 2.2 / 3.2 |

Sources: `fl_slots.py:33` (SLOTS), `core\rgba_overlay.py:34-36` (FL_COLORS; also holds magenta, cyan, gray, which no slot uses),
`targeting_window.py:2206-2219`.

**Names.** `name` is free text the operator types ("Stain name"), default `""`. Two readers:
- `fl_slots.display_name(fl, cid)` (`:110`): stripped name, else the slot label. Machine-facing.
- `fl_slots.channel_label(fl, cid)` (`:567`): `"Green (LaminB1)"`, else `"Green"`. Operator-facing. Tolerates `fl=None`.

Real wells are inconsistent: in pHDF passage 4, A1, A2, B3, C2, C3 say `"Hoechst"` and A3 says `""`; in passage 9, A2 says
`"Hoechst "` with a trailing space, and B3 and D3 say `""` (`inspect_members_output.txt:233-286`). A figure tab should offer its
own editable label. [measured]

**Colour is the LUT:** `fl_lut(color_name)` (`rgba_overlay.py:39-60`) is 256 x 4, constant hue, alpha equal to the index. Dim is
transparent. Bright is opaque.

**Hard limit:** `SLOTS` has three entries, and `select_slot_plane` refuses 2 planes, or 3-4 non-RGB planes, or 5+ planes, with
"load one channel per row" (`fl_slots.py:501-564`). An RGB file loaded into a row uses that row's plane only.

**Behaviour per file layout** [measured, `prototype_synthetic_output.txt`]:

| File layout | Into its own row | Into another row |
|---|---|---|
| Grayscale | used as is | used as is (any row, the row picks the hue) |
| RGB, one plane filled (Blue only) | used | **refused**, "load it into the Blue row" |
| RGB, merged overlay (R==G=BF, B=BF+stain) | Blue row: plane holds **BF + stain**, warning "may be a multi-stain composite" | Red/Green row: plane holds **BF only**, same warning |

So a merged overlay can enter the Blue row with its bright field baked in, and nothing separates it.

**Docs are behind the code.** `docs\superpowers\specs\2026-06-19-multichannel-fl-assignment-design.md` says one N-plane tiff, same
FOV, FL must equal BF size or be rejected, no registration. All of that is superseded by
`docs\superpowers\specs\2026-09-14-per-color-fluorescence-channels-design.md` (per-colour files, three rows, per-colour rot and
offset) and by 2026-10-01 and 2026-10-21 code (canvas and auto-align).

Mixed dtypes are real: the spec's measured `LaminB1_Red.tif` is uint8 beside uint16 Blue and Green (spec table lines 20-25). Levels
must be per plane. [read, not re-measured: those files were not looked for]

---

## 4. Levels: min, max, gamma, brightness, contrast, opacity

| Quantity | Held where | Saved? | Notes |
|---|---|---|---|
| FL base window (lo, hi) | `record["base_levels"]` | **No.** Recomputed by `_show_fl_channel` at every load `targeting_display.py:958` | `fl_display_window(overview)`: 0.35 and 99.65 percentiles of pixels that are not 0 and not dtype max `rgba_overlay.py:70-96` |
| BF base window | `state["bf_base_levels"]` | **No.** `_read_bf_arrays` `targeting_display.py:1675-1676`, `:1747` | `bf_display_window(overview)`: 2-98 width, slid so the histogram mode sits at 45% `rgba_overlay.py:101-134` |
| Brightness, contrast (-100..100) | `window._bc_vals["bf"|"fl<cid>"]` | **Yes**: `display.bc.bf`, `display.fl_channels[cid].bc` | On the window object, **not in state** `targeting_window.py:2679` |
| Opacity (0..100) | `window._opacity_vals` | **Yes**: `display.bf_opacity`, `display.fl_channels[cid].opacity`. Defaults BF 100, colour 70 `targeting\targeting_common.py:43-49` | Older saves lack per-colour opacity; `fl_opacity` is the fallback `targeting_session.py:933` |
| Visibility | toggles `_tgl_bf`, `_tgl_fl_channels` | **Yes**: `display.bf_visible`, `display.fl_channels[cid].visible` | |
| Gamma | **does not exist** | n/a | grep "gamma" in `src\raman`: only a line-filter note and a test string |
| Absolute lo/hi in counts | **never stored** | n/a | |

The window formula (`targeting_display.py:402-425`, a method, no pure twin exists):

```
mid = (lo0 + hi0)/2; width = hi0 - lo0; b = B/100; c = C/100
w = width*(1 - 0.85*c) if c >= 0 else width*(1 - 2*c)
m = mid - b*0.5*width
lo, hi = m - w/2, m + w/2
```

Measured with real saved values [`prototype_real_output.txt`]:

| Well | Image | Overview | Base window | bc | Effective window |
|---|---|---|---|---|---|
| pHDF A1 | BF | 2984x3409, ds 3 | -54.2 to 45516.8 | [-15, -9] | -737.7 to 53036.0 |
| pHDF A1 | Blue Hoechst | 2984x3409, ds 3 | 1.0 to 65497.0 | [0, 0] | same |
| Lyo A2 | BF | 3758x3858, ds 3 | 36884.2 to 66699.2 | [34, -87] | 5876.6 to 87569.7 |

**Consequence for a figure:** a saved look is not a saved number. Because the base is recomputed, a change to the percentile rule
silently restyles every saved well (it happened on 2026-10-01, 2/98 became 0.35/99.65). A figure must store absolute lo/hi.

`_make_overview` (`targeting_display.py:903-938`): if H x W is at most 24 Mpx it returns the array itself. Otherwise area-average
with `ds = ceil(max(H, W)/5000)`. It uses no `self` state.

---

## 5. Where the composite is computed, and the blend

**Canvas (Targeting).** No composite array exists. Each image is its own pyqtgraph `ImageItem`; Qt composites them at paint time.
- No `setCompositionMode` anywhere in `src\raman` (grep: no matches). So **SourceOver**.
- Docstring states the choice and why: additive modes "wash out on the white plot background and on a bright bright field"
  (`targeting_window.py:2193-2200`).
- Stack order: BF overview z0, BF detail z1, Blue, Green, Red. "Where two stains overlap, the upper color occludes the lower."
- Per-pixel alpha = (LUT alpha / 255) x item opacity. **[read]**
- Plot background is white, `plot.setBackground('w')` `targeting_window.py:268`. With BF hidden, stains sit on white. **[read]**
- Level of detail: overview, then a full-res crop when the view is at most 4000 px, prefetched up to 8192 px
  (`targeting_display.py:173-230`).

**Numpy composite that exists** (`analysis\cell_spectra_panel.py:637-655`), one colour over a grey BF:

```
idx   = clip((plane - lo)/(hi - lo), 0, 1)
taken = fl_lut(colour)[rint(idx*255)]
alpha = taken[...,3]/255 * opacity/100
out   = base*(1 - alpha) + taken[...,:3]*alpha
```

`fl_second_panel` (`:671`) applies the offset first with `shift_plane_to_bf`. Chaining this Blue, Green, Red reproduces the canvas
stack. I did that for one colour and the picture matches expectations (see section 7). I did not pixel-compare against a canvas
screenshot, because the app was not launched. **[measured for the numpy path, inferred for equality with the screen]**

**Figure Board** (`app\figure_board_panel.py:388-415`) does **not** composite: a panel is the fluorescence plane through a colormap
(default Inferno), or the bright field if no fluorescence. Its other rules are worth keeping:
- one display range pooled per colour, never across colours (`session\figure_board.py:439-459`),
- a panel that deviates from the shared range is labelled,
- a scale bar is refused without a measured scale (`:762-785`).

**Stain ordering is a real limit.** With SourceOver and alpha = intensity, a saturated Red fully hides Green and Blue at that pixel.
Additive or screen blending would need new code. [inferred]

---

## 6. Mismatched canvases, resolution, rotation, offset, flat-field

The real read order for one colour (`targeting_display.py:1365-1432`; mirrored for bundles at `session\view_repair.py:739-781`):
1. read file, note photometric RGB (`fl_slots.read_fl_file`),
2. pick the row's plane (`select_slot_plane`),
3. bring to BF size (`fl_channels.fl_size_fit`, `resample_fl_to_bf`),
4. if a crop well: fit illumination on the whole parent plane, then cut the ROI (copy),
5. `rotate_stack(plane, rot)`, then `validate_fl_dims`.

The offset is **not** in that chain. It is applied at display.

Size rule (`imaging\fl_channels.py:179-191`):

| Case | Test | Result | Measured example |
|---|---|---|---|
| exact | one axis removed equals BF (H, W) | as is | |
| canvas, automatic | each axis within 2% (`CANVAS_TOL` :90) | pixel-for-pixel, top-left anchored; extra rows/cols cropped, missing ones zero (`_canvas_to_bf` :221) | pHDF A1: BF 8953x10229, file 8913x10164x3. Well A1 40x: BF 11544x11490, file 11600x11535x3 |
| canvas, confirmed | up to 10% (`CONFIRMED_CANVAS_TOL` :95), raises `CanvasNeedsConfirmation`, then `canvas_confirmed` is saved | same placement | synthetic 3.3% case |
| resampled | same aspect within 0.5% and factor beyond 10% from 1 (`same_field_scale` :53, `resolution_factor` :134) | `cv2.INTER_CUBIC` to BF size, warning | Doxo capture: BF 15268x25020, FL 10180x16686x3, factor 1.4996 |
| refused | else; quarter-turned files get their own text | `SizeRefused` | |

The sibling sizes on disk (11167x11014 against 11214x11043) are `canvas` either way round [`check_edge_cases_output.txt`].

| Operation | Stored as | Applied to | Changes disk pixels? | Changes the in-memory plane? | Changes readouts? |
|---|---|---|---|---|---|
| Plane selection / max collapse | `collapse` "plane" or "max" per colour; `max` only for schema-3 legacy | read | No | Yes | Yes |
| Canvas crop/pad | re-derived from shapes; `canvas_confirmed` when beyond 2%; runtime `size_fit`, `valid_box` not saved | read | No | Yes | Readouts use `valid_box` to skip padding |
| Resample | re-derived; runtime `size_fit` | read | No | Yes (cubic) | Yes |
| Well crop (ROI) | `crop_origin` + `bright_field.shape` in manifest; `source.roi` in index; `origin` in view record | read | No | Yes | Yes |
| Rotation `rot` (0-3, CCW quarter turns; refused for a crop) | `fluorescence_channels[i].rot` | read, `np.rot90` `fl_channels.py:352` | No | Yes | Yes |
| Alignment offset `[dx, dy]` (int px, per colour) | `fluorescence_channels[i].offset` | **display**: `setRect` translate `targeting_display.py:964, 149, 994`. Readouts sample at (x-dx, y-dy) `fl_channels.py:380` | No | **No** | Yes, by sampling |
| Auto-align on load | writes `offset` (`fl_autoalign.estimate_fl_offset`, translation only, search max 256 px) | display | No | No | marks out of date |
| Flat-field | `display.flatfield`, `display.flatfield_method`; provenance `readout_flatfield`; runtime `capture_field` | **readouts only** `fl_channels.py:847-904` | No | No | Yes, raw kept in `fl_raw` |
| Brightness, contrast, opacity, LUT | section 4 | display | No | No | No |
| View mirror and rotate | `display.view_flip_h`, `view_flip_v`, `view_rot` | viewport only `targeting_display.py:558-573` | No | No | No |
| BF to grey | none | read: `_bf_gray_f32` channel mean | No | Yes (float32) | used for segmentation |

One legacy exception: the stitched-tile path applies a flat-field to the displayed tile crop (`targeting_display.py:263-280`). It
runs only when `state["stitch"]` has a plan. The single-TIFF path has none. [read]

**Offset sign** (`fl_slots.py:584-605`): fluorescence pixel (x, y) lands on bright-field pixel (x+dx, y+dy), so
`out[y, x] == plane[y-dy, x-dx]`, and uncovered pixels are 0. Confirmed on a real plane [measured].

**Offsets are large and essential on real wells.** Saved values: pHDF P4 [68,31], [67,37], [58,38], [31,4], [13,14], [-11,-1];
P9 [41,48], [36,5], [35,25], [3,8]; Well A1 40x [-41,-40] (`inspect_members_output.txt`). Re-measured with
`estimate_fl_offset` on the unshifted plane [measured]:

| Well | Saved | Re-measured | After applying the saved offset |
|---|---|---|---|
| pHDF A1 | [68, 31] | [68, 31], 17 of 21 tiles, 3.9 s | [0, 1] |
| Well A1 40x | [-41, -40] | [-41, -40], 28 of 36 tiles, 4.0 s | [-1, 0] |

`preview_pHDF_A1_nooffset_vs_offset.png`: left panel, no offset, the nucleus sits beside its cell. Right panel, with offset, it sits
inside. This is the exact error a tab makes if it composites `read_full_panel`'s output directly.

**A small loss at the far edge** [inferred from the code and measured shapes]: `_canvas_to_bf` crops a larger file *before* the
offset. In Well A1 40x the file has 45 more columns than the BF, and offset dx=-41 would have brought them into view, but they were
already discarded, so the last 41 columns read 0 although the file holds data. Same on the canvas today. A window reader taking pixels
from the file could fill that band.

**View orientation in real wells.** Most fitted pHDF wells use `view_flip_h=True, view_rot=270`. P9 B3 uses flip_v + rot 90. Doxo A5
uses flip_h + rot 90. Lyophilized wells use identity. Comment at `targeting_window.py:2595-2602`: the Keyence images from below, the
Raman from above, so the mirror matches the Raman stage. To reproduce in numpy: flips, then `np.rot90(k=-view_rot/90)`, because
`QGraphicsView.rotate` turns clockwise and `_on_rotate` adds +90 (`targeting_display.py:2444`). **[inferred, rotation direction not
checked on screen]**

---

## 7. What is really saved

### Folder layout (`session\experiment_store.py:3-9`, plus what is on disk)

```
<name>.rexp/
  experiment.json        index, schema 1. experiment_id, name, plate_meta, timeline, captures, wells, slides?, plate?, gate?
  image_layout.json      {"answer": "one_well", "recorded": ...}
  wells/<id>.zip         one session bundle per well
  wells/<id>_point_list_band_*   WITec exports: .csv, .cells.csv, .points.csv, .manifest.json, .qc/*.png
  wells/_originals_2026-10-21/   backups left by a repair; not referenced by the index
  views/<id>.npz         comparison record: thumbnails (long edge at most 768) + per-cell table
  captures/<cap id>/     bright_field-<sha16>.tif, fluorescence_<slot>-<sha16>.tif (only slide-derived experiments)
  slides/<cap id>.zip    whole-slide session, referencing captures/
```

Index well entry: `{bundle, view, has_spectra, stamp{mtime,size}, well_area?, source?, metadata?}`. A well may be `{}`
(`D3` in pHDF passage 4, three in `Doxo 40x Well B5`): the slot exists, no bundle. Capture-cut wells carry
`source = {"kind": "crop", "capture": id, "roi": [x,y,w,h], "shape": circle}`, and a capture record carries both original absolute
paths and a `copy` block of kept relative paths. [measured]

### Bundle members, real examples

`Lyophilized .../wells/A2.zip`, 277 MB [measured]:
```
manifest.json 2408 (DEFLATED)   bright_field.tif 277357207 (STORED)   layer_display.json 709   scale_bar.json 177
```
Nothing else: no labels, no cells, **no fluorescence member**.

`pHDF passage 4 .../wells/A1.zip`, 756 MB [measured]:
```
manifest.json 58476 D        bright_field.tif 188749831 S     fluorescence_blue.tif 566237191 S
labels.npz 541423 S          nucleus_mask.npz 103977 S        point_list.csv, mosaic_cells.csv 491446 D
blank_*.json, layer_display.json, nucleus_cell_status.json, scale_bar.json, cell_spectra_figure.json
results_embeddings.npz, results.npz, results.csv, band_results.npz 654199 S
```
`Doxo .../wells/A5.zip`, 5.6 MB, schema 5: no image members. Images are references into `captures/`.

### Schema by version

| Schema | Layout | Where images are | Count on disk |
|---|---|---|---|
| 3 | `fluorescence` block, one image, `channel_names`, `display.fl_color` | embedded `bright_field.tif`, `fluorescence.tif` | 15 |
| 4 | `fluorescence_channels` list | embedded `bright_field.tif`, `fluorescence_<slot>.tif` | 15 |
| 5 | same, plus `shared` reference and `stored_as: None` | `captures/<id>/...` | 31 |

Colour entries across all of them: **42 in `wells/` and 3 in `slides/`, all cid 0, slot blue**. All 11 schema-3 `fluorescence` blocks
were displayed `blue` too (`verify_claims_output.txt`). There are 22 embedded image members named `fluorescence*`.

### Manifest fields a figure tab would read

```
schema_version
bright_field: {filename, stored_as, sha256, shape, shared?}      # shape is the WELL's, possibly smaller than the file
crop_origin: [x, y] | null                                       # where that window sits in the file
fluorescence_channels[i]: {cid, slot, filename, stored_as, sha256, rot, offset, name, mode, collapse, shape,
                           readout_flatfield, shared?, canvas_confirmed?}
display: {bf_visible, bf_opacity, bc:{bf:[b,c]}, fl_channels:{cid:{visible, bc, opacity}}, view_flip_h, view_flip_v, view_rot,
          imaging_objective, imaging_binning, imaging_zoom, flatfield, flatfield_method, ...}
fit_um_per_px, image_um_per_px, image_um_per_px_source
pixel_size_um          # NOT a scale. The hidden widget's value: 0.363 placeholder in 35 of 66 bundles and slides, None in 28,
                       # 0.755 twice, 0.189 once (verify_claims_output.txt)
landmarks, slide_regions, slide_region_wells, well_diameter_mm
```
Also `layer_display.json`, `scale_bar.json` (`{visible, length_um, pos, angle, font_size, thickness}`), `mosaic_cells.csv`,
`labels.npz`, `nucleus_mask.npz`.

Two traps: colour `shape` in schema 5 sometimes records the capture's shape ([15268, 25020]) on a well whose BF shape is
[3132, 3132], and a re-saved one records [3132, 3132]. Use `bright_field.shape` for the well, not the colour's `shape`.

### Are planes in the bundle? Compressed?

- **Yes, full resolution, unmodified bytes.** Every image member in every bundle on disk is STORED: `bright_field` 30, `fluorescence`
  11, `fluorescence_blue` 11, all zip compress type 0 (`inspect_slide_legacy_output.txt`). Written so at `session\session_io.py:888-892`.
- **Inside the zip**, Keyence exports from schema 4 and 5 are uncompressed BigTIFF, tiled 512 x 512, little-endian, `KEYENCE Microscope`,
  resolution tags 72 dpi (no scale). BF `MINISBLACK` uint16 YX. FL `RGB` uint16 YXS with stain in one plane. Older exports (Plate A,
  `48bit_BF`) are LZW, 1 row per strip. `imagecodecs 2026.6.26` is installed. [measured]
- Because the member is STORED and the TIFF uncompressed, a window can be read in place with no extraction and no zip decode.

Measured on `pHDF A1` (warm cache, this machine, 63 GB RAM):

| Read | Time | Peak |
|---|---|---|
| 512 px box, BF, in place from zip | 8 ms (4 tiles) | small |
| 512 px box, RGB FL, in place | 5 ms (4 tiles) | small |
| 4000 px box, BF, in place | 33 ms (81 tiles) | small |
| 4000 px box, RGB FL, in place | 107 ms (81 tiles) | small |
| 512 px box, kept capture FL file | 8 ms | small |
| `zf.read` whole BF member | 0.15 s | 189 MB |
| `read_full_panel` or prototype, BF + 1 colour, embedded | 1.6 s | 2.1 GB peak, 1.17 GB after |
| Prototype, Doxo crop, schema 5, whole capture decoded, FL cubic-resampled | 2.5-3.0 s | 4.4 GB peak |
| `bf_display_window(full plane)` | 1.11 s | |
| `fl_display_window(full plane)` | 0.12 s | |
| `shift_plane_to_bf` 92 Mpx | 0.06 s | |

`app\capture_split_dialog.py:102-126` `_read_strided` is an existing precedent: zarr view through `tf.aszarr`, 1.0 s and 66 MB on a
1.58 GB slide by its own docstring. zarr is available.

### Scale: what is in the bundle

| Experiment | Well | `fit_um_per_px` | `image_um_per_px` | Result of `manifest_measurement_scale` |
|---|---|---|---|---|
| Lyophilized | A2, B2, C2 | None | None | **(None, None)** |
| Well A1 40x | A1 | None | None | (None, None) |
| pHDF passage 4 | A1 A2 A3 B3 C2 C3 | 0.58739 to 0.58852 | None | that, `landmark_fit` |
| pHDF passage 9 | A2 B3 C3 | 0.58772 to 0.58791 | None | that, `landmark_fit` |
| Doxo Attempt 2 | A5 | 1.51819 | 0.754884 objective | 1.51819, `landmark_fit` |
| Doxo Attempt 2 | A1 (sibling) | None | 0.754884 objective | 1.51819, `capture_landmark_fit` |

Lyophilized A2 and C2 hold `scale_bar.json` with `length_um: 50`, so the operator used the app's bar there. In Targeting, the bar's
fallback for a well with no scale is the placeholder: `measurement_scale(state)[0] or pxsz_spin.value()`
(`targeting\targeting_registration.py:629-630`). That is 137.7 px for 50 um. The Figure Board refuses the same case. **Two policies in
one app.** The open question in this project's memory (0.59 measured, 0.346 implied by the A2 figure bar) stays open. This reading does
not settle it, and the keyence note says to ask the user before stating a value.

### What happens when the original TIFF has moved

| Case | Source of pixels | Original moved or deleted | Tested? |
|---|---|---|---|
| Saved well, schema 3 or 4 | embedded in the zip | **No effect.** `filename` is provenance only | read, and all reads above used no originals |
| Saved well, schema 5 | `captures/` inside the experiment, relative path | **No effect.** Original not read. Doxo's original BF path does not exist here and it still loads [measured]. Size + SHA-256 checked each read (`shared_capture.py:215-254`) | measured |
| Kept file deleted or altered | | BF: `SharedCaptureError`, nothing opens [measured]. Colour: live open refuses whole (`session_io.py:320-342`); **but `read_full_panel` silently reports no fluorescence** [measured, section 8] | measured |
| Whole experiment folder moved or renamed | | Fine, relative paths (`experiment_store.py:25-29`) | read |
| One well zip copied out of its experiment, schema 5 | | Refused with a clear message | read |
| Never-saved well (index `source`, no bundle) | absolute paths | `MissingInputError`, after trying the kept copy by size (`app\well_swap.py:763-808`) | read |
| Open session, added colour, file then deleted before save | plane in memory only | Save warns, writes metadata only. On reopen `file_missing` true, plane None, readouts kept (`session_io.py:799-807`) | read |

`stored_as: None` with no `shared` therefore happens legally: the reader must show "file missing", not crash.

---

## 8. Python entry points for a new tab

### For the well that is open now (live, no I/O)

```python
from raman.imaging import fl_slots as fls, image_scale
from raman.core.rgba_overlay import FL_COLORS, fl_lut

state = targeting_bridge.state                       # app\bridges.py:105, the same live AppState object
bf    = state["bf_img"]                              # (H, W) float32, full res
fl    = state.get("fl") or {}
for cid in fls.loaded_cids(fl):                      # slot order, Blue, Green, Red
    rec    = fls.channel(fl, cid)
    plane  = fls.plane(fl, cid)                      # (H, W), native dtype, in BF frame, NOT offset
    label  = fls.channel_label(fl, cid)
    colour = FL_COLORS[fls.SLOT_BY_CID[cid].key]
    offset = rec.get("offset")                       # [dx, dy]
    base   = rec.get("base_levels")                  # (lo, hi), runtime
    box    = rec.get("valid_box")                    # file's own pixels or None
aligned = fls.shift_plane_to_bf(plane, offset)       # a (0,0) offset returns the same array: never write into it
um, src = image_scale.measurement_scale(state)       # (None, None) is a real answer
```
Brightness, contrast, opacity are on the window (`_bc_vals`, `_opacity_vals`), not in state. A tab needs them passed in, or a helper.
Live state includes unsaved nudges. It is one well at a time: on a well swap the arrays go, so hold nothing across a swap (precedent:
the `is` identity checks at `targeting_display.py:1145`). A channel record may have `plane` None with `file_missing` true.

### For any saved well (Qt-free, read-only)

```python
from raman.session import experiment_store as es, figure_board as fb, view_repair as vr
from raman.session.capture_scale import capture_fit_for_bundle
from raman.session.manifest_scale import manifest_measurement_scale
from raman.imaging.fl_slots import shift_plane_to_bf

exp = es.load_experiment(folder)          # read-only: index mtime unchanged [measured], no writes in code
h   = exp.well("A1")                      # h.bundle_path, h.view_path (None for a {} well), h.source
es.missing_files(exp)                     # stat-only list of what is not on this PC

# Convenient, but see the gaps below:
panel = fb.read_full_panel(h.bundle_path, h.view_path, well_id="A1", cid="0")
# panel.bright_field (H,W); panel.fluorescence (1,H,W); panel.um_per_px; panel.obs; panel.note
```

Importing these pulled in **zero** Qt, napari or pyqtgraph modules [measured].

### Gaps in `read_full_panel`, all confirmed

| Gap | Where | Evidence | Effect on a figure |
|---|---|---|---|
| No alignment offset applied or returned | `figure_board.py:1130-1133`; `_bundle_fl_entries` keys have no `offset`, `view_repair.py:650-656` | Plane equals raw file pixels with no shift [measured]; preview image | Nucleus beside its cell |
| One colour per call, re-decodes BF each call | docstring `figure_board.py:1108-1110` | code | 3 colours means 3 BF decodes |
| `canvas_confirmed` dropped, so a confirmed wider canvas is refused | `_bundle_fl_entries` omits it, `_bundle_channel_plane` asks at `view_repair.py:766` | Synthetic Red, 3.3% short, `canvas_confirmed: true`: only Blue and Green came back [measured] | That colour silently absent. Also affects Figure Board export and view repair today |
| A missing or altered kept colour is reported as no fluorescence | `SharedCaptureError` is a `ValueError`, caught at `view_repair.py:777` | Synthetic: `fluorescence None, note ''` [measured]. Contradicts the `_KeptFile` docstring at :171-176 | Figure looks unstained, no error |
| No view path on a crop well cuts at (0, 0), not the well | origin only from view `figure_board.py:1121-1122`, though `crop_origin` is in the manifest | Doxo A5 no-view BF does not match its thumbnail; with view it does [measured] | Wrong picture under the well's name |
| `um_per_px` skips the image's own scale | `figure_board.py:1134-1141` | code | A well with only metadata or objective scale gets no bar |
| No names, rotation, levels, view orientation returned | `FullPanel` :897 | code | Tab reads manifest itself |

### Recommended: one new Qt-free reader, wrapping existing helpers

Working prototype: `prototype_well_planes.py`, function `read_well_planes(bundle_path, view_path=None)`. Tested on pHDF A1, Lyophilized
A2, Well A1 40x, Doxo A5, Doxo A1, and a synthetic three-colour bundle. Thumbnails written by the app match its planes exactly
(`bf` and `fl` both equal to `_downsample(full)`, no offset) [measured].

```python
with zipfile.ZipFile(bundle_path, "r") as zf:
    m = vr._bundle_manifest(zf)
    origin = floor(crop_origin_or_none(m.get("crop_origin")) or prior.get("origin") or (0, 0))
    bf, roi, manifest, parent_hw = vr._bundle_well_frame(zf, origin, prior.get("full_shape"))
    raw = {str(e["cid"]): e for e in manifest.get("fluorescence_channels") or []}
    for entry in vr._bundle_fl_entries(manifest):
        entry["canvas_confirmed"] = raw.get(entry["cid"], {}).get("canvas_confirmed") is True
        plane = vr._bundle_channel_plane(zf, manifest, entry, bf.shape[:2], parent_hw=parent_hw, roi=roi)
        # name = entry["name"], colour = FL_COLORS[entry["slot"]], rot = entry["rot"],
        # offset / filename / canvas from raw[cid], bc / opacity / visible from manifest["display"]["fl_channels"][cid]
cap = capture_fit_for_bundle(bundle_path, manifest)
um, src = manifest_measurement_scale(manifest, capture_fit=None if cap is None else cap["um_per_px"])
```
Sample output: Doxo A1 gives `(3132, 3132) uint16`, roi `(648, 1008, 3132, 3132)`, parent `(15268, 25020)`, scale
`1.51819, capture_landmark_fit`, colour `Blue`, offset `[0, 0]`.

These are underscore-private names in `view_repair`. `figure_board.py:1096-1101` deliberately imports them for this reason, so that is
the established pattern; a new reader belongs beside `read_full_panel`. **The missing-colour case still needs a fix there** (a raise),
not a caller workaround.

### For a colour not yet in the well (a file the operator picks in the tab)

```python
from raman.targeting.targeting_display import DisplayMixin as DM
res = DM._read_fl_channel(None, path, bf_hw, rot, slot_key, roi=None, parent_hw=None, canvas_confirmed=False)
# works with self=None [measured]; res keys: plane, collapse, plane_sums, warning, capture_field, resampled_from, rot,
# size_fit, source_hw, canvas_confirmed, valid_box. Raises CanvasNeedsConfirmation, SizeRefused, or ValueError with operator text.
aa  = DM._measure_fl_offset(bf, res["plane"])   # staticmethod; never raises; {"ok","offset","inliers","tiles","reason",...}
```
`DM._read_bf_arrays(None, path)` does **not** work with `self=None` (`AttributeError` on `_make_overview`) [measured]. A small
adapter is needed, or call `DM._make_overview(None, img)` directly, which does work [measured]. `image_probe.image_shape(path)`
reads shape from the header only (`imaging\image_probe.py:17`).

### Do not call `session_io.read_session` from a tab

It changes process-wide state for the session that is open: `_current_session_path` (`session_io.py:1116`), which names the Results
embedding cache; it creates and supersedes scratch (`_begin_session_scratch` :183-198), sweeps dead scratch, and its `commit` is the
apply half's job. `view_repair.py:19-21` gives the same advice. I did not run it, because it writes to `%TEMP%\raman_explorer_sessions`.

### Other helpers worth reusing

| Need | Entry point |
|---|---|
| Colours, LUT | `core.rgba_overlay.FL_COLORS`, `fl_lut` |
| Auto windows | `rgba_overlay.bf_display_window`, `fl_display_window`, with `DisplayMixin._make_overview` to match the canvas |
| One colour composite | `analysis.cell_spectra_panel.fl_composite` (module imports are heavy; lift to `core`) |
| Shared range across panels | `figure_board.colour_display_ranges`, `pooled_display_range` |
| Scale bar or refusal | `figure_board.scale_bar(um_per_px, um)` |
| Naming a scale's origin | `imaging.image_scale.source_words(source)` |
| Non-GUI-thread painting | `figure_board_panel._qimage`, `_decorate`, QImage only, per its docstring |
| Streaming full-res export | `figure_board.stream_export`, `reduce_by`, `reduction_step` |
| Saving tab settings | pattern of `cell_spectra_figure.json`: `session_io.py:1003` write, :1572-1579 read, `core\app_state.py:59` state key, `targeting_session.py:729, 1501` |
| Thumbnails for pickers | `views/<id>.npz` via `session.well_view.read_view_record`: `bf` 2-D, `fl_image` (C,h,w), `fl_image_cids`, `fl_image_names`, `full_shape`, `origin`, `um_per_px`, `um_per_px_source` |

Thumbnails are decimated from unshifted planes, so offset must be scaled before use over a thumbnail. Some wells have no view record
at all: in `Well A1 40x` the index entry for A1 has no `view` key, so `h.view_path` is None, and `views/` is empty
(`verify_claims_output.txt`). A picker must cope with no thumbnail.

---

## 9. What I could not check

- The app was not launched, per the rules. So no screen comparison: pyqtgraph's exact rounding through LUT and levels, the viewport
  rotation direction, and on-screen equality with `fl_composite` are inferred.
- `session_io.read_session` was read and not run, because it writes to a shared temp folder.
- No real multi-colour experiment exists to test on. Green and Red were exercised only on synthetic bundles.
- The `LaminB1_*.tif` set named in the 2026-09-14 spec was not looked for.
- The GitHub repo was not read; the local clone was. Its working tree has unrelated local edits (`.github/workflows/ci.yml`,
  `RESEARCH_NOTEBOOK.md`, `src/conftest.py`, new `src/test_ci_fast_exit.py`).
- `wells/_originals_2026-10-21`, `Old Save Sessions`, and loose `.zip` sessions were listed, not opened.
- Only one `slides/*.zip` was opened: no image members, references only, `crop_origin` None, 15 regions in `slide_regions`.
- Timings are from one warm-cache run while other Python processes were alive on the machine. Treat them as order of magnitude.

Read-only rule, checked at the end: `git status` shows the same four entries as at the start, no `.pyc` was written under `src` in
the last 90 minutes, and the newest file under `data\targeting\sessions` is `Lyophilized .../experiment.json` at 12:25:34, the user's
own save, before these runs.
