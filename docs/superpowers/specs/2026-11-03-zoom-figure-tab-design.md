# Zoom Figure tab — design

Date: 2026-11-03. Operator: Herb. Status: revised after a senior-developer review, at Herb's request. Herb has said work may begin
once that review is folded in. Nothing is built yet.

Facts are tagged where it matters: **[M]** measured on Herb's files or the real code, **[R]** read in the code, **[I]** inferred.
Anything Herb did not decide is marked "my call". Evidence is in `E:\11_2_26 Date\Zoom_Figure_Tool\design_research\` (section 14).

## In one page

**What you will see**

- A **Zoom Figure** tab in the menu bar, right of Machine Learning. It keeps your work when you leave. Clicking it never swaps wells or
  opens a dialog, and it works with no experiment open.
- **A sidebar in the order you work,** with Export always pinned at the bottom and a one-line list of wells at the top. A well in trouble
  opens by itself.
- **The tool you have now is all still there:** the same boxes, frames, labels and contrast controls. Your A2, B2, C2 project opens looking
  the same.
- **One small table decides the figure.** You tick what to show (DIC, Hoechst, Merged) and choose what runs left to right:
  - **Zoom Levels:** today's look, with one row per well per ticked view, and the same boxes in every row of a well.
  - **Channels:** your 24 Oct panels, with DIC, stain and Merged as titled columns, at the zoom you pick.
- **Merged** defaults to Screen, the blend your Keyence overlays use. Brightest Wins and Stain On Top are one choice away. If Screen is hiding
  stain on a bright cell, the tab says so.
- **Channels line up before a well appears.** If automatic alignment fails, the tab offers its best guess, a **Check By Eye** view where you drag
  the stain onto the nuclei, or Use No Offset. You always see which was used.
- **Figures from saved wells start in Targeting Setup's mirror and rotation,** so P4 wells will look mirrored and rotated against your 24 Oct panels.
  Files you open directly keep the file's orientation.
- **The scale bar** fills in from a landmark fit, a well diameter you entered, or the file. Otherwise it stays off until you type a value. It always says where the
  number came from, and shows the field size that number implies.
- **Above the Export button,** up to three lines say what the export will carry: scale source, contrast, alignment.
- **Export** to TIFF at 600 dpi, PNG or SVG. Each file carries a record of how it was made, and can be reopened as a project.

**You try it at four points:** how dragging feels; a side-by-side with the HTML tool plus a real DIC and Hoechst figure, which then reaches the app you run; the
24 Oct panels; and saved wells. Each delivery reaches your app only when you say so.

**I test it myself first.** Harnesses let me press every control by its label, read back which pixels each panel shows, compare exports with the HTML tool, and look at
pictures of the tab, before you ever see it (section 9).

**Not in this build:** a Merged chain with DIC and stain panels added at its end, Raman spots on figures, before-Raman and after-Raman channels in one Merged panel, and
splitting a finished overlay back into channels.

## 1. Why

Herb, 2026-11-03: "I love the zoom figure tool you created, is there any way to add this tool/functionality into the Raman explorer app as its own tab just like how
"Targeting Setup" and "Explore" are their own tabs? Also I want to make sure this works on multichannel overlay images too."

The tool is `ZoomFigure.html`, a standalone browser page: rows of images, nested zoom panels with draggable boxes, black, red and yellow frames, a label, a scale bar, PNG and SVG
export. Herb loves how it feels, so that feel is a requirement.

It cannot do what Herb's data needs, because a row is exactly one file **[R]**. It cannot merge files, recolour a channel, or put a channel beside a merge. Herb's current wells are separate
files per channel that do not line up, and it has no alignment. It refuses compressed TIFFs, which some of Herb's stitched overlays are. Merged RGB opens with a colour cast **[M]**.

Herb has asked for this kind of figure before. On 2026-10-24 a one-off script outside the app made "DIC then FL then merged" panels, in whole-well and zoomed versions, at TIFF 600 dpi.

## 2. Goals

1. **Its own tab** in the same menu bar as Targeting Setup and Explore.
2. **Everything Herb loves still works** and feels the same.
3. **Merged or any single channel,** in today's layout and in the 24 Oct channels-left-to-right form.
4. **Three ways in:** separate channel files, finished overlay TIFFs, and wells in a saved experiment.
5. **Channels line up,** and the figure says how each was set.
6. **A figure from a saved well starts in Targeting Setup's orientation.**
7. **A scale bar never has an unstated basis.**
8. **A figure can be defended two years later:** how each panel was made is recorded in the file.
9. **Large files stay usable:** up to 1.2 GB on a USB drive at about 50 to 120 MB/s **[M]**.
10. **The builder can evaluate the software unaided,** by harnesses that act as an operator and look at the output (section 9).

## 3. Non-goals for this build

- **A Merged zoom chain with DIC and stain panels added at its end** (layout 3 on the sheet). Herb did not pick it.
- **Before-Raman and after-Raman channels in one Merged panel.** Herb's decision. Choosing each set in its own Add Files press keeps them apart.
- **Raman spots, cell outlines or targets on a figure.** My call.
- **Splitting a finished overlay into channels.** Only exact on raw tiles **[M]**, so never offered.
- **Changing the Figure Board or retiring the HTML tool.** My call. After Herb has used the tab on real figures, ask once whether the Figure Board is still wanted, and agree when the HTML stops getting fixes.
- **Writing anything back to a well.**
- **Quantification.** A figure shows brighter pixels. It does not measure stains or compare wells.
- **Rotation between images of one well, or sub-pixel registration.** Tile scatter of 0.3 to 2.6 px **[M]** is larger than a pixel, so sub-pixel would claim precision the estimator lacks.
- **Multi-page stacks, and flip or rotate controls in the tab.**

## 4. What would make this a failure even if it technically works

- A merged panel with the stain beside the nuclei and nothing saying so.
- A cell whose nucleus is hidden in Merged, with nothing saying so.
- A scale bar whose number came from a default, a placeholder or the previous image.
- Dragging a box feels worse than the HTML tool.
- Clicking the tab swaps wells, asks to save, or offers to create an experiment.
- A figure edit marks a well unsaved, or a well's saved data changes because of a figure.
- A control exists but Herb cannot find it. This is Herb's most repeated catch.
- The preview and the export disagree.
- A figure from a saved well is mirrored the wrong way against Targeting Setup.
- An open image blocks a well save or a re-export (`WinError 5` **[M]**).
- A pop-up where a panel would do.
- Green tests over a feature that does not work, which is how the app's harness came to exist.

## 5. Decisions

### Herb's, 2026-11-03

| Question | Herb's answer |
|---|---|
| Layouts | "I need to be able to do either merged or single channel." |
| The 24 Oct form, DIC, Hoechst and Merged left to right | In this build |
| How Merged looks by default | Screen over DIC, changeable for each figure |
| Where a scale bar gets its pixel size | Measured, file or typed. The source is shown and saved with the figure, and a typed value never reaches the well |
| What gets opened | Separate channel files, wells in a saved experiment, and finished overlay TIFFs |
| A figure from a saved well matches | Targeting Setup, even though the same well opened as a loose file looks different |
| After-Raman channels | Keep separate from before-Raman channels for now |
| Evaluation | The design includes harnesses for the builder to evaluate the software effectively |

### My calls, for Herb to check

The ones that shape the model:

1. **Rebuild in Python and Qt,** not embedding the page (section 8.1), with a stop-and-return feel check first.
2. **One table, not a row list.** You tick views for the whole figure. **What this loses:** A2 as Merged and B2 as DIC alone in one figure. Two figures do that.
3. **One definition of Merged per figure.** A with-DIC and a without-DIC Merged are two figures.
4. **Rows of one well always share boxes.** For two regions of one well, add the file again, as today.
5. **Add Files always adds, grouping only the files chosen together.** New starts over, as one undo step.
6. **Orientation is taken when a saved well joins the figure,** and stored with it. If Targeting Setup's view later changes, one note offers **Use Current View**. Herb's decision was "matches Targeting Setup"; this read of it means a published figure cannot change its picture by itself.
7. **Nothing is placed until its pass and its alignment have both ended,** so a Merged panel is never half right.
8. **Three deliveries into the app Herb runs,** not one at the end.

The others:

9. Named **Zoom Figure**, right of Machine Learning, Alt+Z. Not bound to a well.
10. On this tab, the floppy and Ctrl+S save the figure, and the tooltip says so. Otherwise a habitual Ctrl+S would rewrite a well's bundle and leave the figure unsaved.
11. **Use Same Contrast stays on by default, and the tool's Auto rule is unchanged.** Stains share by name. The per-panel DIC stretch on 24 Oct was an earlier session's choice, not Herb's.
12. A saved offset of exactly 0, 0 is checked by the aligner, not trusted (section 6).
13. **A figure showing a not-aligned channel beside anything else of its well refuses to export until Herb chooses.** Use No Offset is allowed, and is stated first in the legend.
14. A finished overlay is always its own well, because stitched exports are not pixel-aligned with their siblings.
15. A well-diameter scale counts as Measured, with its source named. A typed pixel size stays on its well, and **Use For All Wells** applies it once.
16. Adds TIFF, tagged sRGB, with no alpha in any raster format. Each export carries its record inside the file, with no sidecar. Metadata can be lost when a TIFF passes through other programs, so keep the original export.
17. Closing the app asks about an unsaved figure, and recovery copies protect hand-placed work.
18. A figure reads a well's last save from disk, never the live unsaved state.
19. `session_incremental.py:228`, the well save's final replace, retries briefly. A save must not fail because a figure is reading that bundle. This is the one change to save code.
20. Old projects open and look the same. Saving one goes to Save As, so the HTML keeps its copy.

## 6. What the data looks like

Builders must design around these. Measured on 2026-11-03 unless marked.

**The app runs on `C:\Python314`, not `.venv`** **[M]**. They differ: OpenCV 4.13 against 5.0, imagecodecs 2026.5.10 against 2026.6.26. The display is 2560x1600 at 150%, 1707x1067 logical, on a 24-thread, 68 GB machine. Windows is in dark mode.

**Current exports are one file per channel.** All 40 Keyence files on E: are uncompressed tiled BigTIFF, uint16, one page, no pixel size: gray DIC, plus RGB Hoechst with only blue filled. No file named overlay exists on E:. Slide 5 of `Committee Meeting 2026.pdf` plans 2 channels before Raman and 3 after.

**Size does not identify a file.** 33 of those 40 share an exact byte size with another file **[M]**, because size follows the tile grid. So identity is path, size and modified time for a quick check, plus a SHA-256.

**Sibling files do not share a canvas.** All 18 stitched pairs differ in size, and sizes do not predict the offset.

| Pair (`(dx, dy)` in the `shift_plane_to_bf` convention) | Sizes, rows x columns | Offset | Tiles agreeing |
|---|---|---|---|
| P5 B1 Actin file / Hoechst | 11214x11043, 11167x11014 | (29, 23) | 27 of 28 |
| P5 B2 P21 DIC / Hoechst | 11290x11079, 11168x11016 | (51, 49) | 28 of 28 |
| P4 A1 DIC / Hoechst | 8953x10229, 8913x10164 | (68, 31), saved value matches | 17 of 21 |
| Well A1 40x, stain larger than bright field | 11544x11490, 11600x11535 | (-41, -40), saved value matches | 28 of 36 |
| P4 F1 | 8922x8048, 8912x8008 | refused, 5 of 12 at (41, -3) | failure path |
| P4 D1, 3.3% size difference | 9216x10199, 8908x10088 | refused, 6 of 13 at (63, 150) | failure path |
| LaminB1 bright field / each colour, same size | 1485x1981 | (2, -2) | |

**A refused alignment still returns its best offset** (`fl_autoalign.py:157-160`) **[R]**. On P4 F1 and D1 that offset looks right by eye (`F1_design_contrast.png`), though that is a reviewer's judgement on 4 windows per well. Tile scatter is 0.3 to 2.6 px on accepted pairs: that is scatter, not proof of accuracy.

**A saved offset of 0, 0 may mean nothing.** 31 of 42 saved stain entries hold 0, 0 **[M]**, including `Experiment Not Aligned Images` A1, whose same Hoechst file is saved as (-41, -40) in `Well A1 40x 10_16_26`.

**Three kinds of merge exist in Herb's own work.**

| Merge | Where | Formula |
|---|---|---|
| Screen | Keyence overlays, 24 Oct panels | `1 - (1 - a)(1 - b)`. RMS 0.6 counts on 5 raw tiles; additive is 739 to 2098 |
| Brightest wins | Slide 4 merges, no DIC, nuclei in red | per-plane max |
| Stain on top | Targeting Setup canvas | alpha from intensity times a per-colour opacity, default 70, stacked Blue, Green, Red |

B minus R is not the stain: RMS 2099 against 2.7 for inverse screen. A memory note and two code comments have this wrong.

**Screen hides stain on real wells.** The share of Hoechst pixels reading nearly white in Merged **[M]**: P5 B1 2.1%, P5 B2 3.3%, P4 A1 9.0%, P4 C3 9.7%, P9 C3 10.2%, P9 A2 23.7%. Brightest Wins is worse, at 5.6 to 38.0%. Stain On Top is 0. Some of this is debris. Sheet 2, which Herb chose from, was the best case (`F1_design_contrast.png` shows the opposite).

**Sparse stains dim when reduced.** The median nucleus peak under Auto, whole well, at 1200, 400 and 300 px tall: P5 B1 1.00, 0.45, 0.30; P9 C3 0.79, 0.43, 0.34 **[M]**. So a small preview is much dimmer than its export. Across wells at one height the effect is small on nuclei (at most 1.08x) but follows passage, and spots smaller than a block would fall with the factor squared **[I]**.

**Targeting Setup's orientation.** Saved in `manifest["display"]` as `view_flip_h`, `view_flip_v`, `view_rot`, on 61 of 61 `.rexp` wells **[M]**: identity 50, flip_h + 270 on 8 (6 P4 wells plus P9 A2 and C3), flip_v + 90 on 2, flip_h + 90 on 1. The canvas shifts a stain in data coordinates, applies mirror and flip, then turns clockwise. In numpy: flips, then `np.rot90(k=-rot // 90)`. Checked on all 16 orientations against pyqtgraph built the same way: correlation 0.999 or better against 0.46 at best for any other **[M]**. flip_h + 270 and flip_v + 90 are the same picture.

**Other layouts seen,** with test paths in `overlays_on_disk.md` section 11: RGB with R==G==B; merged with R==G; merged with all planes different; uint8 beside uint16 in one set; float32; LZW and Deflate strips; one tile larger than its image; a thumbnail on page 1; a 19-page Z stack; stains at 1/3 and 2/3 of their bright field's resolution. "Empty" colour planes can hold saturated hot pixels, so a max across planes is unsafe.

**File names do not say what a file is.** `P5_10_27_26_B1_Actin_Positive_Control.tif` is a transmitted-light image. `B2` appears in both `B2_lyophilized` and `B2_P21_PC`.

**October Hoechst exports** are 98.7 to 99.9% exact zero, with up to 64% of the rest saturated. The 1 Oct export of the same stain, with LUT Off in its `.ktf`, is 1.05% zero. The cause is inferred, not known. Values run continuously from 1, which fits a raised black level. No setting in the tab can undo this. The tool's Auto copes, since it drops the zero spike: `P9 A2` 1 to 65535, `P5 B1` 6 to 65535 **[M]**.

**Saved experiments** hold the full-resolution originals and offsets. In `.rexp` wells all 52 image members are STORED, and a window reads in place in 5 to 107 ms **[M]**. Schema 5 wells point at `captures/`. Schema 3 wells have no `fluorescence_channels`. Every saved colour is Blue, and all 77 saved entries have `rot` 0. Stain names vary: blank 35, `Hoechst` 7, `Hoechst ` 1, and `Live/Dead`, `Live & Dead`, `Live&Dead`.

## 7. Behaviour

Labels are the intended wording: Title Case, spelled out, no ellipsis, "Color" as the app spells it. **Saved** is used only for the project. In this document **orientation** means a well's mirror, flip and turn, and **view** means what a panel shows.

**The tool wins where hands and eyes are:** canvas, drag, hover overlay, section names and order, density, fold headers. **The app wins on words and furniture:** Title Case, no dots, Segoe UI in the sidebar, dialogs, accent and amber tokens. Figure text stays Arial. Base the QSS on `#exp_root`. Start the sidebar about 360 px wide.

### 7.1 The tab

- `&Zoom Figure` in the menu bar, right of Machine Learning.
- It is built once on first visit and keeps its work. Clicking it never blocks or opens a dialog. It works with no experiment or image open.
- Entering the tab checks, off the GUI thread, each saved well's offset and orientation against its manifest.
- The empty page names Add Files and Add Saved Wells.

### 7.2 The screen

The left column follows the order the work is done, as Herb asked for Targeting Setup on 2026-10-16.

```
Zoom Figure                    Undo  Redo         <- pinned, never scrolls
New   Open   Save          Project Not Saved
Add Files   Add Saved Wells
----------------------------------------
Wells                                             <- scrolls from here
 > B1  DIC, Hoechst       Aligned
 > B2  DIC, Hoechst       From Experiment
 v F1  DIC, Hoechst       Could Not Align
     DIC      [gray]  Reference
     Hoechst  [blue]  Could Not Align
     Try 41, -3   Check By Eye   Use No Offset
----------------------------------------
Left To Right   [Zoom Levels] [Channels]
Zoom Level      [Whole Image v]                   <- Channels only
            Show   In Merged
DIC          [ ]      [x]
Hoechst      [ ]      [x]
Merged       [x]
Blend           [Screen (Keyence) v]
----------------------------------------
v Boxes
v Contrast     Hoechst 1 To 65535, Shared By 6
> Scale Bar    None On 6 Wells
> Style
> Export Options
===== pinned, never scrolls =====
Not Ready: F1 Alignment              [Show F1]
Scale: A2 Typed 0.5895 um/px, Whole Image 6.8 x 6.6 mm
Contrast: Hoechst Same In All Wells, Gamma 1
Last Export 14:32, Changed Since   [Show In Folder]
[Export TIFF]   [PNG]   [SVG]
```

- **Always visible:** Undo, Redo, New, Open, Save with state, the Add buttons, one line per well with its state, Left To Right, the table, Blend, the export check and Export.
- **Only when needed:** role, name, Move To and Remove in the selected well's opened block; Treat As Same Field; Zoom Level and titles in Channels; relink; Recover.
- **Folded but named:** every section header carries its state, so a folded section still gives the answer. A fold opens when it holds something Herb must act on. Fold state is remembered. No generic Advanced box.
- **Explanations go in tooltips.** Standing text is state, not advice. One amber note per cause.
- **Export Check** is at most three lines from one `figure_status` function: scale, contrast, alignment. Amber only for Typed, None, gamma not 1, a range that differs across one stain, Best Match or No Offset. It repeats in the done message.
- **A reading strip above the canvas** shows `Reading B1 Hoechst, 340 Of 761 MB, About 5 s Left, File 2 Of 4` with Cancel, with a gray placeholder where the well will land. Chips on panels, on screen only, say `Hoechst Not Aligned`, and pressing one jumps to the well. A word in the status bar says when a panel on screen has only overview pixels.
- **Preview Size:** Fit Window or Export Pixels, with the canvas scrolling, because a small preview of a sparse stain is much dimmer than its export. **Fit Whole Figure** is a canvas-only tick for a tall Channels figure.
- Pressing a single-channel panel selects that channel's contrast tab. Pressing Merged leaves the tab where it was.

### 7.3 Wells and channels

A **well** is one well or field: one or more channels on one frame. A **channel** is one plane from one file. A **Finished Overlay** is one well holding one 3-plane picture.

| Channel field | Meaning |
|---|---|
| Name | Editable. See below |
| Role | **Bright Field Or DIC**, **Stain** or **Finished Overlay** |
| Color | Stain: inline swatches, Blue, Green, Red, Magenta, Cyan, Yellow, White, no dialog. Drawn in its color in a single-stain panel too |
| File identity | Path, size, modified time, SHA-256, plane |
| Offset | `(dx, dy)` in reference pixels, how it was set, and the aligner's result beside it |

**The reference** is the well's Bright Field Or DIC channel when it has one, else its first channel. The pixel under reference `(x, y)` is file pixel `(x - dx, y - dy)`, as in `fl_slots.shift_plane_to_bf`. It never changes frame. So a DIC cannot be moved into a stain-only well. **Combine** moves the stains the other way.

**Names.** Bright Field Or DIC: the experiment's name or what Herb typed, else a file-name word (DIC, Bright Field, BF), else DIC. A gray file's name never comes from a word like Actin. Stain: the experiment's stripped name or what Herb typed, else a known stain word in the file name, which beats other words (`B1_Actin_PC_Hoechst` is Hoechst), else the color name. A rename that changes a contrast group says so in one line.

**Add Files** always adds, and marks the project unsaved. A drop on the tab goes the same way, except that a dropped project opens as a project. Grouping looks only at the files chosen together, so a file added again starts a new well.

- **A group** is the files in one folder with one well token (contract section 17). With no token, a shared name prefix that ends at `_`, `-` or a space and is at least 4 characters. Otherwise each file stands alone.
- **Nothing is placed until every pass and alignment in the group has ended.** It is then placed in selection order, gray first, as one history step. New and Open drop any pending entries.
- **Inside a group:** each gray file, including RGB with R==G==B, starts its own well. Each stain joins the gray file with the longest common name prefix, then suffix. So `B2_P21_PC_Hoechst` joins `B2_P21_PC_DIC`, not `B2_lyophilized`. Stains with no gray file make one stain-only well. A Finished Overlay stands alone.
- A file exactly matching a channel with a missing file, by name, size and hash, fills it instead of adding.

**Combine.** Targeting Setup has one Add button per channel, so Herb may add files one at a time. After placement, when a stain-only well and a DIC-only well share a folder and a token or name prefix, one line appears at that well: **Hoechst Belongs With B1 DIC?** with **Combine**. **Changed 2026-11-04, for Herb to see:** two wells with one label are told apart in every sentence, offer and Show button by their number, as the tool's `rowName` adds the row, so with both wells labelled B1 the line reads **Hoechst Belongs With B1 (Well 1) DIC?**. It only offers, so before-Raman and after-Raman sets stay apart. A file can also be dropped on a well line.

**Move To** moves a channel to another well or **New Well**, runs the aligner, and delivers one history step. A move clears a hand-set offset. An emptied well goes. Moving onto a Finished Overlay refuses with a sentence. **Remove** works the same way, and removing a reference refuses while others remain. Gray channels move between Bright Field Or DIC and Stain. A gray stain takes the next unused of Blue, Green, Red.

**Add Saved Wells** shows the plate in place of a list: `_PlateWidget` in its compare mode, click to toggle, because Herb rejected Ctrl-click and already knows this. An experiment chooser sits above it, with the open one first. Pressing Add Saved Wells again folds it. Check it fits the sidebar: its minimum width is 380 px.

**What a file is** comes from the one streaming pass that reads every tile, not a sample. A sample calls `B2_P21 Hoechst` empty **[M]**. Role, plane and color are written once at placement. A pass never changes them.

| The file is | Treated as |
|---|---|
| Gray, or RGB with R==G==B | Bright Field Or DIC |
| RGB with one plane holding at least 95% of the sum (a starting value) | Stain, that plane, colored from it |
| RGB otherwise | Finished Overlay |
| All zero | Empty, said in a sentence |

**Canvas rules** follow the app, through `fl_size_fit`, `canvas_needs_confirmation` and `size_refusal_text`. Within 2% per axis is the same field. Up to 10% per axis, an inline **Treat As Same Field** is offered and recorded. Otherwise the file is refused with the sizes stated.

**Saved wells** come from `.rexp` experiments, through a new pure `session/saved_well.py` that plans a well (frame, origin, per-channel source, plane, offset, scale, orientation) and reads no pixels. **Pixels come from the window reader,** because the existing helpers crop before the offset and decode whole files **[R]**.

- **Frame:** `H, W = manifest bright_field.shape[:2]`. Rows first.
- **Crop wells:** the recorded shape differs from the file's. A file rectangle is the mapped box plus the floored origin. (0, 0) is accepted only from `crop_origin`, because a comparison record defaults to it **[R]**. No usable origin, or one running off the file, is **refused**: otherwise the wrong cells appear under that well's name. The origin applies per color, as `_colour_is_the_well` decides; a stored member needs a form taking a shape.
- **Schema 3 wells:** offset from `manifest["fluorescence"].get("offset")`, `ch0` means no name, plane from the pass.
- Non-zero `rot`, deflated members and lower-resolution stains are refused with a sentence until they are built. An empty well shows its reason. A file missing from the experiment says so, never "no fluorescence".
- Kept files: verify the hash when a well joins and on project open, and only a size check per job. Never call `session_io.read_session`.

### 7.4 Alignment

**A channel's offset lives in the figure like its color.** It is measured before placement and stored with how it was set and both file hashes. There is no separate results store. A job that delivers later (Align Again, Move To, Combine, Treat As Same Field) arrives as one history step, or is dropped if its files no longer match.

| State | Set by | Export |
|---|---|---|
| **Reference** | The frame others align to | Fine |
| **Aligned: 29, 23 px (27 Of 28 Regions)** | `estimate_fl_offset` returned `ok` | Fine |
| **From Experiment: 68, 31 px** | A non-zero saved offset, not re-measured unless asked | Fine |
| **Set By Hand: 12, -4 px** | Typed or dragged. The aligner's number stays beside it for the legend | Fine |
| **Best Match: 41, -3 px (5 Of 12 Regions)** | Herb pressed Try on a refused result | Fine, amber |
| **No Offset: Not Aligned** | Herb pressed Use No Offset | Fine, amber, first in the legend |
| **No Offset: Same File Size** | Stains with no DIC, same size. They usually are registered (LaminB1 within 1 px **[M]**) | Fine, amber |
| **Could Not Align** | The aligner refused, with its reason | Refuses |
| **Not Checked** | The aligner could not run: stains with no DIC and different sizes, or a changed file | Refuses |

- A saved offset of exactly 0, 0 runs the aligner like a file opened directly. Nothing is written back.
- **On Could Not Align** the well opens by itself and shows, in this order: **Try 41, -3** (only when an offset exists and it is not at the search limit), **Check By Eye**, **Use No Offset**. Every stain line also has a small **Adjust**, which opens Check By Eye.
- **Check By Eye** replaces the figure on the canvas with 4 windows of that well at 1:1 or 2:1, picked where the stain has signal, showing the stain as an outline with a dark edge. **2:1 is one file pixel to two of the screen. Changed 2026-11-04, for Herb to see:** the approved mock's button read 1:2 and meant the other way, a reduction with 2 file pixels to one of the screen. What was built is the enlargement, where nucleoli and nucleus edges can be read and an arrow's step shows, so the behaviour stays and the button says 2:1. The wide look of the mock would be a third button, on his word. Drag moves the stain, arrow keys nudge it by 1 px or 10 with Shift, and Done returns. The two number fields are there too. It is on screen only, never exported. **Changed 2026-11-04, for Herb to see:** a stain moved and not Done counts at the close, whose question says so, and any save presses Done first, since a save takes what is on the screen. Open and Recover Figure ask about it too, and an export leaves it out and says so. A reviewer found the outline the easiest to judge, because it stayed visible on bright cells. **Hold To Hide** on a stain line hides it in Merged while pressed, with no state and no unsaved mark.
- **Align Again** on `ok` is one history step, so undo returns the old number. A refused re-run changes nothing and only reports the refusal.
- **One predicate** drives the note and the export handler: anything being exported that draws a channel at Could Not Align or Not Checked in a Merged panel, or next to any other channel of its well. A disabled button is not a refusal in this app, so the footer says `Not Ready: F1 Alignment` with **Show F1** as the primary action.
- The search limit is `min(256, tile / 3)` px.
- A changed saved offset since the figure was made gets one note with both numbers on entering the tab. The figure keeps its number, so it stays reproducible.

### 7.5 Orientation (Herb's decision)

A saved well takes `view_flip_h`, `view_flip_v` and `view_rot` from its manifest when it joins the figure, and stores them. A file opened directly is identity. No keys, or an unparseable value, means identity, and the legend says so.

**Boxes are stored in the on-screen frame, so all ported geometry runs unchanged.** One function maps an on-screen rectangle to a file window. For well frame `W, H` and on-screen box `(x, y, w, h)`:

| `rot` | Rectangle before flips |
|---|---|
| 0 | `(x, y, w, h)` |
| 90 | `(y, H - x - w, h, w)` |
| 180 | `(W - x - w, H - y - h, w, h)` |
| 270 | `(W - y - h, x, h, w)` |

Then `if flip_h: rx = W - rx - rw`, and `if flip_v: ry = H - ry - rh`. Add the origin. The channel window is `(rx - dx, ry - dy, rw, rh)`, read at the output size swapped for 90 and 270. Flips, then the clockwise turn, apply to values and coverage before blending. This inverse had 0 mismatches of 3200 against the forward array transform **[M]**. Undoing in forward order is a tempting mistake that fails on exactly Herb's three non-identity orientations.

- If the well's saved orientation differs later, one note: **A2's View Changed In Targeting Setup**, with **Use Current View**, which converts the boxes as one history step. So the figure never changes its picture by itself.
- When a figure mixes pictures, for example the P9 24 Oct set, where D3 is identity, one note names the well. Show Herb this set before checkpoint 3.
- **"Matches" means orientation and crop.** The default blend is Screen, not the canvas's stain over bright field.
- The scale bar is unaffected. The legend states orientation for every saved well.

### 7.6 The table and the two layouts

**A figure is wells by views by zoom levels.** You tick what to show and choose what runs left to right. This replaces a row list, a column list and per-row choices, with their rules.

- **The table** has one row per kind: Bright Field Or DIC, each stain under its contrast key, then Merged. **Show** ticks are remembered per layout, defaulting to Merged only for Zoom Levels and everything for Channels. A figure with no multichannel well ticks its one kind and has no Merged row. The last ticked Show cannot be unticked.
- A Finished Overlay's view is Merged. Its other cells are blank.
- Table order is figure order, and is adjustable. Wells list order is row order, and is the contrast "first" order in both layouts.
- **Boxes follow the well.** All rows of a well share one zoom chain, stored by id, not aliased, because undo and project save are JSON **[M]**. **Panels** sets the number of zoom levels, figure-wide.
- **Copy Box Sizes** copies to distinct chains other than the source's, names them, and says why when there are none.
- A blank cell (no such channel in that well) draws no image, frame or box, and one note names the wells.

**Zoom Levels** is today's figure: one row per well per ticked view, with columns as zoom levels. For a gray figure this is byte-identical to today's layout arithmetic.

**Channels** is the 24 Oct form: one row per well, with one titled column per ticked view.

- **Zoom Level** picks one level for every panel: Whole Image, Box 1, Box 2, each shown with its frame color swatch. It clamps when Panels goes down. Export at Whole Image and at Box 1 to get the two 24 Oct versions from the same boxes.
- **Show Next Box** is one tick, on by default at Whole Image, drawing the next level's box on each row's first filled cell, as 24 Oct did. To move boxes, switch to Zoom Levels, which is one click. A press here selects the row and channel only. Dragging can come later if Herb asks.
- **Panel rectangles.** Each panel has a `cell` and an `img`. Column width is the largest image width over all rows, the same for every column. `img` has height H and the tool's width for that crop, centered. **Reads, boxes, frame, label, bar length, fits, enlargement and single-panel export all use `img`.** Titles center on the cell.
- **Column titles** are edited in the table, default to the channel name, and shrink to fit. **Row Label** is Left Of Row, turned sideways, by default, as on 24 Oct, or Inside First Panel. Text ops gain a rotate field. SVG gets classes `coltitle` and `rowlabel`.
- **Scale Bar On** defaults to each row's first filled cell, as on 24 Oct, with **one length for all rows,** from the median row unless typed. On 24 Oct's wells at Whole Image the automatic length would otherwise be 2 mm on some rows and 1 mm on others **[M]**.
- Frames use the first frame color. Panel 1's Whole or Square stays. Square has the 24 Oct shape but not its region. Show Herb.
- The enlargement table covers shown cells only: one row per well, one column per view.
- Reads are deduplicated by cache key. A Merged panel keeps its overview composite until all its channels have exact pixels, then swaps once.
- Blank-column and missing-channel rules use the row's first filled cell for the box, bar and any inside label.

**Labels in both layouts.** One well in the figure: the view name when it has several rows, otherwise the well id. Several wells: well id plus view name when a well has several rows, otherwise the well id. An edited label never changes by itself. **Outline** is on for label and bar in new figures with a stain, because a white label on bright DIC is 1.33:1 **[M]**. Old projects stay as they were, and frame defaults do not change. The tool's one-click hint extends to boxes that are hard to see.

### 7.7 Merged

- **In Merged** has one tick per kind across the figure, keyed as in section 7.8. Each well uses its first Bright Field Or DIC channel. All are ticked by default.
- **Blend** is figure-wide, defaulting to **Screen (Keyence)**. The others are **Brightest Wins** and **Stain On Top**.
- With `g` the gray, or black when off, `v` a channel's value after contrast and gamma, and `c` its color, each in 0 to 1, starting from `out = g`, for each ticked stain:
  - Screen: `out = 1 - (1 - out)(1 - v c)`.
  - Brightest Wins: `out = max(out, v c)`, per color plane.
  - Stain On Top: `out = out (1 - v) + c v`, in channel order, at full opacity. The Targeting canvas defaults to 70, so this differs on purpose.
- **Hidden stain.** From the composited panel, compute the share of stain pixels at `v >= 0.25` that read nearly gray. Above 5% (a starting value), when that stain's own panel is not in the figure for that well, Export Check says `P9 A2: Up To 24% Of Hoechst Reads As White In A Merged Panel` with **Use Stain On Top**. The number is the largest of the well's Merged panels at export size, since a pooled one moved with the boxes and could go silent, and the words say so because the whole frame can read far less. It goes in the legend.
- **Coverage.** The reader never clamps a window. It intersects it with the file, pads, and returns values plus a coverage plane. Raw values average over covered pixels only, contrast applies, then `v` is multiplied by coverage. So outside a file the stain contributes nothing. **This replaces the tool's read clamp,** which would shift or smear a window hanging off the file.
- **`channel_merge` is one function serving preview and export.** The float formula is the definition, and a test on real panels bounds any faster route at 1 level. The route to try first: product form per color plane, contrast through a 16-bit table, `cv2` for the arithmetic, 3 threads, and a cached product of the other channels during a contrast drag. A reviewer timed 60 ms for all channels and 23 ms for one contrast tick at 2 Mpx with 4 layers and gamma, on synthetic data, against 247 ms for naive numpy. An 8-bit 256x256 table makes Screen depend on stain order, so do not use it.
- Default stain colors are the app's: Blue (40, 90, 255), Green (0, 220, 0), Red (255, 40, 40).

### 7.8 Contrast

- **Contrast belongs to the channel.** The R, G, B tabs become one tab per channel, marked with its color. A channel's contrast applies wherever it appears, so its Merged and single views always agree. Levels are absolute raw values, allowed to differ in bit depth.
- **Starting values are the tool's own,** per channel: Auto (0.1 to 99.9 percent, zero spike dropped), the bright-background rule, Full Range, and the auto and full state machine in `zoomfigure_contract.md` sections 13 to 15.
- **Use Same Contrast stays on by default.** The check box applies to the selected channel's group and lists who is in it. Keys: Bright Field Or DIC by role, data type and polarity; Stain by name, with case, spaces and punctuation folded, else color, plus data type and polarity; Finished Overlay by `3:<dtype>`. Pooling works on distinct channels, each counted once.
- **A Finished Overlay keeps three-valued min and max and Link,** with its R, G, B tabs. A new open sets Link on, which avoids the colour cast.
- **Gamma** stays for all channels, and any value other than 1 on a stain is amber in Export Check and stated in the legend. **Invert** is for gray channels only. A file whose TIFF says MinIsWhite is corrected and noted.
- **One predicate on resolved values:** do panels of one stain in this figure match on min, max and gamma? If not, Export Check names wells and values. Also flag a stain whose exact-zero share differs by 50 points across wells: `These Wells' Hoechst Files Differ: A1 1% Zero, B1 99% Zero`.
- **The Hoechst finding.** When a stain is above 90% exact zero, the Contrast section shows numbers only: `98.9% Exact Zero, 59% Of Signal At Maximum`. No cause and no advice on screen. The legend starts with: values are as exported, this tool applied no threshold, and brightness cannot be compared between wells.
- **Drawn At Full Color: 64% Of Signal** sits beside Min and Max, computed from the histogram and independent of the preview, because a small preview understates it.
- **Reduction.** One amber line when rows sharing contrast differ in reduction factor by more than 10%. Each panel's factor goes in the record.
- **Use Contrast From Project** copies stain levels by key from a chosen project, and the legend names it, for P4 and P9 as separate figures on one brightness, as on 24 Oct.
- The README's claim that shared contrast keeps "wells comparable" does not move across. A shared range makes panels comparable as pixels.

**Known visible effect.** Hoechst Auto is about the full range, so the median stained pixel shows at 100% on P5 B1, 41% on P4 A1 and 20% on P9 A2 **[M]**. Those wells open dimmer than the P5 wells on the sheets. I kept it, because a median-pixel top needs real thresholding on stains with a background. Show these two at checkpoint 3.

### 7.9 Scale bar

| State | Filled | Rule |
|---|---|---|
| **Measured** | Automatically | `manifest_measurement_scale` with source `landmark_fit`, `capture_landmark_fit` (named as measured in that well) or `well_geometry` (named as the well diameter entered) |
| **From File** | Automatically | `image_metadata` from a manifest, or BioTek XML via `scale_from_tiff` |
| **Typed** | Never by itself | Plain text. **Use Last Value** and **Use For All Wells** are buttons, recorded as such. Later wells do not inherit it |
| **None** | | No bar, and the reason is shown |

- **Beside every scale, show what it implies:** `Whole Image 6.8 x 6.6 mm`. So a wrong number can be caught at a glance by anyone who knows the well's size.
- Filter by that explicit list. `objective`, or an unrecorded source returning `(value, None)`, gets None with a short reason. Pass `capture_fit` as the number, and take the name from `capture_fit_for_bundle`'s `measured_in`.
- Also never used: `pixel_size_um`, `PIXEL_SIZE_DEFAULT_UM`, the hidden widget, `captures[id].um_per_px`. No value is hard-coded anywhere.
- E: wells start at None until a value is typed or a landmark fit exists **[M]**.
- A typed value is stored only in the figure. It must never reach `um_per_px`, `fit_um_per_px`, `image_um_per_px`, `pixel_size_um`, `captures` or `SCALE_SOURCE_WORDS`.
- A typed value differing from a fit on record by more than 2% shows both numbers in amber. No extra click. Honest fits agree to 1% **[R]**.
- A typed length rounding more than 2% off gets one message. The drawn length is in the record: `243 px = 50.0 um`.
- A version 1 project's pixel size loads as Typed, with a note that it came from the old project, and the bar does not change.

### 7.10 Export

- **Export TIFF** (RGB, 8-bit, no alpha, LZW, sRGB tag), **PNG** (RGB, no alpha, sRGB), **SVG** (hand-built as today, with classes `box`, `frame`, `scalebar`, `label`, `scaletext`, and width and height in physical units, so a layout program sizes it right; live Arial, no embedded fonts). No CMYK: it is the editing and submission set, and conversion is the journal's. Per-panel buttons and the zip stay, with no dialog per panel and a counter.
- DPI defaults to 600. **Printed 207 x 154 mm, Label 10 pt, Bar Text 13 pt** is a readout. A **Figure Width** field solves for panel height.
- Pixels come from disk at final size, never from the preview pyramid: area average on raw values, then contrast, then blend.
- Names carry the well ids, and `_whole` or `_box1` in Channels. Nothing is silently overwritten.
- Exports run on a worker with progress and a real **Cancel**, to a temp file then replace. A deep copy of state is taken in the same tick as the request.
- The enlargement warning stays. The 268 Mpx refusal stays for now, as one predicate. Memory is the real limit **[M]**.
- When done, the footer shows `Last Export 14:32`, the name and **Show In Folder**, through `targeting_common.reveal_in_file_manager`. Any later edit turns it to **Changed Since Export**.

**The record.** A reviewer asking two years later how panel C was made must get an answer from the file itself. Herb said on 2026-08-05 to ask how processing is recorded for accountability and tracing.

- **Serialize the deep copy the export already takes:** project JSON plus a per-panel table (channel, file, rectangle in file pixels, output size, resampling, factor), every source hash, app commit with `-dirty`, numpy, cv2, tifffile, Pillow and Qt versions, and the time. Move `_git_commit_stamp` into `raman.core.provenance`.
- **Two parts of text.** A **Legend** of 3 to 5 sentences, disclosures first and only when true: gamma, hand or no-offset alignment, typed scale, export floor, differing ranges, hidden stain, mirrored orientation. It ends with `To Complete: Exposure, Filter Set` and a short Record id. **Copy Caption** copies this. No sentence saying a merge cannot judge colocalization: Herb did not ask for it, and the blend and formula are in the record.
- **Where it goes:** the Legend then JSON, in TIFF ImageDescription (7-bit ASCII, or tifffile raises **[M]**, so write `um` and `ensure_ascii`), PNG iTXt, SVG metadata.
- **Open accepts an exported TIFF, PNG or SVG.** Export again from it, and the decoded pixels are identical. An export counts as saved for the close question.

### 7.11 Saving a figure

- **Save** in the tab, and on this tab the floppy and Ctrl+S too. Ctrl+Shift+S is Save As. Wrap the callables in the controller factory, so `main()` gains no line. Do not bind them in the panel: an ambiguous shortcut fires neither.
- The format is `{app, version, state}` JSON with no pixels, written temp then replace. Version 2 uses a different `app` value, so the HTML gives its clean refusal. Open reads `.zoomfigure.json`, `<figure>_project.json` and exports.
- **Version 1 is a small one-way upgrade in `zoom_project.py`.** Each old row becomes its own well with its own boxes. `S.shared` groups map across, and `sameContrast: false` maps to unshared. An old RGB row becomes a Finished Overlay with its contrasts intact. Saving goes to Save As with a new name. Only one real version 1 project was found **[M]**, so this stays small.
- Default folder is `<experiment>.rexp\figures\` when an experiment is open, otherwise the last folder. The experiment store tolerates that folder **[M, on a synthetic folder]**. Well references inside an experiment are relative to it, so a Save As copy reads its own wells.
- The figure has its own unsaved flag, outside `AppState` and the well bundle. **Closing the app** asks with `exit_guard.SAVE` and `CLOSE_WITHOUT_SAVING`, checked first in `settle_before_closing` and `_unsaved`.
- **Recovery.** After each change, a copy goes to `~/.raman_cell_explorer`, named with time and process id, temp then replace. Keep the last 10 for 14 days, and never delete on a clean close. An inline line offers **Recover Figure** until answered. An environment override keeps tests and worktree copies out of Herb's folder. **Changed 2026-11-04, for Herb to see:** a run that ended with nothing unsaved is not offered, because read literally the line would come up on most launches for work already saved, and a line that always appears is a line nobody reads on the day it matters. A crash or Close Without Saving is still offered, and so is a figure an Open replaced after its question. A figure dropped by New or the last Remove, which ask nothing, is offered only if the run ends with the figure still empty: another figure saved by then settles the run, and what was dropped stays on disk, unoffered. The line opens the newest copy, so where a later figure has written one, that is what it opens. Every copy stays on disk as above, and a settled or answered one goes at 14 days, at a later run's first look at the tab and never at a close.
- **Missing files.** Inline, no dialog, no dots. On open, try the stored path on other drive letters by name, size and hash, and say so in one line. If the stored drive is absent, say `Drive E: Not Connected` with **Look Again**. **Look In Folder** fills every missing file found under one folder. A hash match keeps the stored alignment. A different hash gives one amber line and re-checks, unless hand-set. A saved well relinks by experiment and well id. A partly missing Merged panel draws Image Needed, and the sentence names the well.

### 7.12 Failure cases

| Case | What happens |
|---|---|
| USB drive removed during a read | Job fails, a short message names the file, the figure stays. Never `np.memmap` on these files |
| Cold read of a large file | The reading strip and Cancel. Expect 6 to 15 s per 761 MB file on USB **[I]** |
| Disk full during export | Message, temp file removed, no partial file |
| File changed or missing on refine | The panel keeps its last image and says the file is unavailable |
| A job fails while the tab is hidden | Export failures raise a dialog owned by the Targeting window. Read and aligner failures wait as a note for the next visit |
| Build failure of the panel | Shown, because `_safe_switch_mode` only logs |

### 7.13 What stays exactly as it is

Everything else carries over from `zoomfigure_contract.md`: nesting rules, hit tolerances, the overlay shown only on hover or drag, layout arithmetic, frame and box drawing, labels and their controls, text placement heuristics, keyboard rules, undo depth 300, and messages that still apply. Once merged, the code and its tests are the spec.

## 8. How it is built

### 8.1 Native, not embedded (my call)

| Measured on this machine **[M]** | Native | Embedded page |
|---|---|---|
| Compressed overlays | Yes | Refused |
| Merge, colors, alignment | New Python, using the app's aligner | Must all be written in JS, and alignment stays in Python anyway |
| Memory added before opening an image | 0 | +418 MB in the app, plus an 81 MB renderer |
| Inside napari's window | Not yet measured | Black until `setGraphicsApi(OpenGL)` is set before `QApplication` |
| 3-channel, 3-row figure | 1.15 s + 1.15 s PNG, 406 MB peak | Not available |
| Fidelity to Herb's approved figure | Within 1 of 255, on 0.1% of pixels | Identical |

The cost: 8k to 11k production lines is a reviewer's estimate **[I]**. The pure core has been shown to port exactly: 2000 of 2000 cases on every geometry function, and 0 mismatched pixels on 5 gray crops **[M]**, but not the RGB branch or pointer behaviour.

**Speed is the real risk,** and checkpoint 1 tests it. If it feels worse than the HTML, stop and come back to Herb. Embedding is the fallback.

### 8.2 Parts

**Pure, no Qt:**

| Module | Holds |
|---|---|
| `session/zoom_geometry.py` | The port. Frozen, tested by golden vectors |
| `session/zoom_model.py` | State and mutations, and one `figure_status` returning every note, refusal and state |
| `session/zoom_project.py` | Save, load, version 1 upgrade, recovery |
| `session/zoom_caption.py` | Legend and record |
| `session/saved_well.py` | A plan for a saved well, no pixels. Built after the other session's fix lands, with one agreement test against `_bundle_channel_plane` |
| `core/channel_merge.py` | The formulas |
| `core/provenance.py` | Commit and versions |
| `imaging/zoom_sources.py` | Classify, windowed reads with coverage, one streaming pass |

**Widgets:** `app/zoom_figure_canvas.py` (one hand-painted canvas, with `WA_OpaquePaintEvent`, `Format_RGB32`, one `paint_ops` for preview and export, and a pure `hit_test`), one small class per sidebar section with `sync(view)`, and `app/zoom_figure_panel.py`, under about 500 lines, assembling them. **`app/zoom_engine.py`,** no widgets, is the one job engine.

**One data flow:** a control calls a model op, the op commits, everything syncs from state. **Line ceilings** for zoom modules go in `test_codebase_metrics`, because `figure_board_panel.py` is 1,545 lines and the repo's health note names god-objects as its disease.

**`docs/ZOOM_FIGURE.md`** is one page: the data model, the one pixel path (file window, raw float, contrast, blend, drawing list, output) and three invariants. Data rules such as the crop-well origin rule live in single functions with the reason in the docstring.

**The tool and its spec move into the repo before step 2,** as they sit on an exFAT USB drive with no version control: HTML, README, tests, contract and probes under `tools/zoomfigure_html` and `docs/zoom_figure`, no images, about 300 KB. Goldens go in `src/raman/session/testdata`, so tests need neither Node nor E:.

**Port rules that bite,** measured: one `js_round` = `floor(x + 0.5)` and no built-in `round()` in the core, enforced by a test (with `round()`, 375 of 2000 seed chains match). 8-bit output is `np.rint(np.clip(...))`. Use the tool's own `clamp`. Preview buffers stay raw float per channel per panel, which is why contrast dragging is instant. `figureOps` stays one list driving preview, PNG, TIFF and SVG. Text heuristics stay, or every label moves.

**Cache keys.** Raw buffers: file identity, plane, file window, output size, interpolation, unoriented. Composite: each raw buffer's identity, each ticked channel's contrast and color, orientation and blend.

### 8.3 Jobs

One engine: one named `run_task` worker draining a priority list (visible refine, then pass and aligner, then off-screen refine), delivering through `task.report((key, result))`. Each request has one key, and a result whose key is no longer wanted is dropped. Cancel clears the list and sets the event. Export is its own job in `exit_guard.JOB_NAMES`. Reads and alignment are in `LEAVES_NOTHING` under new names, not `fl-align`. Constants are plain `_X = "..."`, or the guard's scanner misses them **[M]**. Pass `on_quit=event.set`. Under `RAMAN_SYNC_COMPUTE` it runs inline, so tests stay deterministic and can use a fake reader.

**Alignment holds whole planes,** because `estimate_fl_offset` needs two whole 2-D arrays of identical shape **[R]**: read both, place the stain with `_canvas_to_bf`, resample a lower-resolution stain first, and free them. About 4 s, up to 709 MiB transient. It has no cancel hook. **On a crop well, the planes are the well's window:** on `Doxo Experiment 9_22_26.rexp` the whole capture is refused, and 10 of 15 well windows are accepted at (1, 1) to (5, 1) **[M]**. A1, B1, B2, C1 and C2 take the hand route. Offsets vary, so a sibling's number is not used.

### 8.4 Reading large files

- **One window primitive:** tifffile plus its zarr view, for loose files and stored members (`FileHandle(offset, size)`), with a tifffile segment loop for the pass. Compressed files then come free. If Herb notices the warm pass (3.3 s against 1.2 s on 761 MB) or an 8000 px Deflate release (1.5 s against 0.6 s), add a fast path for uncompressed tiles, about 60 lines. A hand-rolled TIFF reader is the kind of code a scientist cannot maintain.
- **Never hold a file between batches.** Open, read one batch, close. `os.replace` fails with `WinError 5` while `open(rb)`, `TiffFile`, `FileHandle`, `np.memmap`, lazy PIL or `QImageReader` holds the file **[M]**. Check file identity on each re-open, and restart the job if it changed. Retry a `PermissionError` on open.
- **The save side:** `session_incremental.py:228` becomes a retrying replace with a budget of about 5 s, moving `replace_retrying` to core. A reader re-opening per batch alone let only 11 of 72 bare replaces through **[M]**, so this retry is what makes it safe. A thread test pins it. `FILE_SHARE_DELETE` does not help **[M]**.
- Use `key=0` and `series[0]`, so thumbnails and extra pages are not picked up. Never read a whole image for a preview: 4.8 GB against 430 MB on the overlay.
- A cached pyramid per channel, 22 to 132 MB per file, serves drag frames. Drop all-zero planes and duplicated R==G. **Changed 2026-11-04, for Herb to see:** there is no cache cap. Every file the figure has named since the last New or Open is held, and Remove Well keeps its scan for undo; only New and Open let any go (`zoom_preview.FigurePixels.keep_scans_of`). No eviction logic until a measured number hurts: P5 B1 held about 118 MiB on another tab. On release, read exact pixels off the GUI thread. Honour fractional offsets at pyramid levels.
- Limit device reads on USB to one or two at a time. More threads made a cold read worse **[M]**.
- **GIL:** `QImage.scaled` and smooth `drawImage` hold it. Reduce with `cv2.resize(INTER_AREA)` and paint at 1:1. Reduce float32 for exports: 0 to 5 pixels differ against the tool, against 0.13% for uint16 **[M]**.
- **PNG:** Pillow is about half the time of `QImage.save`. Avoid `setQuality(0)` and `setCompression(9)`.
- `paintEvent` must stay cheap: `_full_repaint` repaints twice on each activate, resize, move and wake **[R]**.
- **Dependencies:** `cv2`, `imagecodecs` and `zarr` must be named in `requirements.txt` and `pyproject.toml`, at floors that hold in both Pythons (4.13 and 2026.5.10), since Herb's app runs the older versions **[M]**. No numba.
- **A local cache of overview and histogram** is not built yet. Measure a real 9-well reopen first.

### 8.5 App integration

The ordered list with file and line is `tab_integration.md` section 9, at commit 7d08626. The rules that matter:

- **Lifetime:** Help's pattern, a holder that builds once, re-shows, and imports lazily, not `_make_ml_controller`'s rebuild.
- **`main()` is at 800 of 801 lines:** remove the 8 blank lines listed there.
- **Not in `_WELL_BOUND_MODES`.** **Figure state stays out of `SAVABLE_KEYS`.**
- **Experiment through getters:** `experiment_folder()` decides whether one is open, and `get_experiment()` is called only when it is not None, because with no folder it builds a plate that was never saved **[R]**. Add a `selected_well` getter.
- **No reference to `state["bf_img"]` or a stain plane.** They pin whole-slide arrays.
- **Dialogs** through `raman.app.dialogs`, with the Targeting window as owner.
- **House style:** root-scoped QSS, Title Case, tooltips, `_WrappedLabel`, wheel guard rules, no ellipsis, every control has an `objectName`, and the module does not import napari.
- **Keys:** Ctrl+Z means figure undo in number fields and text undo in the label field. Check Ctrl+Z, arrows and Alt against napari's actions in the feel check, where they are cheap to find.
- **Number fields** accept any typed value then report what was limited, so `QLineEdit` or very wide spin boxes.
- **Hit-testing** multiplies by `devicePixelRatio`. Herb's scale is 1.5.
- **Drag and drop:** napari's only drop handler is on `QtViewer`, parked while the tab is central **[R]**, so the panel's own `setAcceptDrops` is enough. Check `QLineEdit` does not swallow a drop.
- Docs: Help text, `docs/GUI_HARNESS.md` (including its plain `python` command, section 9.1), mode lists, and `RESEARCH_NOTEBOOK.md` with `tools/notebook_toc.py`.

### 8.6 Fonts

Figure text is Arial. Offscreen Qt has no font families, and letters draw as empty boxes **[M]**. For CI: `addApplicationFont` on `arial`, `arialbd`, `segoeui`, `segoeuib`, then `app.setFont(QFont('Segoe UI', 9))`. CI on Ubuntu has no Arial, so text-dependent checks skip there and say so. On a machine without Arial, fall back to the app's font with a note.

## 9. Evaluation harnesses

**Herb's requirement: the builder evaluates the software effectively, unaided.** Herb has caught green tests over an unusable feature before. So every step is judged by acting as an operator and by looking at the output, against an independent reference. All the techniques below were tried on sample widgets or real files, with no napari **[M]**, unless marked. A harness's own output is only trusted after its self-test passes.

### 9.1 Safety: harnesses must not touch Herb's setup

- **`gui_env.isolate()`,** called first in `boot()`, `run_capture()`, the rig and `conftest`, before any napari import. It copies the settings file to a temp path and sets **`NAPARI_CONFIG`** there (`napari/settings/_napari_settings.py:22`, read once at import). It sets `RAMAN_RECENT_FILE` and the recovery override, points crash logs at the run folder, and sets `REVEAL_DISABLED`. It prints `sys.prefix`, `raman.__file__` and git HEAD, and **refuses to run if `raman.__file__` is not under the working tree.**
- **A tripwire** records size, modified time and hash of both napari settings files, `recent.json`, `~/.raman_cell_explorer`, and any `.rexp` given, before and after. Any change fails the run.
- **Always `.venv\Scripts\python.exe -B`** for anything importing napari. From a normal shell plain `python` is Herb's real interpreter, so the command in `docs/GUI_HARNESS.md` rewrites Herb's settings. Fix that doc.
- **Saved wells are read from a temp copy of the wells used,** never a live `.rexp`, since a read can make a real save fail. Files on E: are read-only and safe.
- **Hidden windows only:** `WA_DontShowOnScreen`, checking `IsWindowVisible` is 0. **Never `QTest.mouseMove(widget)` with no button held:** it moved the real cursor and delivered nothing **[M]**. Use `QTest` on `windowHandle()` or `sendEvent`.
- **Never `QTest.qWait` while a worker runs:** a 16 ms job took 8 to 11 s against 0.02 s **[M]**. Use `qt_wait.wait_for` in tests and `QEventLoop.exec` inside a timed run.
- **Answer every dialog** before any flow, including `getOpenFileNames`, `QColorDialog` and `QInputDialog`, which today would open real pickers on Herb's screen. Copy Caption runs only under a clipboard guard.
- **No new image goldens and no blessing.** `test_gui_golden` silently writes a missing golden into the repo, and a golden blesses a wrong picture. Assert against an independent reference.
- **A missing input is NOT RUN with a non-zero exit, never a pass.** A slot that raises fails its step, since today `click()` returns normally **[M]**.
- Mutants touch only a temp copy or an in-memory overlay. Run output stays outside the repo. Build agents run targeted tests only, and the orchestrator runs the full suite.

### 9.2 What gets built

| Harness | Question it answers | How | Leaves for me to read |
|---|---|---|---|
| **Panel rig** | What does the tab look like after this change? | Builds the panel alone, no napari, in 0.5 to 0.8 s **[M]**, hidden on the `windows` platform with real fonts at 1707x1067, or offscreen for CI. Takes files or a fixture and a list of actions, runs real threads, waits on `when_idle`. The panel exposes a read-only seam like the tool's: `state_json`, `when_idle`, `layout_rects`, `selection`, `panel_quality`, `read_native`, `job_states`, `messages`. | `window.png`, `figure.png`, `sidebar.png`, native crops, `tree.txt`, `state.json`, `ops.json`, `messages.txt`, and a facts line (platform, style, scale, fonts, timer floor) |
| **Operator helpers** | Could an operator really reach and press this, and did it raise? | `press(label)`: exactly one exact match, no hidden ancestor, enabled, scrolled into view, `childAt(centre)` is that widget, then a real press. `drag_on`, `drop_files`, `FileDialogAnswer.open_many`, `SlotErrorGuard`, `LogGuard`, `ClipboardGuard`, and a NOT RUN state. | FAIL lines naming the covering widget, hidden ancestor or traceback |
| **Control census** | Does every control do something? | Walks every visible enabled control, operates it, and compares model state, drawing list, figure pixel hash and messages before and after. No change and no message fails, unless listed with a reason. Also Title Case, no ellipsis, tooltip. The contract names 15 controls no test touches. | `controls.md`, `sidebar_full.png` |
| **Placement audit** | Can every control be reached at these sizes, and is any text clipped? | Per layout, at 1366x768, 1707x1067, 1920x1080, at 100% and 150%: hidden, rectangle, below the fold, scroll needed, hit test at centre, text need against have. Found 5 of 5 seeded defects in 0.57 s **[M]**. Fold checks are final only on native: the same control sat at y 2559 offscreen and 2866 native **[M]**. Pins that with 9 wells, Export and the table are visible with no scrolling. | A row per control, and a PNG with red and green boxes |
| **Picture truth check** | Is this panel really showing the box, channel, offset and orientation the state claims? | Fixture files whose pixel value is their own x or y coordinate, one per channel. Fit a plane to the drawn panel, with no knowledge of the drawing code, and read back the file rectangle, mirror, turn and channel. On the P4 orientation with offset (29, 23): correct within 1 px, flipped sign off by 57 and 45, ignored offset off by 28 and 22 **[M]**. Run at preview and export, both layouts, non-square crop well. | `truth.json`, failing panels as PNG |
| **Registration check** | Does the stain sit on the nuclei? | Over a grid of crops, correlates smoothed DIC gradient with smoothed stain, and finds the residual shift. **ALIGNED, MISALIGNED by (x, y), or CANNOT TELL.** Judges on the residual, not the score. On real pairs: aligned 0.57, unaligned 0.02 to 0.09, seeds tracked to the pixel, wrong well says CANNOT TELL **[M]**. A second opinion, not independent proof. | A row per crop, and an aligned against unaligned PNG |
| **Real-file sheets** | Does it look right on Herb's wells? | The section 6 table through real Add Files: state line against expected, one sheet per well, and panels against an independent numpy and tifffile reference. | `sheet_<well>.png`, crops, `align.csv`, `index.md`. The same sheets go to Herb |
| **Port differential** | Does the core match the HTML, case for case? | Generates seeded cases from the real `zoomCore()` under Node into one committed gzip. Replayed in pytest as one data-driven test. Extends the probe to the RGB branch. | Failures naming function, case and both values |
| **Pointer replay** | Does the same drag end with the same boxes as the HTML? | Headless Chrome runs the real HTML once, records seeded gestures (60 in about 19 s **[M]**), and replays through `sendEvent` on the canvas. Corners and handles on purpose. | `pointer_replay.json` |
| **Export audit and image compare** | Does the file match the preview, and what the design promises? | Panel at export size against the export. SVG rasterised against PNG. Reads back: 8-bit RGB, no alpha, LZW, 600 dpi, sRGB, ASCII description, non-ASCII stain name, record present. Reopen an export and export again: identical. The Whole Image box equals Box 1's crop. A 1 px shift and a single changed pixel are both detected **[M]**. | `export_audit.json`, side-by-side and difference images |
| **HTML side-by-side** | Does the tab reproduce Herb's approved figure? | Opens the example project through real Open, exports, and compares with the HTML's PNG and SVG, by panel. | `side_by_side.png`, `difference.png`, numbers |
| **Interaction bench** | What does each drag frame cost, and does anything stall or flash? | 200 moves at 16 ms in a `QEventLoop`: handler, paint, sync, paint gap, moves per second, a 2 ms heartbeat, and a film of every 10th frame. Sets `IGNORE_TIMER_RESOLUTION`, because a hidden process otherwise drifts to 15.6 ms **[M]**. Runs on `windows` at 150%, since offscreen flatters by 4.5x **[M]**. | `bench.json`, `film.png` |
| **Frame recorder** | With Herb's real hand, what do the same numbers read? | An environment flag logs the same numbers while Herb drags at a checkpoint, so a number ties to Herb's verdict. This is the only route to real presentation data. | JSONL, summarised to the same table |
| **Zoom sharpness** | Once settled, does each panel show real pixels at 150%? | Reads `panel_quality`. Compares high-frequency energy with the reference, and checks the buffer is in device pixels. | `zoom_crops.png`, `sharpness.json` |
| **Memory, handles, cold reads** | What is the true peak? Is a file held? Was this run really cold? | `peak_wset` in a fresh child. A read-only DELETE-access open predicted `os.replace` in 20 of 20 states **[M]**. A `NO_BUFFERING` open evicts one file, and the disk read counter certifies COLD or WARM **[M]**. Plus a save landing during a read. | One JSON line per job |
| **Scale and leak audit** | Can a bar appear with no basis, or a figure reach a well? | A table over every source: state, bar drawn or not, bar length from exported pixels, source in legend and metadata. A sentinel typed value is searched for in `AppState`, manifests, captures and the index. A well's dirty flag and bundle bytes stay unchanged. | `scale_matrix.md`, `leak_report.json` |
| **Real-app flow** | Can an operator do the whole job in the real app? | `flow_zoom_figure` through `menu_switch`, asserting the router really changed. No swap, no dialog, no veto, no experiment needed, work survives leaving. Add Files on the B1 pair, Merged, Channels, export, Save, reopen, Ctrl+S saves the figure and leaves the well's bundle alone, close asks. A picture, tree and state after each step. Plus a `gui_capture` scenario. | `steps.jsonl`, `index.md`, `NN_<step>.png` |
| **Python parity** | Will it work in the Python Herb actually runs? | Runs the Qt-free tests under `C:\Python314\python.exe -B` too. Compares `cv2.resize` results, since OpenCV differs. One flow under it at the end, with `NAPARI_CONFIG` set. | `parity.json` |
| **Mutation matrix** | Would these harnesses catch the bug, and can they ever pass? | Seeded defects applied at runtime, never edited into source: drop the offset, flip its sign, use `round()`, export from the overview, disconnect a control, swap flip order, hide a group, raise in a slot, write a typed scale to state. Each must turn its harness red. About 2.3 s each **[M]**. For the guards that protect the science, not every guard. | `mutations.md`: defect, harness, red or green |
| **Evaluation runner** | At this step, what passed, what failed, what should Herb look at? | Runs what applies, each self-test first (a seeded stall, a seeded defect, a 1 px shift, a seeded 5 px misalignment), and writes one report. No line says PASS if its self-test failed. Marks each line measured or not run. | `report.md` beside the PNGs |

### 9.3 How they are used

**The everyday loop:** change code, rig, look at the pictures, then the checks that apply. A step is not done until the report is clean **and I have looked at its pictures**. Passing numbers alone do not close a step.

**The test budget:** the feature adds under 60 s and about 250 tests to the fast suite. CI gets the data-driven golden test, pure `hit_test` tests, about 10 `QTest` cases through the canvas, synthetic truth checks, the leak audit and offscreen census. Local real-file runs happen at each delivery. No timing is ever a pass or fail in CI: assert counts and state. Do not port the 155 browser tests one by one or pin every message string. Most mouse tests become pure `hit_test` tests. Test what can really go wrong: a synthetic pair with a known offset through all 8 distinct orientations on a non-square frame, crop-well refusal, typed scale leak, handles during a save, and file identity.

**If only a few get built first:** environment guard, operator helpers, panel rig, placement audit, interaction bench, then the rest as each step needs them.

**A narrow use of the real desktop.** At the last delivery, and only when Herb says so, I may drive a second instance from the worktree through computer-use tools, never Herb's running copy, for what a hidden window cannot reach: the real menu bar, key routing, real file pickers and dragging from Explorer. It cannot run while Herb works, and it shares Herb's mouse.

### 9.4 What only Herb can judge

- How dragging feels on a real display. A hidden window presents nothing **[M]**, so the bench stops at the raster.
- Whether the tab looks like the tool Herb loves, beyond the numbers.
- Whether Herb can find things and whether the words read right. The audit proves a control is reachable, not that its name and place make sense.
- Orientation on P4 and P9 against what Herb expects, Square against the 24 Oct crop, and Hoechst defaults on P4 A1 and P9 A2.
- Whether Screen hiding stain matters on a given figure, and whether a hand-aligned stain really sits on the nuclei.
- The true Keyence pixel size.
- A real file drag from Explorer, and pulling the USB drive during a read.

## 10. Build order and checkpoints

Each delivery reaches `main`, and so the app Herb runs, only on Herb's go-ahead. Pushing is a separate approval. The HTML covers whatever is not there yet.

**Step 0, foundation.** A worktree from HEAD. `gui_env.isolate`, operator helpers, panel rig, image compare, interaction bench, a small evaluation runner. The tool, contract and probes move into the repo. **A mock sheet:** static screens with real thumbnails, no code: empty, one well aligned, six wells, a refused well, Channels at two zoom levels, the P9 mixed-orientation set, and the F1 Screen sheet. Herb can mark it up, since Herb judges by looking and decided quickly from sheets. Work continues meanwhile, because the next steps do not depend on the sidebar's look.

**Step 1, can native feel right?** A throwaway panel in the real app's window on a real display, with real files: 3 rows of 4 panels sharing boxes, including a Merged row over DIC with 2 stains, Screen and gamma on, through the route in section 7.7. Drag a box, drag contrast, press Ctrl+Z, arrows and Alt inside napari's window, read the real `devicePixelRatio`, and try a first drag on a cold E: file beside the HTML. Bench target: median under 20 ms, p95 under 50 ms, labelled as GUI work, not feel. **Checkpoint 1: Herb drags it, with the frame recorder on. If it feels worse than the HTML, stop.**

**Delivery 1, files.**
2. Core port on the channel-shaped model, with goldens, project save and load, version 1 upgrade, recovery, record. No Qt.
3. Reader, blend, aligner, engine. Truth check, memory, handles, cold reads. The save-side retry.
4. The tab: Add Files, Combine, wells list, the table, Zoom Levels, shared boxes, per-channel contrast, Check By Eye, Finished Overlays (Herb's words were "multichannel overlay images"), Typed scale, Export Check, TIFF, PNG, SVG, Ctrl+S, close guard. Census, placement audit, export audit, HTML side-by-side, real-file sheets, flow.

**Checkpoint 2: Herb compares A2, B2, C2 with the HTML, and makes a real P5 B1 DIC and Hoechst figure and opens a finished overlay. Full suite, then merge on Herb's word.**

**Delivery 2, the 24 Oct form.**
5. Channels layout, column titles, Zoom Level, one bar length, Use Contrast From Project.

**Checkpoint: Herb makes the 24 Oct panels, beside the old previews. Merge on Herb's word.**

**Delivery 3, saved wells.**
6. `saved_well.py`, after the Figure Board session lands, orientation, Measured scale, Add Saved Wells, tab-entry checks.

**Checkpoint 3: Herb makes a figure from P4 and P9 wells and compares orientation with Targeting Setup. Show P4 A1 and P9 A2 Hoechst, and Square against the 24 Oct crop. Merge on Herb's word.**

**Delivery 4, what remains.**
7. Lower-resolution stains if Herb wants Doxo figures, and the Later items Herb asks for. Mutation matrix in full, adversarial review, Python parity, optional real-desktop smoke pass.

**Checkpoint 4: Herb's hands-on check.**

The uncommitted CI work on `main` (`ci.yml`, `RESEARCH_NOTEBOOK.md`, `conftest.py`, `test_ci_fast_exit.py`) is not touched. If it is still uncommitted at a merge, ask Herb. The notebook TOC line and `src/conftest.py`, which `gui_env` also edits, will need resolving then. Never `git add -A`. Each commit carries its notebook entry and `tools/notebook_toc.py`.

## 11. Left to the builder

Class names. Exact order below the fold. Pyramid levels and the cache cap. Whether threads, `cv2` routes or caching meet the frame target, under the rule in section 7.7. The list of known stain words. The thresholds marked as starting values. Anything else section 7 does not fix, in the direction of "as ZoomFigure does today".

## 12. Later

**Cut from this build because Herb's current data does not need them.** Nothing here needs a project migration.

- The Keyence MakerNote reader: 0 of 40 current files have one, and Typed covers the rest. `probes\figboard_keyence_reader_prototype.py` is a working start, and it must not fold into `scale_from_tiff`, which feeds cell areas.
- PNG and JPEG intake. The HTML still reads them.
- Role edits to and from Finished Overlay.
- Dragging boxes inside Channels.
- Pyramid eviction, and removing the 268 Mpx refusal.
- A local cache of overview and histogram, after a real 9-well reopen is measured.
- Export Source Crops: native 16-bit crops per panel, for when a journal asks for unprocessed data.
- Show Stain Panels In Gray, a color-blind hint when Red and Green are both in Merged, and Same Reduction In Every Row, for when spot-like or three-stain data exists.
- Stain-to-stain alignment, non-zero `rot`, very tall compressed strips, a note before reading online-only OneDrive files.
- A figure-only **Turn D3 To Match**, if the mixed P9 set bothers Herb.

**Not chosen, and would need new design:** layout 3, Raman spots, a figure title, passage sections inside one figure, old loose session zips as a way in.

## 13. Known limits and open items

- **After-Raman channels** stay a separate well (Herb's decision). No such images exist yet, and a re-mounted, rotated sample would be refused.
- **The Keyence pixel size on the lyophilized wells is unconfirmed.** About 0.59 was measured on C2. Nine landmark fits on P4 and P9 wells sit at 0.5874 to 0.5885, and a 1 Oct `.ktf` says 0.566 at 40x with 3x3 binning, a 3.8% gap that is unresolved. Saved manifests say `imaging_binning` 1 where that `.ktf` says 3x3, so objective plus saved binning would be about 3x wrong. The tab ships no number. One Keyence software value or a stage micrometer image settles this.
- **Why October Hoechst exports are mostly zero and saturated** is unknown. Asked on 2026-11-03, Herb did not know of a changed setting ("No or not sure"). A re-export of one well, such as P5 B1, with black balance and LUT off would settle it. The tab shows the numbers and the legend states them either way.
- **Real screen presentation** has not been measured for either route.
- **`P5_10_27_26_B1_Actin_Positive_Control.tif` is a transmitted image,** and no actin or P21 fluorescence TIFF was found in the folders searched. Z: was not searched.
- **Bench and speed numbers are from a machine shared with other jobs,** and the blend route's numbers are synthetic until step 1.
- **Separate work, already running:** the Figure Board reader's defects and the Targeting bar's placeholder fallback are in their own sessions. `reference_keyence_overlay_tif_structure` is a stale memory note to correct.

## 14. Evidence

`E:\11_2_26 Date\Zoom_Figure_Tool\design_research\`, until it moves into the repo in step 0:

| File | What it holds |
|---|---|
| `zoomfigure_contract.md` | The complete behaviour contract: state, defaults, limits, every message, port traps, per-test table |
| `tab_integration.md` | Every wiring point, guard and rule, with the 20-step change list |
| `overlays_on_disk.md` | The files, measured, with the test image table in section 11 |
| `app_overlays.md` | What "overlay" means in the app, what is saved, entry points |
| `figure_board_reuse.md` | Reuse table with signatures, the scale-bar conflict, export comparison |
| `large_image_spike.md` | Read, memory and frame timings; native against embedded |
| `history_and_preferences.md` | Herb's words on figures and working style, with sources |
| `prior_art_figure_panel_app.md` | The earlier React figure tool |
| `critic.md` | An adversarial check of the above. Where a report and the critic disagree, the critic's measurement stands |
| `harness_study.txt` | What the existing harnesses do, and what was tried for section 9, with numbers |
| `human_developer_review.txt` | The senior-developer review behind this revision, including what was kept and why |
| `design_review.txt`, `design_final_check.txt`, `design_last_pass.txt` | Earlier review rounds. Where they and this document differ, this document holds the decision |
| `probes\`, `probes\harness\` | `core_probe.js`, `port_check.py`, goldens, `prototype_well_planes.py`, orientation and alignment checks, and sample harness code: `zf_placement.py`, `zf_imgdiff.py`, `zf_register.py`, `mutcheck.py`, `s1b_drag.py` and more |
| `sheet_1_layouts.png`, `sheet_2_merges.png`, `F1_design_contrast.png`, `D1_design_contrast.png`, `defaults_on_real_wells.png` | The picture sheets |
