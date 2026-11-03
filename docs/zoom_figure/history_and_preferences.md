# History and preferences: what the user has said, and the rules this work must obey

Scope: what the user said over the project's history about overlays, figures, zooms, colours and tool behaviour, and the development rules for the repo. Read-only research for a planned figure tab. Date of this note: 2026-11-03.

## How to read this note

**Citations.**
- Repo paths are relative to `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project`.
- Memory notes are in `C:\Users\herbe\.claude\projects\C--Code-Single-Cell-Area-Scan-Raman---Fluorescence-Overlay-Project\memory\` unless stated.
- `RESEARCH_NOTEBOOK.md` is cited by **dated entry heading, never by line number**. It is newest-first, so line numbers decay. That is the project's own rule (`feedback_cite_notebook_by_entry.md:11-14`; `docs/figures/00_START_HERE.md:23`).
- Quotes are at most 15 words. Spelling is the user's. Each carries the session id prefix and date.

**Session files (transcripts).**

| Prefix | Folder under `.claude\projects` |
|---|---|
| b41b6764, 89830eec, 9889b6a5, 08363e62, 34e0c89c, aa09858c, f0d4d230, 835530e4, af416eb8, 1dd19963, b49f8a7c, e1b4903c, 183fe6a5, b691b87a, 24ce086b, 6e658b38 | `C--Code-Single-Cell-Area-Scan-Raman---Fluorescence-Overlay-Project` |
| 62fbc554, 3135d6aa, 88798da0, c0a99636 | `C--Code-All-Raman-Data-Analysis` (see the gap below) |
| e6a5a8d2 | `E--11-2-26-Date` (this session) |

**Honest gaps in the evidence.**
- Typed messages in the named `C--Code-Single-Cell-Area-Scan*` folders run only from **2026-07-15 to 2026-10-16** (measured: 611 messages in the main folder, 1 in each of two worktree folders). Everything earlier exists only as quotes in memory notes and the notebook.
- **App work from 2026-10-16 to 2026-10-30 was done from a session under `C--Code-All-Raman-Data-Analysis`** (104 typed messages), so I searched that folder too. The brief did not name it.
- I read the user's typed text only. Screenshots and marked-up images attached to messages were not viewed, so feedback given only inside an image (for example the 2026-10-16 and 2026-10-27 reviews) comes through the notebook's retelling.
- Short replies such as "The plan looks right. Build it natively in this session, committing locally on feat/one-click-open; don't push." read like prefilled reply buttons (inferred). I treat them as approvals, not as evidence of the user's own vocabulary.
- The notebook is 3 MB. I grepped it and read about 25 entries, not all 513. Case-insensitive line counts: overlay 261, figure 495, composite 24, zoom 117, inset 7, scale bar 61, Hoechst 42, colour map or LUT 208, Inferno 0.
- **Actin:** the case-insensitive count of 12 is all false hits (such as "interacting"). The whole-word search `\bActin\b` finds nothing, so no notebook entry treats Actin as a stain. The only typed mention found is a dilution question unrelated to the app (`C--Code-Spectometer-Hardware-Project` 186a9a28, 2026-09-11).
- `inset` hits are all plot or slide layout; none is a micrograph zoom inset.
- I did not check how often the user has actually used the Figure Board. No log of use exists in what I read.

---

## 1. What the user asked for now

e6a5a8d2, 2026-11-03:
- "I love the zoom figure tool you created"
- wants it "as its own tab just like how" Targeting Setup and Explore are
- "I want to make sure this works on multichannel overlay images too"
- planned "in advance with deep brainstorming"

The reference figure they supplied on 2026-11-02 is described in the session summary (e6a5a8d2, compaction of 2026-11-03): a 4-panel nested zoom series. A2 whole well with black frame and bold white label, then a red box leading to a red-framed zoom, then yellow boxes and frames, with a white "50 µm" bar on the last panel. ZoomFigure encodes this as defaults (`E:\11_2_26 Date\Zoom_Figure_Tool\ZoomFigure.html:1262`, `:1270-1271`).

---

## 2. What a figure should look like

### 2.1 Said by the user

| Topic | Words (at most 15) | Source |
|---|---|---|
| The panel grammar | "I need to show DIC then FL then merged version" | 62fbc554, 2026-10-24 |
| Grouping | "Put passage 4 wells in one set and passage 9 in another" | 62fbc554, 2026-10-24 |
| Whole plus zoom | "Make a verion with the whole well and then a seperate zoomed in version" | answer recorded in 62fbc554's summary, 2026-10-24 |
| Same brightness | chose "Same for all" over "Auto per well" for Hoechst | same |
| File format | chose "TIFF 600 dpi" | same |
| Cropped overlays | "yes overlay them and show me the zoomed regions" | b49f8a7c, 2026-09-21 |
| Arranging | "compare the pictures of each well side by side and arrange them" | 89830eec, 2026-07-27 |
| Simplicity | "keep the figures simple and clear to understand" | b691b87a, 2026-10-10 |
| No filler | "Do not show pointless stuff or images that do not add value" | b691b87a, 2026-10-10 |
| Crowding | figures were "overcrowded and have poor explainations" | b49f8a7c, 2026-09-23 |
| Grey on grey | "The grey on grey coloring is too difficult to tell the difference" | e1b4903c, 2026-09-30 |
| Show steps | "The figure should show Raw and then after baseline correction" | b691b87a, 2026-10-10 |
| Captions | "I do not understand the x and y axis or how these figures were generated" | 3135d6aa, 2026-10-19 |
| Editable | "easy for me to change the esthetics of each figure individually" | 3135d6aa, 2026-10-19 |
| Preview honesty | "I want the previewer to match the saved DPI" | b41b6764, 2026-07-16 |
| Colour bar label | "vertical forces the reader to turn their head to read it" | b41b6764, 2026-07-15 |
| Colour bar ends | "The very top and bottom of the color bar should be labeled" | b41b6764, 2026-07-15 |
| Colour bar floor | "The lowest increment shown on the scale bar should never be lower than 0" | b41b6764, 2026-07-15 |
| Label case | "The first letter of each word in the scale bar label should be capitalized" | b41b6764, 2026-07-15 |
| Scale bar units | "make sure the proper units are included on the scale bars" | b41b6764, 2026-07-15 |
| Line control | "increase or decrease the line thickness by typed pt number" | b49f8a7c, 2026-09-24 |
| Toggles | "turn the cell segmentation outline on or off" | b49f8a7c, 2026-09-24 |
| Annotation control | "control that lines color size and opacity" | b49f8a7c, 2026-09-24 |
| Foreground | coloured cells of interest go above grey ones | b41b6764, 2026-07-15 |

From the 2026-07-15 colour-bar message (b41b6764), also: the title and scale must look like one plot on one white background; font type, size and bolding must match across a plot and its scale.

The 2026-09-24 request for the Cell Spectra Figure (b49f8a7c) is the closest precedent for how the user specifies a figure tool. It lists individually adjustable things: spacing, outline on or off, thickness by typed pt, error circles on or off, crop, annotation lines with colour, size and opacity, and an optional fluorescence overlay box. The same parameters are applied to every trace "for equal comparison". Reading this: expect the user to want direct control over each visual element, not a fixed style.

### 2.2 Inferred or built by earlier sessions, not said by the user

- **The 2026-10-24 display rules** (`C:\Code\All Raman Data Analysis\2026-10-21 pHDF P4 vs P9\analyses\f5_image_panels\make_image_panels.py:13-20`; `CAPTIONS.md`): DIC stretched per panel at 0.5 to 99.5 percent, inside the well circle for whole-well panels. Hoechst blue is RGB 0.10, 0.45, 1.0 on black. Merge is a screen blend. White scale bar with black stroke on the DIC panel; yellow box on the whole-well DIC marking the zoom. Panels are 2 x 2 in, 600 dpi RGB, no alpha, LZW. The assistant chose these. The user's next messages moved on with no comment recorded; that silence is not approval.
- **White export background, transparent toggle.** Recorded as a decision in the superseded punch list (`docs/planning/feedback_punchlist.md:91`, `:115`). Author unclear.
- **Every exported figure carries its parameters.** Notebook entries 2026-09-24 "Every exported cell figure now carries the parameters that made it" and "A figure's method is part of the session, and one comment cost a subscript".
- **The caption standard** (`C--Code-All-Raman-Data-Analysis\memory\feedback-figure-captions.md`): what it shows, axes, encodings, how made, n. The trigger was the user's words; the five-part list is the session's reading.
- **A figure must survive rendering checks.** Notebook entry 2026-09-25 "The Cell Spectra Figure's page: a caption printed through the axis, an empty half-page, no intensity scale, and the blank no longer subtracted by default": artist-level tests passed while a caption was printed through the axis. Later guards measure the drawn canvas.
- **The deck rules.** `docs/figures/VISUAL_SYSTEM.md` is an AI-written system for the presentation deck, requested by the user only as "a consistent color/design scheme" (08363e62, 2026-07-21). See section 3.3 for its scope.

---

## 3. Colours

### 3.1 Said by the user

- Channels are named by colour: "expect 3 fluorescence channels (blue, red, green)" (b49f8a7c, 2026-09-19); "I would like a seperate add tiff button for each channel" (1dd19963, 2026-09-14).
- "it would be nice to see the FL channel colored or have that option" (89830eec, queued 2026-07-29). This is the whole origin of colour maps in Compare Wells.
- Grey on grey is too hard to read (e1b4903c, 2026-09-30).
- Their reference figure uses black, red and yellow frames, a white label and a white bar (e6a5a8d2).

**Named colour maps: never.** Across 720 typed messages in the three relevant project folders, "inferno", "viridis" and "magma" have 0 hits (measured, `hp_final.py`). No typed message dislikes a named map either. No stated preference for a Hoechst shade exists beyond "blue".

### 3.2 Choices made by earlier sessions

| Colour | Where | Who chose |
|---|---|---|
| Inferno default for fluorescence in Compare Wells and Figure Board | `src/raman/app/well_compare_dialog.py:128-151`, `figure_board_panel.py:16-18` | Assistant. Reasoning is in the code comment only; "Inferno" has 0 notebook hits |
| Grayscale as the second option | same | Assistant |
| Rainbow maps refused there (jet, turbo) by a test | `well_compare_dialog.py:144-146` | Assistant |
| Explore, Cell Spectra and Field Reconstruction offer `magma, inferno, viridis, plasma, cividis, turbo, gray`, default magma in Explore | `cell_spectra_panel.py:167`, `field_reconstruction_panel.py:309`, `explore_window.py:3492` | Assistant. Note turbo is offered here and refused in Compare Wells |
| Default blue for fluorescence "since the typical stain here is Hoechst/DAPI" | notebook 2026-06-23 "FL display layer, per-image brightness/contrast, self-contained sessions, in-Explore gate overlay" | Assistant |
| App stain colours: blue (40,90,255), green (0,220,0), red (255,40,40), also magenta, cyan, gray | `src/raman/core/rgba_overlay.py:34-36` | Assistant |
| Alpha-proportional overlay, Blue bottom, Green, Red on top; additive rejected because it washes out over a bright field | notebook 2026-09-14 "Per-color fluorescence channels", decision 8 | Assistant. It states the composite "cannot be used to judge colocalization" |
| Figure Board gate rings cyan `#00E5FF` | `figure_board_panel.py:107-110` | Assistant |
| Threshold line red | user asked only that it be on top (89830eec, 2026-07-28) | Colour pre-existing |
| Cell outlines pure yellow by default | `docs/figures/briefs/02_Experiment.md:1404` cites `layer_display.default_settings` | Assistant |

### 3.3 Reserved colours in the visual system

`docs/figures/VISUAL_SYSTEM.md:1` is titled for the deck "(F01-F113)". Its rules are binding for that deck. Nothing I found applies them to the app's own image figures.

| Token | Hex | Meaning |
|---|---|---|
| `RAMAN-532` | `#17A81A` | 532 nm laser, Raman, anything predicted from Raman (`:76`) |
| `FL1` | `#2E74D9` | Fluorescence channel 1, the live/dead stain, Fixable Blue (`:77`) |
| `FL2` | `#C24BB8` | Any second or other stain (`:78`) |
| `CELL-EDGE` | `#E8B10A` | Cell-boundary stroke only (`:79`) |
| `NUCLEUS` | `#00A6C0` | Nucleus mask or region (`:80`) |
| `SIG` | `#6A3D9A` | Statistically significant (`:98`) |
| `PROBLEM` | `#C0392B` | Defect, bug, wrong number (`:125`) |
| `FIX` | `#0F766E` | The fix or guard (`:126`) |
| `HUMAN`, `SOFTWARE`, `INSTRUMENT` | `#A8623C`, `#46618C`, `#3A3F45` | Actor lanes (`:113-115`) |

Also from that file:
- Orange is not in the deck (`:92`).
- Permitted sequential maps are viridis, cividis and magma (`:177-179`); banned are jet, rainbow, hsv, turbo and others (`:185`). **Inferno is not on the permitted list.**
- Multi-panel labels are capital letters, top-left, outside the panel (`:253-256`).
- Raster micrographs are never inverted (`:391`). Omit full-field micrographs "when a 0.6 in crop makes the point" (`:359`).
- Type never below 13 pt on the slide (`:209`). Every number has a unit (`:218-225`).

**Conflict worth a decision (inferred).** The user's reference frames are red and yellow. In the deck, a crimson is reserved for problems and amber for cell edges. These are different hexes and a different context, so nothing forbids the tab's defaults, but such a figure pasted into the deck would break `:136-140`. `tools/figures/visual_system.py` holds the palette as code (`project_figure_catalog.md:37`).

---

## 4. How the user compares wells

### 4.1 Said by the user

- "really I want to be able to compare by FL side by side" (89830eec, 2026-07-28), then says wells were "collected with the exact same gain and other settings".
- Same brightness across wells for the panel, as above (62fbc554, 2026-10-24).
- A single threshold across wells, counts and percent positive: "set the FL intensity threshold across all the wells at the same time" (89830eec, 2026-07-27). They report number positive, total and percent, not medians (89830eec, 2026-07-29).
- "All the images generated in the Compare Wells panel need to be aligned" (89830eec, 2026-07-29).
- Purpose of one capture across coverslips: to keep intensities comparable. "How will this processing be recorded for scientific accountability and data tracing?" (f0d4d230, 2026-08-05).
- "I need to see the comparison images side by side." (835530e4, 2026-08-06).
- Legend order should match the plate layout; legend should name the drug (89830eec, 2026-07-28).
- Wells come grouped by passage or drug. Now one well per image: "Images moving forwards will always be a single cropped well" (notebook 2026-10-16 "The left column in the order the work is done, every image one well, and nuclei from the stain"); confirmed 2026-10-21 and 2026-10-22 (`C--Code-All-Raman-Data-Analysis\memory\one-well-per-image.md`).
- Flow cytometry software is their stated inspiration for reports (folder `OneDrive\Desktop\Flow Cytometry Software Inspiration and Examples`, 89830eec, 2026-07-28).

### 4.2 Inferred or built by earlier sessions

- One shared display range per colour, printed in numbers, deviation labelled. Bright field keeps its own stretch (`well_compare_dialog.py:15-28`; design `docs/superpowers/specs/2026-07-27-cross-well-results-design.md` Phase 3; notebook 2026-09-15 "Per-color fluorescence: the full suite and an adversarial review, and what they changed").
- A banner states whether wells may be compared; the claim "a brighter panel is a brighter well" depends on it (notebook 2026-07-28 "Round three"). The user waved this off for their case ("it would be dumb to assume", 89830eec, 2026-07-28), but the caution stayed as a dismissible note (notebook 2026-07-29 "Choosing wells for comparison").
- Padded, not resized, for different sizes; joint percentiles (`project_dox_sens_a1_a3_comparison.md:23-29`, a 2026-07-25 side-by-side viewer with locked pan and zoom).
- Only one well is resident in memory, so comparison reads small view records (`well_compare_dialog.py:3-6`). Full export streams from the bundle (notebook 2026-07-29 "Cross-well results, phases 2 and 3").

---

## 5. What the user rejected, and why

| Rejected | Words | Source | Lesson for the tab |
|---|---|---|---|
| A pop-up for comparison | "it should be a proper tab" | 89830eec, 2026-07-28 | Full-window tab, no modal. The modal was then deleted outright (notebook 2026-07-28 "Round three") |
| Button text with dots | "You should never create a button that has 3 dots in the text" | 89830eec, 2026-07-28 | No "Export..." labels |
| Ctrl-click to choose wells | "I do not like how the user has to Ctrl-click" | notebook 2026-07-29 "Choosing wells for comparison" | Explicit picker, press to add, press to remove |
| Buttons that repeat a route | "Set Up Well", "Open well in targeting", "Add Well Images" | 89830eec, 2026-07-28 | One route per job |
| New toolbar icons | "I do not like these 2 new icons. Please remove." | 89830eec, 2026-07-29 | Do not add icons unasked |
| "Add Multi-Well Capture" | "I do not like" that button | 89830eec, 2026-07-30 | Follow their real sequence |
| Explanatory sentences on screen | "I don't think this is necessary to display to the user" | 89830eec, 2026-07-28 | Short text only. Also removed the "Cascade:" line and the "Selected:" line |
| Long or dashed explainers | "not use dashes and be simple and easy to understand" | 89830eec, 2026-07-29 | No dashes joining clauses |
| The word "well" repeated in every label | named | 89830eec, 2026-07-28 | Label once |
| "Excluded" in a gating table | not the appropriate term | 89830eec, 2026-07-28 | Became "Omitted" |
| Abbreviated labels ("op", "thick", "size") | request of 2026-10-27 | notebook 2026-10-27 "Display Layers" | Spell out: Opacity, Thickness |
| Boxes that clip their text | "50.0 µ" | same | Measure the styled text |
| Typing display values | "not something the user has to type in values" | 183fe6a5, 2026-10-02 | Automatic display by default |
| Red dots leading nowhere | "still no square or circle icon I can click and drag" | af416eb8, 2026-09-08 | Draw and resize directly on the image |
| Companion files in view | "I don't want the user to see the companion files, it will confuse them." | notebook 2026-10-20 "WITec export" | One visible output |
| Prompting for saved files | "I don't know why i was prompted with this" | 89830eec, 2026-07-29 | No surprise dialogs |
| Flickering pop-ups | "just have one loading pop up that counts wells"; "kind of annoying" | b49f8a7c, 2026-09-21 | One progress surface |
| Fake test data | "your test strategy sounds overly complicated and uses meaningless fake data" | `feedback_simple_tests_real_data.md:12-13`, 2026-10-01 | Their real files, side by side |
| Subtraction by default | "I dont want you performing spectra subtraction by default for these figures" | b49f8a7c, 2026-09-25 | Figure defaults must not process data silently |
| Whole-slide images | see section 4 | | No slide paths |
| Named well groups, Make Group | "don't make sense to me" | 89830eec, 2026-07-28 | Notebook 2026-07-28 "Named well-groups removed" |

Note a small contradiction, 2026-07-28: "Please make sure the color legend labels use proper units that are not abbreviated", then in a later message "nanomolar" should be "nM". The later message is the working rule (89830eec).

---

## 6. Recurring failures the user caught

1. **Could not find a built feature.**
   - Slide Regions rendered below the fold and "appeared missing for five weeks" (`project_qt_panel_placement.md:18-21`; notebook 2026-09-07).
   - Four rounds of real bug fixes while the wanted interaction did not exist (`feedback_read_the_request.md:11-22`).
   - File then Open could not find a saved well (1dd19963, 2026-10-10; PR 3).
   - Lesson stated in the note: a widget below the fold is indistinguishable from one never built. Assert placement.
2. **Green tests, unusable feature.** About 4,270 tests passed and the feature could not be used. "Build yourself a harness so you can test it from a users perspective" (af416eb8, 2026-09-08). `project_gui_flows_harness.md:19-23`.
3. **Wrong picture, right data.** A1's image and data shown under A3's name (89830eec, 2026-07-27). `feedback_guard_the_rendered_state.md:8-16` records that for this class of fault the user is the only detector.
4. **A number on a figure with nothing behind it.** The user caught a 50 µm bar on well A5 from an exported figure (notebook 2026-07-29 "A scale bar drawn from a hidden widget's default"; `project_pixel_size_is_a_default.md:40-47`). Fresh case: the A2 bar in the user's own figure may be 1.7x long (`E--11-2-26-Date\memory\keyence-pixel-size-unconfirmed.md`).
5. **Image quality on zoom.** "I notice that when I zoom in on the images that they are very pixilated" (f0d4d230, 2026-07-30). Also glitchy zoom with lost structure (2026-07-30) and "Things are very pixelated on this page" (b49f8a7c, 2026-09-21). Fixes: area-averaged overview, centred prefetch (`project_keyence_image_downsampled.md:68-78`).
6. **Overlay does not line up.** FL misaligned (835530e4, 2026-08-06; 183fe6a5, 2026-10-02). "Is there a way that the software can automatically fix this" (183fe6a5). Sibling files differ in size, measured in notebook 2026-10-21 "Herb's feedback": Hoechst 8908 x 10088 against DIC 9216 x 10199.
7. **Display that hides the biology.** Nuclei on the microscope, whole cells in the app (183fe6a5, 2026-10-02). Notebook 2026-10-01 "The fluorescence display window". Bright field "too dark" (notebook 2026-10-02 "Bright fields open at a usable brightness").
8. **Layout details.** Red threshold line hidden behind a plot; table showing one row; dark space beside combos; a crash on scrolling a combo; "Needs a scroll bar for the window panel" (f0d4d230, 2026-08-03); images not aligned across the row.
9. **Where is the output?** "Where can I see the comparison image?" (835530e4); "All of the figures and summarys ... being saved in a folder right ?" (b49f8a7c, 2026-09-23; the answer was no); "I dont see the read me folder" (e1b4903c, 2026-10-09); "where can I find the report" (c0a99636, 2026-10-22). And "Show me all figures as they are generated" (c0a99636, 2026-10-22).
10. **Silent data loss.** 64 of 131 cells left out of focal bands without a word (notebook 2026-10-21). N points per cell not honoured (b49f8a7c, 2026-09-25).
11. **Being lectured.** "it is insulting you think to remind me of this" (9889b6a5, 2026-07-22). "I am using a blue spider gal thanks stop correcting me" (aa09858c, 2026-07-25). "Your first and second points are horrible ideas built on your own wild assumptions" (e1b4903c, 2026-09-30).

---

## 7. Current plans and backlog touching a figure tab

**No plan or brief for nested zooms exists.** `grep` for figure tab, zoom figure, zoom series, nested zoom and micrograph panel across `docs/planning`, `docs/CODEBASE_HEALTH.md`, `docs/superpowers`, `README.md` hit only "figure board" text. The closest briefs are `docs/figures/briefs/02_Experiment.md` G10 "One field of the coverslip" (an annotated micrograph with overlays; a deck figure) and `01_Motivation.md:1064`.

| Item | State | Evidence |
|---|---|---|
| **Figure Board** | Built 2026-07-29, a tab inside the Experiment page. Grid of wells, shared range, Inferno or grayscale, gate rings, labels, scale bar with refusals, full-res streamed export plus per-cell CSV | `src/raman/app/experiment_panel.py:1121-1125`; `figure_board_panel.py:1-47`; `src/raman/session/figure_board.py` |
| Channel picker in Compare Wells, the plate gate and the figure board | "Not in this build (a follow-up)". Still absent from the panel: combos are label field and colour map only. The model takes a `channel` argument | notebook 2026-09-14; `figure_board_panel.py:657-674`; `figure_board.py:405,462` |
| Combined multi-colour targeting, per-colour imaging rounds | Same follow-up list, unbuilt | notebook 2026-09-14 |
| Merged image in the app's figures | Not offered by the Figure Board (reads one plane per panel). The 2026-10-24 DIC, Hoechst, Merge panel was made by a one-off script **outside the app** | `make_image_panels.py`; inferred from grep of `figure_board_panel.py` for merge or composite: none |
| Downstream pictures ignore a colour's alignment offset | Recorded as known in PR 1 | PR 1 body, "Known and not fixed" |
| Saved animations gallery | Built. Precedent for saved figures | see section 8 |
| Zarr for later bundles | The user asked saved gifs be easy to migrate (b41b6764, 2026-07-15) and asked on 2026-10-22 whether the move happened (c0a99636) | |
| Multi-well Excel export | Backlog, not figures | `one-well-per-image.md` |
| Help mode text | Flagged stale in July; a new mode will need Help text if Help is still kept current | `project_ui_state.md:36-39` (may be stale, not rechecked) |
| Pixel size of the Keyence well images | Open, awaiting the user | `E--11-2-26-Date\memory\keyence-pixel-size-unconfirmed.md`. Related measurements in section 9 |
| Raman laser position on figures | Open, awaiting the user | `raman-laser-position-assumed.md` |
| Punch list | **Superseded; do not work it** | `docs/planning/feedback_punchlist.md:3-7` |

The user asked "what is the next thing we should work on" on 2026-10-22 and 2026-10-27 (62fbc554, c0a99636). I looked for the answers and did not find a backlog statement in the last long reply of either turn. That is a gap, not evidence there is none.

The user has not mentioned the Figure Board by name since it was built. Their only typed mention is a 2026-07-28 quote calling it unbuilt (89830eec). On 2026-10-24 they asked for a panel from scratch (62fbc554). Inference: it did not reach them or does not fit, but this is absence of evidence (`feedback_absence_is_not_evidence.md`), so ask.

---

## 8. How the user wants saved things to behave (precedents)

- "I think it is best if the user actually has to click a save" for a generated gif, because not all are worth keeping (b41b6764, 2026-07-15).
- Auto-named from the settings: "this way I don't have to come up with good names" (same). "a short counter so nothing silently overwrites" (same). "I expect to hoard dozens." (same).
- Saved into the experiment's save, easy to reload from others; last settings reload with the session (same).
- An export button beside each saved item (b41b6764, 2026-07-16).
- Open dialogs at the sessions folder, not "this arbitrary location" (same).
- "I am okay with the save files getting larger" for saved results that avoid recalculation (9889b6a5, 2026-07-20).
- One longer load over a stall per tab (notebook 2026-07-18 "Load a session fully up front").
- A gate is a claim, so it is recorded (notebook 2026-07-29 "Choosing wells for comparison"). Silence after an edit reads as lost; the panel confirms (notebook 2026-07-29 "A scale bar drawn..."). Title bar shows Saved or Unsaved (`project_dirty_tracking.md:9`).
- Say "experiment", not "session" (`C--Code-All-Raman-Data-Analysis\memory\feedback-experiment-terminology.md`; 62fbc554, 2026-10-20).
- "I want to be able to select one folder and the data is loaded." (62fbc554, 2026-10-19).

---

## 9. Scale bars: the rule, and an unresolved conflict

**What the user said.** "the user specifies the objective that was used" and "I will use this to check accuracy of pixel size conversions" (f0d4d230, 2026-08-06).

**What earlier sessions decided** (not the user's words, though they caught the first failure):
- `um_per_px` is landmark-only; `image_um_per_px` is the file or objective scale; merge only through `measurement_scale` (`project_pixel_size_is_a_default.md:14-21`).
- Figures: "a scale bar requires paired landmarks", "A wrong scale bar printed in a paper is not" recoverable (notebook 2026-09-07 "A pixel size and a calibration are two different things").
- `manifest_scale` reads `fit_um_per_px` and re-fits old manifests; needs at least 3 pairs (`src/raman/session/manifest_scale.py:1-23,38-44`).

**So there are three behaviours today.**

| Surface | Scale it draws from | Evidence |
|---|---|---|
| Targeting Setup bar | `measurement_scale`, so an objective value is accepted; falls back to the hidden widget | `src/raman/targeting/targeting_registration.py:620-631` |
| Figure Board | The record's landmark fit, or the capture's fit for the full panel; otherwise refuses | `figure_board.py:788-812`; notebook 2026-09-23 "The scale in force..." |
| ZoomFigure | Only what the user types, never guessed; remembers the last value as a button | `Zoom_Figure_Tool\README.md:19-21` |

A figure tab must pick one, and it is the user's call.

**Measured values that bear on it.**
- 40x table: 0.1887 µm/px. A 40x B5 fit agreed within 3.6% (`project_b5_40x_capture_facts.md`).
- P4 and P9 wells at "40x, NA 0.60": landmark fits 0.5874 to 0.5885 µm/px (`f5_image_panels\CAPTIONS.md`).
- ZoomFigure measured about 0.59 on lyophilized C2 (`Zoom_Figure_Tool\README.md:23`).
- So two "40x" sets differ about 3x. An objective lookup alone cannot be trusted across export settings (inferred; the cause was not established).

---

## 10. Display facts for multichannel overlays

- Keyence merged overlays: R == G is brightfield, stain added into B, `B - R` recovers it, with small negatives (`reference_keyence_overlay_tif_structure.md:16-22`).
- Per-colour RGB exports: use the row's plane, never the per-pixel maximum. A 1% rule refuses the wrong row (notebook 2026-09-14). PR 1.
- Near-same-size files are a different canvas: place pixel-for-pixel, never stretch, then apply the measured offset (`project_keyence_fl_export_mismatch.md:41-47`; notebook 2026-10-01 "Fluorescence that sat 40 pixels off"). Padding is not signal (notebook 2026-10-21).
- Offset convention: FL pixel p drawn at p + offset (`project_fl_auto_align.md:16`).
- **Hoechst exports are clipped at both ends.** 98.4 to 99.8% of pixels inside each well are exactly 0, and 6 to 47% of nuclear pixels are at 65,535. The 99th percentile is 65,535 in most wells, so a percentile top leaves dimmer wells faint (`CAPTIONS.md`; `make_image_panels.py:195-196`). This is a measured limit on any automatic window.
- App FL window: 0.35 to 99.65 percent of informative pixels, excluding exact zeros and dtype maximum, chosen on eight real files (`rgba_overlay.fl_display_window`; notebook 2026-10-01). No global window fixes uneven illumination (same). Bright field: floor at 45% grey (notebook 2026-10-02).
- ZoomFigure's Auto: 0.1 to 99.9 percent, ignores a zero spike (`README.md:36`). Different rule.
- "Hoechst lights the cytoplasm" on A1 (notebook 2026-10-16). The blue stain in the Doxo wells is whole-cell, not nuclear (`project_blue_stain_is_whole_cell.md`). Never label a blue region "nucleus" without knowing the stain.
- Three different merges exist: Keyence additive into blue, app alpha-proportional, and screen blend on 2026-10-24. Each makes a different picture from one data set.
- The user calls the transmitted image DIC (62fbc554; `MEMORY.md:89`). The app labels it Bright Field.

---

## 11. Development rules

### 11.1 Stated in the repo

| Rule | Evidence |
|---|---|
| Notebook entry after any significant change: date heading, motivation, what, methodological decisions, verification. Readable prose. **Committed with the code** | `CLAUDE.md:3-17` |
| Non-scientific changes still get an entry, with a note that they do not change data | `project_research_notebook.md:23-31`. The user noticed skipped commits on 2026-06-28 |
| Heading form `## YYYY-MM-DD — Title`; no inline links or `_emphasis_` in headings | `tools/notebook_toc.py:68`, `:83-84` |
| After an entry run `python tools/notebook_toc.py`. `src/test_research_notebook_toc.py` fails if stale | `CLAUDE.md:19-21`. Measured now: `--check` exit 0, "TOC is current (513 entries, 5 months)" |
| In parallel builds only the orchestrator writes the notebook | `project_autonomous_run_state.md:72-73,81-84` |
| Tests beside modules as `test_*.py`, a few at `src/` | `CLAUDE.md:25-28` |
| Repo holds source only; three documented data exceptions | `CLAUDE.md:29-35` |
| Keep `AGENTS.md` in sync if one is added (none exists) | `CLAUDE.md:41-42` |
| Layer order: app -> targeting/analysis -> imaging -> session -> core | `src/raman/core/rgba_overlay.py` comment near `:30-33` |
| Qt-free model plus thin panel, "this file draws, it does not decide" | `figure_board_panel.py:7-14` |
| Labels Title Case, enforced for `QPushButton` and `QGroupBox` literals | `src/test_ui_titlecase.py:1-3,63-69`. It does not cover ellipses; that rule is unguarded |
| Longest function ceiling 801 lines, subscripts ceiling 449. Comments count | `src/test_codebase_metrics.py:17,215`; `feedback_metric_gated_functions.md`. New tabs go in small factories, not in `main()` |
| Static guards to run: `test_codebase_metrics`, `test_no_dangling_globals`, `test_self_attrs_exist`, `test_ui_titlecase`, `test_no_silent_duplicates`, `test_body_identity` | notebook 2026-09-24 "The Cell Spectra Figure is a tab in the application". Also present: `test_no_conditional_state_restore`, `test_no_bare_prints`, `test_no_method_shadowing`, `test_no_legacy_fl_keys`, `test_capture_guard` (`ls src`) |
| Modes listed for capture: six | `src/raman/app/gui_capture.py:22` |
| Tab order is positional in Results; append last, and test for order | notebook 2026-09-24 same entry |
| Every `run_task` group is classified or the swap test fails | `src/raman/app/well_swap.py:339-358`; `test_well_swap.py:1367,1483-1487`; `project_bf_load_clears_stale_state.md:60-63` |
| Every per-well widget goes in `OVERLAY_REFRESHERS` | `project_bf_load_clears_stale_state.md:57-59` |
| New per-image state is cleared in both the restore path and `_apply_bf_loaded` | `project_bf_load_clears_stale_state.md:26-29` |
| New savable state goes in `SAVABLE_KEYS` or marks dirty explicitly, plus the guard | `project_dirty_tracking.md` |
| New dialogs call `hide_in_capture`; parent via `dialogs.warn(self, ...)` | `project_gui_harness.md:40-49`; `project_gui_flows_harness.md:58-59` |
| Any real `QFileDialog` in tests raises `UnexpectedFileDialog` | `feedback_workflow_agents_must_not_run_full_suite.md:30` |
| Background work through `qt_worker.run_task`; wait with `raman.core.qt_wait.wait_for`, not `QTest.qWait` | `project_task_unification.md`; `feedback_qtest_qwait_starves_workers.md:47-49` |
| Do not key caches on `id()` of replaceable objects | `feedback_id_memo_hazard.md` |
| No per-interaction full-image work on these images | `project_keyence_image_downsampled.md:80-87` |
| Panels insert before the column's stretch; assert placement | `project_qt_panel_placement.md:14-18,34-42` |
| One `QFileDialog` cannot pick a folder or a file | `project_qt_no_file_or_folder_picker.md` |
| All parameters with a rationale, no magic numbers, no fabricated domain values | `feedback_working_style.md:12-16` |
| No silent fallbacks: hard stop plus QC, or a loud opt-in | `feedback_working_style.md:23` |

### 11.2 Goldens

- User, 2026-07-12: "Please do even less goldens so we can move faster." (`feedback_golden_discipline.md:10`).
- The golden is rare; use static proofs, the fast suite and an adversarial workflow (same, `:17-29`).
- Current state: "not re-blessed"; goldens "date from 16-18 July 2026 and already drift" (notebook 2026-10-27). A new mode has no golden to compare against. Do not bless.
- `src/gui_golden/*.tree.txt` keys on widget class names (`project_a11y_golden_widget_class_name.md`).

### 11.3 Boot and flows

- **Boot after construction changes.** The fast suite does not boot the app, so a panel-build crash passes. Run `RAMAN_LOG_LEVEL=WARNING python -m raman.app.gui_capture --session <zip> --out <tmp> --scenario coverage` and grep for `could not open Targeting Setup` or `AttributeError` (`feedback_boot_after_construction_changes.md:20-25`).
- **A flow for every operator-visible entry point.** `PYTHONPATH=src python -m raman.app.gui_flows --flow <name>`, registered in `gui_flows.FLOWS` as `flow_x(objs, workdir, **options)` (`docs/GUI_HARNESS.md:29,65-68`).
- Traps: `QAbstractButton.click()` works on a hidden button, and `offscreen` Qt renders no text and no GL on this machine; use the native platform with `WA_DontShowOnScreen` (`project_gui_flows_harness.md:49-51,64-72`). Flows must silence `os.startfile`; the user came back to a desktop full of Explorer windows (same).
- A test double that replaces more than the thing under test makes a blind spot (`docs/GUI_HARNESS.md:38-42`).
- Test with real `AppState` (`feedback_test_state_against_real_appstate.md`).
- Screenshot real windows for what no assertion can see (`docs/superpowers/specs/2026-07-27-cross-well-results-design.md`, "What would be verified").

### 11.4 Suites

- `pytest src` takes about 31 min; last clean: 7,428 passed, 44 skipped, 0 failed (notebook 2026-10-27).
- **Do not edit source while it runs**: 5 false failures from that (same).
- Workflow build agents must not run the full suite; the orchestrator runs it once afterwards (`feedback_workflow_agents_must_not_run_full_suite.md:20-24,30`).
- CI: `fast-suite` on main and PRs, Ubuntu 3.14, Windows 3.14, Ubuntu 3.12, limit 75 min (`.github/workflows/ci.yml:23-27,44-67`). `project_cloud_ci_setup.md` says 60; that is stale.
- If CI is red, check duration first; a cancel at the limit looks like a failure (`project_cloud_ci_setup.md:91-92`).

### 11.5 Branch habits

- **Actual record:** feature branch (`feat/`, `fix/`, `ui/`), usually a worktree under `.claude/worktrees/`, merged to `main` with a merge commit titled in plain words ("Merge feat/display-layers-labels: cells can no longer be drawn by hand; ..."). `git log --merges`, `git worktree list`. Commit trailer per the harness.
- **Only `main` on GitHub** (`git branch -a`). The user wants it tidy: "I want the online repo to be in good order." (62fbc554, 2026-10-23).
- **The app runs from main:** "so the app I run from main has it" (62fbc554, 2026-10-19). Merging changes what the user launches, and they may have it open while work goes on.
- **Conflicting instructions, newest last.**
  - 2026-10-11: merge finished work to main yourself, tell them after; no pull request gate (`feedback_dont_over_ask.md:26-30`).
  - 2026-10-19 to 2026-10-27: repeated per-merge approvals, "into main locally (no push)", and a separate approval to push (62fbc554, c0a99636). Possibly prefilled buttons.
  - The harness: commit or push only when the user asks.
  - Safest reading: build on a branch, say so, merge and push on approval.
- **Keep one revert handle** when a merge changes measurements: `--no-ff` (`feedback_dont_over_ask.md:30`).
- **Parallel branches silently duplicate** methods and dict keys; `src/test_no_silent_duplicates.py` guards it; merge one at a time (`feedback_parallel_merge_silent_duplicates.md`).
- Worktrees may be stale; agents recompute from code and check their base (`feedback_worktree_may_be_stale.md:31-41`). Cut from a feature branch by hand.
- **Mutation tests:** restore with a backup or a WIP commit, never `git checkout --` on uncommitted work (`feedback_verify_guards_by_mutation.md:29-47`).
- **`main`'s working tree is dirty now:** `.github/workflows/ci.yml`, `RESEARCH_NOTEBOOK.md` (the 2026-10-29 entry), `src/conftest.py`, and untracked `src/test_ci_fast_exit.py`. HEAD is 7d08626 of 2026-10-27. A branch cut from HEAD will not hold that work.

### 11.6 PRs

- PR 1, per-colour channels, closed 2026-10-11 as superseded. Its one comment says every commit was already on main, and I confirmed `fl_slots.py`'s first commit is an ancestor of main. It holds the plain-language decisions and the test plan: three fixed rows (Blue, Green, Red), one plane per row, one gate driving targeting, and two points left for review (old view records, Replace keeps the offset).
- PR 2, multi-coverslip: empty body, 0 comments, merged 2026-09-15.
- PR 3, a save is an experiment: merged 2026-10-11, carries the 2026-10-10 report and review.
- Since 2026-10-11 no PRs: the user chose direct merge over a review page.

### 11.7 What "verified" has meant

Stated by the user:
- "you should be doing these types of checks" (`feedback_dont_over_ask.md:19`, 2026-07-09). Build the check yourself rather than asking them to click.
- "You should have a harness already built for this no?" (89830eec, 2026-07-26).
- Real files, side by side, with few options (`feedback_simple_tests_real_data.md`).
- They judge by looking. They also now run their own check before a merge: "I've done the hands-on checks and they're fine." (62fbc554, 2026-10-20).
- "it is okay to take longer to do robust work" (`feedback_dont_over_ask.md:19`). "we are not done until all issues have been addressed" (same).

As practised by sessions (inferred from entries):
1. A test watched failing first, then a mutation showing it goes red, one statement at a time. Build the clean case end to end too; a guard that can only fire is broken (`feedback_verify_guards_by_mutation.md:49-68`).
2. Real files for size and geometry: measure time and peak RSS once (`feedback_test_on_the_real_file.md:26-29`).
3. A flow clicks the real window on the real pair, and reports N of N (notebook 2026-10-16: 81/81 and others).
4. Full suite on the merged tree, not just on the branch (commit 422e901 "Notebook: the full suite on the merged tree").
5. Adversarial review for cross-module or quantitative changes, each finding checked by a second agent trying to refute it (notebook 2026-10-21; `feedback_adversarial_workflow_catches_real_bugs.md`).
6. Before and after identical fingerprints when behaviour should not change; `data\` unchanged (notebook 2026-10-22).
7. Say what is **not** established (notebook 2026-10-16 "What this does not establish"). Never claim a guard you have not opened (`feedback_check_the_artifact_you_cite.md:63-66`).
8. Guard rendered state, not stored state (`feedback_guard_the_rendered_state.md:23-26`).
9. Probe with distinct values (`feedback_guards_check_bindings_not_values.md`). Do not point destructive agents at real data; use a copy and check (notebook 2026-07-28 "Round three").

### 11.8 Deliverables

Three tiers, decided when made: scratch, `C:/Code/Raman Analysis Archive/<date> <dataset>/` with `INDEX.md`, or `docs/evidence/` in the repo (`feedback_deliverables_outside_scratchpad.md:19-26`).

---

## 12. How the user prefers to be worked with

**Said by the user.**
- "This is all too complicated for me to understand and so unconcise." (1dd19963, 2026-10-11). `feedback_concise.md:18-24` lists words to avoid when a decision is theirs: branch, merge, commit, push, PR, base, fast-forward, upstream.
- "Ask me a series of simple questions to help us work through a plan." (62fbc554, 2026-10-19).
- "put the recommended option upfront in the options" (89830eec, 2026-07-30).
- "I want you to pretend to be a human developer and review this plan" (62fbc554, 2026-10-19).
- Sequence on the last features: questions, design doc, "I approve", plan, developer review, "The plan looks right", build on a branch, hands-on checks, merge (62fbc554, 2026-10-19 and 2026-10-20). `docs/superpowers/specs/2026-10-19-one-click-open-design.md` shows the format: status line, goal, then a numbered list of the user's decisions with their words.
- Reviewer personas: developer, data scientist, UI/UX designer (af416eb8, 9889b6a5, 2026-07-19 and 2026-07-20).
- "it only slows us down that you ask for my approval" (`feedback_dont_over_ask.md:17`, 2026-07-07). Decide expert calls; ask where biology, instrument or methods decide the result.
- "stop asking me this same question just assume yes I want this." (same, `:22`, 2026-07-21).
- Busy and often away: "I am going home for the night please continue without me" (62fbc554, 2026-10-20). "You can make decisions if multiple reviewer/personas have also given the okay" (9889b6a5, 2026-07-22).
- "Show me all figures as they are generated" (c0a99636, 2026-10-22).
- "Make it more concise and no em dashes." (34e0c89c, 2026-07-24).
- Define terms at first use (`feedback-explain-stats-plainly.md`; `feedback_define_notation_show_processing_steps.md`).

**Inferred by earlier sessions.**
- Inspect first; one stage at a time; show outputs (`feedback_working_style.md:12-13`). Note this has an older basis (May) and a later pull toward autonomy.
- Treat every listed feedback item as in scope; never silently defer (`feedback_working_style.md:25`).
- Re-read literal words when a report repeats (`feedback_read_the_request.md:28-35`).
- Surface assumptions on magnification, pixel size and band assignments (`user_herb.md:16`).
- Do not sweep drives for a missing file; ask (`feedback_ask_dont_sweep_disk.md`).

---

## 13. Stale leads to avoid

- `project_pixel_size_is_a_default.md:34` says the user's data is BioTek, "NOT Keyence". The user corrected this: "No my images are from Keyence no longer BioTek Cytation 7." (f0d4d230, 2026-08-06).
- `project_cloud_ci_setup.md` limit of 60 is now 75.
- `STATUS.md` is July and names an old branch. `docs/planning/feedback_punchlist.md` is superseded.
- `project_ui_state.md` is from July; `CENTRAL_MODES` lists six modes, and the app opens on Experiment.
- The 2026-07-28 "File menu has two entries" rule was superseded on 2026-10-19 and 2026-10-20 (`2026-10-19-one-click-open-design.md`).
- `project_blue_stain_is_whole_cell.md` applies to the Doxo live/dead data only, not to Hoechst wells.
