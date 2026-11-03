# figure_board_reuse: what exists for figures, what a zoom tab can reuse, where the rules conflict

Repo state read: `main` at 7d08626 (2026-10-27). Paths under `src\raman\` unless stated. "ZF" is ZoomFigure.
Nothing outside this scratch folder was changed. Saved experiments were opened for reading only.

Scripts behind every measured number, all in this folder: `figboard_scan_tiff_meta.py` (with
`figboard_tiff_meta.json`), `figboard_print_tags.py`, `figboard_makernote_probe.py`,
`figboard_keyence_reader_prototype.py`, `figboard_scan_sessions.py`, `figboard_measure_a.py`, `_b.py`, `_c.py`, `_d.py`,
`figboard_user_words.py`.


## 0. Short answers

1. **New top-level mode, not a bigger Figure Board.** The board's data model is one well, one panel, one plane. It
   refuses a repeated well, which is what a zoom series is. Reuse its Qt-free pieces and its discipline.
2. **ZF's export cannot sit on `stream_export`.** Integer stride, one plane, uniform panels, no gaps. It needs its own
   short path. That path is simpler than expected: a whole well area-averages in 0.15 s with `cv2.INTER_AREA`, which
   matches ZF's box filter to 0.008 raw units.
3. **Allow a typed pixel size, labelled, recorded, and sealed off from the rest of the app.** The rule the code
   actually enforces is "the number must be able to name its origin", not "landmarks only". Details in section 6.
4. **None of the 40 current Keyence TIFFs carries a MakerNote, and `scale_from_tiff` returns `None` for all 40.**
5. **The app already holds nine landmark fits on sibling Keyence wells (P4 and P9), range 0.5874 to 0.5885 um/px.**
   Those are other wells. They do not settle the open check on the lyophilized wells, which have no paired landmarks.


## 1. What the Figure Board does today

**Where it lives.** A sub-tab inside Experiment mode's right-hand tab strip, not a top-level mode
(`app\experiment_panel.py:1121-1125`). The top-level modes are five `ModeSpec` entries: Experiment, Targeting Setup,
Explore, Results, Machine Learning (`app\napari_explorer.py:3243-3249`).

**Inputs.** Only wells of an open experiment that have a view record (`experiment_panel.py:1592-1600`). It cannot open
a loose TIFF. Dependencies are injected, so it builds headless (`figure_board_panel.py:486-501`). Importing it does not
import napari (measured: `napari in sys.modules: False`).

**On screen.** Ticked wells in a grid, each drawn in a fixed 260 px box from the record's thumbnail
(`_PANEL_BOX`, `figure_board_panel.py:100`; `VIEW_MAX_EDGE = 768`, `session\well_view.py:50`). One range per colour,
pooled at 0.5 to 99.5 percentile (`figure_board.py:76,439-459`). A panel draws **one plane**: the colour of the well's
numbers, in Inferno or Grayscale (`well_compare_dialog.py:151`, `figure_board.py:405-431`). The bright field appears
only when there is no fluorescence (`figure_board_panel.py:399-401`). **There is no composite or overlay of channels.**
Optional centroid rings from the Gate and Counts threshold, scale bar, label from well metadata, per-panel brightness
override that is labelled.

**Export.** PNG file dialog (`figure_board_panel.py:1448`). Re-reads each well from its bundle, one at a time, strides
down, paints on a `QImage` on a worker thread, writes a per-cell CSV beside it when a threshold exists
(`figure_board_panel.py:418-478`).

**Not kept.** Order, ticks and overrides live only in the widget. The panel is rebuilt on every entry into Experiment
mode (`experiment_panel.py:1629-1634`). No board state appears in `session\experiment.py` or `experiment_store.py`
(grep). ZF has project save and load.


## 2. What it refuses, and why

| Refusal | Where | Why given |
|---|---|---|
| A repeated well id | `figure_board.py:170-178` | Two panels of one population would double-count in the per-cell table |
| Grid too small for the wells | `figure_board.py:191-193`, falls back and says so `figure_board_panel.py:1027-1041` | Silently dropping panels makes a figure that is missing wells |
| Scale bar: no size, NaN, non-positive, bad length, no frame | `figure_board.py:99-107,762-785,788-812` | A bar from an assumed default is "a fabricated measurement" |
| One range over two stains | `figure_board.py:435-436,448-450,477-481` | A range over both darkens one stain by the other's brightness, which reads as a well difference |
| Another colour's plane under a well's numbers | `figure_board.py:415-419`, `well_compare_dialog.py:368-389` | Picture and number must describe one stain |
| Override for a well not on the board, or a non-rising range | `figure_board.py:494-507` | A stale entry must not quietly do nothing |
| Rendering any non 2-D array | `figure_board_panel.py:220-233` (measured: `(10,10,3)` returns a null image) | QImage would show the first third of interleaved RGB without complaint |
| Figure over 60,000,000 px | `figure_board_panel.py:105,1374-1391` | 1200 dpi at 20 in asks for about 7 GB, and a handler that trusted a disabled button once allocated it |
| Gate calls with no threshold | `figure_board_panel.py:155-157,472` | A column of calls nobody set the cut for |
| Marks that disagree with the counts | `figure_board.py:623-630` | Raises rather than draws |
| A threshold of its own | `figure_board_panel.py:494-496` | A figure disagreeing with Gate and Counts is worse than no dots |

**Scale bar on the user's real wells (measured with `scale_bar_for_record`, full-frame space):**
Lyophilized C2 refused ("recorded pixel size is not a number"). P4 D1 refused. P4 C2 drawn, 50 um = 85.07 px.


## 3. What the user has said

From the notebook, the memory notes, and a sibling agent's extract of 564 user messages in this project's transcripts
(`user_msgs_all.jsonl`, 2026-07-15 to 2026-10-16, so nothing after that date):

| Date | Said by the user | Source |
|---|---|---|
| 2026-07-27 | Compare the pictures of each well side by side and "arrange them how I need to make figures" | `user_msgs_all.jsonl`, spec lines 7-13 |
| 2026-07-27 | Cross-capture comparison is allowed, with a warning, because it is useful for exploration | spec lines 71-73 |
| 2026-07-29 | Caught a 50 um bar on A5 and said none of these samples have WITec stage calibration data | `RESEARCH_NOTEBOOK.md:21555-21559` |
| 2026-08-06 | Images are Keyence; the user states the objective; exports are full scale; "I will use this to check accuracy of pixel size conversions" | `user_msgs_all.jsonl`, notebook:20081-20101 |
| 2026-09-23 | "use the Raman measured coords to determine the pixel size when Raman coord data is availible" | `user_msgs_all.jsonl`, `image_scale.py:28` |
| 2026-07-15 | Style for figure text: proper units, first letter of each word capitalised, labels not vertical, little white space between label and bar | `user_msgs_all.jsonl` |

**No other feedback on the board was found.** Git shows six commits to its two files; only the first two were about the
board, the other four came from colour and scale work (`git log -- figure_board.py figure_board_panel.py`). The memory
notes mention it only in the pixel-size note. Inferred, not known: the user does not make their zoom figures there.
Their A2 reference was hand-placed (`examples\NOTES.txt`: the red box "was placed by hand").


## 4. New top-level tab, or grow the Figure Board?

**Recommendation: a new top-level mode.** The user asked for that, and the board's core contracts would all have to
change to do it otherwise.

| Against growing the board | Evidence |
|---|---|
| A zoom series repeats a well; the board forbids it | `figure_board.py:174-178`; measured: `layout_board(["A2"]*4)` raises |
| `Panel` has no crop; ranges are keyed by well id | `figure_board.py:113-120,827-831,844-850` |
| Experiment wells only; ZF works on any file | `experiment_panel.py:1592-1600` |
| One plane; no overlay at all | `figure_board.py:990-994`, `figure_board_panel.py:395-401` |
| Fixed 260 px picture in a QLabel; ZF needs drag, resize, nudge, undo on a live canvas | `figure_board_panel.py:1091-1094` |
| State is lost on leaving the mode | `experiment_panel.py:1629-1634` |
| 177 tests pin these contracts (94 panel, 83 model, by `grep -c "^def test_"`) | `app\test_figure_board_panel.py`, `session\test_figure_board.py` |
| A mode is cheap: "a new central-swap mode is ONE ModeSpec" | `napari_explorer.py:3238-3241` |

| For growing it, and how to answer each | Answer |
|---|---|
| Two places that make figures: the app already deleted a second route into Compare Wells because "a second way into one place is one more thing to explain" (`experiment_panel.py:1099-1102`) | Different jobs. Board is many wells, one view each, tied to the gate. Zoom is nested crops of a few images. A later "Open In Zoom Figure" from the board or plate would join them |
| The board already has metadata labels, the gate, the comparability verdict | Reuse them by import when a row comes from an experiment well (section 5) |
| Two sets of contrast defaults | Real cost. Share the arithmetic and name the method on screen (section 8) |

**Mode wiring facts for whoever designs it.** `_WELL_BOUND_MODES` is `("Targeting Setup", "Explore", "Results")`
(`napari_explorer.py:2574`). A tab that works from files should stay out of it. An export job name must be added to
`exit_guard.JOB_NAMES` and read jobs to `LEAVES_NOTHING`, or `test_every_background_job_is_named_or_known_to_lose_nothing`
fails (`app\exit_guard.py:63-97`). Keep figure state out of `AppState`: the stringly-keyed-state counter is at its
ceiling (`cell_spectra_figure.py:506-508`), and one AppState is reused for the whole run.


## 5. Reusable functions, with signatures

"As is" means callable today with no change. Layers point down (app -> targeting/analysis -> imaging -> session -> core,
`core\rgba_overlay.py:30-32`), so a Qt-free `session\zoom_figure.py` may import `session\figure_board.py`.
`cell_spectra_figure` already does (`:3115`).

### Shading and colour
| Function | Signature | Where | Use |
|---|---|---|---|
| `_shaded_bytes` | `(arr, levels, lut)` | `figure_board_panel.py:197` | As is for one plane. No gamma or invert, and the `lut` argument is unused inside |
| `_qimage` | `(arr, levels=None, lut=None)` | `figure_board_panel.py:213` | As is for 2-D only. Worker-thread safe. A new RGB twin is needed for composites |
| `_lut` | `(name)` | `well_compare_dialog.py:269` | As is |
| `_resolve_cmap` | `(name)` | `well_compare_dialog.py:294` | As is, so the menu names the map really drawn |
| `_FL_COLORMAPS` | `(("Inferno","inferno"),("Grayscale",None))` | `well_compare_dialog.py:151` | As is. Rainbow maps are refused by a test |
| `_percentile_range` | `(values, pct=(2.0,98.0))` | `well_compare_dialog.py:309` | Not for full-res; it pools |
| `fl_lut` | `(color_name)` | `core\rgba_overlay.py:39` | As is: constant hue, alpha rises with intensity. The Targeting canvas table |
| `FL_COLORS`, `RGBA_LEVELS` | constants | `core\rgba_overlay.py:34,25` | As is |
| `fl_display_window` | `(image)` | `core\rgba_overlay.py:73` | As is: 0.35 to 99.65, excludes 0 and the dtype maximum |
| `bf_display_window` | `(image)` | `core\rgba_overlay.py:104` | As is |
| **`fl_composite`** | `(bright, levels_bf, plane, levels_fl, colour, opacity_pct)` | `analysis\cell_spectra_panel.py:637` | **The overlay function already exists.** Returns `(H,W,3)` uint8. Apply once per stain. Move it to `core` so `app` and `session` need not import a panel module |

### Range pooling
| Function | Signature | Where | Use |
|---|---|---|---|
| `pooled_display_range` | `(arrays, *, percentiles=(0.5,99.5), bins=65536)` | `figure_board.py:322` | As is, and streaming: `arrays` may be a zero-argument callable. Pass non-zero values (section 8) |
| `colour_display_ranges` | `(pairs, *, percentiles=...)` | `figure_board.py:439` | As is: `[(channel_key, plane)]`, never pools across keys |
| `panel_display_ranges` | `(well_ids, shared, overrides=None)` | `figure_board.py:486` | As is with row ids as keys |
| `DisplayRange` | dataclass, `.usable` | `figure_board.py:222` | As is |

### Reduction
| Function | Signature | Where | Use |
|---|---|---|---|
| `reduction_step`, `reduce_by` | `(native_hw, target_hw)`, `(arr, step)` | `figure_board.py:940,953` | **Do not use for panels** (section 7). `reduce_by` is fine for a preview pyramid |
| `_make_overview` | `(self, arr, max_side=5000, max_px=24_000_000)` | `targeting\targeting_display.py:903` | Method on a mixin, `self` unused. Integer-block area mean, display only. Precedent, and usable for a preview |
| `cv2.resize(..., INTER_AREA)` | | new call | Measured equal to ZF's box filter. `opencv-python-headless` 5.0.0.93 is installed and imported by `imaging\fl_channels.py` and others, but is not named in `requirements.txt` or `pyproject.toml` |

### Export streaming and painting off the GUI thread
| Function | Signature | Where | Use |
|---|---|---|---|
| `stream_export` | `(plan, load_panel, sink) -> ExportReport` | `figure_board.py:1019` | Copy its shape (callback not generator, record failures and continue). Not callable for this |
| `ExportReport` | `rendered, failed, panel_px, enlarged` | `figure_board.py:931` | Copy or reuse |
| `read_full_panel` | `(bundle_path, view_path=None, *, well_id="", cid=None) -> FullPanel` | `figure_board.py:1092` | As is but one colour and 2.3 GB peak. Prefer a window reader (section 7) |
| `_bundle_fl_planes` | `(zf, bf_hw, manifest, *, parent_hw=None, roi=None, cids=None)` | `session\view_repair.py:784` | As is. `cids=None` decodes every colour |
| `_bundle_fl_entries`, `_bundle_channel_member`, `_bundle_well_frame` | `(manifest)`, `(zf, manifest, entry)`, `(zf, view_origin, well_hw_fallback=None)` | `view_repair.py:615,679,816` | As is. Holds the crop-well ordering that must not be re-derived |
| `_figure_image` | `(plan)` | `figure_board_panel.py:371` | Duck-types on `figure_px`, `dpi`. Forces white; ZF's background is a setting |
| `_decorate`, `_paint_bar`, `_paint_label`, `_paint_overlay` | `(image, *, label="", overlay=None, bar=None)` etc. | `figure_board_panel.py:260-366` | Not for the figure: ZF draws from one op list. `_paint_overlay` only if rings are added later |
| `_fit` | `(image, box_h, box_w)` | `figure_board_panel.py:250` | Avoid: it resamples 8-bit after contrast, and it enlarges (section 9) |
| Depth check | `image.depth() < 24` then convert | `figure_board_panel.py:278-285` | Copy: a coloured box on a grayscale QImage comes out grey |
| Painter safety | `painter.end()` in `finally` | `figure_board_panel.py:302-304` | Copy: an un-ended QPainter kills Qt at teardown |

### Scale
| Function | Signature | Where | Use |
|---|---|---|---|
| `scale_bar` | `(um_per_px, um) -> ScaleBar` | `figure_board.py:762` | As is. **It does not check provenance**: typed 0.5 and 50 um gives 100.0 px (measured). Same length as ZF's formula: 44.444 px both ways on a 3600 to 1600 panel (measured) |
| `measurement_scale_of_record` | `(um_per_px, image_um_per_px, source)` | `imaging\image_scale.py:253` | As is, for a row that is an experiment well |
| `manifest_fit_detail`, `manifest_fit_um_per_px` | `(manifest)` | `session\manifest_scale.py:178,296` | As is. Gives value, n landmarks, RMS. Pure, no pixels read |
| `scale_disagreement_sentence` | `(state, tol=0.10)` | `image_scale.py:354` | Pattern for typed against fit; takes a state mapping |
| `FigureScale`, `figure_scale` | `(state, refit_um_per_px=None, tol=...)` | `analysis\cell_spectra_figure.py:967,990` | The closest existing model of a scale with its words and warning |
| `bar_length_px`, `default_settings` | `(length_um, pixel_size_um)`, `()` | `core\scale_bar.py` | Not needed |

### CSV and provenance
| Function | Signature | Where | Use |
|---|---|---|---|
| `per_cell_rows`, `write_per_cell_csv` | `(records, *, threshold, quantity="fl")`, `(path, records, *, threshold, quantity="fl")` | `figure_board.py:676,717` | Only if a gate overlay is added. Copy the style: `#` comment lines, Title Case columns, provenance repeated on every row, empty means no reading |
| `build_export_manifest` | `(plan, *, scope, gates_meta, fiducial_labels, output_files, timestamp, git_commit, sensor_placement=None)` | `targeting\targeting_export.py:1310` | Pattern for `{base}.manifest.json`, schema string, git commit, timestamp |
| `_export_summary` | `(payload)` | `figure_board_panel.py:1482` | Pattern: say what came out, what is missing and why |

### Progress and cancel (`core\qt_worker.py`)
| Function | Signature | Line |
|---|---|---|
| `run_task` | `(fn, *, on_done=None, on_error=None, on_progress=None, owner=None, name=None, group=None, busy=None, on_quit=None)` | 363 |
| `Task.report`, `Task.cancelled`, `Task.cancel`, `Task.is_alive` | `(value)`, property, `()`, `()` | 252, 245, 248, 232 |
| `cancel_group` | `(group)` returns the Task or None | 85 |
| `busy` | `(widget=None, status_label=None, message=None)` | 149 |
| `set_synchronous` | `(flag)`; tests run inline via `RAMAN_SYNC_COMPUTE` | 56 |

Facts the cancel design must respect:
- **The board has no cancel.** `_export_work` never reads `task.cancelled`, and `stream_export` has no hook. ZF has a
  Cancel that promises no file (`ZoomFigure.html:2707-2712,2797`).
- **A cancelled task delivers nothing, including `busy.finish()`** (`qt_worker.py:329-336`). The Cancel handler must
  re-enable the button itself, as `cancel_find_wells` does (`qt_worker.py:93-99`).
- **`exit_guard` skips a cancelled task** (`exit_guard.py:135`), so a cancelled export still inside `QImage.save` does
  not hold the window open. Write to a temp file, check the flag, then `os.replace`, as `experiment_store.py:260-271`
  does. The board writes in place (`figure_board_panel.py:470`).
- Exceptions raised from a sink propagate out of `stream_export` (line 1058 is outside its `try`), which is how a cancel
  could be raised through that loop shape.

### Small UI pieces worth keeping
`_WrappedLabel(width, parent=None)` (`figure_board_panel.py:163`, measured reason in its docstring),
`spin.wheelEvent = lambda e: e.ignore()` on every spin box, injected `pick_save_path`, generation tokens for stale
results, `_clear_board`'s `setParent(None)` before `deleteLater` (`figure_board_panel.py:1071-1083`).


## 6. The scale-bar conflict

### 6.1 Where the rule actually lives (the brief and the memory note are partly stale)

- **`view_repair._calibration_ran` no longer gates anything.** Grep finds only comments and two test asserts:
  `capture_split.py:822,824`, `slide_bundle.py:19`, `figure_board_panel.py:149`, `test_slide_bundle.py:77,160`. Its own
  docstring says so: "It no longer gates a scale" (`view_repair.py:512-514`). The memory note
  `project_pixel_size_is_a_default` and the comment at `figure_board_panel.py:143-150` still describe the older design.
- **The gate is now the source of the number.** The record's `um_per_px` is `fit_scale` only (`well_view.py:431-442`).
  `read_full_panel` falls back to `_manifest_um_per_px` (the recorded or re-derived fit) then `_capture_fit_um_per_px`
  (`figure_board.py:1134-1141`). `scale_bar` itself takes any positive number.
- **The app has three scale-bar policies today:**

| Surface | Scale it accepts | Evidence |
|---|---|---|
| Figure Board | Landmark fit (own or capture), else refuses | above |
| Cell Spectra Figure, **exported** | Anything `measurement_scale` returns. A non-fit scale with no landmarks to check is drawn, with a warning note; a non-fit scale that a refit contradicts falls back to pixels; pixel size and its source are printed in the caption | `cell_spectra_figure.py:1031-1034,3116-3117,2484-2485,3579,3619` |
| Targeting live bar, on screen | `measurement_scale`, **else the hidden widget, which ships at 0.363** | `targeting\targeting_registration.py:629-630`, `targeting_display.py:2000`. Read in code; not run in the app |

The stated principle is at `image_scale.py:80-83`: "a number whose origin cannot be named is not evidence". The 2026-09-07
notebook entry gives two reasons figures were left out of the metadata change: asymmetry of error, and mechanism, since
legacy manifests carry the placeholder with no per-record provenance (`RESEARCH_NOTEBOOK.md:19541-19548`). Neither reason
is about a person typing a number for a figure.

### 6.2 What is in the files

**All 40 TIFFs in `E:\11_2_26 Date` (10) and `E:\Keyence Images` (30), measured:**

| Property | Result |
|---|---|
| Software tag | `KEYENCE Microscope` on 40 of 40 |
| Make, Model, DateTime, ImageDescription | absent on 40 of 40 |
| XResolution, YResolution | 72/1 per inch on 40 of 40 (a placeholder) |
| EXIF IFD, MakerNote | **absent on 40 of 40** |
| Byte probe of first and last 1 MB for `KmsFile`, `OriginalImageSize`, `Calibration`, `BTIImageMetaData`, `XyStageRegion` | no hits |
| `image_scale.scale_from_tiff` | **`None` on 40 of 40** |
| Layout | BigTIFF, tiled 512 x 512, uncompressed, uint16 |
| Sidecars | no `.ktf`, `.gci` or `.bcf` anywhere on E: |

**Older exports do carry it.** A MakerNote is 158 bytes starting `KmsFile`, with an entry 0x0800 pointing at acquisition
XML near the end of the file. A prototype of about 30 lines (`figboard_keyence_reader_prototype.py`) reads it:

| File | MakerNote um/px | Stage width / saved width | `scale_from_tiff` |
|---|---|---|---|
| `C:\Users\herbe\OneDrive\Desktop\A2_A4_A6_BF.tif`, `_FL`, `_Overlay` (6111 x 2049 saved from 27583 x 9248) | 5.110936 | 5.110936 | `None` |
| `C:\Users\herbe\OneDrive\Desktop\XY01\20x_XY01_00001_{CH1,CH4,Overlay}.tif` (640 x 480) | 1.132325 | 1.132325 | `None` |
| `C:\Users\herbe\OneDrive\Desktop\XY01_stitched\20x_XY01_Overlay_fullres.tif` (an earlier restitch; tifffile wrote it) | no MakerNote | | `None` |
| Any of the 40 current files | no MakerNote | | `None` |

`scale_from_tiff` reads BioTek only (`image_scale.py:549-568`). No Keyence reader exists in `src` (grep `MakerNote|KmsFile`
finds nothing). The tile value agrees with the sheet formula: 3 x 7.54884 / 20 = 1.13233.

**Why the current files lack it is not known.** They look like a different export route. Only the Keyence software can
say. Do not rely on a MakerNote appearing.

**Caution on adding the reader.** `scale_from_tiff` feeds `_apply_bf_loaded`, which writes `image_um_per_px`
(`targeting_display.py:1682,1978,1995-1996`), which feeds cell areas and the debris cutoffs. Folding a Keyence reader into
`scale_from_tiff` changes those on load. Keep it a separate function first.

### 6.3 What saved wells already hold (read-only scan of the user's experiments)

| Well | Fit um/px | Landmarks paired | RMS um | Would the board draw a bar? |
|---|---|---|---|---|
| P4 A1 | 0.58787 | 7 | 1.00 | yes |
| P4 A2 | 0.58739 | 6 | 0.51 | yes |
| P4 A3 | 0.58852 | 5 | 0.36 | yes |
| P4 B3 | 0.58747 | 9 | 0.70 | yes |
| P4 C2 | 0.58773 | 13 | 1.13 | yes |
| P4 C3 | 0.58765 | 10 | 0.76 | yes |
| P4 D1 | none | 0 | | no |
| P9 A2 | 0.58791 | 18 | 2.20 | yes |
| P9 B3 | 0.58773 | 18 | 0.98 | yes |
| P9 C3 | 0.58772 | 19 | 1.13 | yes |
| P9 D3 | none | 0 | | no |
| Lyophilized A2 | none | 0 of 0 rows | | no |
| Lyophilized B2 | none | 0 of 4 rows | | no |
| Lyophilized C2 | none | 0 of 4 rows | | no |

Nine fits: mean 0.58778, SD 0.00033 (0.056%). All record `pixel_size_um: 0.363` beside the fit, the placeholder trap.
Files: `pHDF passage 4 with 9 wells 10_20_26.rexp`, `pHDF passage 9 with 6 wells 10_20_26 Slide.rexp`,
`Lyophilized_Cells_Test_11_2_26.rexp` (folder modified 2026-11-03 12:25, so the user may be working in it; `captures` is
empty there).

**Limits of this evidence.** These are P4 and P9 wells in files named `10_16_26`, not the lyophilized wells in files named
`10_27_26`. The TIFFs do not record objective or export settings, so whether the lyophilized wells share them is unknown. The open check stands:
about 0.59 measured on C2 against about 0.346 implied by the user's A2 figure. **Neither is stated as fact here.**
A landmark fit on one lyophilized well, in the normal Targeting workflow, would be a direct measurement by the app and an
alternative to the Keyence software. That is for the user to choose.

**The objective table does not help here.** `7.54884 / mag x binning` gives 0.37744 (20x), 0.75488 (10x). The fits imply
mag/binning of 12.84, which matches no integer combination, so a rescale or another factor is involved (inferred). The
table has already been wrong on the well slides (`image_scale.py:50-51,107-112`).

### 6.4 Can the typed value and its provenance be recorded? Yes, in four places

| Place | How | Checked |
|---|---|---|
| Figure project file | Add to each row `{um_per_px, source, words, note, entered_at}`. ZF stores only `row.pixelSize` and `S.pixelSize` | `ZoomFigure.html:924-927,2436-2441` |
| Sidecar `{figure}.manifest.json` | Schema `raman-zoom-figure/1`, git commit, timestamp, per-row source, crops, contrast, reduction method | Pattern `targeting_export.py:1310-1328` |
| PNG `tEXt` | `QImage.setText(key, value)` | **Measured round trip**, plus 300 dpi via `setDotsPerMeterX` |
| SVG `<metadata>` or `<desc>` | Plain string | Trivial; not run |

Also print it on screen, and in the export summary. Cell Spectra prints pixel size and source in its caption
(`cell_spectra_figure.py:3579,3619`). It should not go inside the image of a paper figure.

**Where it must never go:**

| Do not write to | Because |
|---|---|
| `state["um_per_px"]`, `fit_um_per_px` | Four export interlocks read it as "this mount is registered" (`image_scale.py:4-11`) |
| `state["image_um_per_px"]` | Feeds cell areas and debris cutoffs. The A5 incident turned a 450 um2 floor into 1821 um2 (`image_scale.py:53-63`) |
| Manifest `pixel_size_um` | Ambiguous key; the placeholder lives there (`manifest_scale.py:8-15`) |
| `captures[id]["um_per_px"]` | Feeds `well_source.resolve_source` and the board's bar; "filling it would start drawing bars nobody vouched for" (`capture_scale.py:21-23`) |
| `SCALE_SOURCE_WORDS` as a new key | Its keys are the trusted sources: `debris_filter.py:463` and `targeting_session.py:1908` read membership. Use a tag local to the zoom model |

### 6.5 Recommendation

**Allow a typed pixel size. Label it, record it, keep it out of the rest of the app, and leave the Figure Board's rule as
it is.**

Reasoning:
1. **The rule protects against an unnamed number, and a typed value has a named origin.** The incident was a default
   laundered into a measurement by a recovery routine. A person typing a value for one figure is a different act.
2. **Refusing does not prevent a wrong bar. It moves it.** 40 of 40 files have no metadata and 3 of 3 lyophilized wells
   have no fit, so a landmarks-only rule means no bar on the user's current figures. A bar then gets added by hand in
   Illustrator, with no record. The A2 bar now in question is what that looks like. A typed value leaves a trail.
3. **The app already draws bars from non-landmark scales** (6.1). A uniform rule is more honest than three.
4. **A typed value can be wrong**, so it must not look measured, and it must not spread.
5. **The Figure Board stays strict** because it reads stored records where the placeholder is indistinguishable without
   the fit key. Its reason still holds for its input.

The rule, stated once: *a bar may be drawn only from a scale that can name its origin, and the origin travels with the
figure.*

**Row states**, in order of precedence, one per row:

| State | Source | Fills itself? | Display |
|---|---|---|---|
| Measured | Landmark fit of this well, or of its capture (`measured_fit_scale`, `manifest_fit_detail`) | Yes, for an experiment well. This is the user's 2026-09-23 instruction | "0.5877 um/px, landmark fit, 13 landmarks, RMS 1.13 um" |
| From File | BioTek metadata (`scale_from_biotek`), or a Keyence MakerNote once a reader exists | Yes | "from the image file's own metadata" |
| Typed | The user | **Never.** Blank until typed | Amber. "typed by you, not measured", plus an optional note saying where it came from |
| None | | | No bar, and the reason is shown. ZF already does this (`ZoomFigure.html:2465-2466`) |

**Never a source:** `PIXEL_SIZE_DEFAULT_UM`, `pixel_size_um`, the hidden widget, `captures[id]["um_per_px"]`, the objective
table as an automatic fill, and no hard-coded 0.59 or 0.346 anywhere including example projects and tests of real
behaviour. The sample project in `examples\` holds a value, so it must not ship as a default.

**Specific guards:**
- **Disagreement.** If a row has a fit on record and a typed value differs by more than `SCALE_DISAGREEMENT_TOL` (10%),
  say both numbers and the area factor, as `scale_disagreement_sentence` does. The fit stays in force unless the user
  explicitly overrides, and the override and both numbers go in the sidecar.
- **"Use last value".** ZF keeps this behind a click (`ZoomFigure.html:2431-2434,2447-2450`). Keep the click. The app has
  been bitten by the automatic form: "an image with no scale must fall back ... never to the LAST image's number"
  (`image_scale.py:75-77`). Record it as "typed, reused from a previous image".
- **"Same pixel size for all rows".** ZF defaults to linked (`ZoomFigure.html:2427`). Linking two files asserts they share
  a magnification. Offer it, but show per-row source: "typed for A2, applied to this row". Linking must not overwrite a
  Measured row.
- **Bar too wide.** Keep ZF's "does not fit, not drawn, and says so" (`ZoomFigure.html:2481-2487`). `_paint_bar` has no such
  check (`figure_board_panel.py:330-349`).

**Open for the user.** Which value is right for the lyophilized wells. Also whether a typed bar is acceptable to them at
all, since the notebook records a firm position on bars. That decision is theirs to confirm.


## 7. Export pipelines compared

| Step | Figure Board | ZoomFigure | Share? |
|---|---|---|---|
| Source | Bundle, whole member decoded (`read_full_panel`) | Any TIFF, tile at a time | New window reader |
| Panel model | `Panel(well_id, index, row, col)`, one per well | Crop chain, N per row | No |
| Sizes | One `panel_px`; no gap or margin (`figure_board.py:887-889`) | Per-panel width, gap, margin, alignment (`ZoomFigure.html:895-923`) | No |
| Channels | `(1,H,W)`, one plane (`figure_board.py:990-994`) | Gray or RGB, per-channel min and max | New |
| Reduction | Integer stride on raw, then `QImage.scaled` smooth on 8-bit (`figure_board.py:940-967`, `figure_board_panel.py:403-404`) | True area average on raw, contrast afterwards (`ZoomFigure.html:651-698,1144-1156`); bilinear or nearest only when enlarging | **No, conflict** |
| Contrast | `levels` + LUT | min, max, gamma, invert (`ZoomFigure.html:702-730`) | Partly |
| Decoration | `_decorate` into each panel | One op list drawn over everything, shared by canvas and SVG (`ZoomFigure.html:962-1001`) | No |
| Formats | PNG | PNG with pHYs, SVG, one panel, ZIP of panels | New |
| Vector | None | Hand-built SVG: panels as embedded PNG, frames, boxes, labels, bars as shapes with classes (`ZoomFigure.html:2803-2835`) | New |
| Cancel | None | Yes, no file | New |
| Failure | Recorded per well; figure still written | Throws to a message | Keep the board's |
| Ceiling | 60 Mpx | 268 Mpx (`ZoomFigure.html:2738`) | One predicate |
| Provenance | Summary and CSV | Project JSON | New sidecar |

**Verdict: own path.** Could `load_panel` return crops under synthetic ids like `A2|2`? That dodges the repeated-well
refusal, but the stride, the single plane, the uniform panels and the missing gaps remain, and `_fit` would still resample
8-bit. About 25 lines of `stream_export`'s loop are worth copying. The function is not worth calling.

**Why the stride cannot stay, measured on C2, whole-well panel, step 9:**
RMS difference between stride and area mean is 2308 raw units, about 11.6 grey levels on a 5641 to 56284 window. Robust
local noise is 572 against 273, a factor of 2.10. The board's docstring defends the stride because every surviving pixel
is a measured value (`figure_board.py:943-946`). But the same app switched its own overview to area averaging after the
user complained of structure lost when zoomed out (`targeting_display.py:922-927`, memory
`project_keyence_image_downsampled`). And the board's exported pixels are not original values anyway: they pass through
8-bit shading and a smooth scale.

**The Python path is simpler than ZF's, measured:**

| Operation | Result |
|---|---|
| Window via `tifffile` + `zarr` (`well_detection.py:279` pattern) on C2 | 612 x 612: 1 ms. 3600 x 3600: 22 ms. Whole 11264 x 11559: 175 ms, 260 MB |
| Same on an RGB Hoechst | 3600 x 3600 x 3: 56 ms. Blue plane of a whole well: 0.3 s |
| **Window out of a bundle's stored member** (ZIP compress type 0) via `tifffile.FileHandle(offset, size)` | Open 20 ms, read 60 ms, 78 MB, RSS 172 MB. **Bytes equal a whole decode** |
| `read_full_panel` on the same well (P9 A2, one colour) | 1.4 s, **peak 2290 MB** |
| `cv2.resize(float32, INTER_AREA)`, whole C2 to 1232 x 1200 | 0.15 s, RSS 348 MB |
| INTER_AREA against ZF's box table, non-integer ratio 2.25 | Max difference 0.0078 raw units, mean 0.0018 |

Read times are probably from the OS file cache; a cold read will be slower and I could not flush the cache to measure it.
Windowed bundle reads apply only to stored, uncompressed members. A fluorescence member can differ in size from the bright
field and carries an offset (P9 A2 member 10553 x 10585 x 3, bright field 10631 x 10628, offset [41, 48]), so a window must
be shifted and the slot plane selected. A schema-5 `shared` member is a separate kept file (`view_repair.py:690-691`).

**Painting and writing, measured on a worker thread, offscreen Qt, no real app:**

| Figure | Paint | PNG save | File | RSS |
|---|---|---|---|---|
| 4880 x 3640, 17.8 Mpx (the ZF example size) | 0.04 s | 0.71 s | 17.8 MB | 138 MB |
| 7746 x 7746, 60 Mpx | 0.07 s | 1.89 s | 38.4 MB | 258 MB |
| 12200 x 9100, 111 Mpx | 0.09 s | 3.5 s | 46.2 MB | 405 MB |

Content was a repeated noise tile, so PNG sizes and times will differ on real images. I did not inspect how painted text
rendered, only that painting and saving succeeded. So the 60 Mpx ceiling could rise. RGB888 at ZF's 268 Mpx is about
800 MB before encoding. Keep the one-predicate refusal and let the design pick the number. For scale, three rows of four
panels at 1200 px is 17.8 Mpx.

**SVG.** Port ZF's string builder. It needs only `QImage.save(QBuffer, "PNG")` plus base64 (measured working). `QtSvg`'s
`QSvgGenerator` imports, but it would emit painter commands and lose the `id="row1_panel1"` and `class="scalebar"`
structure that makes the file editable and that ZF's tests assert (`tests\test_zoomfigure.py:902-978`). Matplotlib's route
(`cell_spectra_figure.save`, line 3756) would re-render the panels and by default turn text to paths (inferred, not run).
The ZF example SVG is 22.9 MB against 16.7 MB for the PNG.

**Suggested shape:**
- `session\zoom_figure.py`, Qt-free: crop chain, layout, op list, scale state, plan, sidecar content. Ported from
  `computeLayout`, `figureOps`, `scaleBarFor`. This follows the app's "preview equals file by construction" rule
  (`targeting_export.plan_gated_targets`).
- `imaging\` window reader: a file or a stored bundle member, returning raw windows per channel.
- `app\zoom_figure_panel.py`: canvas, controls, and a QImage painter and SVG writer that both consume the op list.
- Load once per row, then crop. `stream_export` calls `load_panel` per panel, which would decode one well N times.


## 8. Other conflicts between ZF and the app's rules

| Topic | ZF | App | Suggested resolution |
|---|---|---|---|
| **Claim about wells** | README line 13: shared contrast "so wells stay comparable too" | A shared range makes panels commensurable as pixels, not as wells (`well_compare_dialog.py:23-27,181-209`). Tier A and B verdict from `fl_comparability` | Drop the claim. Say "brighter pixels". For experiment wells, show the verdict; for loose files, the unverified caption |
| **What gets pooled** | `contrastKey` = channels:dtype:polarity (`ZoomFigure.html:1436`), so an Actin gray and a DIC gray pool together | Never across stains (`figure_board.py:448-450`) | Key by channel identity, using `colour_display_ranges` |
| **Zeros in a range** | Ignores a zero spike (`ZoomFigure.html:732-740`) | `pooled_display_range` counts zeros | Measured on C2 (1.0% zeros): 0 to 52771 with, 6857 to 52783 without. Pass `a[a>0]`; no change to the board needed |
| **Which auto window** | Auto 0.1 to 99.9, Full range, bright-background start | Board 0.5 to 99.5, Compare 2 to 98, `fl_display_window` 0.35 to 99.65, `bf_display_window` slid floor | Six methods exist. Keep ZF's look the user likes for bright field, and name the method on screen |
| **Sparse, saturated stain** | No warning | Cell Spectra's clause: at or above 98% of ceiling is a lower bound (`cell_spectra_panel.py:182,627-634`) | Measured: P5 B1 Hoechst blue is 98.87% zeros, and 59.4% of its non-zero pixels are 65535. P9 A2: 99.6% and 18.9%. Percentile autos give about the full range (9 to 65524). Say so |
| **Deviation** | Separate contrast noted only under the histogram | Allowed and labelled; summary names the panels (`figure_board.py:490-492`, `figure_board_panel.py:1511-1517`) | List deviating rows in the export summary and sidecar |
| **Enlargement** | Allowed, bilinear default, warning with the factor, height helper | Cell Spectra refuses an upsampled stain plane (notebook:7413-7415); board claims not to enlarge (see 9) | Keep ZF's explicit warning. The user's last panel is enlarged 1.96x in the examples, so refusal would break their figure |
| **Overlay** | Shows the file's RGB as stored | `fl_composite` over the bright field. Cell Spectra's second panel is "never composited" for a scalar gradient (`cell_spectra_figure.py:2617-2620`), which is about Raman fields, not a stain | Use `fl_composite` for stain over bright field. State the opacity, as that function's docstring asks |
| **Labels** | From the file name, skipping P tokens | From experiment fields (`panel_label`, `figure_board_panel.py:1179-1196`) | Use the experiment field when a row is a well |
| **Text style** | Default "50 µm", free-form labels | User asked for capitalised words, proper units, no vertical labels | Follow the user |
| **Colours** | `#000000, #ff0000, #ffff00` frames | `docs\figures\VISUAL_SYSTEM.md` reserves `#17A81A, #2E74D9, #6A3D9A, #C0392B, #0F766E`, for the presentation deck | No collision today |


## 9. Side findings, not for this tab to fix, but the designer should know

1. **The board's summary sentence is false.** `_fit` enlarges: 100 x 100 into a 300 x 300 cell returns 300 x 300 (measured).
   The summary then prints "They are drawn at their own resolution rather than enlarged" (measured, `figure_board_panel.py:1500-1501`).
2. **The live Targeting bar can still draw from the 0.363 placeholder** when no scale is in force
   (`targeting_registration.py:629-630`, `targeting_display.py:2000`). Read in code, not exercised, and only when the user has
   turned the bar on. It is the 2026-07-29 failure on screen rather than in a file.
3. **`_calibration_ran` is dead as a gate** (6.1), and the comments and the memory note still point at it.
4. **`opencv-python-headless` is imported across `imaging\` but is not pinned** in `requirements.txt` or `pyproject.toml`.
   Presumably it arrives through another dependency (inferred).
5. **`_shaded_bytes` takes a `lut` it does not use.**
6. **Exports are not atomic** (`figure_board_panel.py:470`).


## 10. What I could not check

- Cold read speed from the E: drive, and read speed from the OneDrive folder.
- Illustrator and Inkscape opening a Python-written SVG (ZF's own README says this was not done for its SVGs either).
- PNG cost on real figure content at large sizes.
- Behaviour in the real app: not launched, by rule.
- The user's messages after 2026-10-16, because the extract stops there and covers only this project's transcripts.
- Why the current Keyence exports have no MakerNote. No Keyence project file is on E:.
- Which pixel size is right for the lyophilized wells. Still open with the user.
