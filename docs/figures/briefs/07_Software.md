# Software — 17 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F69 | CUT | core | The Master Map: one canvas, six package layers, six numbered zoom regions |
| F70 | CUT | core | Two-Master Index: the workflow strip over the architecture stack, with connectors |
| F71 | KEEP | core | End-to-end data path: from a .tiff to a significant wavenumber, module by module |
| F72 | MERGE→F89 | core | The measured dependency graph: imports point down, and the four upward edges that don't run |
| F73 | MERGE→F71 | core | Where the numbers stop and the pixels start: the Qt-free boundary and the one Task that crosses it |
| F74 | KEEP | core | Project → Experiment → Sample → Cell → Point, and the plate that makes it real |
| F75 | KEEP | core | validate(): what the app refuses to analyse |
| F76 | MERGE→F22 | core | One planner, one plan: the eight-step funnel from segmented cells to laser targets |
| F77 | MERGE→G08 | supporting | The session file: one well, one self-contained bundle, written so a crash cannot destroy it |
| F78 | KEEP | core | Every artifact carries what it takes to regenerate itself |
| F79 | MERGE→F80 | core | The verification pyramid: what actually checks this app |
| F80 | KEEP | supporting | Proving the tests: plant a signal, then delete the fix |
| F81 | MERGE→F64 | supporting | One door for data: the governed split, and the four things it refuses |
| G07 | KEEP | core | The raw instrument file, drawn: WITec ASCII text → two readers → typed arrays |
| G08 | KEEP | core | Format evolution: one integer, a migration chain that is still a comment, and the zarr cutover |
| G13 | KEEP | core | The application, as it actually renders: segmentation, gate, results |
| G15 | KEEP | core | The archival unit behind one published number |

---

> **REVISION: CUT** — The Master Map (six package layers, six zoom regions) is a navigation device that exists only because the deck is 113 slides. At ~80 it is unnecessary, and critic 3 is right that it fails in 20 seconds. The fixed F71 is the one software overview that survives.

### F69 — The Master Map: one canvas, six package layers, six numbered zoom regions

**Section:** Software · **Priority:** core · **Type:** master system map: left-to-right flow band across six stacked package layers, mode strip on top, artifact strip below, six numbered dashed zoom-boxes overlaid

**Why this figure exists**

A scientific audience seeing a one-person desktop app assumes a folder of scripts. This figure replaces that assumption in one breath: instrument files enter on the left, six named packages with an *enforced* import order sit in the middle, scientific outputs leave on the right, the five user-facing modes run along the top and the persisted session artifacts along the bottom. It also does a second, purely practical job — it fixes the R1–R6 region labels that every other Software figure in this deck inherits, so when a later slide opens on a permutation-test null distribution the presenter can say "this is region 5" and the audience knows exactly where they are. Without it, a fourteen-figure software section reads as fourteen unrelated implementation details, and the single most important structural fact — that the spectrum leaves the app, goes to the WITec, and comes back — never gets stated.

**The one takeaway**

*A label-free Raman spectrum becomes a predicted stain readout through six named, individually testable package layers — and every other software figure in this deck is a labelled zoom into one numbered region of this canvas.*

**What it must show**

**A · TOP STRIP — the five modes** (verified correction: five, not four)
- Five modes registered on `ModeRouter`, all `kind="central"`: `Help`, `Targeting Setup`, `Explore`, `Results`, `Experiment` *(src/raman/app/napari_explorer.py:1496–1505)*. Menubar order is `Experiment · Targeting Setup · Explore · Results` with Help wired separately *(napari_explorer.py:1105–1109)*; draw the strip in menubar order and put `Help` last.
- Strip caption: `MODES — one napari window, one central widget, swapped` *(app_shell.py ModeRouter/ModeStyler; central_swapper.py)*.

**B · LEFT — three instrument inputs, no code**
- `Brightfield` — one pre-stitched `.tiff` (`Load Bright Field Image` → `Add Tiff File`, *targeting_window.py:336, :339*).
- `Fluorescence` — "a single same-FOV multichannel fluorescence tiff overlaid on the brightfield cells" *(verbatim, src/raman/imaging/fl_channels.py:1–3)*; `Load Fluorescence Channel Image` → `Add Tiff File` *(targeting_window.py:1931, :1933)*.
- `Raman 532 nm` — WITec point-list results, parsed by `pointlist_results.py` *(src/raman/session/pointlist_results.py:1–7)*.

**C · MIDDLE — six package rows, top→bottom in the enforced import order** (`app → targeting/analysis → imaging → session → core`, imports point **down**, *docs/CODEBASE_HEALTH.md:14–28*). Row gutter carries package name, one-line role, module count, LOC:

| Row | Name | Role (one line, on canvas) | Modules | LOC |
|---|---|---|---|---|
| 1 | `app` | one napari QMainWindow; the modes above swap its central widget | 15 | 7,437 |
| 2 | `targeting` | plan and export what the laser visits | 20 | 12,625 |
| 3 | `analysis` | ingest, statistics, embeddings | 41 | 12,995 |
| 4 | `imaging` | register, segment, read fluorescence, place points | 25 | 6,509 |
| 5 | `session` | parse instrument results, validate, persist | 11 | 2,936 |
| 6 | `core` | AppState, background tasks, logging, provenance | 18 | 2,501 |

Totals: **130 non-test modules · 45,003 LOC · 134 test files** (counting rule: `src/raman/<pkg>/**/*.py`, excluding `test_*.py`, including `__init__.py`; measured at the deck snapshot — see *Data / assets needed*, the repo is under active development and these drift).
- One measured annotation under the stack: `89 of 122 modules never import Qt` (rule excludes `__init__.py`; core 1 of 17 · session 0 of 10 · imaging 0 of 24 · analysis 12 of 38 · targeting 8 of 19 all deferred · app 12 of 14).
- `app` and `core` are drawn as **full-width bands** — they span every region rather than belonging to one. `core` carries `app_state · qt_worker · app_logging · provenance`; `app` carries `napari_explorer · central_swapper · mode_wiring`.

**D · THE SIX NUMBERED ZOOM REGIONS** — dashed boxes overlaid left→right; box **height = which layers the stage touches** (all module filenames verified present, 2026-07-20):

| # | Region name | Layer span | Anchor module drawn on canvas | Also inside (speaker notes) |
|---|---|---|---|---|
| R1 | `REGISTRATION` | imaging | `landmark_fit.py` | `registration.py`, `register_landmarks.py` |
| R2 | `SEGMENTATION` | imaging | `nucleus_seg.py` | `segment_mosaic.py`, `segmentation.py`, `cell_edit.py` |
| R3 | `GATE · TARGET · EXPORT` | targeting + analysis + imaging | `targeting_export.py` (targeting), `gating.py` (analysis), `cell_sampling.py` (imaging) | `fl_channels.py`, `focal_bands.py`, `pointlist_export.py` |
| R4 | `INGEST · PROVENANCE` | analysis + session | `analysis_ingest.py` (analysis), `raman_dataset.py` (session) | `build_recipe.py`, `pointlist_results.py` |
| R5 | `STATISTICS` | analysis | `group_stats.py` | `correlation.py`, `coprimary.py` |
| R6 | `EMBEDDINGS · MODEL` | analysis | `results_snapshot.py` | `embedding_runner.py`, `shape_clustering.py` |

- **R4 is the choke point** and must be marked as such: every build ends at `RamanDataset.from_art(result).validate_or_raise("analysis_ingest")` *(src/raman/analysis/analysis_ingest.py:220–228)*. One-word callout on the box: `one door`.
- **R6 carries a BUILD-STATUS stripe split in two**: left portion solid (built), right portion vertical-hatched `NEUTRAL-3` with `SPECIFIED, NOT BUILT` in ANNOTATION caps at its bottom-right. Verified: `grep -rlE "RandomForest|LogisticRegression|roc_auc|cross_val" src/ tools/` returns **zero files**; the design lives only in `docs/superpowers/specs/2026-07-15-ml-tab-design.md`.

**E · THE INSTRUMENT GAP** — between R3 and R4 the flow leaves the software entirely. Draw a break in the flow band, `INSTRUMENT`-coloured, labelled `WITec · 532 nm acquisition — outside the app`. This is the single most important structural fact on the canvas.

**F · BOTTOM STRIP — persisted artifacts** *(all from src/raman/session/)*
- `session .zip` — `schema_version 3`, hash-gated copy-forward, already-compressed binaries STORED, `.tmp` + atomic `os.replace` *(session_io.py:30; session_incremental.py:1–17)*.
- `session scratch/` — the per-load extract dir, dropped only once the next load commits *(session_io.py:33–59)*.
- `results_embeddings_cache_<session_key>.npz` — per session, never project-wide *(napari_explorer.py:1301, :1313)*.

**G · RIGHT — three scientific outputs**
- `Significant wavenumbers` / `max-stat FWER + permutation-FDR from one null` *(src/raman/analysis/group_stats.py:1–27; README.md:36–44)*.
- `results.csv` / `per cell, incl. pca, cluster_kmeans3` *(src/raman/analysis/results_snapshot.py:77–128)*.
- `Predicted stain readout` — drawn in the **BLANK** encoding (no fill, dashed outline) with `SPECIFIED, NOT BUILT` beneath, matching R6. The endpoint of the takeaway is honestly marked as the one hop that does not ship yet.

**Layout**

Single canvas 13.333 × 7.5 in, one panel, no sub-panel letters. Live width 12.23 in (x 0.55 → 12.78).

- **Title band** y 0.45–1.20. Title at TITLE 28/600 left margin; `SOFTWARE` right-aligned ANNOTATION caps `INK-2`; `F69` in ANNOTATION mono above it.
- **Mode strip** y 1.24–1.62 (0.38 in). Caption `MODES — one napari window, one central widget, swapped` at x 0.55 in ANNOTATION; five chips right of it, each 0.28 in tall, auto-width + 0.14 in inner padding, 0.10 in apart, ending at x 12.78. ≈ **6 % of canvas**.
- **Region-name header** y 1.70–1.94. Above each region column: a 0.30 in filled number chip (`R1`…`R6`) then the region name in LABEL 16/500 caps, +40/1000 tracking.
- **Body / layer stack** y 1.98–6.00 (4.02 in). ≈ **54 % of canvas.**
  - *Layer gutter* x 0.55–1.83 (1.28 in). Three lines per row: package name LABEL 16/500 **JetBrains Mono**, then `N modules` and `N,NNN LOC` in ANNOTATION `INK-2`. Header above the gutter at y 1.70: `LAYERS (imports point down ↓)`.
  - *Input column* x 1.91–3.01 (1.10 in). Three chips stacked, each 1.10 × 0.72 in, vertically centred on the imaging + session rows. Each = a 0.22 in thumbnail + two ANNOTATION lines.
  - *Region area* x 3.09–11.45 (8.36 in). Six columns of **1.33 in** with 0.075 in gaps: R1 3.09–4.42 · R2 4.50–5.83 · R3 5.90–7.23 · R4 7.31–8.64 · R5 8.71–10.04 · R6 10.12–11.45.
  - *Output column* x 11.53–12.78 (1.25 in). Three chips stacked, each 1.25 × 0.80 in.
  - *Rows*, each 0.62 in tall with 0.06 in gaps, top→bottom: app 1.98–2.60 · targeting 2.66–3.28 · analysis 3.34–3.96 · imaging 4.02–4.64 · session 4.70–5.32 · core 5.38–6.00.
  - *Module chips* sit at the intersection of a region column and a layer row, 1.21 in wide, ANNOTATION 13 pt JetBrains Mono. **Wrap rule:** a filename longer than 12 characters breaks after its underscore onto a second mono line (`analysis_` / `ingest.py`). Never shrink below 13 pt.
  - *Flow arrow*: one 2 px `INK-2` dataflow arrow with an open 30° V-head at y 1.94, running from the input column's right edge to the output column's left edge, passing beneath the region-name header. Payload labels ride it at three points only, in ANNOTATION mono: `BF .tiff + FL .tiff` (into R1) · `WITec point-list .csv` (into R4) · `RamanDataset — validated` (into R5).
  - *Instrument gap*: the arrow is interrupted between R3 and R4 by a 0.34 in break; a 3 px `INSTRUMENT` vertical bar fills it, label beneath in ANNOTATION.
  - *One measured annotation* below the stack at x 0.55, y 6.06: `89 of 122 modules never import Qt`.
- **Artifact strip** y 6.10–6.55, x 0.55–10.05 only (the locator inset owns the right end). `PANEL` band, 1 px `RULE` top border, caption `PERSISTED` at the left, three mono chips each on two ANNOTATION lines. ≈ **7 % of canvas.**
- **Locator inset** x 10.18–12.78, y 6.03–6.55 (2.60 × 0.52 in). 18-segment rail, segments 5–18 filled `SOFTWARE` with a 1 px `INK` outline around the run; caption `S05–S18 · REGISTER → MODEL`.
- **Takeaway strip** y 6.65–7.10. 3 px left rule in `SOFTWARE`, sentence at HEAD 20/600 `INK`.

**Reading order:** title → mode strip → input chips → R1 number chip and rightward along the flow → down into the layer rows the dashed boxes cover → the instrument gap → output chips → artifact strip → takeaway.

**Color & style application**

- `PAPER #FFFFFF` canvas; every layer row `PANEL #F5F7FA` fill with a 1 px `RULE #C7CDD6` border and a **4 px left accent bar** per §6.11 — `SOFTWARE #46618C` on `targeting`, `analysis`, `imaging`, `session`, `core` (pure/Qt-free-dominant); `HUMAN #A8623C` on the `app` row alone (Qt-bound), which visually ties it to the mode strip directly above.
- **Mode chips:** `UI-LAYER` fill `#EDD9CE` with a 1.5 px `HUMAN #A8623C` stroke, text `INK #1F2937`. Deliberate: UI is where the human touches the software.
- **Input chips:** `PANEL` fill, 1.5 px `INSTRUMENT #3A3F45` stroke. Each carries one physical-register thumbnail — the only licensed mixing of registers on this canvas (§2): brightfield = a 0.22 in square, `BF` fill `#E9EBEE` / stroke `#8C9196`; fluorescence = the **fluorescence-tile motif**, `FL1 #2E74D9` at 35 % tint with a 1 px `FL1` border; Raman = the **spectrum-sparkline motif**, a single 1.5 px `RAMAN-532 #17A81A` polyline, 4:1 aspect, no fill.
- **Instrument gap bar:** `INSTRUMENT #3A3F45`, 3 px.
- **Region boxes:** 1.5 px `INK-2 #5B6572` dashed `4,3`; number chip = a 0.30 in filled `INK #1F2937` square with `PAPER` text. Region names `INK`.
- **R6 status stripe** and the `Predicted stain readout` output chip: vertical hatch on `NEUTRAL-3 #98A1AC` and the `BLANK` encoding (no fill, `INK-2` dashed 1.5 px outline) respectively — hatch angle **vertical = planned/not-built**, per §3.
- **Flow arrow:** 2 px `INK-2` with an open V-head (dataflow, an artifact moves). No causality arrows anywhere on this canvas — nothing here asserts "this caused that".
- **Artifact strip:** `PANEL` band, `RULE` border, mono text `INK`, second lines `INK-2`.
- **Takeaway rule:** `SOFTWARE #46618C` — the figure's dominant semantic colour.
- **Reserved hues used exactly once each and never as a category:** `RAMAN-532` only in the input sparkline, `FL1` only in the fluorescence tile, `INSTRUMENT` only on the acquisition gap and input strokes. No `PROBLEM`, no `FIX`, no `SIG`, no `CELL-EDGE`, no `NUCLEUS` on this canvas.
- **Grayscale/CVD:** every distinction is carried by position (row, column, strip) plus a direct text label; the only two fills that could be confused (`UI-LAYER` tint vs `PANEL`) differ by border colour *and* live in different strips.

**Annotations & callouts**

- Title: `The master map: one canvas, six package layers, six numbered zoom regions`
- Strip captions: `MODES — one napari window, one central widget, swapped` · `LAYERS (imports point down ↓)` · `INPUTS` · `OUTPUTS` · `PERSISTED`
- Mode chips: `Experiment` `Targeting Setup` `Explore` `Results` `Help`
- Input chips (line 1 / line 2): `Brightfield` / `one pre-stitched .tiff` — `Fluorescence` / `same-FOV multichannel .tiff` — `Raman 532 nm` / `WITec point-list results`
- Layer rows (name / role / badges): `app` / `one napari QMainWindow; the modes above swap its central widget` / `15 modules · 7,437 LOC` — `targeting` / `plan and export what the laser visits` / `20 modules · 12,625 LOC` — `analysis` / `ingest, statistics, embeddings` / `41 modules · 12,995 LOC` — `imaging` / `register, segment, read fluorescence, place points` / `25 modules · 6,509 LOC` — `session` / `parse instrument results, validate, persist` / `11 modules · 2,936 LOC` — `core` / `AppState, background tasks, logging, provenance` / `18 modules · 2,501 LOC`
- Region labels: `R1 REGISTRATION` · `R2 SEGMENTATION` · `R3 GATE · TARGET · EXPORT` · `R4 INGEST · PROVENANCE` · `R5 STATISTICS` · `R6 EMBEDDINGS · MODEL`
- Module chips: `landmark_fit.py` · `nucleus_seg.py` · `targeting_export.py` · `gating.py` · `cell_sampling.py` · `analysis_ingest.py` · `raman_dataset.py` · `group_stats.py` · `results_snapshot.py`
- Flow payloads: `BF .tiff + FL .tiff` · `WITec point-list .csv` · `RamanDataset — validated`
- Gap label: `WITec · 532 nm acquisition — outside the app`
- R4 callout: `one door`
- R6 status: `SPECIFIED, NOT BUILT`
- Under-stack annotation: `89 of 122 modules never import Qt`
- Artifact chips: `session .zip` / `schema_version 3 · atomic replace` — `session scratch/` / `dropped when the next load commits` — `results_embeddings_cache_<key>.npz` / `per session, never project-wide`
- Output chips: `Significant wavenumbers` / `max-stat FWER + permutation-FDR from one null` — `results.csv` / `per cell, incl. pca, cluster_kmeans3` — `Predicted stain readout` / `SPECIFIED, NOT BUILT`
- Locator caption: `S05–S18 · REGISTER → MODEL`
- Takeaway: `A label-free Raman spectrum becomes a predicted stain readout through six named, individually testable package layers — and every other software figure in this deck is a labelled zoom into one numbered region of this canvas.`

**Deliberately omitted**

- **Import-edge weights and arrows between layers** — that is the dedicated layer-map figure's job; duplicating it here would push this canvas past nine objects.
- **The full 130-module inventory** — one anchor module per region rewards the second look; the rest belong in speaker notes.
- **The S1–S18 stage boxes and the three actor lanes** — F19 owns the workflow rail; F69 owns the code.
- **napari / Qt / Python branding and any UI chrome** (menus, tabs, title bars) — the mode strip is block structure only, per §7.
- **The live/dead ML baseline numbers** (ρ, AUC) — they belong on the ML figures; here they would imply R6 ships.

**Data / assets needed**

None — fully schematic, no micrographs, no plots, no exports. Two presenter obligations:

1. **Re-measure the counts on the morning of the talk.** The repo is under active development (HEAD moved during the drafting of this brief); a re-run at commit `9bd78f9` already gave 131 modules / 45,171 LOC / 136 test files against the deck snapshot's 130 / 45,003 / 134. Re-run and update the six gutter badges and the totals with:
   `python -c "import os,glob;[print(p,len([f for f in glob.glob(os.path.join('src','raman',p,'**','*.py'),recursive=True) if not os.path.basename(f).startswith('test_')]),sum(sum(1 for _ in open(f,encoding='utf-8',errors='replace')) for f in glob.glob(os.path.join('src','raman',p,'**','*.py'),recursive=True) if not os.path.basename(f).startswith('test_'))) for p in ['core','session','imaging','analysis','targeting','app']]"`
2. **Re-run the not-built check before claiming R6's status**, so the hatched stripe stays honest: `grep -rlE "RandomForest|LogisticRegression|roc_auc|cross_val" src/ tools/` must still return nothing.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in vector architecture map on white `#FFFFFF`, Inter type (filenames in JetBrains Mono), no 3D, no shadows, no gradients, no icons. Title top-left: "The master map: one canvas, six package layers, six numbered zoom regions"; "SOFTWARE" right-aligned in grey `#5B6572`. Below the title, a strip of five chips filled `#EDD9CE` with `#A8623C` borders: Experiment, Targeting Setup, Explore, Results, Help. The body is six stacked full-width rows filled `#F5F7FA` with 1 px `#C7CDD6` borders and a 4 px left accent bar — `#46618C` on targeting, analysis, imaging, session, core, and `#A8623C` on the top row, app. A left gutter names each row and gives "N modules · N,NNN LOC". At the far left, three input chips outlined `#3A3F45`: Brightfield, Fluorescence, Raman 532 nm; the Raman chip carries a thin green `#17A81A` spectrum line, the fluorescence chip a blue `#2E74D9` tinted square. Overlay six numbered dashed `#5B6572` boxes left to right — R1 REGISTRATION, R2 SEGMENTATION, R3 GATE · TARGET · EXPORT, R4 INGEST · PROVENANCE, R5 STATISTICS, R6 EMBEDDINGS · MODEL — each box only as tall as the rows it covers, each containing one small mono filename. A grey arrow runs left to right beneath the region names and is broken between R3 and R4 by a dark `#3A3F45` bar labelled "WITec · 532 nm acquisition — outside the app". R6's right third is vertically hatched grey and labelled "SPECIFIED, NOT BUILT". Three output chips sit at the right; the last has no fill and a dashed outline. A bottom strip lists three file names in mono. A one-sentence takeaway sits along the bottom behind a 3 px `#46618C` rule.

---

> **REVISION: CUT** — Two-Master Index is furniture - an addressing scheme for figures, not a claim about the science or the system. Nothing in it survives F69's removal.

### F70 — Two-Master Index: the workflow strip over the architecture stack, with connectors

**Section:** Software · **Priority:** core · **Type:** specification plate: address grammar as worked examples, life-size dimensioned locator inset (18-segment stage rail over 6-cell package rail plus connector), three-state highlight legend

**Why this figure exists**

A deck this wide fails in the Q&A, not in the talk: someone says "go back to the slide with the masks" and nobody can say which pipeline stage that was or which module drew it. This plate fixes a permanent two-part address on every detail figure — one half pointing at the S01–S18 workflow master (F19), the other at the six-package architecture master (F69) — and specifies the corner inset that renders that address pre-attentively, at the same absolute position on every slide. It also fixes the two escape hatches that keep the scheme honest: a figure with no code behind it (a protocol table, an instrument photo) prints an em dash rather than a blank, and a figure that genuinely spans three or more packages must say `cross-cutting` instead of quietly claiming one. Without this plate the inset drifts — different sizes, different corners, invented colours — and stops reading as a fixed instrument.

**The one takeaway**

*Every figure carries a two-part address — which workflow stage it belongs to, drawn above which package produced it, joined by a connector tick — so any slide can be located in the pipeline and in the codebase from its corner alone.*

**What it must show**

**Reconciliation note (binding).** The commissioning line specified a 9-cell stage rail. That is stale: VISUAL_SYSTEM §5 and F19 both fix the canonical rail at **18 segments (S01–S18) grouped into six phases 4 / 4 / 4 / 2 / 3 / 1** — `BENCH · REGISTER · PLAN · ACQUIRE · RE-JOIN · MODEL`. This plate is drawn to 18, because F70's whole job is to specify what is printed on ~100 other figures; a spec plate that contradicts them would be worse than none. The genuine addition here is the **second rail** (packages) and the **connector**.

**Address grammar** — `S<nn> · <PHASE> / <package>`

- The stage half is an S-number from F19's rail plus its phase name (F19, "Canonical S-numbering", 18 stages in 6 phases).
- The package half is one of exactly six real directory names under `src/raman/` — **verified by directory listing 2026-07-20**: `core`, `session`, `imaging`, `analysis`, `targeting`, `app`. Non-test module counts, measured the same day: core 17 · session 10 · imaging 24 · analysis 38 · targeting 19 · app 14 = **122 modules**.
- Rail order is frozen to the enforced layer order, read bottom-of-stack → top: `core → session → imaging → analysis → targeting → app`, from `docs/CODEBASE_HEALTH.md:17` ("imports pointing **down** the layer order `app → targeting/analysis → imaging → session → core`"). `analysis` and `targeting` are peer layers; their left-right order is fixed alphabetically, by fiat, so the rail never reorders.

**Three worked examples, all verified against the repo**

| Address | What it addresses | Primary owner (verified) |
|---|---|---|
| `S07 · REGISTER / imaging` | Cellpose cell + nucleus masks | `segment_mosaic.py` (docstring: "run a segmenter (Cellpose) on each block… centroid-in-core"), `segmentation.py` |
| `S11 · PLAN / targeting` | focal Z-banding | `targeting_surface.py`; **collaborator** `imaging/focal_bands.py` ("bin them into bands of width = 2 × tolerance") — collaborator goes in the caption, never in the address |
| `S17 · RE-JOIN / analysis` | per-wavenumber permutation test | `group_stats.py` (docstring: "per-wavenumber, two-tailed **permutation test**") |

**Two escape hatches, both required**

- **No code behind it** → `S02 · BENCH / —`. An em dash, never a blank, so a missing address is visibly a bug rather than an oversight.
- **Architecture-only, no scientific stage** → drop the stage half entirely: `A / all`, stage rail drawn all-inactive. Worked example, the CI-ratchet figure: `src/test_codebase_metrics.py:17` `MAX_FN_LINES = 796` and `src/test_codebase_metrics.py:203` `MAX_SUBSCRIPTS = 424` — **both values read from the file today** (note: 424, not the 423 quoted in two other section entries).
- **Spans 3+ packages** → activate no package cell and write `S16 · RE-JOIN / cross-cutting`. At most **2** package cells may ever be active at once; this is a forcing function, because a figure that cannot name one or two owning packages is usually two figures.

**Life-size inset geometry** (13.333 × 7.5 in canvas; all figures below are in inches at 1×)

- Overall block **2.60 × 0.72 in**. Anchored bottom-right: right edge on the right margin `x = 12.78`, bottom edge `y = 6.55` (0.10 in above the TAKEAWAY strip). Identical absolute position on every slide — never moves, resizes or reflows. This extends VISUAL_SYSTEM §5's single-rail 2.60 × 0.52 in inset by exactly the 0.20 in the package rail and connector need; width and anchor are unchanged.
- **Row 1, stage rail** `y 5.83–5.99`: 18 segments, each **0.115 × 0.16 in**, gap **0.012 in** inside a phase, **0.05 in** between phases. Width = 18(0.115) + 12(0.012) + 5(0.05) = **2.464 in**. A 1 px phase tick sits beneath each of the six groups.
- **Connector gutter** `y 5.99–6.13`, 0.14 in.
- **Row 2, package rail** `y 6.13–6.29`: 6 cells, each **0.369 × 0.16 in**, gap **0.05 in**. Width = 6(0.369) + 5(0.05) = **2.464 in** — flush with row 1 by construction.
- **Caption band** `y 6.37–6.55`: the literal address string, ANNOTATION 13 pt JetBrains Mono, right-aligned to `x = 12.78`.
- **Connector tick**: 1.5 px `INK` line from the bottom-centre of the active stage cell to the top-centre of the active package cell, one 90° elbow at the gutter mid-line `y = 6.06` when they are not vertically aligned. Worked: S07's centre is `x = 11.038`, `imaging`'s is `x = 11.203` → a 0.165 in elbow. This is what makes the inset a miniature of F19-over-F69 rather than two unrelated progress bars.

**Corrections to the commissioning notes, made here and binding**

- **No text inside any rail cell, ever.** 13 pt is the deck's hard floor (VISUAL_SYSTEM §4/§8) and a two-digit Inter numeral is ≈0.20 in wide — it cannot fit a 0.115 in segment. The commissioned "11 pt bold in-cell label" is therefore illegal twice over. The active cell is identified by fill, outline and position; it is **named in the caption**.
- **No per-section colour.** ACTIVE is always `SOFTWARE` `#46618C` (VISUAL_SYSTEM §5). The "presenter must supply the section palette" placeholder is void.
- Canvas is 13.333 × 7.5 in, type is Inter + JetBrains Mono (§4/§8) — the other two supplied placeholders are void as well.

**Layout**

Three panels, split 6 + 6, plus one free-standing life-size specimen in the corner. Reading order A → B → C → specimen.

- **TITLE band** `y 0.45–1.20`: title at TITLE 28/600 on one line, left margin. `SOFTWARE` right-aligned in ANNOTATION caps `INK-2`; `F70` in ANNOTATION mono directly above it.
- **Panel A — "Anatomy (drawn 3×)"**, `x 0.55–6.29`, `y 1.30–4.40`. The inset enlarged to exactly 3× (7.80 × 2.16 in nominal, cropped to fit: draw the first 10 stage segments plus an ellipsis break, all 6 package cells). Every dimension carried on `INK-2` dimension lines with real arrowheads and a unit: `2.60 in` overall width (above), `0.72 in` overall height (right), `0.115 in` one stage segment, `0.369 in` one package cell, `0.16 in` row height, `0.05 in` phase gap, `0.14 in` gutter. Leader lines, ANNOTATION 13 pt, name each part: `stage rail — 18 segments = S01…S18 (F19)`, `phase tick`, `connector tick, 1.5 px`, `package rail — the 6 directories under src/raman/ (F69)`, `address caption — 13 pt mono`. Phase names `BENCH REGISTER PLAN ACQUIRE RE-JOIN MODEL` in ANNOTATION caps under their groups; package names `core session imaging analysis targeting app` in ANNOTATION mono under their cells. ≈32 % of canvas.
- **Panel B — "Three-state highlight"**, `x 0.55–6.29`, `y 4.66–6.55`. Three stacked rows, 0.55 in apart. Each row: a 5-segment rail fragment at 1× on the left (`x 0.75–1.45`), the state name in LABEL caps +40/1000 (`x 1.65`), the rule in ANNOTATION to its right. A single ANNOTATION rule line closes the panel. ≈18 %.
- **Panel C — "Address grammar"**, `x 6.59–12.78`, `y 1.30–5.55`. Header line: the grammar itself, `S<nn> · <PHASE> / <package>`, at HEAD 20/600 in JetBrains Mono. Then a 3-column table-graphic with 1 px `RULE` horizontal rules only (no verticals, no fills): col 1 `x 6.59–9.15` the literal address in mono; col 2 `x 9.25–11.05` what it addresses; col 3 `x 11.15–12.78` the owning file in mono. Three worked-example rows, then a heavier 1.5 px `RULE` divider and the sub-head `ESCAPE HATCHES` in LABEL caps, then three hatch rows. ≈36 %.
- **Life-size specimen**, `x 10.18–12.78`, `y 5.83–6.55` — exactly the coordinates given above, so the plate demonstrates the anchor by using it. Set to the first worked example. One ANNOTATION `INK-2` line to its left at `y 6.15`: `1× — the real thing, at its permanent position`. ≈5 %.
- **TAKEAWAY strip** `y 6.65–7.10`, full width, 3 px left rule in `SOFTWARE`, sentence at HEAD 20/600 `INK`.
- **No corner locator inset of F70's own.** VISUAL_SYSTEM §5 omits the inset on the master figures; the same exemption applies to the plate that specifies it. The corner object is a labelled specimen, not F70's address.

**Color & style application**

- **INACTIVE cell** — fill `NEUTRAL-1` `#DDE1E7`, 1 px `RULE` `#C7CDD6` stroke, no label. Inactive cells are texture, not content.
- **ACTIVE cell** — fill `SOFTWARE` `#46618C`, 1 px `INK` `#1F2937` outline drawn around the whole active run. This is the only saturated colour in the inset and it means exactly one thing: *you are here*.
- **CONTEXT cell** (optional, Pipeline sequences only) — fill `NEUTRAL-2` `#BFC6CF` **plus** a 1 px `INK-2` `#5B6572` dashed outline, no label. The dash is load-bearing: `NEUTRAL-1` and `NEUTRAL-2` are only ≈10 L* apart, under the ≥25 L* same-shape rule, so value alone cannot carry this state (VISUAL_SYSTEM §3).
- **Connector tick** — 1.5 px `INK` `#1F2937`, no arrowhead. It is an *identity* mark, not a dataflow or causality arrow, so it carries neither head style (§6.7).
- Panels: `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 0.18 in inner padding. Dimension lines, leaders, units and the specimen caption: `INK-2` `#5B6572`. Table rules: `RULE`. Body type `INK` `#1F2937`.
- Motifs reused: §6.11 architecture layer-block colour logic (`SOFTWARE` = pure/Qt-free package accent) is the source of the active fill; §5 locator-inset geometry is extended, not replaced. No physical, statistical or problem/fix register appears anywhere on this plate — no green, no blue, no crimson, no teal, no amber. That absence is deliberate: the inset must never compete with the figure it sits on.
- Type: Inter throughout; JetBrains Mono for every address string, package name and file name; nothing below 13 pt.

**Annotations & callouts**

- Title: `Two-master index: the workflow strip over the architecture stack`
- Panel A head: `A — Anatomy (drawn 3×)`
- Panel A leaders: `stage rail — 18 segments = S01…S18 (F19)` · `phase tick` · `connector tick, 1.5 px` · `package rail — the 6 directories under src/raman/ (F69)` · `address caption — 13 pt mono`
- Panel A dimensions: `2.60 in` · `0.72 in` · `0.115 in` · `0.369 in` · `0.16 in` · `0.05 in` · `0.14 in`
- Panel A anchor note: `Bottom-right. Right edge on the right margin, bottom edge 0.10 in above the takeaway strip. Never moves.`
- Panel B head: `B — Three-state highlight`
- Panel B rows: `INACTIVE — NEUTRAL-1 fill, 1 px RULE stroke, no label` · `ACTIVE — SOFTWARE fill, 1 px INK outline round the run, no label` · `CONTEXT — NEUTRAL-2 fill + dashed INK-2 outline; Pipeline sequences only`
- Panel B rule line: `No text inside any cell — 13 pt will not fit in 0.115 in. The cell is named in the caption.`
- Panel C head: `C — Address grammar` ; grammar line `S<nn> · <PHASE> / <package>`
- Panel C rows: `S07 · REGISTER / imaging` — `Cellpose cell + nucleus masks` — `segment_mosaic.py` · `S11 · PLAN / targeting` — `focal Z-banding` — `targeting_surface.py` · `S17 · RE-JOIN / analysis` — `per-wavenumber permutation test` — `group_stats.py`
- Panel C sub-head: `ESCAPE HATCHES`
- Hatch rows: `S02 · BENCH / —` — `no code behind it` — `em dash, never blank` · `A / all` — `architecture only, no stage` — `test_codebase_metrics.py:17, :203` · `S16 · RE-JOIN / cross-cutting` — `spans 3+ packages` — `activate no package cell`
- Panel C footer: `At most 2 package cells active. No inset on F19, F69, F70, or section dividers.`
- Specimen caption: `1× — the real thing, at its permanent position` and, inside the inset, `S07 · REGISTER / imaging`
- Takeaway: `Every figure carries a two-part address — stage above, package below, joined by a tick — so any slide can be located in the pipeline and in the codebase from its corner alone.`

**Deliberately omitted**

- Per-cell text inside the rails — 13 pt cannot fit 0.115 in, and the caption already names the active cells.
- A colour key for the six packages — six hues would burn the reserved palette for a rail whose order is frozen and printed once on F69.
- The S01–S18 stage names — they belong to F19; repeating them here turns a spec plate into a second master.
- Module counts / LOC badges on the package cells — the address is an identifier, not a metric, and the numbers drift daily.
- A dark-variant mock-up — the swap is mechanical (§8) and adding it would double the plate for no new rule.

**Data / assets needed**

None — fully schematic, and every literal in it is already verified: the six package names and their module counts (directory listing of `src/raman/`, 2026-07-20), `src/raman/imaging/segment_mosaic.py`, `src/raman/imaging/segmentation.py`, `src/raman/imaging/focal_bands.py`, `src/raman/targeting/targeting_surface.py`, `src/raman/analysis/group_stats.py`, `src/test_codebase_metrics.py:17` (`MAX_FN_LINES = 796`) and `:203` (`MAX_SUBSCRIPTS = 424`), and `docs/CODEBASE_HEALTH.md:17` for the layer order. The three placeholders carried in the working notes (section palette, typefaces, canvas size) are all resolved by the binding visual system and must not be drawn as placeholders. The only thing the presenter must do is confirm F19 and F69 keep their numbers in the final deck order, since both are named on this plate.

**Prompt for a graphics AI**

Draw a flat 16:9 specification plate, 13.333 × 7.5 in, white `#FFFFFF`, Inter type, mono for identifiers, nothing under 13 pt, no shadows or gradients. Title top-left: "Two-master index: the workflow strip over the architecture stack"; "F70" and "SOFTWARE" top-right in grey `#5B6572`. Left half, panel A: a two-row miniature rail enlarged 3× — top row 18 small rectangles grouped 4/4/4/2/3/1 under labels BENCH REGISTER PLAN ACQUIRE RE-JOIN MODEL; bottom row 6 wider rectangles labelled core session imaging analysis targeting app. All cells fill `#DDE1E7` with `#C7CDD6` hairlines, except the 7th stage cell and the "imaging" cell which fill `#46618C` with a `#1F2937` outline; a 1.5 px `#1F2937` elbowed tick joins their centres. Grey `#5B6572` dimension lines label 2.60 in, 0.72 in, 0.115 in, 0.369 in. Lower-left panel B: three legend rows — INACTIVE, ACTIVE, CONTEXT (`#BFC6CF` with a dashed `#5B6572` outline). Right half, panel C: a rule-only table of mono addresses `S07 · REGISTER / imaging`, `S11 · PLAN / targeting`, `S17 · RE-JOIN / analysis`, then ESCAPE HATCHES: `S02 · BENCH / —`, `A / all`, `S16 · RE-JOIN / cross-cutting`. Bottom-right corner: the same rail at 1×, captioned `S07 · REGISTER / imaging`. Bottom strip: a 3 px `#46618C` rule and the takeaway sentence in `#1F2937`.

---

> **COMPLEXITY FIX** — Ten hops labelled with module names in one row - and per critic 2 it omits both instrument boundaries and the per-band merge, so the hardest-to-read figure is also incomplete.
>
> *Fix:* Redraw as three swim-bands with a hop count each, not ten equal boxes: INSTRUMENT IN (FL imager tiff; WITec ASCII export) -> APP (segment, plan, ingest) -> NUMBER (significant wavenumber). Put the per-band merge on the seam it actually sits on. Module filenames drop to small type, readable only on the printed copy.

### F71 — End-to-end data path: from a .tiff to a significant wavenumber, module by module

**Section:** Software · **Priority:** core · **Type:** horizontal pipeline with one lane per hop: artifact in → owning module (real filename) → artifact out, with the five app modes as a parallel rail above

**Why this figure exists**

After the master map (F69) shows the territory, the audience still cannot answer the question a software-heavy thesis talk always provokes: *where, exactly, does my cell's spectrum come from, and what code touched it?* This figure walks one cell's data along the single path it actually takes and prints the owning module's real basename at every hop, so a reader who wants to audit a number knows which file to open. It simultaneously pins each hop to the app mode and panel the operator drives, which kills the usual confusion that the "conceptual pipeline" and the "literal navigation model" are two different things — they are the same eight steps. Without it, every downstream methods figure floats: the permutation test looks like an isolated statistic rather than the last link in a chain that began with a landmark click. It also lands one non-obvious structural fact for free: all eight owning modules are pure and Qt-free, so the Qt lives only in the rail.

**The one takeaway**

*Every transformation from brightfield .tiff to significant wavenumber is owned by one named, Qt-free module — the pipeline is a list of files you can open, not a metaphor.*

**What it must show**

Eight hops, each a stacked lane. Module column carries the real basename; artifact column carries the real produced artifact. All facts below verified by reading the cited file at 2026-07-21.

- **Inputs** — `bright_field.tiff` (one pre-stitched brightfield tiff; panel "Load Bright Field Image", button "Add Tiff File" — `src/raman/targeting/targeting_window.py:336,339`) and `fluorescence.tiff` ("a single same-FOV multichannel fluorescence tiff overlaid on the brightfield cells" — `src/raman/imaging/fl_channels.py:1-3`; panel "Load Fluorescence Channel Image", `targeting_window.py:1931`).
- **Hop 1 REGISTER** — `landmark_fit.py` · `fit_pixel_to_stage()` (`src/raman/imaging/landmark_fit.py:45`, wrapping `registration.py`'s closed-form complex-LSQ similarity fit). Out: `StageCalibration` — pixel → WITec stage µm. Export aborts above `landmark_max_rms_residual_um: 5.0` (`configs/config.yaml:163`). Panel: "Landmarks: Pixel ↔ WITec Stage Coordinates (in µm)" (`targeting_window.py:357`) + "Fit Accuracy & Laser Spot" (`:1633`).
- **Hop 2 SEGMENT** — `segment_mosaic.py` · `segment_mosaic()` (`src/raman/imaging/segment_mosaic.py:220`; Cellpose runner `make_cellpose_runner`, `:302`; block-tiled). Out: per-cell outlines + label ids, persisted as `mosaic_cells.csv` (`src/raman/session/session_io.py:472-477`). Panel: "Segment Cells" (`targeting_window.py:1214`).
- **Hop 3 READ FL & GATE** — `fl_channels.py` · `compute_cell_readouts()` (mean intensity inside each cell outline, `src/raman/imaging/fl_channels.py:86`; called via `compute_readouts_dual` from `targeting/targeting_segmentation.py:500`) → `gating.py` · `threshold_split()` / `select_in_polygon()` (`src/raman/analysis/gating.py:19,37`; called at `app/explore_window.py:1134,1155`). Out: named gate groups, persisted as `fl_gates.json` (`session_io.py:485`). Panel: "Cell dot plot  (area × fluorescence)" under the header "Explore — cells (Bright Field + Fluorescence, no Raman yet)" (`explore_window.py:1081-1082`).
- **Hop 4 PLAN & EXPORT** — `targeting_export.py` · `plan_gated_targets()` (`:119`; the ONE pure planner — drop excluded → hull clip → resolve gates → cap → N points/cell → pixel→stage µm → focal tiling → blank interleave, `:1-20`) → `pointlist_export.py` · `write_band_pointlists()` (`:123`). Out: one WITec-import CSV per focal band, named `band_{NN}_z{+dd.d}.csv` (e.g. `band_03_z+12.4.csv`, `:139`), 3 columns `Name,X[µm],Y[µm]`, no header (`pointlist_export.py:1-13`), points named `c{id}_p{k}` centre-first (`targeting_export.py:88`), plus `band_manifest.csv` (`pointlist_export.py:144`) and a `{base}.manifest.json` provenance sidecar (`targeting/targeting_acquisition.py:687`). Panels: "Focal Z-Banding" (`:1668`), "Export WITec Coordinates" (`:1734`).
- **Hop 5 ACQUIRE (instrument)** — WITec Control 6, 532 nm, point list. Out: per-band ASCII exports, one column per point (`X-Axis,{name}--Spectrum--NNN--Spec.Data 1,…`; `src/raman/session/pointlist_results.py:306-314`); `expected_size_graph: 1024` spectral channels (`configs/config.yaml:32`). Laser spot Ø ≈ 1.3 µm (1.22·λ/NA at 532 nm / 0.5 NA, `configs/config.yaml:197-198`).
- **Hop 6 MERGE** — `pointlist_results.py` · `merge_band_results()` (`:92`; shared wavenumber axis asserted, never resampled; per-cell spectrum = mean over its sub-points) → `write_merged_npz()` (`:369`). Out: `merged_per_cell_spectra.npz` (literal filename, `targeting/targeting_acquisition.py:2039`). Button: **"Load Band Result"** — the single import entry point, one press per focal band. The plural "Load Band Results" and the whole-population "Load Raman Scan File" were removed 2026-07-22: extra routes to the same merge, and the whole-population one silently discarded blanks.
- **Hop 7 INGEST (the choke point)** — `analysis_ingest.py` · `build_art_from_merged()` (`:41`), consuming a `BuildRecipe` (`analysis/build_recipe.py`). "`excluded_ids` are dropped from EVERY output array — the single analysis choke-point, so an excluded cell never reaches any viewer/statistic" (`analysis_ingest.py:52-53`). Call site: `app/explore_window.py:1677`. Out: `RamanDataset` (`session/raman_dataset.py:40`) — `X` = preprocessed spectra, `wn` = the var axis (cm⁻¹), `point_spectra` layer. Preprocessing chain: despike → crop `[370.0, 3100.0]` cm⁻¹ → arPLS baseline → Savitzky-Golay (window 9, order 3) → L2 norm (`configs/config.yaml:52-77`); ≈668 wavenumbers on the cropped axis (`docs/superpowers/specs/2026-05-26-single-cell-raman-explorer-design.md:146,168`). Stored float32 / computed float64 (`analysis_ingest.py:26-30`).
- **Hop 8 TEST** — `group_stats.py` · `permutation_test()` (`:146`). Out: per-wavenumber significant bands (cm⁻¹) under **Max-stat FWER** or **Permutation-FDR** (`analysis/group_stats_panel.py:39-42`), with bootstrap CI on δ. UI defaults **N = 5000 permutations** (`group_stats_panel.py:44` — note the *library* default is `n_perm=10000`, `group_stats.py:146`) and **α = 0.05** (`group_stats_panel.py:46`). Panel: Results → "Group Stats" tab (`analysis/analysis_panel.py:80`).
- **Mode rail (five registered central modes)** — `Help`, `Targeting Setup`, `Explore`, `Results`, `Experiment`, all `kind="central"` (`src/raman/app/napari_explorer.py:1496-1505`); menubar reads File · Experiment · Targeting Setup · Explore · Results (`RESEARCH_NOTEBOOK.md:295-296`). Per-hop ownership: input row = Experiment; hops 1–2 = Targeting Setup; hop 3 = Targeting Setup (readout) → Explore (gate); hop 4 = Targeting Setup; hop 5 = off-app; hop 6 = Targeting Setup; hop 7 = Explore (the ingest call site); hop 8 = Results. Help owns no data hop.
- **All eight owning modules are Qt-free** — verified in each module's own header (`registration.py`, `segment_mosaic.py`, `fl_channels.py` "No Qt / no global state", `gating.py` "pure, Qt-free", `targeting_export.py` "Pure numpy: no Qt", `pointlist_export.py` "pure I/O", `pointlist_results.py` "Pure logic", `analysis_ingest.py` "no Qt, no I/O", `raman_dataset.py` "Pure numpy; no Qt", `group_stats.py` "no Qt, no I/O").

**Layout**

Single panel, 13.333 × 7.5 in. TITLE band 0.45–1.20 in, title left, `SOFTWARE` section tag and `F71` right. BODY 1.30–6.02 in; bottom strip 6.03–6.55 in; TAKEAWAY from 6.65 in.

Three columns, fixed x: **RAIL** 0.55–1.98 in (1.43 in) · **MODULE** 2.10–5.85 in (3.75 in) · **ARTIFACT** 6.25–12.78 in (6.53 in). A 0.40 in arrow gap sits between MODULE and ARTIFACT.

Rows, top to bottom: a 0.28 in header row (y 1.30–1.58) with three ANNOTATION-caps `INK-2` column heads — `APP MODE` · `OWNING MODULE (Qt-free)` · `ARTIFACT IT PRODUCES`. Then a 0.40 in **input row** (1.58–1.98) that has no module block: in the ARTIFACT column, two 0.30 in image tiles side by side with their filenames beside them. Then **eight lanes** filling 1.98–6.02 in, each 0.505 in tall: a 0.417 in module block plus a 0.088 in gap.

Each lane: a module block 3.75 in wide × 0.417 in tall at x 2.10, holding two left-aligned lines — line 1 the module basename(s) in 16 pt JetBrains Mono, line 2 the phase word in 13 pt Inter caps + `·` + the entry function in 13 pt mono. A 2 px dataflow arrow leaves the block's right edge at 5.85 and ends at 6.25; the artifact name (13 pt mono) starts at 6.30 with its plain-English role and units continuing on the same line in 13 pt Inter, wrapping to a second line if needed. Consecutive blocks are joined by a 2 px vertical dataflow arrow in the 0.088 in gap, at x = 2.55 — this vertical chain is the "one continuous path" and it never breaks, including through the instrument lane.

RAIL column: mode chips 1.43 in wide, each spanning the full height of the lanes it owns (Targeting Setup spans lanes 1–2, so one tall chip; lane 3's chip is split horizontally into a `Targeting Setup` upper half and an `Explore` lower half, matching the two module names in that block). Mode name in 16 pt Inter, vertically centred.

Bottom strip (6.03–6.55 in): LOCATOR INSET at the right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at 6.55 — all 18 segments filled, caption `S01–S18 · BENCH → MODEL`. To its left, two ANNOTATION lines of provenance.

Reading order is strictly top-to-bottom, with a rightward glance per lane. Canvas share: RAIL ≈ 12 %, MODULE ≈ 31 %, ARTIFACT ≈ 54 %, bottom strip the remainder.

**Color & style application**

- Module blocks 1–4, 6–8: **architecture layer-block** motif (§6.11) — `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 4 px left accent bar `SOFTWARE` `#46618C` (pure / Qt-free), and a 4 px solid `SOFTWARE` BUILD-STATUS stripe on the bottom edge (all eight hops are BUILT). No shadows, no rounded cards.
- Lane 5 (WITec Control 6): same block geometry but the left accent bar is `INSTRUMENT` `#3A3F45`, no build stripe, and the word `INSTRUMENT` in ANNOTATION caps `#3A3F45` at its bottom-right. It is the only block with no filename — that absence is the encoding.
- Mode-rail chips: `UI-LAYER` — `#EDD9CE` fill with a 1.5 px `HUMAN` `#A8623C` stroke — because the rail is where the human touches the software. The lane-5 rail cell is instead `INSTRUMENT` `#3A3F45` at 12 % tint with a 3 px `#3A3F45` left accent bar and the words `— off-app —`.
- All arrows are the **dataflow** form (§6.7): 2 px solid `INK-2` `#5B6572`, open 30° V-head. No causality arrows in this figure — nothing here is a claim about cause.
- Artifact filenames 13 pt JetBrains Mono in `INK` `#1F2937`; their roles and units 13 pt Inter in `INK-2` `#5B6572`.
- Input row tiles: brightfield tile `BF` — `#E9EBEE` fill, 1 px `#8C9196` stroke; fluorescence tile per the fluorescence-tile motif — `FL1` `#2E74D9` at 35 % tint, 1 px `#2E74D9` border.
- Lane 5's artifact line is preceded by the **spectrum sparkline** motif: one 1.5 px `RAMAN-532` `#17A81A` polyline, 0.60 × 0.15 in, no axis, no fill — the first moment a spectrum exists.
- Lane 7 carries one **fix badge** (§6.9): a 0.26 in `FIX` `#0F766E` rounded square with a white `✓`, the word `GUARD` in ANNOTATION caps `#0F766E`, inset at the block's right end.
- Lane 8's artifact line is preceded by a 0.09 in filled `SIG` `#6A3D9A` disk — the only appearance of the statistical register, marking the destination.
- Locator inset: inactive segments would be `NEUTRAL-1` `#DDE1E7`, but here all 18 are filled `SOFTWARE` `#46618C` inside a 1 px `INK` outline.
- TAKEAWAY strip: 3 px left rule in `SOFTWARE` `#46618C`, text `INK`, HEAD 600.
- Dark variant: swap base tokens and each hue to its dark-column value; hatches, dashes and layout identical.

**Annotations & callouts**

- Title: `End-to-end data path: from a .tiff to a significant wavenumber, module by module`
- Column heads: `APP MODE` · `OWNING MODULE (Qt-free)` · `ARTIFACT IT PRODUCES`
- Input row: tiles + `bright_field.tiff` — one pre-stitched brightfield tiff · `fluorescence.tiff` — same-FOV multichannel stack. Rail chip: `Experiment` (24-well plate; "Open well" loads that well's session).
- Lane 1 — block `landmark_fit.py` / `REGISTER · fit_pixel_to_stage()`. Artifact: `StageCalibration` — pixel → WITec stage similarity fit (µm); export aborts if RMS > 5.0 µm. Rail: `Targeting Setup`.
- Lane 2 — block `segment_mosaic.py` / `SEGMENT · segment_mosaic()`. Artifact: `mosaic_cells.csv` — per-cell outlines + label ids (Cellpose, block-tiled). Rail: `Targeting Setup`.
- Lane 3 — block `fl_channels.py` / `GATE · → gating.py`. Artifact: `fl_gates.json` — named groups from the area × fluorescence dot plot. Rail: split chip `Targeting Setup` / `Explore`.
- Lane 4 — block `targeting_export.py` / `EXPORT · → pointlist_export.py`. Artifact: `band_00_z+0.0.csv` … + `band_manifest.csv` — WITec-import CSVs, `Name,X[µm],Y[µm]`, no header; points named `c{id}_p{k}`. Rail: `Targeting Setup`.
- Lane 5 — block `WITec Control 6` / `ACQUIRE · 532 nm · point list`. Artifact: sparkline + per-band ASCII export — one column per point, 1024 spectral channels. Rail: `— off-app —`.
- Lane 6 — block `pointlist_results.py` / `MERGE · merge_band_results()`. Artifact: `merged_per_cell_spectra.npz` — per-cell means + every per-point sub-spectrum + gate groups. Rail: `Targeting Setup`.
- Lane 7 — block `analysis_ingest.py` / `INGEST · build_art_from_merged()` + `✓ GUARD`. Artifact: `RamanDataset` (`raman_dataset.py`) — X = n cells × ≈668 wavenumbers (cm⁻¹), preprocessed. Badge caption: `excluded cells dropped here — every viewer and statistic downstream`. Rail: `Explore`.
- Lane 8 — block `group_stats.py` / `TEST · permutation_test()`. Artifact: ● significant wavenumbers (cm⁻¹) — Max-stat FWER or Permutation-FDR, N = 5000 permutations, α = 0.05. Rail: `Results`.
- Bottom-left provenance, two ANNOTATION lines: `Five registered central modes (napari_explorer.py:1496–1505). Help owns no data hop; Targeting Setup and Explore are each re-entered.` and `Every owning module is Qt-free; the Qt lives only in the rail. Paths: src/raman/{imaging,analysis,targeting,session}/`.
- Locator caption: `S01–S18 · BENCH → MODEL`
- Takeaway strip: `Every transformation from brightfield .tiff to significant wavenumber is owned by one named, Qt-free module — the pipeline is a list of files you can open, not a metaphor.`

**Deliberately omitted**

- Per-cell point placement (`cell_sampling.py`, radial vs medial-axis) — its own figure; naming it here would add a third module line to lane 4.
- The focus-surface / Z-banding maths (`focus_surface.py`, `focal_bands.py`) — the artifact `band_NN_z….csv` already carries the fact that bands exist.
- Session persistence (`session_io.py`, the `.zip`, schema_version 3) — it is a sidecar to the path, not a hop on it.
- Nucleus segmentation, mask editing, blanks and background subtraction — real branches, but branches; this figure is the trunk.
- LOC and module counts — F69 owns the inventory; repeating it here dilutes the single takeaway.

**Data / assets needed**

None required — fully schematic, and every string above is a verified literal from the repo. Optional, if the presenter wants the two input tiles to be real rather than drawn: two 0.30 in square crops from `docs/images/overlay.png` (brightfield region and fluorescence region), embedded as PNG at ≥300 ppi with a 1 px `RULE` border. If the presenter would rather show a real acquisition's numbers in lane 8 (n cells, n significant wavenumbers), those must come from a specific session and are otherwise `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat, 13.333 × 7.5 in light-background figure titled "End-to-end data path: from a .tiff to a significant wavenumber, module by module", tag "SOFTWARE" and "F71" top-right. Use Inter for prose and JetBrains Mono for filenames; nothing below 13 pt. Three columns: a narrow left rail of app-mode chips (fill #EDD9CE, 1.5 px #A8623C stroke), a middle column of eight stacked rectangles (fill #F5F7FA, 1 px #C7CDD6 border, 4 px left bar #46618C, 4 px bottom stripe #46618C), and a wide right column of artifact text. The eight boxes read, top to bottom: `landmark_fit.py`, `segment_mosaic.py`, `fl_channels.py`, `targeting_export.py`, `WITec Control 6` (left bar #3A3F45 instead, no filename), `pointlist_results.py`, `analysis_ingest.py`, `group_stats.py`. Join them with an unbroken 2 px #5B6572 vertical arrow chain. From each box a 2 px #5B6572 arrow points right to its artifact, set in mono #1F2937 with a plain role in #5B6572: `StageCalibration`, `mosaic_cells.csv`, `fl_gates.json`, `band_00_z+0.0.csv`, a green (#17A81A) spectrum sparkline, `merged_per_cell_spectra.npz`, `RamanDataset`, and a #6A3D9A dot before "significant wavenumbers (cm⁻¹)". Rail labels: Experiment, Targeting Setup, Explore, Results. No shadows, no icons, no gradients.

---

> **REVISION: MERGE→F89** — F72's measured import edges are already printed on F89. Keep F89's layering claim only; the weighted import graph does not survive as its own slide.

### F72 — The measured dependency graph: imports point down, and the four upward edges that don't run

**Section:** Software · **Priority:** core · **Type:** weighted layered dependency graph (arrow labels = import-statement counts, down-edges solid, four back-edges drawn inverted and dashed) with a before/after LOC inset

> **VERIFICATION CORRECTION — read before drawing.** I re-measured the AST import graph of `src/raman/` on 2026-07-20 (124 non-test modules, `__init__.py` and `test_*.py` excluded, recursive). The back-edge count is **five ordered package-pairs, not four**: `targeting→app` 26 · `analysis→app` 7 · `session→analysis` 2 · `session→imaging` 2 · `core→imaging` 1 (38 statements total). The source note in `sec_Software.json` folded `session`'s two back-edges into one line, which is where "four" came from. The *scientific* claim is unchanged and stronger than advertised: **0 of the 38 upward statements are module-level.** The title should read **"…and the five upward edges that don't run."** Draw five. Two further stale claims corrected below.

**Why this figure exists**

An architecture slide normally shows a hand-drawn box stack that nobody has checked against the code, and a sceptical committee member knows it. This one is generated from `ast` — every arrow is a counted number of `import` statements in the real tree, so the layer order `app → targeting/analysis → imaging → session → core` is a measurement, not a diagram. It also answers the question that actually matters for a science codebase: can the analysis and imaging layers be imported and unit-tested without booting napari? The answer is yes, and the figure proves it by drawing the exceptions instead of hiding them — the upward references exist, they are counted, and they are all inside function bodies or an `if TYPE_CHECKING:` block, so none executes at import time. Without this slide, "it's a package now" is an assertion; with it, the honest history in the inset (one function that once held 15,927 lines, now 796 and CI-capped) reads as engineering discipline rather than a claim.

**The one takeaway**

*Every inter-package import that actually executes at import time — all 63 of them — points down the layer order; the five upward edges are function-scope or `TYPE_CHECKING`-only, so no upward import ever runs.*

**What it must show**

All numbers below were measured directly on `C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project/src/raman/` on **2026-07-20** by AST walk (exclude `test_*.py`, `_smoke*`, `conftest*`, `__init__.py`; recursive, so `analysis/chem_priors` is included). They drift by a few lines from the numbers in `sec_Software.json` because a parallel session is editing the repo — use these.

- **Six package blocks in five rungs**, top to bottom, with `targeting` and `analysis` side by side on rung 2 (this is what the declared order `app → targeting/analysis → imaging → session → core` literally says — `docs/PACKAGING.md:56`, `docs/CODEBASE_HEALTH.md:17-18`). Each block carries package name, one-line role, `n modules · N lines`, and `Qt at import: k`:
  - `raman.app` — napari/PySide6 shell, windows, dialogs — **14 modules · 7,448 lines** · Qt at import: **7**
  - `raman.targeting` — segmentation → gating → WITec point export & acquisition — **19 modules · 12,699 lines** · Qt at import: **0**
  - `raman.analysis` — ingest, group stats, embeddings, results panels — **40 modules · 13,033 lines** · Qt at import: **11**
  - `raman.imaging` — preprocess, registration, stitching, cell/nucleus masks — **24 modules · 6,509 lines** · Qt at import: **0**
  - `raman.session` — session I/O, zarr, datasets, focal bands — **10 modules · 2,940 lines** · Qt at import: **0**
  - `raman.core` — AppState, config, logging, provenance, `qt_worker` — **17 modules · 2,501 lines** · Qt at import: **1** (`qt_worker.py` only)
  - Totals: **124 non-test modules · 45,130 lines**. Roles taken from the package listing at `docs/PACKAGING.md:34-53`.
- **Six labelled down-edges** (solid, stroke width ∝ count), which carry 237 of the 293 strictly-downward statements: `targeting → core` **79** · `targeting → imaging` **63** · `analysis → core` **42** · `app → analysis` **24** · `targeting → session` **18** · `app → session` **11**.
- **One bundle chip** for the rest: `+ 8 lighter down-edges · 56 statements` (`analysis→imaging` 10, `app→core` 10, `app→imaging` 9, `analysis→session` 8, `imaging→core` 7, `session→core` 6, `imaging→session` 3, `app→targeting` 3). Do **not** draw these as arrows.
- **One same-rung note:** `targeting → analysis` **8** statements, all function-scope; `analysis → targeting` **0**. Not an up-edge, not a down-edge — a sideways one, and it only goes one way.
- **Five inverted back-edges**, dashed, arrowheads pointing UP, drawn in the right-hand channel, each labelled with its count and its scope:
  - `targeting → app` **26** — 24 function-scope + 2 `TYPE_CHECKING`
  - `analysis → app` **7** — all function-scope, all in `perplexity_animation_panel.py`
  - `session → analysis` **2** — function-scope (`session_io.py:274`, `:771`)
  - `session → imaging` **2** — function-scope (`session_io.py:275`, `:796`)
  - `core → imaging` **1** — function-scope (`provenance.py:44`)
- **The verdict chip** on the back-edge group: `✓ 0 of 38 run at import time`. Derivation to state in the caption: of 339 inter-package import statements, **63 are module-level, 235 function-scope, 3 `TYPE_CHECKING` downward; 0 module-level, 36 function-scope, 2 `TYPE_CHECKING` upward.** Because every import-time edge points down, the import-time graph is acyclic by construction.
- **History inset (before/after), two bars on one length scale:** `napari_explorer.py::main()` **15,927 lines** on 2026-07-07 — "≈60% of the code… ~503 nested functions + 14 nested classes… untyped `_state` dict (~724 references)" (`docs/planning/REFACTORING_PLAN.md:19-23`) → **796 lines** on 2026-07-20 (AST span, `napari_explorer.py:823`). 796 is *exactly* the CI ceiling `MAX_FN_LINES = 796` (`src/test_codebase_metrics.py:17`); second-longest is `targeting_window.py::open()` at **742 lines**.
- **Verbatim evidence, exactly three literal lines** (the design system's cap):
  - `if TYPE_CHECKING:  # all annotations are PEP 563 strings, so none of this runs at runtime` — `targeting/targeting_surface.py:26`
  - `from raman.app.bridges import ExploreDataSource` — `targeting/targeting_surface.py:49`
  - `from raman.app import dialogs` — `targeting/targeting_acquisition.py:106` (inside a method body)
- **Two stale-doc corrections to state as footnotes, not as defects.** (1) `docs/PACKAGING.md:58` and `docs/CODEBASE_HEALTH.md:20-22` list only *three* residual upward references (`provenance→preprocess`, `session_io→stitch_montage`, `targeting↔napari_explorer`); the measured set is five — `analysis→app` and `session→analysis` are not in the docs. The safety property still holds (all lazy). (2) There is **no CI test that enforces the layer order** — I grepped `src/` and `tools/` and found none; `test_codebase_metrics.py` ratchets function length and `_state[`/`art[` subscripts only. Write the block heading as "measured", never "enforced".
- **Qt-purity footnote (measured):** 33 of 124 non-test modules import Qt/napari at all; **91 never touch Qt**. `session` (0/10) and `imaging` (0/24) are Qt-free outright; `targeting` touches Qt in 8 of 19 modules but **never at module level**, so the whole targeting package imports without a Qt event loop.

**Layout**

Three panels, reading order A → B → C, on the standard 13.333 × 7.5 in canvas.

- **TITLE band** (y 0.45–1.20 in): title left, `SOFTWARE` section tag right in ANNOTATION caps, `F72` in ANNOTATION mono above it.
- **Panel A — the graph. Columns 1–8 (x 0.55–7.44 in), y 1.30–6.55 in, ≈55% of the canvas.** Vertical structure inside: a 0.95 in **down-channel** on the left (x 0.55–1.50), a 4.0 in **block column** in the middle (x 1.55–5.55), a 1.85 in **up-channel** on the right (x 5.60–7.44). Five rungs, each block 0.72 in tall with 0.34 in vertical gaps: `raman.app` (full 4.0 in wide, top), then rung 2 = two 1.90 in blocks side by side (`raman.targeting` left, `raman.analysis` right, 0.20 in gutter), then `raman.imaging`, `raman.session`, `raman.core` each full width. Down-edges are cubic arcs that leave the source block's left edge, bow out into the down-channel, and enter the target block's left edge with an open V-head; skip-level arcs bow further left than adjacent-rung arcs so they nest without crossing. Up-edges are dashed arcs in the right channel with V-heads pointing up. The bundle chip sits at the bottom of the down-channel; the verdict chip at the bottom of the up-channel. Same-rung `targeting → analysis 8` is a short horizontal dashed arrow in the 0.20 in gutter between the two rung-2 blocks, label above it.
- **Panel B — history inset. Columns 9–12 (x 7.74–12.78 in), y 1.30–3.55 in, ≈17% of canvas.** Heading `The longest function in the repo`. Two horizontal bars sharing one x-axis: axis title `Function length (lines)`, range 0–16,000, ticks at 0 · 4,000 · 8,000 · 12,000 · 16,000, no gridlines beyond those five, no top/right spine. Bar 1 (top), length 15,927, row label `napari_explorer.py::main()  ·  2026-07-07`. Bar 2, length 796, row label `napari_explorer.py::main()  ·  2026-07-20`; because it is a 5 mm sliver, its value sits on a leader line to the right. A vertical 1.5 px dashed rule at x = 796 spanning the plot, labelled `CI ceiling MAX_FN_LINES = 796`. One ANNOTATION line beneath: `next longest: targeting_window.py::open() — 742 lines`.
- **Panel C — evidence. Columns 9–12 (x 7.74–12.78 in), y 3.85–5.90 in, ≈13% of canvas.** Heading `Why the upward edges never run`. The three literal code lines in JetBrains Mono at ANNOTATION size, each with its `file:line` provenance in `INK-2` on the line beneath, then the two stale-doc footnotes.
- **LOCATOR INSET** at the mandated bottom-right (2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip). All 18 segments filled `SOFTWARE` with a 1 px `INK` outline around the full run; caption `S01–S18 · ALL PHASES` — this package runs every stage of the workflow.
- **TAKEAWAY strip** from y 6.65 in, height 0.45 in, 3 px left rule in `SOFTWARE`.

**Color & style application**

- Layer blocks use the **architecture layer-block motif** (§6.11): `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 4 px left accent bar, package name in LABEL mono, role in ANNOTATION beneath, solid `SOFTWARE` BUILD-STATUS stripe along the bottom edge (all six packages are built) with `BUILT` in ANNOTATION caps at bottom-right.
- **Accent bar encodes one measured binary, stated in words on the block:** `SOFTWARE` `#46618C` = no Qt import at module level (`targeting`, `imaging`, `session`); `UI-LAYER` `#EDD9CE` fill with `HUMAN` `#A8623C` 1.5 px stroke = Qt runs at module import (`app` 7, `analysis` 11, `core` 1). The `Qt at import: k` text in each block is the redundant encoding.
- **Down-edges:** solid `INK` `#1F2937`, open 30° V-head (dataflow-arrow head, §6.7), stroke width scaled 1.5 px (11 statements) → 5 px (79 statements). Count labels in ANNOTATION mono, `INK`, in a `PAPER`-filled pill so they read over the arc.
- **Up-edges:** `INK-2` `#5B6572`, 1.5 px, dash `4,3`, same open V-head but pointing up, in a separate channel. Four redundant encodings distinguish them from down-edges: direction, dash, side of the canvas, and the word `lazy` in each label.
- **Verdict chip:** the **fix badge** (§6.9) — `FIX` `#0F766E` filled rounded chip, white `✓`, text `0 OF 38 RUN AT IMPORT TIME` in ANNOTATION caps. This is the one place teal appears; no nucleus glyph is in this figure, so there is no `FIX`/`NUCLEUS` collision.
- **Bundle chip and same-rung note:** `NEUTRAL-2` `#BFC6CF` fill, `INK-2` text — non-semantic, so the neutral ladder, not a hue.
- **Panel B bars:** both `NEUTRAL-3` `#98A1AC` — this is one quantity at two dates, not two categories, so no hue is spent on it. The CI-ceiling rule is `PROBLEM`-free: it is a guard, so draw it 1.5 px dashed `FIX` `#0F766E` with its label in `FIX`.
- **Panel C code:** JetBrains Mono, `INK`; provenance paths `INK-2`. No syntax highlighting.
- Takeaway left rule and locator active segments: `SOFTWARE` `#46618C`. **No** `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS`, `SIG`, or `PROBLEM` anywhere in this figure — nothing here is a spectrum, a stain, a cell, a statistic, or a defect.
- Dark variant: swap `PAPER`/`PANEL`/`RULE`/`INK`/`INK-2`/`NEUTRAL-*` to the dark column, `SOFTWARE`→`#7C9BC9`, `FIX`→`#31A79D`, `UI-LAYER`→`#3A2A22` fill + `#D08A62` stroke. Dash patterns, arrow directions and layout identical.

**Annotations & callouts**

- Title: `The measured dependency graph: imports point down, and the five upward edges that don't run`
- Section tag: `SOFTWARE` · Figure ID: `F72`
- Panel A heading: `A  Import graph of src/raman/ — AST-measured, 2026-07-20`
- Channel captions: `DOWN-EDGES (solid) — 293 statements, 14 package pairs` · `BACK-EDGES (dashed, inverted) — 38 statements, 5 package pairs`
- Down-edge labels: `79` · `63` · `42` · `24` · `18` · `11`
- Bundle chip: `+ 8 lighter down-edges · 56 statements`
- Same-rung label: `targeting → analysis 8 · function-scope · reverse edge: 0`
- Up-edge labels: `26 lazy (24 in-function, 2 TYPE_CHECKING)` · `7 lazy` · `2 lazy` · `2 lazy` · `1 lazy`
- Verdict chip: `✓ 0 OF 38 RUN AT IMPORT TIME`
- Panel A footnote: `339 inter-package import statements: 63 module-level (all downward), 235 in-function, 41 TYPE_CHECKING or lazy upward. The import-time graph is acyclic by construction.`
- Qt footnote: `91 of 124 non-test modules never import Qt or napari. session 0/10 · imaging 0/24 · targeting 8/19, none at module level.`
- Panel B heading: `B  The longest function in the repo`
- Panel B rows: `napari_explorer.py::main() · 2026-07-07 — 15,927 lines (≈60% of the code, ~503 nested functions)` · `napari_explorer.py::main() · 2026-07-20 — 796 lines`
- Panel B rule label: `CI ceiling MAX_FN_LINES = 796`
- Panel B footnote: `next longest: targeting_window.py::open() — 742 lines`
- Panel C heading: `C  Why the upward edges never run`
- Panel C lines (mono) and their provenance: `if TYPE_CHECKING:  # all annotations are PEP 563 strings, so none of this runs at runtime` → `targeting_surface.py:26`; `from raman.app.bridges import ExploreDataSource` → `targeting_surface.py:49`; `from raman.app import dialogs` → `targeting_acquisition.py:106 (inside a method body)`
- Panel C footnotes: `Layer order is documented and measured, not CI-enforced — no import-layering test exists today.` · `PACKAGING.md lists 3 residual upward references; 5 are measured. The two extra (analysis→app, session→analysis) are also lazy.`
- Locator caption: `S01–S18 · ALL PHASES`
- Takeaway: `All 63 import-time edges point down the layer order; the five upward edges are function-scope or TYPE_CHECKING-only and never run.`

**Deliberately omitted**

- Module-level nodes inside each package — 124 nodes would be a hairball; the package is the unit of the claim.
- The 8 lighter down-edges as arrows — they add 8 strokes and change nothing about the direction claim.
- A colour legend — every arrow family is captioned in place and every block prints its own `Qt at import` count.
- `RAMAN-532` / `FL1` / cell and nucleus glyphs — no physical-register object appears in this figure at all.
- Per-package test counts and the `MAX_SUBSCRIPTS` ratchet — a second structural metric would make this two figures.

**Data / assets needed**

None external; the figure is generated from the repo. To regenerate: AST walk `src/raman/**/*.py` excluding `test_*.py`, `_smoke*`, `conftest*`, `__init__.py`, counting `ast.Import` / `ast.ImportFrom` nodes whose module starts with `raman.`, classified by scope (module / inside a `FunctionDef` / inside an `if TYPE_CHECKING:` block). Cited sources, all repo-relative to `C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project/`: `docs/PACKAGING.md:34-60` (layout + declared order), `docs/CODEBASE_HEALTH.md:14-28` (2026-07-13 migration note), `docs/planning/REFACTORING_PLAN.md:19-23` (the 15,927-line baseline), `src/test_codebase_metrics.py:17,243-270` (`MAX_FN_LINES = 796` and the AST span measurement), `src/raman/targeting/targeting_surface.py:26,49-50`, `src/raman/targeting/targeting_acquisition.py:106`, `src/raman/core/provenance.py:44`, `src/raman/session/session_io.py:274-275,771,796`. Presenter must re-run the count on the day of the talk if the repo has moved — all counts here are dated 2026-07-20.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light-background (#FFFFFF) slide, Inter type, no shadows or 3D. Title top-left in 28 pt: "The measured dependency graph: imports point down, and the five upward edges that don't run"; "SOFTWARE" and "F72" at top-right in 13 pt #5B6572. Left 55%: five stacked rungs of rounded-free rectangles filled #F5F7FA with 1 px #C7CDD6 borders and a 4 px left accent bar — top "raman.app · 14 modules · 7,448 lines · Qt at import: 7" (accent #A8623C), rung two side-by-side "raman.targeting · 19 · 12,699 · Qt 0" and "raman.analysis · 40 · 13,033 · Qt 11" (accents #46618C and #A8623C), then "raman.imaging · 24 · 6,509 · Qt 0", "raman.session · 10 · 2,940 · Qt 0", "raman.core · 17 · 2,501 · Qt 1" (accent #46618C). In a left channel draw six solid #1F2937 arcs with open V-heads pointing downward, widths scaled to their labels 79, 63, 42, 24, 18, 11, plus a grey #BFC6CF chip "+ 8 lighter down-edges · 56 statements". In a right channel draw five dashed (4,3) #5B6572 arcs with V-heads pointing UP, labelled "26 lazy", "7 lazy", "2 lazy", "2 lazy", "1 lazy", ending in a teal #0F766E chip with a white check reading "0 OF 38 RUN AT IMPORT TIME". Right 35%: a two-bar chart in #98A1AC, x-axis "Function length (lines)" 0–16,000, bars 15,927 and 796 labelled "napari_explorer.py::main() 2026-07-07" and "2026-07-20", with a dashed #0F766E vertical rule at 796 labelled "CI ceiling MAX_FN_LINES = 796"; below it three JetBrains Mono lines of evidence. Bottom strip: a 3 px #46618C left rule and the sentence "All 63 import-time edges point down the layer order; the five upward edges are function-scope or TYPE_CHECKING-only and never run."

---

> **REVISION: MERGE→F71** — F73's headline invariant is false as stated - eleven analysis panels import PySide6 and no CI check enforces it. The true residue (one Task crosses the boundary) belongs on the data path. F71 must also gain both instrument boundaries and the per-band merge.

### F73 — Where the numbers stop and the pixels start: the Qt-free boundary and the one Task that crosses it

**Section:** Software · **Priority:** core · **Type:** two-column split (pure/Qt-free vs Qt-bound) with per-package purity bars, plus a sequence inset of the main-thread → worker → on_done handoff

**Why this figure exists**
The first hostile question after any statistics slide is "how do I know the app didn't compute that wrong?" — and the honest answer is architectural, not statistical: every module that produces a scientific number imports no Qt and no napari, so a test can call it directly with no window on screen. This figure makes that claim inspectable instead of asserted, package by package, including the packages where the boundary is leaky. It also explains two things the audience has already noticed if they have watched a demo: a 5,000-permutation Group-Stats run no longer greys out the window, and re-clicking Run cannot deliver the previous run's answer. Without this slide the presenter has to say "trust me, it's tested"; with it, the same one sentence covers testability, responsiveness and staleness.

**The one takeaway**
*Every scientific number is computed by Qt-free code a test can call with no app running, and one `run_task` primitive is the only thing that carries it to the pixels.*

**What it must show**

- **Per-package Qt-free purity, measured** (non-test, non-`__init__` modules under `src/raman/<pkg>/`; "Qt-bound" = imports `qtpy` / `PySide6` / `PyQt5` / `napari` / `superqt` / `magicgui` / `vispy` at any scope; AST import scan, 2026-07-20):
  `session` **10/10 (100 %)** · `imaging` **24/24 (100 %)** · `core` **16/17 (94 %)** · `analysis` **26/38 (68 %)** · `targeting` **11/19 (58 %)** · `app` **3/14 (21 %)**. Whole package tree: **90/122 modules (74 %) Qt-free**.
  *(These are my own re-measurement and they supersede the counts in the source note idx 24, which disagreed — e.g. it claimed imaging 23/25 and core 12/18. The `analysis` split 26 pure / 12 Qt-bound independently matches source note idx 32 exactly.)*
- **`core` is 16/17 Qt-free and the single exception is `qt_worker.py`** — i.e. the one impure module in the foundation package *is the boundary crossing itself* (`src/raman/core/qt_worker.py:41`, the only `from qtpy.QtCore import …` in the package).
- **The named modules that compute the numbers, each with a docstring that states its own purity** (verified line 1–8 of each): `group_stats.py` "Pure logic (numpy only): no Qt, no I/O — unit-testable" · `correlation.py` "Pure numpy; unit-testable" · `gating.py` "pure, Qt-free cell-selection math" · `analysis_ingest.py` "Pure logic (numpy + scipy.ndimage): no Qt, no I/O" · `focal_bands.py` "Pure logic" · also `coprimary.py`, `storage_qc.py`, `build_recipe.py`, `targeting_export.py`.
- **The crossing, in four steps, from the real Group-Stats Run handler** (`src/raman/analysis/group_stats_panel.py`):
  1. main thread, l.191–192 comment: *"Snapshot every shared-state / widget input on the MAIN thread before scheduling; the compute runs on a worker thread and must touch NO Qt and no live state"*;
  2. l.315–319: `_qw.run_task(_compute, on_done=_display, on_error=_error, group="group-stats", name="group-stats", busy=(run_btn, status, f"Running {n_perm} permutations over {X.shape[1]} wavenumbers…"))`;
  3. worker thread, l.203–206: `# Qt-FREE heavy half — pure numpy/stats on the snapshotted locals` → `permutation_test(X, mask_b, n_perm=n_perm, alpha=alpha, seed=0)`;
  4. back on the main thread via `Qt.QueuedConnection` (`qt_worker.py:288–295`) into `on_done=_display`, which may safely touch widgets.
- **n_perm default = 5,000** (`group_stats_panel.py:43–44`, `QSpinBox` range 200–500 000) — the "5,000-permutation run" is the shipped default, not an example.
- **Staleness is structural, not hand-rolled:** a new task with `group="group-stats"` cancels the previous in-flight task *and suppresses its terminal callback* (`qt_worker.py:14–16, 272–278`), and Save is disabled the instant a new run starts so a click mid-recompute cannot persist the old payload (`group_stats_panel.py:199–201`).
- **Determinism under test:** `set_synchronous(True)`, honoured via env `RAMAN_SYNC_COMPUTE=1` which conftest sets — `fn` runs inline, callbacks fire directly (`qt_worker.py:23–25, 56–66`).
- **One primitive, counted:** 19 `run_task` / `run_in_thread` invocation sites across 10 non-test modules, plus one injection site (`clustering_panel.py:462` passes `run_task` into the perplexity panel); six production groups — `ask`, `group-stats`, `embed-precompute`, `band-build`, `shape_clusters`, `field-recon`.
- **Honest caveats, printed small:** `app` is the leakiest package at 3/14 — it *is* the window; and purity is asserted per-module in docstrings plus one static drift guard (`src/raman/analysis/test_build_recipe_purity.py`, a symtable/inspect guard that fails if `build_art_from_merged` regains a loose arg or reads a module-global outside a pure-helper allowlist), **not** a global lint gate.
- **What the boundary buys, in tests:** 136 `test_*.py` files under `src/`, 2 106 test functions defined (static `def test_` count; the pytest-collected number is higher because of parametrisation and was not run in this pass). Pure-module examples: `test_group_stats.py` 34, `test_storage_qc.py` 33, `test_build_recipe.py` 18, `test_calibration_record.py` 13, `test_results_snapshot.py` 13, `test_coprimary.py` 11, `test_gating.py` 9, `test_correlation.py` 8 — all callable without launching the app.

**Layout**

Canvas 13.333 × 7.5 in. Title band, body 1.30–5.75 in, locator inset, takeaway strip. **Two panels, 6 + 6 columns.**

**Panel A — "What is Qt-free" (x 0.55–6.45 in, y 1.30–5.75 in).** A single **diverging bar chart anchored on one vertical boundary rule** at x = 4.74 in, drawn 2 px `INK` from y 1.75 to 5.30. Scale: **1 module = 0.11 in**; the pure count extends **left** from the rule, the Qt-bound count extends **right**. Six rows, 0.34 in tall, 0.20 in apart, ordered **bottom-of-stack → top** (which is also purity descending): `session` 10|0 · `imaging` 24|0 · `core` 16|1 · `analysis` 26|12 · `targeting` 11|8 · `app` 3|11. Package names in LABEL mono in a 1.15 in left gutter starting at x 0.73; the fraction (`26/38`) in ANNOTATION at the outer left tip of each bar; the Qt-bound count in ANNOTATION at the outer right tip. Column headers sit above the rule at y 1.55: `PURE · Qt-free` left-of-rule, `Qt-BOUND · view layer` right-of-rule. Three tick marks only, under the bars: `20`, `10`, `0` left of the rule and `10` right, axis title `Modules (n, non-test)` in ANNOTATION. The silhouette is a **wedge** — full-left at the top, tipping right at the bottom. Below the bars (y 5.00–5.55), one mono column headed `the modules that compute the numbers`: `group_stats.py`, `correlation.py`, `gating.py`, `analysis_ingest.py`, `focal_bands.py`. A leader line from the `core` row's 1-module right stub to a single ANNOTATION callout.

**Panel B — "How a number crosses" (x 6.75–12.78 in, y 1.30–5.30 in).** A two-lifeline sequence, time downward. Lifelines: `MAIN THREAD (Qt)` at x 7.90, `WORKER THREAD (daemon)` at x 11.60, each a 1 px `RULE` vertical from y 1.95 to 4.95, name in LABEL caps at the top. Three architecture layer-blocks (motif 11), 1.9 in wide: **B1** on the main lifeline at y 2.05 (`UI-LAYER` accent) — *snapshot*; **B2** on the worker lifeline at y 3.05 (`SOFTWARE` accent, 0.95 in tall) — *the compute*; **B3** on the main lifeline at y 4.35 (`UI-LAYER` accent) — *on_done paints*. Two dataflow arrows (motif 7, 2 px `INK-2`, open V-head, mono payload riding the arrow): B1→B2 left-to-right at y 2.75, B2→B3 right-to-left at y 4.15. One ghost stub — a 0.55 in `NEUTRAL-2` lifeline fragment at x 11.60, y 1.55–1.95, labelled `previous run` — emits a `PROBLEM` dashed arrow toward the main lane with a `✕` at its midpoint. A `FIX` chip with a `✓` sits beside it. Reading order: A then B, left to right; inside B, top to bottom.

**Locator inset:** bottom-right, 2.60 × 0.52 in, right edge at x 12.78, bottom edge at y 6.55 − 0.10; 18 segments, the MODEL-phase run filled `SOFTWARE` with a 1 px `INK` outline, all others `NEUTRAL-1`. Caption: `S## · MODEL [PLACEHOLDER — presenter to supply]`.

**Color & style application**

- `SOFTWARE` `#46618C` — the pure/Qt-free half: left-of-rule bar fills, the worker block's 4 px left accent and its solid BUILT stripe, the active locator segments. Nothing else.
- `UI-LAYER` `#EDD9CE` fill with a 1.5 px `HUMAN` `#A8623C` stroke — the Qt-bound half: right-of-rule bar fills and the two main-thread blocks' accents. Deliberately the human hue: the UI is where the human touches the software.
- `INK` `#1F2937` — the 2 px boundary rule, package names, block text. `INK-2` `#5B6572` — dataflow arrows, counts, ticks, units, caveat lines, mono payload labels.
- `PROBLEM` `#C0392B` — one object only: the dashed struck-out arrow with the `✕` carrying the superseded run's result. `FIX` `#0F766E` — one filled chip with `✓` and the word `GUARD`.
- `PANEL` `#F5F7FA` fill + 1 px `RULE` `#C7CDD6` border on both panels; `NEUTRAL-1` `#DDE1E7` for inactive locator segments, `NEUTRAL-2` `#BFC6CF` for the ghost lifeline.
- Redundant encoding: the pure/Qt-bound split is carried by **side of the rule** and by **fill state** (solid vs outlined), not by hue alone. Type: Inter (TITLE 28 / HEAD 20 / LABEL 16 / ANNOTATION 13); every module path, group key and code fragment in JetBrains Mono at the same size as its step. No reserved physical or statistical hue appears anywhere in this figure.
- Motifs reused: architecture layer-block (§6.11), dataflow arrow + struck-out forbidden path (§6.7), fix badge (§6.9), locator inset (§5).

**Annotations & callouts**

- Drawn title (one line, short form): `Where the numbers stop and the pixels start`
- Section tag, right: `SOFTWARE` · Figure ID, above it: `F73`
- Panel A head: `A  What is Qt-free` · column heads `PURE · Qt-free` / `Qt-BOUND · view layer` · axis `Modules (n, non-test)`
- Row labels + fractions: `session 10/10` · `imaging 24/24` · `core 16/17` · `analysis 26/38` · `targeting 11/19` · `app 3/14`
- Core callout: `core's only Qt import is qt_worker.py — the crossing itself`
- Mono list head: `the modules that compute the numbers`
- Panel A footnote (ANNOTATION, `INK-2`): `90/122 modules Qt-free. app is the leakiest — it is the window. Purity is asserted per module and by one static drift guard (test_build_recipe_purity.py), not a global lint gate.`
- Panel B head: `B  How a number crosses`
- B1: `Snapshot inputs on the main thread` / `X, mask_b, n_perm=5000, α` / `after this line: no Qt`
- Arrow 1 payload: `run_task(_compute, on_done=_display, group="group-stats")`
- B2: `permutation_test(X, mask_b, n_perm=5000, seed=0)` / `pure numpy · no Qt · seeded` / stripe word `BUILT`
- Arrow 2 payload: `queued Qt signal (Qt.QueuedConnection)`
- B3: `on_done=_display` / `paints; may touch widgets`
- Struck arrow: `superseded run's result — callback suppressed` · chip: `✓ GUARD  group auto-cancel`
- Panel B footnote: `RAMAN_SYNC_COMPUTE=1 runs the same path inline — deterministic under pytest.`
- Takeaway strip: `Every scientific number is computed Qt-free; one run_task carries it to the pixels.`

**Deliberately omitted**

- The full `run_task` signature and its `owner=` / `on_progress=` parameters — the takeaway rests on the snapshot and the queued return, not the API surface.
- The three documented non-migrations (napari `@thread_worker` cellpose, the BF/FL parallel-join decode, the fire-and-forget import pre-warm) — they belong to the companion "one Task" figure, not to the purity boundary.
- Per-module test counts on the bars — one aggregate line carries it; 122 labels would not.
- The `busy=(widget, label, message)` convention and the stale-Save guard as drawn objects — mentioned in speaker notes only.
- Any window chrome, tab strip or napari canvas — the figure is about which code imports Qt, not what Qt draws.

**Data / assets needed**

None to acquire — every number above is measured from the repo and reproducible read-only. The presenter should re-run the count before the talk if the tree has moved; the source files are `src/raman/core/qt_worker.py`, `src/raman/analysis/group_stats_panel.py`, `src/raman/analysis/{group_stats,correlation,coprimary,gating,analysis_ingest,storage_qc,build_recipe,test_build_recipe_purity}.py`, `src/raman/imaging/focal_bands.py`, `src/raman/targeting/targeting_export.py`, and `docs/CODEBASE_HEALTH.md` (2026-07-13 update, the E9 unification entry). Two items still need supplying: the locator inset's stage numbers from F19 (`[PLACEHOLDER — presenter to supply]`), and the pytest-collected test total if the presenter wants a collected count rather than the static 2 106 definitions.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide figure, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left, 28 pt: "Where the numbers stop and the pixels start"; tag "SOFTWARE" and "F73" top-right in `#5B6572`. Left panel (fill `#F5F7FA`, 1 px `#C7CDD6` border): a diverging horizontal bar chart on one vertical 2 px `#1F2937` rule; bars extend LEFT in solid `#46618C` (pure) and RIGHT in `#EDD9CE` with 1.5 px `#A8623C` stroke (Qt-bound); six rows top to bottom labelled in mono — session 10|0, imaging 24|0, core 16|1, analysis 26|12, targeting 11|8, app 3|11 — forming a wedge. Headers "PURE · Qt-free" and "Qt-BOUND · view layer"; axis "Modules (n, non-test)". Right panel: a two-lifeline sequence, "MAIN THREAD (Qt)" and "WORKER THREAD (daemon)", with three rectangles — "Snapshot inputs on the main thread", "permutation_test(X, mask_b, n_perm=5000, seed=0) — pure numpy · no Qt · seeded", "on_done=_display — paints" — joined by two 2 px `#5B6572` open-head arrows labelled in mono `run_task(..., group="group-stats")` and `queued Qt signal`; one dashed `#C0392B` arrow with an ✕ labelled "superseded run's result — callback suppressed", beside a `#0F766E` chip "✓ GUARD". Bottom strip, 20 pt: "Every scientific number is computed Qt-free; one run_task carries it to the pixels."

---

### F74 — Project → Experiment → Sample → Cell → Point, and the plate that makes it real

**Section:** Software · **Priority:** core · **Type:** layered hierarchy diagram with a side column of what attaches at each level, the plate widget beside it, and a two-row claim→unit-of-replication table

**Why this figure exists**

Two questions arrive together whenever a single-cell dataset is shown, and this is the only figure that answers both at once. The first is bookkeeping: every well's segmentation independently numbers its cells 1, 2, 3…, so pooling two wells without a composite key silently merges cell 7 of well A1 with cell 7 of well B1. The second is statistical and far more dangerous: pooling ~100 cells × 3 wells and calling it N = 300 reports evidence for 300 independent units when the real replication is 3 — the pseudoreplication error that invalidates more single-cell papers than any analysis choice downstream of it. Without this figure the audience assumes a flat table of cells, and every subsequent claim about "significant bands" or "AUC on held-out cells" inherits an ambiguity about what was held out. Pairing the abstract ladder with the shipped 24-well plate widget also pre-empts the reflex that a data model is a diagram rather than something the operator touches: the level called *Sample* is a well you click.

**The one takeaway**

*Cells are keyed on (experiment_id, well_id, cell_id), and the legitimate unit of replication moves with the claim — the well for population claims, the cell only for single-cell prediction.*

**What it must show**

Everything below is verified against the repo at the cited path unless flagged. Build status is drawn, not asserted in prose.

- **The five-level ladder**, verbatim from `docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md:57–63`:
  `Project` (most senior; contains N experiments as references, not copies) → `Experiment` (one 24-well plate; up to 24 samples) → `Sample` (one well; many cells) → `Cell` (one segmented cell; N point spectra + per-cell measures) → `Point` (one Raman spectrum + its own sub-measures).
- **Per-level build status**, verified by inspection, drawn as the §6.11 stripe:
  - `Project` — **SPECIFIED, NOT BUILT**. Verified: no project module and no `project_id` anywhere under `src/raman/` (directory listing of `src/raman/session/`; grep for `class Project|project_id` returns nothing).
  - `Experiment` — **PARTLY BUILT**. `Experiment(experiment_id, name, wells, active_well_id, plate_meta)` exists in `session/experiment.py:46–74`; its own docstring says "Persistence (the on-disk index) is M3 — this is in-memory."
  - `Sample` — **BUILT**. `WellHandle(well_id, bundle_path, status, metadata, handle_transient)`, `session/experiment.py:21–33`.
  - `Cell` — **BUILT**. Per-cell obs rows in `RamanDataset`, `session/raman_dataset.py:44–60`.
  - `Point` — **PARTLY BUILT**. `point_spectra` / `point_spectra_raw` are real; `point_xy`, `point_region`, `point_fl` are annotated "reserved; empty at v1" (`raman_dataset.py:61–63`).
- **The "what attaches here" side column**, one line per level, using the real field names:
  - Project — *nothing on disk yet*
  - Experiment — `experiment_id` (stable UUID, `uuid4().hex`, minted by `new_experiment()`, `experiment.py:77–80`) · `plate_meta` (plate-default metadata)
  - Sample — `well_id` ∈ `A1…D6` · `metadata` (the well-level override) · `bundle_path` (this well's session `.zip`) · `handle_transient` (per-well Explore view/group state, in-memory only at M2)
  - Cell — `ids` (the cell_id obs axis) · `xs, ys, area` · `round_id` · `batch_id` · `gate_group` · `fl[channel]` · `sample_meta` (N open metadata columns)
  - Point — `point_spectra {cell_id: {sub_idx: spectrum}}` · `point_spectra_raw` · reserved `point_xy` / `point_region` / `point_fl`
- **The composite key chip**, spanning the Experiment→Cell rows: `(experiment_id, well_id, cell_id)`, with the honest implementation note — it ships as **two dataset-level scalars plus the per-cell `ids` column**, not three per-cell columns (`raman_dataset.py:55–56`, emitted by `analysis_ingest.build_art_from_merged`, `analysis_ingest.py:141, 215`). The art contract is **23 keys** (`ALL_KEYS`, `raman_dataset.py:236–243`) — correcting the research note's "12 → 13 keys", which was the earlier `round_id` increment only.
- **One integrity line under the ladder**: `RamanDataset.validate()` row-aligns `xs, ys, area, round_id, batch_id` and every `sample_meta` column to `n_obs`, and requires `ids` unique, integer-valued and finite (`raman_dataset.py:166–210`) — the hierarchy is enforced, not merely drawn.
- **The plate widget**, drawn to the shipped geometry: 6 columns × 4 rows, `PLATE_ROWS = "ABCD"`, `PLATE_COLS = range(1, 7)`, ids `A1…D6` row-major (`session/experiment.py:12–18`); chamfered A1 orientation notch, row/column gutter labels, recessed wells, `_ASPECT = 3.0/2.0` (`app/experiment_panel.py:76–105`).
- **Three well states, derived not typed**: `bundle_path` present → `acquired`; `metadata` present → `configured`; else `empty` (`experiment.py:36–43`). Shipped colours are `empty (216,216,212)` · `configured (240,173,45)` amber · `acquired (46,170,100)` green (`experiment_panel.py:44–52`) — **remapped in this figure** to the deck's neutral ladder because amber and green are hard-reserved (§2.2); state the remap in a footnote.
- **The plate's real current state**: `Acquired 1 of 24` (`experiment_panel.py:511–515`, total always 24). Today the container is a **1-well bootstrap** — `import_legacy_session(<current bundle>, well_id="A1")` derived lazily from the loaded session path; before any load the plate is an empty 24-well grid with Open disabled (`napari_explorer.py:763–794`; RESEARCH_NOTEBOOK.md, 2026-07-20 "Phase-2: the Experiment tab wired into the app"). Draw A1 acquired and the other 23 empty. Do not fabricate a populated plate.
- **The cascade inspector**, in its real `value · source` format (`experiment_panel.py:380–392, 495–509`): identity rows carry no source tag; metadata rows are tagged `well` or `plate default`, with well overriding plate default. **Correction to carry on the figure:** the shipped resolver is **two levels**; the spec's middle `Well-group` scope (`spec §4.1`, plate → well-group → well) is not implemented (grep for `well_group` under `src/raman/` returns nothing).
- **The two-row claim → unit table**, verbatim from `spec:386–398`:
  | Claim | Unit | Approach |
  | "Dose **changes the population** phenotype" (inference) | the **WELL** | permute **well** labels, not cell labels; or one per-well summary tested across wells |
  | "Predict stain from **one cell's** spectrum" (ML) | the **CELL** | cell-level is correct — the cell is the unit of interest |
- **The pseudoreplication badge**: "pooling ~100 cells × 3 wells as N = 300 inflates significance to reflect 300 cells when real replication is 3 wells" (`spec:394–397`). Status **SPECIFIED, NOT BUILT** — verified: `grep -rn "pseudorepl" src/` returns no hits; the doctrine lives only in `docs/`.
- **The grouping order**, one annotation line: analysis reads the **coarsest grouping present, well ⊃ round ⊃ batch**; a round is a measurement *visit*, a batch is a biological *prep* (`docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md:122–126, 189–201`, accepted decision 2026-07-20). Shipped `batch_id` is honest about being provisional: `batch_grouping.derive_batch_id()` labels one batch per `acq_date` (`batch:<date>`, else `LEGACY_BATCH = "batch0"`) and its own docstring says it is a Phase-0 placeholder that is "NOT yet the honest leave-one-batch-out unit" (`analysis/batch_grouping.py:1–13, 22–55`).

**Layout**

Canvas 13.333 × 7.5 in. Title band top-left, `SOFTWARE` section tag and `F74` top-right. Body from y = 1.30 to 6.55 in.

**Upper body (y 1.30 → 5.05 in), split 7 + 5 columns.**

*Panel A, left, columns 1–7 (7.16 in wide).* Five layer-blocks stacked vertically, each 0.62 in tall with 0.09 in gaps, indented **0.28 in per level** so the ladder reads as containment (Project flush left at x = 0.55 in, Point indented 1.12 in). Each block: `PANEL` fill, 1 px `RULE` border, 4 px left accent bar, level name in LABEL, one-line role in ANNOTATION beneath, module basename in ANNOTATION mono at the block's right end (`experiment.py`, `experiment.py`, `raman_dataset.py`, `raman_dataset.py`), a 4 px BUILD-STATUS stripe along the bottom edge and the status word in ANNOTATION caps bottom-right. To the **right of the block column**, from x = 4.30 in, the "what attaches here" side column: unboxed ANNOTATION mono field names, one flush-top line per block, wrapping to at most two lines. A vertical hairline at x = 4.20 in separates ladder from attachments. The composite-key chip is a 1 px `RULE`-bordered mono chip on the far right (x 6.10–7.16 in), vertically bracketing rows 2–4 with a thin bracket: `(experiment_id, well_id, cell_id)`.

*Panel B, right, columns 8–12 (4.75 in wide).* Top 2.55 in: the plate, drawn orthographically at 3:2 aspect (~3.9 × 2.6 in), centred, with the A1 chamfer at top-left, row labels A–D at the left gutter and column labels 1–6 above. Beneath it, a single legend row (three 0.14 in swatches + words) and the line `Acquired 1 of 24`. Bottom 1.15 in of panel B: the cascade inspector as a 2-column form, label column right-aligned, four rows.

**Lower body (y 5.31 → 6.55 in).** Panel C, columns 1–9 (9.24 in), the claim → unit table: one header row plus two data rows, 1 px `RULE` horizontal rules only (no verticals, no outer box). Column widths 4.0 / 1.9 / 3.3 in. The Unit cell contains a **miniature of the corresponding ladder block** (0.9 × 0.26 in, same fill and accent as panel A) so the table visually points back into panel A. A `PROBLEM` badge with its one-line text sits directly beneath the table's last rule. The locator inset occupies the bottom-right 2.60 × 0.52 in, right edge on the right margin, bottom edge at 6.55 in.

**Reading order:** ladder (A) → what attaches (A right) → the plate that instantiates level 3 (B) → what the levels mean for inference (C).
**Canvas share:** panel A ≈ 40 %, panel B ≈ 28 %, panel C ≈ 20 %, title + takeaway + locator ≈ 12 %.
Takeaway strip from y = 6.65 in, 3 px left rule in `SOFTWARE` `#46618C`.

**Color & style application**

- **`SOFTWARE` `#46618C`** — accent bar and solid BUILD-STATUS stripe on every **built** level (Sample, Cell); the active locator segments; the takeaway rule. It is the figure's dominant semantic colour: this figure is about software structure.
- **`NEUTRAL-3` `#98A1AC`, vertical hatch** — the `Project` build stripe (SPECIFIED, NOT BUILT). **`NEUTRAL-2` `#BFC6CF` at 50 %** — the `Experiment` and `Point` stripes (PARTLY BUILT). Hatch angle is the fixed vertical = planned/not-built.
- **`PANEL` `#F5F7FA` + `RULE` `#C7CDD6`** — all five layer-blocks, the table rules, the plate body, the inspector. No block gets a semantic fill; status lives only in the stripe.
- **Plate well states, redundantly encoded** (colour + fill state + direct label): `empty` = `BLANK` (no fill, 1.5 px `#5B6572` dashed outline); `configured` = solid `NEUTRAL-2` `#BFC6CF`; `acquired` = solid `NEUTRAL-4` `#6B7480`. Well A1 additionally carries a direct label. Lightness separation between the two filled states is ≈ 35 L*, above the ≥25 L* floor.
- **`PROBLEM` `#C0392B`** — the pseudoreplication badge only (a 0.26 in rounded square with a white `!` plus one line of `PROBLEM`-coloured LABEL text). It appears nowhere else, and no green same-shape sibling exists in the panel, so the green/crimson deuteranopia rule is satisfied by construction.
- **`INK` `#1F2937` / `INK-2` `#5B6572`** — type, hairlines, the containment indent guides, the composite-key bracket, all `[PLACEHOLDER]` strings.
- **Motifs reused:** the §6.11 architecture layer-block (five times, plus two miniatures in the table); the §6.8 problem badge (once). No cell glyph, no laser spot, no spectrum sparkline — this figure is structural, not physical.
- **Deliberate deviation to footnote:** the shipped plate's amber/green status colours are remapped to the neutral ladder because `CELL-EDGE` amber and `RAMAN-532` green are hard-reserved (§2.2, §2.6).

**Annotations & callouts**

- Title: `Project → Experiment → Sample → Cell → Point, and the plate that makes it real`
- Section tag: `SOFTWARE` · Figure id: `F74`
- Panel A heading: `A  The hierarchy every analysis reads`
- Ladder rows (name / role / module / status):
  `Project` · "N experiments, by reference" · — · `SPECIFIED, NOT BUILT`
  `Experiment` · "one 24-well plate; up to 24 samples" · `experiment.py` · `PARTLY BUILT`
  `Sample` · "one well; many cells" · `experiment.py` · `BUILT`
  `Cell` · "one segmented cell" · `raman_dataset.py` · `BUILT`
  `Point` · "one Raman spectrum, 532 nm" · `raman_dataset.py` · `PARTLY BUILT`
- Side-column head: `What attaches here`
- Side-column lines (mono): `—` / `experiment_id (UUID) · plate_meta` / `well_id (A1–D6) · metadata · bundle_path · handle_transient` / `ids · xs, ys · area (µm²) · round_id · batch_id · gate_group · fl[channel] · sample_meta` / `point_spectra · point_spectra_raw · point_xy, point_region, point_fl (reserved, empty at v1)`
- Composite-key chip: `(experiment_id, well_id, cell_id)` · beneath, ANNOTATION: `cell ids restart at 1 in every well`
- Under panel A: `validate() row-aligns every obs column to n_obs and requires ids unique, integer, finite — raman_dataset.py:166–210`
- Panel B heading: `B  The container the operator clicks`
- Plate legend: `Empty` · `Configured` · `Acquired` · progress line `Acquired 1 of 24`
- Under the plate: `Today: 1-well bootstrap — a legacy session imported as well A1. Multi-well authoring waits on the on-disk plate index (M3).`
- Inspector rows: `Well:  A1` / `Status:  acquired` / `Cell type:  [PLACEHOLDER — presenter to supply] · plate default` / `Fixation:  [PLACEHOLDER — presenter to supply] · well`
- Inspector footnote: `Most specific wins. Shipped cascade is two levels; the spec's well-group scope is not implemented.`
- Panel C heading: `C  The unit of replication moves with the claim`
- Table header: `Claim` | `Unit` | `Approach`
- Row 1: `"Dose changes the population phenotype"` | `Sample = well` | `permute WELL labels, not cell labels; or one per-well summary across wells`
- Row 2: `"Predict this stain from one cell's spectrum"` | `Cell` | `cell-level is correct — the cell is the unit of interest`
- Problem badge: `!  Pseudoreplication — ~100 cells × 3 wells pooled as N = 300 reports evidence for 300 cells when the real replication is 3.`  Beside it, ANNOTATION caps: `SPECIFIED, NOT BUILT`
- Grouping note (ANNOTATION, under panel C): `Analysis reads the coarsest grouping present: well ⊃ round ⊃ batch. A round is a measurement visit; a batch is a biological prep. Shipped batch_id is one label per acq_date — a Phase-0 placeholder, not yet the leave-one-batch-out unit.`
- Colour footnote (ANNOTATION, `INK-2`): `Plate status colours redrawn on the deck's neutral ladder; shipped values are amber (240,173,45) and green (46,170,100).`
- Locator caption: `S01–S18 · BENCH → MODEL` — every stage writes into or reads from this hierarchy. *(Confirm the range against F19's master rail before export; F19 wins.)*
- Takeaway strip: `Keyed on (experiment_id, well_id, cell_id) — and the unit of replication moves with the claim: the well for population claims, the cell only for single-cell prediction.`

**Deliberately omitted**

- The 7-step active-well swap protocol and its 30 s save timeout — it is the plate figure's subject, not this one's.
- The full metadata field catalog (cell type, passage, media, treatment, fixation, stain, wash) — the cascade *mechanism* is the point; the catalog is speaker notes.
- The three metadata provenances (recorded / derived-from-metadata / derived measurement) — one more axis than the ladder can carry at LABEL size.
- The lazy memory model (only the active well materialised; a single session is ~1.6 GB) — an engineering constraint, not a data-model claim.
- The single-well-group case (n = 1, well-level inference undefined) — a genuine caveat, but a third table row breaks the two-row silhouette.
- Plate skeuomorphism actually in the code (rim, inner-shadow ring, hover ring) — flat-only rule, §1.3.

**Data / assets needed**

None strictly — the figure is fully drawable from the values above, and drawing the plate as vector is preferred to a screenshot (flat-only, live text, dark-variant parity).

Optional cross-check for the designer: the Experiment mode is capturable offscreen — `CENTRAL_MODES` in `src/raman/app/gui_capture.py:22` includes `"Experiment"`, so a default `gui_capture` run renders the real tab. No committed golden exists for it yet (`src/gui_golden/` holds `explore`, `help`, `results`, `targeting_setup` only), so any screenshot is a fresh capture, not an archived artifact.

Presenter must supply: the two `[PLACEHOLDER — presenter to supply]` metadata values in the cascade inspector (e.g. a real cell type at plate scope and a real per-well override) — these are user-entered fields with no value anywhere in the repo, and must not be invented.

**Prompt for a graphics AI**

Draw a flat, vector, 13.333 × 7.5 in slide on white `#FFFFFF`, Inter type, no shadows or gradients. Title top-left: "Project → Experiment → Sample → Cell → Point, and the plate that makes it real"; `SOFTWARE` and `F74` top-right in grey `#5B6572`. Left 55 %: five stacked rectangles, fill `#F5F7FA`, 1 px border `#C7CDD6`, each indented 0.28 in further right than the one above — labelled Project, Experiment, Sample, Cell, Point with one-line roles and mono module names (`experiment.py`, `raman_dataset.py`). A 4 px stripe along each rectangle's bottom: vertical-hatched `#98A1AC` on Project, 50 % `#BFC6CF` on Experiment and Point, solid `#46618C` on Sample and Cell; status word in 13 pt caps at bottom-right of each. To their right, plain mono field lists per level. A bordered mono chip reads `(experiment_id, well_id, cell_id)`. Right 40 %: a 6 × 4 microplate, off-white body, chamfered top-left corner, row labels A–D, column labels 1–6; well A1 filled `#6B7480`, the other 23 unfilled with dashed `#5B6572` outlines; caption `Acquired 1 of 24`. Bottom-left: a three-column, two-row table (Claim | Unit | Approach) with horizontal hairlines only, and a crimson `#C0392B` badge reading "Pseudoreplication". Bottom strip: a 3 px `#46618C` rule and one bold sentence.

---

### F75 — validate(): what the app refuses to analyse

**Section:** Software · **Priority:** core · **Type:** table-graphic, one row per invariant: what is checked | what it catches | where enforced, with the two honest gaps flagged

**Why this figure exists**

The question sitting in a reviewer's head during a one-person-desktop-app talk is "how do you know the significant bands you just showed me belong to the wavenumbers you labelled them with?" Alignment errors are the only class of bug in this pipeline that is completely invisible in the output: a spectra matrix one row out of step with its cell ids, or one column out of step with its wavenumber axis, produces a permutation test that runs perfectly, returns plausible p-values, and mislabels every band. There is no plot that reveals it. This figure answers the question structurally instead of anecdotally — it enumerates the nine alignment invariants the app enforces, names the exactly-one validator they all live in, shows that a violation raises a typed `DataModelError` and leaves the panel empty rather than drawing a result, and prints the two things the check honestly cannot do. Without it the Software section is a tour of features and the audience has to take the numbers on trust.

**The one takeaway**

*A misaligned dataset refuses to build with a typed error instead of quietly producing wrong significant wavenumbers.*

**What it must show**

All facts below verified by reading the cited files on 2026-07-20; line numbers are current-HEAD.

- **One validator, three build exits.** `RamanDataset.validate()` / `.validate_or_raise(context)` is defined once (`src/raman/session/raman_dataset.py:161–235`) and called at every place a finished analysis `art` exists:
  - `src/raman/analysis/analysis_ingest.py:228` — `RamanDataset.from_art(result).validate_or_raise("analysis_ingest")`, the last statement of `build_art_from_merged`
  - `src/raman/app/explore_window.py:1377` — `validate_or_raise("explore_window: BF+FL cell build")`
  - `src/raman/app/explore_window.py:1619` — `validate_or_raise("explore_window: Raman + FL join")`
  - *Correction to the research material:* the source note said "single choke-point … every build ends with `analysis_ingest`". There are **three** production call sites of one validator. The honest claim is "one validator, called on every build exit path" — draw it that way.
- **Typed failure.** `class DataModelError(ValueError)` (`raman_dataset.py:33–36`), docstring verbatim: enforced "so a misaligned dataset REFUSES to build (surfaced as 'refuse + explain') instead of silently producing possibly-wrong significant wavenumbers."
- **The refusal is visible, not a traceback.** Both Explore sites catch it and write a red status line: literal string `f"Data integrity error — analysis not built: {_dme}"`, stylesheet `color: #b00;` (`explore_window.py:1379–1380`, `:1621–1622`), then `return` — no scatter is drawn.
- **Seven table rows** (the nine code-level checks, grouped):
  1. **Row count** — `X` rows, `spectra_raw` rows, and every per-cell column (`xs`, `ys`, `area`, `round_id`, `batch_id`, every `sample_meta[col]`) must equal `n_obs` → `raman_dataset.py:168–176, :206–208`
  2. **Column count** — `X` columns must equal `len(wn)` → `raman_dataset.py:180–184`. Code comment verbatim: "a truncated/extra wn column silently mislabels every significant wavenumber". **This is the headline row.**
  3. **obs ids** — unique, integer-valued, finite → `raman_dataset.py:187–200`
  4. **FL join** — `fl[channel]` length == `n_obs`, and `set(fl) == set(fl_cid)` → `raman_dataset.py:201–203, :209–210`
  5. **Point layers** — the six layers `point_spectra`, `gate_group`, `point_spectra_raw`, `point_xy`, `point_region`, `point_fl` may reference only cell ids present in `ids` → `raman_dataset.py:217–223`
  6. **Frozen labels** — a *committed* well may not contain a measured cell with no matching segmentation label → `analysis_ingest.py:108–112`; the same invariant is re-checked on load by a labels SHA-256 comparison → `session_io.py:1018–1026`
  7. **On-disk re-read** — the merged `.npz` re-read raises on four separate corruption invariants: spectra rows vs `cell_ids`, spectra columns vs `wavenumbers`, per-point parallel-array lengths, per-point XY parallel-array lengths → `pointlist_results.py:436–445, :459–461, :470–472`. *Correction:* the research note said three; there are **four**.
- **One literal error message**, so the audience sees what "typed error" means. Use a string built from the real f-string and the repo's own test values (`raman_dataset.py:184`; test at `src/raman/session/test_raman_dataset.py:206–213`):
  `data-model integrity check failed (analysis_ingest): X has 4 wavenumber column(s) != len(wn) 5`
- **Two flagged gaps** (see note on ordering below):
  - **GAP 1 — a reordering is invisible.** A same-length *permutation* of an FL column has the right length and the right key set, so `validate()` accepts it. Catching it requires id-keyed FL storage, i.e. the AnnData/obs migration. Documented in code at `explore_window.py:1369–1373` and `:1612–1613`; pinned by the test `test_validate_does_NOT_catch_a_reordered_fl_channel` (`src/raman/app/test_explore_window.py:395`).
  - **GAP 2 — the aggregation invariant is specified but not implemented.** The design spec calls for "each cell's `X` == mean of its point spectra (within a float tolerance). This is the one that catches a silent misalignment between means and points" (`docs/superpowers/specs/2026-07-09-per-cell-data-model-design.md:72–74`). No such check exists in `RamanDataset.validate()` — verified by grep.
  - *Ordering note for the presenter:* the section research file named GAP 2 and the "counters not surfaced" item as its two gaps. GAP 1 is verified in code and is squarely on this figure's theme (alignment), so it is promoted here and the counters item is demoted to a footnote. Swap if deck consistency demands.
- **Footnote** (verified): `n_excluded` and `n_gate_out_of_round` are computed and returned (`analysis_ingest.py:101, :218–219`) but only `n_unmatched` reaches the Explore status line (`explore_window.py:1644–1649`).
- **Coverage credit (optional ANNOTATION):** 23 unit tests in `src/raman/session/test_raman_dataset.py` exercise the model, including named tests for the wavenumber-column mismatch, duplicate/non-finite ids, `round_id` and `batch_id` length, and stray cids in the new point layers.
- **Do not print** any real-session cell count, wavenumber count, or file size on this figure — none is needed and none is verified for this panel. If the presenter wants "n = … cells in the well the numbers came from", that is `[PLACEHOLDER — presenter to supply]`.

**Layout**

13.333 × 7.5 in. Standard bands: TITLE 0.45–1.20 in, BODY 1.30–5.90 in, GAPS strip 6.03–6.55 in, TAKEAWAY from 6.65 in.

*BODY, split 3 + 9 across the 12-column grid.*

- **Panel A — left, x 0.55 → 3.45 in (2.90 in wide, ~24 % of body width), full body height.** Head: `One validator, every build exit`. Vertically: three short dataflow arrows entering from the left edge, stacked, each labelled in JetBrains Mono ANNOTATION with its call site (`analysis_ingest.py:228`, `explore_window.py:1377`, `explore_window.py:1619`) and a one-word role beneath in ANNOTATION (`ingest`, `BF+FL build`, `Raman+FL join`). They converge on a single **gate diamond**, 0.55 in across, centred at roughly (2.00, 3.10) in, containing the word `aligned?` in ANNOTATION. Pass arm exits right-and-up, solid `INK` causality arrow, label `PASS`, terminating in a FIX-badge chip `✓ analysis builds`. Reject arm exits down, 2 px dashed `PROBLEM` arrow with an `✕` at midpoint, label `REJECT →`, terminating in a stacked block: a PROBLEM badge reading `DataModelError`, then the literal error string in JetBrains Mono ANNOTATION wrapped to three lines inside a 1 px `RULE` box, then one LABEL line `Panel stays empty and explains.` Panel A carries ≤ 5 objects.
- **Panel B — right, x 3.75 → 12.78 in (9.03 in wide, ~76 %), y 1.30 → 5.90 in.** A three-column table, no vertical rules, 1 px `RULE` horizontal hairline under the header and between rows, no outer box, no zebra fill.
  - Column widths: **What is checked** 3.40 in · **What it catches** 3.55 in · **Where enforced** 2.08 in.
  - Header row 0.40 in tall, HEAD 20 pt weight 600, `INK`.
  - Seven body rows, each 0.52 in tall (7 × 0.52 = 3.64 in; 0.18 in inner padding top and bottom leaves ~0.4 in slack — distribute as extra leading, do not add an eighth row).
  - Row 2 (**Column count**) is the emphasis row: a 3 px `PROBLEM` bar on its left edge and its "what it catches" text set in `PROBLEM`. Every other row's catch text is `INK`.
  - "Where enforced" cells are small **architecture layer-blocks**: module basename in JetBrains Mono LABEL with a 4 px left accent bar — `SOFTWARE` blue for the pure/Qt-free modules (`raman_dataset.py`, `analysis_ingest.py`, `pointlist_results.py`, `session_io.py`), `UI-LAYER` for `explore_window.py`. Line numbers beneath in ANNOTATION `INK-2`. No full paths.
- **GAPS strip — x 0.55 → 9.88 in, y 6.03 → 6.55 in.** Two side-by-side OPEN-status badges (PANEL fill, 1.5 px `PROBLEM` outline, `!` glyph), each 4.55 in wide, each with a LABEL-caps head (`GAP 1 — NOT CAUGHT`, `GAP 2 — NOT IMPLEMENTED`) and two ANNOTATION lines. A single ANNOTATION `INK-2` footnote line runs under them at y ≈ 6.50 in.
- **LOCATOR INSET — bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at 6.55 in.** 18-segment rail, the RE-JOIN phase group filled `SOFTWARE` with a 1 px `INK` outline around the active run. Caption: `S## · RE-JOIN` where `##` is `[PLACEHOLDER — presenter to supply exact stage number from F19]`.
- **Reading order:** title → Panel A (one gate, two outcomes) → Panel B top-to-bottom → gaps strip → takeaway.
- **Object count: 8** — entry-arrow bundle, gate diamond, pass chip, reject block, table, gaps strip, locator inset, takeaway rule.

**Color & style application**

- `PAPER #FFFFFF` canvas · `PANEL #F5F7FA` for the two gap badges and the error-string box · `RULE #C7CDD6` for every table hairline and box border · `INK #1F2937` for title, header, checked-column and catch-column text, and the PASS causality arrow · `INK-2 #5B6572` for line numbers, the footnote, the locator caption and all units/provenance.
- `GATE` — `INK` outline diamond with `PANEL` fill, per motif 10. This is the whole left panel's anchor.
- `FIX #0F766E` — the PASS chip only, drawn as a filled rounded chip with a white `✓` and the words `analysis builds`. Nowhere else. (Keeps it clear of `NUCLEUS` cyan, which does not appear in this figure at all.)
- `PROBLEM #C0392B` — the reject arm (dashed, `✕` at midpoint), the `DataModelError` badge, the emphasis bar and catch text on the Column-count row, and the two GAP badge outlines. Used only as badge / struck-path / consequence, never as a same-shape sibling of a green mark. **No `RAMAN-532` green appears anywhere in this figure**, so the green-vs-crimson deuteranopia risk is structurally absent.
- `SOFTWARE #46618C` — 4 px left accent bar on the pure/Qt-free module blocks and the active locator-rail segments. `UI-LAYER` (`#EDD9CE` fill, `#A8623C` 1.5 px stroke) — the `explore_window.py` module block only. This is load-bearing: it shows at a glance that two of the three enforcement sites are in the Qt layer and one is in pure code.
- `NEUTRAL-1 #DDE1E7` — inactive locator-rail segments. That is the only neutral needed.
- **Redundant encoding:** the emphasis row is marked by colour *and* a left bar *and* position (row 2); pass/reject by colour *and* arrow head *and* dash pattern *and* the words `PASS` / `REJECT →`; the two module layers by colour *and* the text label under each block.
- **Type:** Inter throughout; JetBrains Mono for every module basename, line range, identifier (`X`, `wn`, `n_obs`, `fl_cid`, `DataModelError`) and the literal error string, always at the surrounding step's size.
- **Motifs reused:** gate/reject diamond (§6.10), fix badge (§6.9), problem badge and its OPEN variant (§6.8/6.9), architecture layer-block with accent bar (§6.11, build-status stripe omitted — everything here is BUILT except the two gaps, which carry OPEN badges instead), dataflow vs causality arrows (§6.7).
- **Dark variant:** straight token swap per §8; hatches, dashes and layout identical.

**Annotations & callouts**

Title: `validate(): what the app refuses to analyse`
Section tag (right, ANNOTATION caps): `SOFTWARE` · Figure ID (mono, above it): `F75`

Panel A head: `One validator, every build exit`
Entry labels (mono): `analysis_ingest.py:228` / `explore_window.py:1377` / `explore_window.py:1619`
Entry roles: `ingest` / `BF+FL build` / `Raman+FL join`
Gate: `aligned?`
Pass: `PASS` → `✓ analysis builds`
Reject: `REJECT →` → `DataModelError`
Error string (mono): `data-model integrity check failed (analysis_ingest): X has 4 wavenumber column(s) != len(wn) 5`
Under it: `Panel stays empty and explains.`

Table header: `What is checked` · `What it catches` · `Where enforced`

| What is checked | What it catches | Where enforced |
|---|---|---|
| `Row count` — `X` rows, `spectra_raw` rows and every per-cell column (`xs`, `ys`, `area`, `round_id`, `batch_id`, `sample_meta[*]`) == `n_obs` | A spectra matrix one row out of step with its cell ids | `raman_dataset.py` :168–176, :206–208 |
| `Column count` — `X` columns == `len(wn)` | A truncated or extra wavenumber column silently mislabels **every** significant wavenumber | `raman_dataset.py` :180–184 |
| `obs ids` — unique, integer-valued, finite | A duplicate id silently collapses two cells at the point / gate / FL join | `raman_dataset.py` :187–200 |
| `fl[channel]` length == `n_obs`; `set(fl) == set(fl_cid)` | A truncated or mis-keyed stain column where a Raman row is married to an FL value | `raman_dataset.py` :201–210 |
| 6 point layers reference only ids present in `ids` | A per-point spectrum attributed to a cell that is not in the dataset | `raman_dataset.py` :217–223 |
| Frozen labels — a committed well has no measured cell without a segmentation label | Re-segmentation after acquisition orphaning already-measured spectra | `analysis_ingest.py` :108–112 · `session_io.py` :1018–1026 |
| Merged `.npz` re-read — 4 parallel-array invariants | A partial or corrupt write mis-aligning id ↔ spectrum | `pointlist_results.py` :436–445, :459–461, :470–472 |

Gap badge 1 head: `GAP 1 — NOT CAUGHT`
Body: `A same-length reordering of an FL column has the right length and the right keys, so validate() accepts it. Needs id-keyed FL storage (the AnnData/obs migration).`
Sub-line (mono, INK-2): `pinned by test_validate_does_NOT_catch_a_reordered_fl_channel`

Gap badge 2 head: `GAP 2 — NOT IMPLEMENTED`
Body: `The specified cross-level invariant — each cell's X == the mean of its point spectra, within float tolerance — is not in validate().`
Sub-line (mono, INK-2): `spec 2026-07-09-per-cell-data-model-design.md :72–74`

Footnote (ANNOTATION, INK-2): `Also computed but not surfaced: n_excluded, n_gate_out_of_round — only n_unmatched reaches the Explore status line.`

Locator caption: `S## · RE-JOIN` — `##` is `[PLACEHOLDER — presenter to supply exact stage number from F19]`

Takeaway strip (3 px `FIX` left rule, HEAD 600): `A misaligned dataset refuses to build with a typed error instead of quietly producing wrong significant wavenumbers.`

**Deliberately omitted**

- The body of `validate()` — nine `if` blocks read as a wall; the table *is* the source, restated.
- The 23-key `art` contract and `ALL_KEYS` — a different figure's subject; it would double the table.
- The `session_io.py:328–337` duplicate-`session_id` refusal — a real `DataModelError` site, but it is a round-keyspace guard, not an alignment invariant.
- Per-invariant unit-test names — one ANNOTATION count (23 tests) carries the same credibility at a tenth of the ink.
- Any real cell/wavenumber/session-size number — none is load-bearing here, and the error string's `4` and `5` come from the repo's own test.

**Data / assets needed**

None — fully schematic; every string on the figure is quoted from the repo files listed above. Two optional presenter supplies: (a) the exact S-number for the locator caption, read off F19's own 18-segment rail; (b) if the presenter wants the refusal shown as a real UI crop rather than a drawn chip, a screenshot of the Explore status line in its error state (`src/raman/app/explore_window.py:1379–1380`) — not required, and the drawn version is cleaner.

**Prompt for a graphics AI**

Draw a flat, 16:9 (13.333 × 7.5 in) light-background slide, white `#FFFFFF`, Inter type, JetBrains Mono for code strings; no shadows, no gradients, no icons, no 3D. Title top-left at 28 pt `#1F2937`: "validate(): what the app refuses to analyse"; right-aligned small caps "SOFTWARE" and, above it, mono "F75" in `#5B6572`. Left quarter: three short grey arrows labelled in mono ("analysis_ingest.py:228", "explore_window.py:1377", "explore_window.py:1619") converging into one diamond outlined `#1F2937` with `#F5F7FA` fill containing "aligned?". A solid dark arrow labelled PASS exits right to a teal `#0F766E` chip "✓ analysis builds"; a dashed crimson `#C0392B` arrow with an ✕ exits down, labelled "REJECT →", to a crimson badge "DataModelError" above a bordered box holding the mono line "data-model integrity check failed (analysis_ingest): X has 4 wavenumber column(s) != len(wn) 5". Right three-quarters: a seven-row, three-column table with only thin horizontal rules `#C7CDD6`, headers "What is checked / What it catches / Where enforced". The second row carries a 3 px crimson left bar and crimson catch text. Bottom-left: two rectangles with 1.5 px crimson outlines headed "GAP 1 — NOT CAUGHT" and "GAP 2 — NOT IMPLEMENTED". Bottom strip: a 3 px teal rule then, at 20 pt, "A misaligned dataset refuses to build with a typed error instead of quietly producing wrong significant wavenumbers."

---

> **REVISION: MERGE→F22** — One planner drawn twice. F22 keeps the counted-drop rail that feeds G01's attrition numbers; F76's real contribution - preview, CSV and manifest are one plan object - becomes a footer claim.

### F76 — One planner, one plan: the eight-step funnel from segmented cells to laser targets

**Section:** Software · **Priority:** core · **Type:** vertical funnel with eight ordered stages and real counts at each drop, plus the single plan object feeding preview + CSV + manifest

**Why this figure exists**
Which cells the laser visits *is* the dataset's inclusion criterion — it decides which single cells ever get a Raman spectrum, and therefore which cells can ever become training rows for virtual staining. The app used to expose two export buttons that disagreed about it: the legacy "Run pipeline" mosaic branch applied no landmark-hull clip, exported one centroid per cell instead of N points, and wrote unparseable `cell{id}` names, so downstream coverage saw zero measured cells (`RESEARCH_NOTEBOOK.md:4530–4560`). That is a silent change to a scientific inclusion criterion caused by a UI choice, and a talk that skips it invites the obvious reviewer question — "how do you know the cells you measured are the cells you meant to measure?" — with no answer. This figure answers it structurally: one pure planner, one fixed order, one returned object, and counts that are derived from the very tuple that gets serialized. It also makes the two human-facing safety valves visible: a blocking calibration gate and an explicit confirmation whenever a cell is dropped outside the fiducial hull.

**The one takeaway**
*Every export now runs the same eight ordered stages inside one pure planner, and the number in the preview is the same object that is written and recorded — they cannot drift apart.*

**What it must show**

- The eight canonical stages, in order, exactly as documented in the module header (`src/raman/targeting/targeting_export.py:15–23`, function `plan_gated_targets`, lines 119–233):
  1. `Drop manually-excluded cells` — `cell['excluded']`
  2. `Hull clip — landmark convex hull` — `landmarks.cells_inside_hull` (the calibration trust region)
  3. `FL gating` — `fl_channels.resolve_gates`
  4. `Top-N cap per gate group` — `fl_channels.cap_gate_targets`
  5. `N points per cell, centre first` — `_sample_points_for_cell` → names `c{id}_p{k}`
  6. `Pixel → stage (µm)` — `registration.apply_similarity`, after dividing by the overview factor
  7. `Focal tiling` — `pointlist_export.assign_focal_tiles` (one file per focal plane)
  8. `Blank interleave` — `targeting._interleave_cells_and_blanks`
- Real funnel counts from the headless end-to-end run on the real 1.6 GB session `Save_Session_21` (`RESEARCH_NOTEBOOK.md:4508–4512`): **5 284 cells in scope → 7 dropped outside hull → 5 277 exported**, at **5 points per cell**, and **preview total == written file == 23 468 spectra**.
- Cells entering stage 1 (`n_input`) and the manually-excluded count for that run: **[PLACEHOLDER — presenter to supply]** (only `n_matched = 5 284`, i.e. post-manual-exclusion, was recorded).
- Stages 3 and 4 removed **0 cells in this run** — DERIVED, not quoted: `format_plan_preview` prints the gate clause only when `n_gate_excluded > 0`, and 5 284 − 7 = 5 277 leaves no room for either drop. Draw them as pass-through stages with `− 0`.
- Stage 5 arithmetic, flagged as derived: `5 × 5 277 = 26 385 nominal points`, but **23 468 spectra were written** — small cells place fewer than 5 points under the minimum-spacing rule (`min_spacing_frac = 0.28`, `edge_margin_frac = 0.07` of the cell's equivalent radius; `src/raman/imaging/cell_sampling.py::points_for_outline`). Exact cell-point / blank split for this run: **[PLACEHOLDER — presenter to supply]**.
- Stage 7 in this run: `tile_um = 0` → **0 focal tiles → 1 output file** (the focal-tile control is a hidden fixed-0 widget kept for session back-compat, `RESEARCH_NOTEBOOK.md:4556–4560`).
- Blanks placed in this run: **[PLACEHOLDER — presenter to supply]**.
- The single return object `TargetPlan(files, summary)` (`targeting_export.py:44–75`), with the load-bearing sentence that `PlanSummary` counts are computed from the same `files` tuple the writer serializes (`targeting_export.py:213–233`).
- Its three consumers, from that one object: the live preview (`format_plan_preview`, `targeting_export.py:342`), the WITec point-list CSV (`_write_plan` → `pointlist_export.write_point_list_csv`), and the sidecar `{base}.manifest.json` (`build_export_manifest`, `targeting_export.py:379`; written by `targeting_acquisition.py:674–692`).
- The blocking calibration gate, in its real precedence order (`export_block_reason`, `targeting_export.py:306–337`): not calibrated (needs ≥3 complete landmarks) → fit RMS over `landmark_max_rms_residual_um` (**5.0 µm**, `configs/config.yaml:163`) → leave-one-out (PRESS) held-out residual over the same threshold → nothing to export.
- The operator-confirm valve: `export_needs_confirm` returns True whenever `n_dropped_outside_hull > 0` (`targeting_export.py:241–245`), and both export buttons route through the single guarded `_export_with_confirm` (`targeting_acquisition.py:1388–1428`).
- One provenance line: property test `test_property_no_exported_cell_lies_outside_the_hull` (`src/raman/targeting/test_targeting_export.py:233`); hull-clip and cap guards mutation-tested.

**Layout**

Canvas 13.333 × 7.5 in. Title band top-left: "One planner, one plan: the eight-step funnel from segmented cells to laser targets"; right-aligned section tag `SOFTWARE`; `F76` in mono above it. Body occupies y = 1.30–6.55 in, split **7 + 5** columns.

*Left region (columns 1–7, ≈ 6.0 in wide, ~55 % of body).* A single-file vertical stack of eight stage bars, reading strictly top → bottom.

- Above the stack, a `GATE` diamond 0.55 in across, centred on the stack's axis, containing `Calibrated?`. Pass arm exits down into stage 1 (solid `INK`, label `PASS`). Reject arm exits left, dashed, with a three-line ordered list beside it in ANNOTATION: `1 ≥3 complete landmarks` / `2 Fit RMS ≤ 5.0 µm` / `3 Leave-one-out residual ≤ 5.0 µm`, then `REJECT → export button disabled, nothing written`.
- Eight bars, each 0.46 in tall with a 0.10 in vertical gap (8 × 0.56 = 4.48 in total). Each bar: `PANEL` fill, 1 px `RULE` border, 4 px left accent bar in `SOFTWARE`. Bar width tapers uniformly from 5.0 in (stage 1) to 3.9 in (stage 8), centred on a common vertical axis. Inside each bar, left to right: the step number in mono (`1`…`8`), the stage name at LABEL, the function name in mono ANNOTATION beneath or trailing, and a right-aligned running count in mono LABEL.
- Right-aligned counts inside the bars, with units: `5 284 (n cells)` · `5 277 (n cells)` · `5 277 (n cells)` · `5 277 (n cells)` · `×5 points/cell` · `stage µm` · `1 file, 0 tiles` · `23 468 (n spectra)`.
- Drop stubs: a short 0.5 in horizontal dataflow arrow exits the **right** edge of stages 1–4 only, ending in a small `EXCLUDED` chip (0.30 × 0.22 in, hatched, with `✕`). Chip labels: stage 1 `[PLACEHOLDER — presenter to supply]`, stage 2 `− 7 cells`, stage 3 `− 0`, stage 4 `− 0`.
- Attached to the stage-2 drop chip only, one `HUMAN`-hued chip, 1.6 × 0.26 in: `Operator must confirm`.
- Under the stack, one ANNOTATION line in `INK-2`: `Bar width shows order, not count — the real drop is 7 of 5 284 cells.`

*Right region (columns 8–12, ≈ 4.0 in wide, ~35 % of body).* Vertically centred on the stack.

- One layer-block 3.6 × 1.05 in: header `TargetPlan(files, summary)` in mono LABEL, two inner rows `files: tuple[TargetFile]` and `summary: PlanSummary`, and beneath them the sentence `summary counts are derived from this same files tuple`. Solid `SOFTWARE` BUILD-STATUS stripe along the bottom edge; `BUILT` in ANNOTATION caps at bottom-right. A `FIX` badge sits at its top-left: `✓ GUARD`.
- One 2 px `INK-2` dataflow arrow enters this block from stage 8 (horizontal, crossing the panel gutter).
- Three dataflow arrows fan out to the right/below into three chips stacked 0.30 in apart, each 3.4 × 0.42 in, `PANEL` fill, 1 px `RULE`:
  1. `Export preview (Targeting Setup panel)` — `format_plan_preview`
  2. `WITec point list — c{id}_p{k}.csv` — preceded by a 0.14 in `RAMAN-532` open ring, solid stroke (the "exported to the instrument" target state)
  3. `{base}.manifest.json — provenance sidecar` — `build_export_manifest`
- A single brace or a 3 px `FIX` vertical rule spanning all three chips, labelled once: `same object — cannot drift`.

*Locator inset.* Bottom-right, 2.60 × 0.52 in, 18-segment rail, active segment(s) = the target-planning stage of the F19 master rail, caption `S07 · PLAN` (verify the index against F19 before export).

*Takeaway strip.* From y = 6.65 in, 3 px left rule in `SOFTWARE` `#46618C`, then the takeaway sentence at HEAD weight.

**Color & style application**

- `SOFTWARE` `#46618C` — the pure, Qt-free planner: every stage bar's left accent, the `TargetPlan` block accent and its solid BUILT stripe, the takeaway rule, and the active locator segment. This figure's dominant semantic colour.
- `PANEL` `#F5F7FA` fill + `RULE` `#C7CDD6` 1 px border — all bars and chips. Depth by value only; no shadows.
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` — every drop chip. Reserved encoding for a dropped row; never hue alone.
- `HUMAN` `#A8623C` — the `Operator must confirm` chip only (the one manual step in an otherwise automatic path).
- `GATE` — `INK` `#1F2937` outline diamond on `PANEL` fill; pass arm solid `INK`; reject arm dashed `PROBLEM` `#C0392B` with the reject text in `PROBLEM`.
- `FIX` `#0F766E` — the `✓ GUARD` badge and the `same object — cannot drift` rule. Nothing else teal.
- `RAMAN-532` `#17A81A` — one open ring, 1.5 px solid stroke, marking the CSV chip as the artifact the laser actually visits (motif §2.2, "exported to the instrument" state). No green fills anywhere else.
- `INK-2` `#5B6572` — dataflow arrows (2 px, open 30° V-head), function names in mono, units, the width caveat, and every `[PLACEHOLDER — presenter to supply]` string.
- Motifs reused: architecture layer-block with BUILD-STATUS stripe (§6.11), gate/reject diamond (§6.10), fix badge (§6.9), dataflow arrow (§6.7), target-point ring (§2.2).
- Type: Inter throughout; JetBrains Mono for `plan_gated_targets`, `c{id}_p{k}`, `{base}.manifest.json`, `TargetPlan(files, summary)`, and all counts.

**Annotations & callouts**

- Title: `One planner, one plan: the eight-step funnel from segmented cells to laser targets`
- Gate: `Calibrated?` · `PASS` · `1 ≥3 complete landmarks` · `2 Fit RMS ≤ 5.0 µm` · `3 Leave-one-out residual ≤ 5.0 µm` · `REJECT → export button disabled, nothing written`
- Stage bars: `1 Drop manually-excluded cells` · `2 Hull clip — landmark convex hull` · `3 FL gating` · `4 Top-N cap per gate group` · `5 N points per cell, centre first` · `6 Pixel → stage (µm)` · `7 Focal tiling` · `8 Blank interleave`
- Mono sub-labels: `cell['excluded']` · `cells_inside_hull` · `resolve_gates` · `cap_gate_targets` · `_sample_points_for_cell → c{id}_p{k}` · `apply_similarity` · `assign_focal_tiles` · `_interleave_cells_and_blanks`
- Counts: `5 284 (n cells)` · `5 277 (n cells)` · `5 277 (n cells)` · `5 277 (n cells)` · `×5 points/cell` · `stage µm` · `1 file, 0 tiles` · `23 468 (n spectra)`
- Drop chips: `[PLACEHOLDER — presenter to supply]` · `− 7 cells` · `− 0` · `− 0`
- Confirm chip: `Operator must confirm`
- Under-stack caveat: `Bar width shows order, not count — the real drop is 7 of 5 284 cells.`
- Stage-5 footnote: `5 × 5 277 = 26 385 nominal; 23 468 written — small cells place fewer than 5 spaced points.`
- Plan block: `TargetPlan(files, summary)` · `files: tuple[TargetFile]` · `summary: PlanSummary` · `summary counts are derived from this same files tuple` · `✓ GUARD` · `BUILT`
- Consumers: `Export preview (Targeting Setup panel)` · `WITec point list — c{id}_p{k}.csv` · `{base}.manifest.json — provenance sidecar` · `same object — cannot drift`
- Provenance line, ANNOTATION, bottom-left of the body: `Counts: headless run on Save_Session_21. Property test: no exported target lies outside the landmark hull.`
- Locator caption: `S07 · PLAN`

**Deliberately omitted**

- The legacy "Run pipeline" / `cell{id}` divergence — it is F-series Problems material; showing both eras here would double the object count and blur the one takeaway.
- Panel pixels, button chrome and the napari window — the figure is about order and object identity, not UI.
- The `combine` / per-group multi-file layout and the seeded within-round shuffle — real planner parameters, but the takeaway does not depend on them.
- The manifest's full JSON schema — one chip name carries it; the field list belongs in speaker notes.
- Absolute repo paths — module basenames only, per §7.

**Data / assets needed**

Fully schematic geometry; all counts already verified in-repo. Presenter must supply three real numbers if they want the funnel fully populated, all from the same `Save_Session_21` export: (a) `n_input` and the manually-excluded count at stage 1, (b) blanks placed, (c) the cell-point / blank split of the 23 468 total. All three are recorded in the export's own `{base}.manifest.json` sidecar next to the written point list (fields `n_input`, `n_excluded_manual`, `n_blanks`, `n_cell_points`, `n_total_spectra`; builder at `src/raman/targeting/targeting_export.py:379`). No screenshot, no micrograph, no plot data required.

**Prompt for a graphics AI**

Draw a flat, 16:9 (13.333 × 7.5 in) vector slide on white `#FFFFFF`, Inter type, JetBrains Mono for code strings, no shadows, no 3D, no icons. Title top-left in dark slate `#1F2937`: "One planner, one plan: the eight-step funnel from segmented cells to laser targets"; small grey `#5B6572` tag `SOFTWARE` and `F76` top-right. Left 55 %: a diamond outlined `#1F2937` labelled "Calibrated?" with a dashed crimson `#C0392B` reject arm reading "REJECT → export button disabled, nothing written", feeding a vertical stack of eight light-grey `#F5F7FA` bars with 1 px `#C7CDD6` borders and a 4 px steel-blue `#46618C` left accent, tapering slightly in width top to bottom. Bars read: "1 Drop manually-excluded cells | 5 284 (n cells)", "2 Hull clip — landmark convex hull | 5 277 (n cells)", "3 FL gating | 5 277", "4 Top-N cap per gate group | 5 277", "5 N points per cell, centre first | ×5 points/cell", "6 Pixel → stage (µm)", "7 Focal tiling | 1 file, 0 tiles", "8 Blank interleave | 23 468 (n spectra)". Bars 1–4 emit short grey arrows to small 45°-hatched grey `#98A1AC` chips with ✕: "[PLACEHOLDER — presenter to supply]", "− 7 cells", "− 0", "− 0"; the second also carries a rust `#A8623C` chip "Operator must confirm". Right 35 %: a block "TargetPlan(files, summary)" with a teal `#0F766E` ✓ GUARD badge, fanning by grey arrows into three chips — "Export preview", "WITec point list — c{id}_p{k}.csv" (preceded by a small green `#17A81A` open ring), "{base}.manifest.json" — joined by a teal rule labelled "same object — cannot drift".

---

> **REVISION: MERGE→G08** — F77 implies zarr is live when session_zarr.py is Phase 1 with no production callers. G08 is the honest version and already carries the schema_version / migration-chain gap.

### F77 — The session file: one well, one self-contained bundle, written so a crash cannot destroy it

**Section:** Software · **Priority:** supporting · **Type:** two-panel: annotated bundle contents with stored/deflated/copy-forward badges, beside the write pipeline as a linear commit path with the three-problem → three-fix mapping

**Why this figure exists**

A committee will ask "where does the data live, and what happens if the acquisition PC dies mid-save?" — and the honest answer is a methods-section fact, not implementation trivia. The session `.zip` is the unit of scientific record for one well: it must be openable years later without the folder tree it was born in, and a crashed save must never take the previous copy with it. Without this slide the talk has to hand-wave "it saves to a file", which invites the worse question — whether any of the reported spectra can be re-derived from what was archived. It also lets the format migration be motivated honestly: three *named*, written-down deficiencies drive it, not a preference for a newer library, and the single-well store is deliberately designed to become the per-well plate store rather than being thrown away.

**The one takeaway**

*One well is one schema-v3 zip of named members; unchanged arrays copy forward by content hash, and the new file is CRC-verified before it atomically replaces the old one.*

**What it must show**

Panel A — bundle contents (all verified in `src/raman/session/session_io.py` `write_session_zip`, lines 375–577, and `src/raman/targeting/targeting_session.py:238–285`):

- **29 fixed member names plus 2 variable-length families** (`tiles/*`, t-SNE GIF blobs). **FACT CORRECTION:** the source brief said "~25 named members"; the verified count of distinct fixed names is 29. Every member except `manifest.json` and the brightfield image is optional.
- **`manifest.json`** — **21 keys** written by `targeting_session.py`: `schema_version`, `app`, `created`, `bright_field{filename, stored_as, sha256, shape}`, `landmarks[{label, pixel, stage, z}]`, `pixel_size_um`, `blanks`, `points_per_cell`, `laser_power_mw`, `acq_objective`, `acq_integration_s`, `acq_accumulations`, `focal_tile_um`, `output_csv`, `avg_cell_diam_px`, `roi_source`, `scan`, `fluorescence`, `display`, `revision`, `sensor_placement` — plus **2 added by the writer** (`entry_hashes`, `labels_sha256`) = **23 at write time**.
- **`_KNOWN_SCHEMA_VERSION = 3`** (`session_io.py:30`). A bundle written by a newer app is *flagged forward-incompatible*, not silently mis-decoded (`session_io.py:640–646`).
- **Images, ZIP_STORED, original encoded bytes:** `<bf stored_as>` and `<fl stored_as>`, each with a `sha256` in the manifest. **FACT CORRECTION:** these two are `stored=True` but **not** `copyforward` (`session_io.py:387–389`) — they are re-read from the scratch extract and rewritten on every save. That is exactly the cost the successor format removes.
- **Arrays (.npz), ZIP_STORED, copy-forward eligible:** `labels.npz`, `nucleus_mask.npz`, `nucleus_manual_mask.npz`, `band_results.npz` (+ `tiles/*`, t-SNE GIF blobs). **STORED but not copy-forward and best-effort (skipped on error):** `results.npz`, `results_embeddings.npz`, `round_backgrounds.npz`.
- **Text/JSON, ZIP_DEFLATED, always regenerated:** `point_list.csv`, `scan.csv`, `exclusions_log.csv`, `mosaic_cells.csv`, `results.csv`, `stitch.json`, `tsne_gifs.json`, and **12 JSON blobs** — `fl_gates`, `region_polys`, `include_polys`, `blank_px`, `blank_ids`, `blank_seq`, `layer_display`, `nucleus_cell_status`, `scale_bar`, `tsne_animation`, `acquisition_sessions`, `calibration_records`.
- One in-code quotation, ≤15 words, on `band_results.npz`: "this is the acquired data, not a recomputable cache" (`session_io.py:535`).

Panel B — the commit path (all verified in `src/raman/session/session_incremental.py`, 158 lines):

- **HASH-GATED copy-forward** — copy only when the prior manifest's stored `source_hash` equals this entry's freshly computed hash **and** the prior zip has the entry (`:111–113`); never a remembered dirty flag (`:12–13`).
- **WRITE `<out>.zip.tmp`** (`:103–105`); member timestamps default to 1980 → deterministic bytes (`:70`).
- **VERIFY BEFORE COMMIT** — reopen the `.tmp`, `testzip()` CRC check, entry-set equality against `{manifest.json} ∪ {entry names}`, and `manifest.json` re-parsed (`:120–133`).
- **CONCURRENT-WRITE GUARD (crit-5)** — re-read on-disk `manifest["revision"]` at the last moment; if it advanced past the revision the session was loaded at, delete the `.tmp` and raise `ConcurrentWriteError` (`:39–66, 144–156`).
- **ATOMIC `os.replace(tmp, out_path)`** (`:157`) — "prior session intact until here".

Panel C — three problems → three fixes (all verbatim from `docs/ZARR_MIGRATION.md` "Why"):

- P1 "It cannot be read in place." A **~1.65 GB** zip forces extract-to-decode on load and read-back-to-re-embed on save → F1 chunked arrays are lazily/`mmap`-readable.
- P2 "Saves rewrite whole members." Copy-forward is member-level → touching one cell's spectra re-serializes the whole `band_results.npz` → F2 writes are chunk-level.
- P3 "Everything is in memory." No out-of-core path → F3 a chunk is a natural unit for incremental save.
- Status, honest: `src/raman/session/session_zarr.py`, `SCHEMA_VERSION = 1`, **331 lines**, **zero production callers** (verified by grep). Stack pinned `zarr==3.2.1` + `numcodecs==0.16.5`.
- Nesting line: `.rmz` well store (v1) → `.rmzx` experiment index (v2) → `.rmzp` project index (v3); "the v1 single-session `.rmz` store **is** the future per-well store."

**Layout**

13.333 × 7.5 in. Title band 0.45–1.20 in; body 1.30–5.95 in; locator strip 6.03–6.55 in; takeaway from 6.65 in.

- **Panel A** (left, columns 1–5, x = 0.55–4.85 in, y = 1.30–5.95 in, ≈35 % of body area). A single vertical stack of **four labelled group blocks**, top to bottom, each a `PANEL`-filled rectangle with a 1 px `RULE` border and a 4 px `SOFTWARE` left accent bar: `MANIFEST (1)`, `IMAGES (2)`, `ARRAYS · .npz (7)`, `TEXT + JSON (19 + 2 families)`. Member names inside in JetBrains Mono at LABEL size, one per line, each followed by its badge chip flush right. Where a group has more members than fit, list the named ones and close with an ANNOTATION line `+ 12 JSON blobs` — never shrink type. A 0.30 in `BF`-fill square sits left of `<bf>.tif`; a 0.30 in `FL1`-at-35 %-tint square with a 1 px `FL1` border sits left of `<fl>.tif`; a 1.5 px `RAMAN-532` spectrum sparkline (aspect 4:1, 0.50 in wide) sits left of `band_results.npz`. Badge key is inline, not a legend: the first STORED, DEFLATED and COPY-FORWARD chips each carry their word; later ones repeat the chip shape only.
- **Panel B** (right, columns 6–12, x = 5.15–12.78 in, y = 1.30–3.70 in, ≈28 %). A single left-to-right rail of five stages, each a `PANEL` box 1.30 in wide, 0.70 in tall, joined by 2 px `INK-2` dataflow arrows with open 30° V-heads. Stage 1 is preceded by a 0.55 in `GATE` diamond. Above stages 1, 3, 4 and 5 sit four `FIX` badges in a row — this is the "four stacked safeties" silhouette the viewer reads from 3 m. Two reject arms drop *downward* from the rail as 2 px `PROBLEM` dashed arrows with a `✕` at midpoint: one from the gate (`REJECT → produce() re-serializes`) and one from the guard (`REJECT → ConcurrentWriteError, .tmp binned`).
- **Panel C** (right, columns 6–12, x = 5.15–12.78 in, y = 3.96–5.95 in, ≈23 %). Three rows, each: a `PROBLEM` badge + problem sentence on the left half, a 2 px `INK` causality arrow, and a `FIX` chip + fix clause on the right half. A 4 px BUILD-STATUS stripe (NEUTRAL-2 at 50 % = PARTLY BUILT) runs the full width of the panel's bottom edge, status word `PARTLY BUILT` in ANNOTATION caps at bottom-right, with the nesting line above it.
- **Locator inset**, bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at 6.55 in.

Reading order: A (what is in the file) → B (how it is committed) → C (why it is being replaced).

**Color & style application**

- `SOFTWARE` `#46618C` — the format/structure itself: the 4 px left accent bar on every group block in Panel A, the rail box strokes in Panel B, and the active locator segments. This figure is about pure, Qt-free code; no `UI-LAYER` appears.
- `FIX` `#0F766E` — the four write safeties (badge fill, white `✓`) and the three fix chips in Panel C. This is the figure's dominant semantic colour, so the takeaway strip's 3 px left rule is `FIX`.
- `PROBLEM` `#C0392B` — the two reject arms in Panel B and the three problem badges in Panel C. Crimson appears only as badges and struck-out dashed arrows, never as a same-shape sibling of a green object (deuteranopia rule).
- `NEUTRAL` ladder for the three compression badges, value-ordered and shape-differentiated so they survive greyscale: `COPY-FORWARD` = solid `NEUTRAL-4` `#6B7480` chip, `PAPER` text, leading `→` glyph; `STORED` = solid `NEUTRAL-2` `#BFC6CF` chip, `INK` text; `DEFLATED` = `PANEL` fill with 1 px `NEUTRAL-3` `#98A1AC` outline, `INK-2` text.
- Physical register appears **only** as the three thumbnail motifs beside their own members: `BF` fill `#E9EBEE` / stroke `#8C9196`, `FL1` `#2E74D9` at 35 % tint (§6.4 fluorescence tile), and the `RAMAN-532` `#17A81A` spectrum sparkline (§6.4). No physical hue is used as a category fill anywhere else.
- Motifs reused: architecture layer-block (§6.11) for Panel A's group blocks and Panel C's status stripe; gate/reject diamond (§6.10); dataflow vs causality arrows (§6.7); problem and fix badges (§6.8, §6.9); spectrum sparkline and fluorescence tile (§6.4). Flat fills, 1 px hairlines, no shadow, no gradient, no rounded card elevation.

**Annotations & callouts**

- Title: `The session file: one well, one self-contained bundle, written so a crash cannot destroy it`
- Section tag (right, ANNOTATION caps): `SOFTWARE` · Figure ID: `F77`
- Panel A head: `A  What one well's .zip contains` · sub-line: `session_io.py · 29 member names + tiles/* + GIF blobs`
- Group heads: `MANIFEST (1)` · `IMAGES — original encoded bytes (2)` · `ARRAYS · .npz (7)` · `TEXT + JSON (19 + 2 families)`
- Manifest block lines: `manifest.json`, then `schema_version: 3`, `revision (monotonic)`, `bright_field.sha256`, `entry_hashes{}`, `labels_sha256`, `landmarks[] (pixel, stage, z)`, `pixel_size_um (µm/px)`, then `21 keys + 2 written by the writer = 23`
- Callout on `band_results.npz`: `"this is the acquired data, not a recomputable cache"`
- Callout beneath Panel A: `The analysis matrix X is never stored — it is recomputed on every load.`
- Panel B head: `B  How it is committed` · sub-line: `session_incremental.py · 158 lines`
- Gate text: `prior hash == fresh hash AND entry in prior zip?` · pass arm `PASS` · reject arm `REJECT → produce() re-serializes`
- Rail boxes: `copy bytes forward` · `write session.zip.tmp` · `verify: CRC + entry set + manifest parses` · `re-read on-disk revision` · `os.replace(tmp, out)`
- Fix badges above the rail: `HASH-GATED` · `VERIFIED` · `GUARDED` · `ATOMIC`
- Guard reject arm: `REJECT → ConcurrentWriteError, .tmp binned`
- Terminal annotation: `A crash before os.replace leaves the previous session fully intact.`
- Footnote (ANNOTATION, `INK-2`): `Member timestamps pinned to 1980 → deterministic bytes.`
- Panel C head: `C  Why the successor format is a chunked store`
- Rows: `Cannot be read in place — a ~1.65 GB zip is extracted to decode` → `chunked arrays are lazily / mmap-readable` · `Saves rewrite whole members — one cell re-serializes all of band_results.npz` → `writes are chunk-level` · `Everything is in memory — no out-of-core path` → `a chunk is the natural unit of incremental save`
- Nesting line: `.rmz well (v1) → .rmzx experiment (v2) → .rmzp project (v3) — the well store is the future per-well plate store`
- Status: `PARTLY BUILT` + `session_zarr.py · SCHEMA_VERSION = 1 · 331 lines · zero production callers`
- Locator caption: `S01–S18 · ALL PHASES` (the bundle is written and re-read at every stage). If the deck's S1–S18 map assigns session save/load to a narrower run, substitute it: `[PLACEHOLDER — presenter to supply]`
- Takeaway strip: `One well is one schema-v3 zip; unchanged arrays copy forward by content hash, and the new file is CRC-verified before it atomically replaces the old one.`

**Deliberately omitted**

- The `.tmp` cleanup `try/except` and the `finally: prior_zip.close()` — mechanism, not a safety property.
- The session-scratch lifetime story (the 476 orphaned extracts / 337 GB incident) — it is its own figure; here it is compressed to "images are re-read on every save".
- The full 23-key manifest listing — six named keys plus a count carries it; the rest is speaker-notes material.
- Zarr's internal group layout (`analysis/X`, CSR-flattened `point_spectra`, sharding) — Panel C argues *why*, not *how*.
- The CSV column schemas of `point_list.csv` / `scan.csv` — a different figure owns the export format.

**Data / assets needed**

None — fully schematic; every label, count, and code path is drawn from the repo and verified. Optional but not required: a real `namelist()` dump from one of Herb's sessions to confirm which optional members that particular well actually carries (`python -c "import zipfile;print(sorted(zipfile.ZipFile(r'<session>.zip').namelist()))"`). The `~1.65 GB` figure is quoted from `docs/ZARR_MIGRATION.md`, not measured here; if the presenter wants a live number for the well shown in the deck, substitute the real byte size or leave it as quoted. Line counts verified 2026-07-20 and will drift: `session_io.py` 1,059 · `session_incremental.py` 158 · `session_zarr.py` 331 · `test_session_io.py` 811 · `test_session_scratch.py` 418.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light-background (`#FFFFFF`) technical slide, Inter type, machine strings in JetBrains Mono, no shadows or gradients. Title top-left, 28 pt: "The session file: one well, one self-contained bundle, written so a crash cannot destroy it"; "SOFTWARE" and "F77" top-right in grey `#5B6572`. Left third, panel A: four stacked `#F5F7FA` boxes with 1 px `#C7CDD6` borders and 4 px `#46618C` left bars, headed MANIFEST (1), IMAGES (2), ARRAYS · .npz (7), TEXT + JSON (19 + 2 families); inside, mono filenames (`manifest.json`, `labels.npz`, `band_results.npz`, `point_list.csv`, `fl_gates.json`) each with a right-flush chip: solid `#6B7480` "→ COPY-FORWARD", solid `#BFC6CF` "STORED", outlined `#98A1AC` "DEFLATED". Right two-thirds, upper panel B: a left-to-right rail of five bordered boxes — "copy bytes forward", "write session.zip.tmp", "verify: CRC + entry set + manifest parses", "re-read on-disk revision", "os.replace(tmp, out)" — preceded by a diamond gate, joined by 2 px grey arrows, with four teal `#0F766E` check badges above reading HASH-GATED, VERIFIED, GUARDED, ATOMIC, and two crimson `#C0392B` dashed reject arrows dropping below. Right lower panel C: three rows pairing a crimson problem badge with a teal fix chip, and a grey PARTLY BUILT stripe along the bottom. Full-width bottom strip with a 3 px `#0F766E` left rule and one 20 pt sentence.

---

### F78 — Every artifact carries what it takes to regenerate itself

**Section:** Software · **Priority:** core · **Type:** artifact cards in a grid, each split into "what it is" and "what it stamps", with the fingerprint payload shown once as a worked record card

**Why this figure exists**

Every committee asks "could someone else reproduce this?", and most projects answer with a promise of discipline. This figure answers with a mechanism: the built analysis object is a pure function of one frozen `BuildRecipe`, so its content-derived signature covers every input by construction — to make the build use a new input you must add it to the recipe, which automatically adds it to the fingerprint. It then shows that the same habit runs through everything the platform emits: a session `.zip` that hashes its own images and mask, a WITec export whose sidecar counts come from the export plan's own summary so preview and file can never disagree, and a saved statistics result that carries the full preprocessing config rather than a summary string. Without this slide, the audience has to take reproducibility on faith, and the one genuinely dangerous failure mode goes unnamed — a model separated from its fitted preprocessor does not crash on new data, it silently predicts nonsense.

**The one takeaway**

*The fingerprint is complete by construction, not by discipline: a new input cannot be silently forgotten.*

**What it must show**

Five artifact cards (Panel A), the opened fingerprint payload (Panel B), the failure the packaging prevents (Panel C). All facts below were read directly from the repo unless flagged.

Panel A — cards, each "what it is" over "what it stamps":

- **Card 1 · Session bundle** — `session .zip`, schema version 3 (`_KNOWN_SCHEMA_VERSION = 3`, `src/raman/session/session_io.py:30`). Stamps: `manifest.json` + **26 named sub-dataset members** (14 binary/CSV: `labels.npz`, `nucleus_mask.npz`, `nucleus_manual_mask.npz`, `point_list.csv`, `scan.csv`, `exclusions_log.csv`, `stitch.json`, `mosaic_cells.csv`, `tsne_gifs.json`, `results_embeddings.npz`, `results.npz`, `results.csv`, `band_results.npz`, `round_backgrounds.npz`; 12 JSON: `fl_gates.json`, `region_polys.json`, `include_polys.json`, `blank_px.json`, `blank_ids.json`, `blank_seq.json`, `layer_display.json`, `nucleus_cell_status.json`, `scale_bar.json`, `tsne_animation.json`, `acquisition_sessions.json`, `calibration_records.json`); plus `bright_field.sha256`, `fluorescence.sha256` and top-level `labels_sha256` (`session_io.py:342–397`); a forward-incompatible version is flagged, not silently mis-decoded. STATUS: BUILT.
- **Card 2 · WITec target export** — point-list `.csv` per focal band plus a `{base}.manifest.json` provenance sidecar, kept separate so it cannot break WITec's parser (`targeting_acquisition.py:660–690`). Stamps: `schema: "raman-witec-export/1"`, `timestamp`, `git_commit`, `scope`, `output_files`, `gates`, `fiducials` (n + labels), `points_per_cell`, `focal_tiles`, `groups`, and a **9-field `counts` block**: `input`, `excluded_manual`, `matched`, `dropped_outside_hull`, `gate_excluded`, `cells_exported`, `cell_points`, `blanks`, `total_spectra` (`targeting_export.py:379–417`). The commit stamp is suffixed `-dirty` when the tree has uncommitted changes (`targeting_acquisition.py:698–713`). Counts are read from the export plan's **own** summary, so preview, written file and manifest cannot disagree. STATUS: BUILT.
- **Card 3 · Saved statistics result** — a Group-Stats / Ask result persisted into the session. Stamps: full `preprocessing` = `preprocessor_from_config(cfg).get_params()` — the same object used at ingest, not a summary string — plus `grouping`, `group_a`, `group_b`, `correction`, `n_perm`, `alpha`, `n_a`, `n_b`, `fwer_threshold`, a prose `test` sentence, `git_commit`, `saved_at` (`group_stats_panel.py:352–393`; `ask_panel.py:888–1065`; `core/provenance.py`). A parallel `raw` block carries `RAW_ARM_NOTE = "none (raw intensities - no baseline, denoise, or normalization)"` because the analysis is co-primary raw + preprocessed. STATUS: BUILT.
- **Card 4 · Field-reconstruction record** — provenance-stamped JSON saved into the session. Stamps: `seed`, `kernel = "ConstantKernel*Matern(nu=1.5)+WhiteKernel"`, `kernel_provenance = "leave-one-cell-out"`, `pca_components`, `matern_nu`, `n_sweep`, `bootstrap_n`, `n_cells_used`/`n_cells_skipped`, `git_commit`, `saved_at` (`field_reconstruction_panel.py:385–415`). This is the one **built** artifact that stamps a random seed. STATUS: BUILT.
- **Card 5 · Registered model package** — one `.zip`, never bare weights: `manifest.json`, `preprocessor.json` + fitted arrays, the fitted model in a non-executable per-type format (skops · native JSON/UBJ · safetensors), optional `model.onnx`, `model_card.md` (`docs/superpowers/specs/2026-07-15-ml-tab-design.md §12.1`). Manifest carries dataset `sha256`, splits by `(experiment, well, cell)`, exclusions, label source + version, the preprocessor+mask fingerprint, HPO space **and** final hyperparameters, all random seeds, LOBO folds, metrics + CIs, git commit, package versions, hardware, and a pinned pretraining checkpoint (§12). STATUS: **SPECIFIED, NOT BUILT** — there is no `src/raman/analysis/ml` package (verified by directory listing).

Panel B — the worked record card, `BuildRecipe.signature()` (`src/raman/analysis/build_recipe.py:109–144`):

- Signature form, literal: `f"{mode}:{sha256(canonical_json(payload))}"` over `json.dumps(payload, sort_keys=True, separators=(",",":"))` — structured sorted JSON, not a delimiter-joined string; the mode tag appears in **both** the prefix and the payload so `band:` and `cells:` can never collide.
- The band payload's **15 keys**, verbatim: `mode`, `band_content`, `labels`, `excluded`, `preprocess`, `background_on`, `round_view`, `round_of_cell`, `committed`, `fl`, `um_per_px`, `fl_round`, `sessions`, `experiment_id`, `well_id`.
- Completeness claim, from the module docstring: `build_art_from_merged` reads **only** the recipe (`analysis_ingest.py:41–57`, purity enforced by `test_build_recipe_purity`), so a new build input must be added to `BuildRecipe` — and is then automatically in the fingerprint.
- The struck-out predecessor: `f"{band_results_token}|bg=…|rv=…"`, which omitted the excluded-cell set, the preprocessing config, per-cell FL and geometry, the labels mask and `um_per_px` (`RESEARCH_NOTEBOOK.md`, 2026-07-20 entry, lines 216–224).
- The digest **value** is never drawn. Show the form `band:⟨64-hex sha256⟩` in `INK-2`; if a real digest is wanted on the slide it is `[PLACEHOLDER — presenter to supply]`.

Panel C — the failure the package prevents (`ml-tab-design.md §12.1`, §10.1(4)):

- The struck path: bare weights → `predict(new spectra)` → runs, returns numbers, **no error**.
- The two mandatory load-time guards: (a) framework-version compatibility → warn / refuse; (b) new data's wavenumber axis + preprocessor match the package → resample / refuse.
- Both guards are specified, not built — the panel carries the same vertical-hatch status stripe as Card 5.

**Layout**

13.333 × 7.5 in. Title band at top-left: `Every artifact carries what it takes to regenerate itself` (TITLE 28 pt/600); right-aligned section tag `SOFTWARE` and, above it, `F78` in ANNOTATION mono, `INK-2`. Body from y = 1.30 to 6.55 in.

**Panel A** (label `A`, top-left outside the row) — full live width 12.23 in, y 1.30–3.80 in (2.50 in tall, ≈45 % of the body). Five equal cards in one row: width 2.206 in each, 0.30 in gutters. Each card: `PANEL` fill, 1 px `RULE` border, 4 px `SOFTWARE` left accent bar, inner padding 0.14 in. Card internals top→bottom: (i) artifact name, LABEL 16 pt/500, `INK`, one line; (ii) the "what it is" line, ANNOTATION 13 pt, `INK-2`, mono where it is a literal (`session .zip · schema v3`); (iii) a 1 px `RULE` hairline; (iv) the "what it stamps" list, 4–5 lines, ANNOTATION 13 pt mono, `INK`, one field per line, no bullets; (v) the module basename in ANNOTATION mono `INK-2` on the last line; (vi) a 4 px BUILD-STATUS stripe along the full card bottom edge with the status word in ANNOTATION caps at bottom-right.

**Panel B** (label `B`) — bottom-left, columns 1–7 (7.13 in wide), y 4.10–6.55 in (≈30 % of the body). One card, same construction as Panel A's cards but with a HEAD-size header `The input fingerprint, opened up` and `build_recipe.py` in ANNOTATION mono beneath. Its contents, top→bottom: two mono lines giving the signature form and the canonical-JSON call; then the 15 payload keys laid out as a 3-column × 5-row mono grid at ANNOTATION 13 pt with 0.16 in row pitch (the grid is the visual heart of the panel — a compact block of keys, not prose); beneath it a `FIX` chip reading `✓ COMPLETE BY CONSTRUCTION` with one ANNOTATION line of explanation; at the very bottom, the struck-out predecessor string on one mono line with a `✕` at its midpoint and one ANNOTATION line of consequence in `PROBLEM`.

**Panel C** (label `C`) — bottom-right, columns 8–12 (4.78 in wide), y 4.10–5.90 in (≈17 %). No panel fill; it reads as an open ledger against `PAPER`. Top: a `PROBLEM` badge (0.26 in filled rounded square, white `!`) followed by `Weights without their fitted preprocessor`. Middle: a horizontal struck path — a small mono label `weights only`, a 2 px `PROBLEM` dashed arrow with `✕` at its midpoint, and the consequence in `PROBLEM` ANNOTATION. Bottom: a `GATE` diamond 0.55 in across containing `axis + preprocessor match?`, pass arm exiting right as a solid `INK` causality arrow labelled `PASS → predict()`, reject arm exiting down as a dashed `PROBLEM` arrow labelled `REJECT → resample or refuse`. A 4 px vertical-hatched `NEUTRAL-3` stripe along the panel's bottom edge with `SPECIFIED, NOT BUILT` in ANNOTATION caps at its right.

**Locator inset** — bottom-right, right edge on the right margin, bottom edge at y = 6.55 in, 2.60 × 0.52 in. 18-segment rail, six phase groups; active segments `S12` and `S15–S18` filled `SOFTWARE` `#46618C` with a 1 px `INK` outline around each active run, the rest `NEUTRAL-1` `#DDE1E7`. Caption `S12–S18 · PLAN → MODEL` (verify segment indices against F19 before export).

**Reading order:** title → Panel A cards left to right (Session → Export → Statistics → Field reconstruction → Model package) → Panel B (zoom into the fingerprint) → Panel C (the failure it prevents) → takeaway. Canvas share: Panel A ≈ 45 %, Panel B ≈ 30 %, Panel C ≈ 17 %, chrome ≈ 8 %.

**Takeaway strip** — full width from y = 6.65 in, height 0.45 in, 3 px left rule in `SOFTWARE` `#46618C`, text in HEAD 20 pt/600, `INK`.

**Color & style application**

- `SOFTWARE` `#46618C` — the dominant semantic colour: every card's 4 px left accent bar, the solid BUILT status stripes on Cards 1–4 and Panel B, the active locator segments, and the takeaway strip's left rule. It encodes "pure, Qt-free code and the artifacts it emits".
- `NEUTRAL-3` `#98A1AC`, vertical hatch — the BUILD-STATUS stripe for SPECIFIED-BUT-NOT-BUILT, used on Card 5 and Panel C only. Vertical hatch is the deck's fixed "planned / not built" hatch angle, so status survives greyscale.
- `PROBLEM` `#C0392B` — the struck-out predecessor fingerprint in Panel B, the problem badge and the struck bare-weights path in Panel C, and the reject arm of the gate. Nothing else.
- `FIX` `#0F766E` — one filled chip only, `✓ COMPLETE BY CONSTRUCTION` in Panel B. It appears as a chip containing a `✓` and words, per the FIX/NUCLEUS separation rule; no teal area fills anywhere.
- `GATE` — `INK` `#1F2937` outline diamond on `PANEL` `#F5F7FA` fill, neutral until a branch is taken.
- `PANEL` `#F5F7FA` fill + `RULE` `#C7CDD6` 1 px borders and hairlines for all six cards; `INK` `#1F2937` for names, keys and pass arrows; `INK-2` `#5B6572` for the "what it is" lines, module basenames, units and the hex-form placeholder.
- **Motifs reused:** the architecture layer-block (§6.11) is the card template — `PANEL` fill, `RULE` border, `SOFTWARE` left accent, BUILD-STATUS stripe with the status word at bottom-right. The struck-out/forbidden path (§6.7), the problem badge (§6.8), the fix badge (§6.9) and the gate/reject diamond (§6.10) are used unmodified.
- **No reserved physical or statistical hue appears.** `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS`, `SIG` are absent by design — this is a pure system-register figure. Typography: Inter throughout; JetBrains Mono for every literal machine string (field names, schema strings, module basenames, the signature form) at the same pt size as its step.

**Annotations & callouts**

Title: `Every artifact carries what it takes to regenerate itself`
Section tag: `SOFTWARE` · Figure ID: `F78`

Panel A card headers and sub-lines:
- `Session bundle` / `session .zip · schema v3`
- `WITec target export` / `point list .csv + .manifest.json sidecar`
- `Saved statistics result` / `Group Stats / Ask → into the session`
- `Field-reconstruction record` / `provenance-stamped JSON in the session`
- `Registered model package` / `one .zip — never bare weights`

Panel A stamp lines (mono):
- Card 1: `manifest.json + 26 named members` · `bright_field.sha256` · `fluorescence.sha256` · `labels_sha256` · `session_io.py`
- Card 2: `schema: raman-witec-export/1` · `git_commit  (…-dirty if uncommitted)` · `gates · fiducials · points_per_cell` · `counts: input → total_spectra  (9 fields)` · `targeting_export.py`
- Card 3: `preprocessing (full params, not a summary)` · `correction · n_perm · alpha · n_a · n_b` · `test  (the methods sentence)` · `git_commit · saved_at` · `+ co-primary raw block` · `group_stats_panel.py`
- Card 4: `seed` · `kernel_provenance: leave-one-cell-out` · `pca_components · matern_nu · bootstrap_n` · `git_commit · saved_at` · `field_reconstruction_panel.py`
- Card 5: `manifest.json — data sha256, splits, seeds` · `preprocessor.json + fitted arrays` · `skops / JSON-UBJ / safetensors` · `model.onnx (optional) · model_card.md` · `ml-tab-design.md §12.1`

Status words (ANNOTATION caps, bottom-right of each stripe): `BUILT` (Cards 1–4, Panel B) · `SPECIFIED, NOT BUILT` (Card 5, Panel C).

Panel B:
- Header: `The input fingerprint, opened up` / `build_recipe.py`
- `f"{mode}:{sha256(canonical_json(payload))}"`
- `json.dumps(payload, sort_keys=True, separators=(",",":"))`
- Key grid (15, in payload order): `mode` `band_content` `labels` `excluded` `preprocess` `background_on` `round_view` `round_of_cell` `committed` `fl` `um_per_px` `fl_round` `sessions` `experiment_id` `well_id`
- Value line, `INK-2`: `band:⟨64-hex sha256⟩`
- FIX chip: `✓ COMPLETE BY CONSTRUCTION` + `The build reads ONLY the recipe — a new input must be added here, and is then automatically in the fingerprint.`
- Struck line: `f"{band_results_token}|bg=…|rv=…"` ✕ + `Omitted the excluded set, preprocessing, per-cell FL + geometry, the labels mask and um_per_px — would serve a stale figure.`

Panel C:
- `!` badge + `Weights without their fitted preprocessor`
- `weights only → predict(new spectra)` · `Runs. Returns numbers. No error.`
- Gate: `axis + preprocessor match?` · `PASS → predict()` · `REJECT → resample or refuse`
- Second guard line: `framework version compatible? → warn / refuse`

Locator caption: `S12–S18 · PLAN → MODEL`

Takeaway strip: `The fingerprint is complete by construction, not by discipline: a new input cannot be silently forgotten.`

**Deliberately omitted**

- Any actual sha256 digest — inventing one would fabricate a value the deck cannot verify.
- Full file paths — module basenames only, per the deck's path rule.
- The cells-mode payload (`mode`, `geometry`, `fl`, `um_per_px`, `excluded`) — one worked mode carries the argument; two makes it a table.
- The `id(labels)` memo-aliasing bug and its strong-reference fix — a real finding, but it belongs in the Problems section, not on the artifact slide.
- The 12 JSON sub-dataset member names on Card 1 — the count plus four representative members makes the point; the list would crowd out the other four cards.

**Data / assets needed**

None required — the figure is fully schematic and every literal string above is transcribed from the repo. Sources to re-check before export: `src/raman/analysis/build_recipe.py:109–144`, `src/raman/analysis/analysis_ingest.py:41–57`, `src/raman/core/provenance.py`, `src/raman/analysis/group_stats_panel.py:352–393`, `src/raman/analysis/ask_panel.py:888–1065`, `src/raman/analysis/field_reconstruction_panel.py:385–415`, `src/raman/session/session_io.py:30, 342–397, 402–571`, `src/raman/targeting/targeting_export.py:379–417`, `src/raman/targeting/targeting_acquisition.py:660–713`, `docs/superpowers/specs/2026-07-15-ml-tab-design.md §12, §12.1`, `RESEARCH_NOTEBOOK.md` (2026-07-20 entry, lines 216–224). Optional, if the presenter wants a live digest on the slide instead of the form: one real `signature()` value from a loaded session — otherwise draw `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Flat vector slide, 13.333 × 7.5 in, white `#FFFFFF`, Inter type, JetBrains Mono for code strings; no shadows, gradients, 3D or icons. Top-left title `Every artifact carries what it takes to regenerate itself` (28 pt, 600, `#1F2937`); top-right `F78` above `SOFTWARE` in 13 pt `#5B6572`. Row A: five equal cards across the full width, each `#F5F7FA` fill, 1 px `#C7CDD6` border, 4 px `#46618C` left bar. Card names (16 pt, 500): `Session bundle`, `WITec target export`, `Saved statistics result`, `Field-reconstruction record`, `Registered model package`; under each a 13 pt grey sub-line then 4–5 mono field lines (e.g. `bright_field.sha256`, `counts: input → total_spectra (9 fields)`, `preprocessing (full params, not a summary)`, `kernel_provenance: leave-one-cell-out`, `preprocessor.json + fitted arrays`). Each card's bottom edge carries a 4 px stripe: solid `#46618C` with `BUILT` for cards 1–4, vertical-hatched `#98A1AC` with `SPECIFIED, NOT BUILT` for card 5. Below left, a wide card headed `The input fingerprint, opened up` showing `f"{mode}:{sha256(canonical_json(payload))}"`, a 3 × 5 mono grid of the 15 keys `mode band_content labels excluded preprocess background_on round_view round_of_cell committed fl um_per_px fl_round sessions experiment_id well_id`, a teal `#0F766E` chip `✓ COMPLETE BY CONSTRUCTION`, and a struck-through crimson `#C0392B` line `f"{band_results_token}|bg=…|rv=…"` with an `✕`. Below right, a crimson `!` badge `Weights without their fitted preprocessor`, a dashed crimson arrow with `✕` labelled `Runs. Returns numbers. No error.`, and a `#1F2937`-outlined diamond `axis + preprocessor match?` with `PASS → predict()` right and dashed `REJECT → resample or refuse` down. Bottom full-width strip: 3 px `#46618C` rule then, in 20 pt 600, `The fingerprint is complete by construction, not by discipline: a new input cannot be silently forgotten.`

---

> **REVISION: MERGE→F80** — Three figures asking 'how do we know it is right'. F80 is the only one carrying evidence (plant a signal, delete the fix). A test count is not coverage: replace F79's number with a named blind-spot band - drivers, parsers, Qt panel logic.

### F79 — The verification pyramid: what actually checks this app

**Section:** Software · **Priority:** core · **Type:** layered pyramid with measured counts and one named example bug class per tier

**Why this figure exists**
A committee looking at a one-person desktop app assumes it is a script, and therefore assumes the numbers it emits are unaudited. This figure answers the unspoken question — *why should I believe a p-value that came out of your GUI?* — with measured counts rather than an assertion of diligence. It also makes a second, less obvious point: the layers are not redundant. Each tier catches a bug class the tier below **structurally cannot** see (a pure test never boots the app; the app-boot golden cannot see an unreferenced global; neither runs on another OS). Without this slide, the engineering half of the Software section is a list of features with no reason to trust any of them, and the audience silently discounts every downstream statistic.

**The one takeaway**
*Trust here is layered: ~2,100 cheap pure tests carry the volume, a thin band of static scans catches what running code cannot, and a small deliberately-targeted set of whole-app goldens catches what neither can.*

**What it must show**

All counts below were re-measured directly in the repo on **2026-07-20**. The repo is under active development and these drift by a few units per day — the presenter must re-measure the morning of the talk.

- **Tier 1 — pure unit tests (base).** `2,106` `def test_` functions across `136` `test_*.py` files, `31,954` test lines (LOC). Co-located next to each module (`src/raman/analysis` 37 files · `imaging` 22 · `targeting` 17 · `core` 15 · `app` 12 · `session` 12 · `src/` top level 19). Latest full-suite run recorded in the notebook: **2,092 passed** (`RESEARCH_NOTEBOOK.md`, 2026-07-20 "Canonical staleness signature" entry, ~line 264).
  - Named bug class: **wrong math on already-broken input.** A single non-finite value in the per-cell spectra made `group_stats.permutation_test` report a *manufactured significant band* — `NaN >= x` is `False`, so the null counter `count_ge` never incremented and that wavenumber received `p_raw ≈ 1/(n_perm+1)`; the same `NaN` also poisoned the max-stat FWER null. Fixed with a finite-row filter (`RESEARCH_NOTEBOOK.md`, 2026-07-12 entry, ~line 4930).
- **Tier 2 — static structural guards.** `8` files at `src/` top level: `test_codebase_metrics.py`, `test_no_dangling_globals.py`, `test_self_attrs_exist.py`, `test_no_bare_prints.py`, `test_body_identity.py`, `test_ui_titlecase.py`, `test_capture_guard.py`, `test_numba_no_colorama.py`. They read source text with `ast` / `symtable` / regex and never import the app.
  - Named bug class: **refactor-made `NameError` / `AttributeError` that no running test path reaches.** `_sample_points_for_cell` — the per-cell acquisition-point expander — was left behind in `napari_explorer.py` by the E13 extraction while its call sites, *including the WITec band export*, moved to `targeting_window.py`; the reference was unresolvable and would have raised only at export time. Two more of the same class the same day (`_build_from_band_results`; `ids`/`finite`/`pos` in the FL-threshold release branch). All three were invisible to the golden (`src/test_no_dangling_globals.py` docstring, lines 1–14).
  - Second guard worth naming on the slide: `test_codebase_metrics.py` is a **ratchet** — `MAX_FN_LINES = 796` and `MAX_SUBSCRIPTS = 424`; `napari_explorer.main()` is the longest function in the codebase at exactly `796` lines and sits on its own ceiling (`src/test_codebase_metrics.py:17, 203`).
- **Tier 3 — whole-app GUI golden.** `src/test_gui_golden.py`: `24` test functions, **`30` collected** after two `@pytest.mark.parametrize` sweeps over four modes each; `12` module-scope capture fixtures, each of which boots the real app in a clean subprocess. `23` committed artifacts in `src/gui_golden/` = `6` PNG + `6` `.tree.txt` widget trees + `11` `.json` numeric fingerprints. `14` interaction scenarios registered in `gui_capture._SCENARIOS` (`src/raman/app/gui_capture.py:1233–1248`); `11` are golden-pinned, `3` (`band_assignments`, `sensor_placement`, `perplexity_live`) are boot-check only. Requires a real desktop (native Qt platform + GL) and a real session bundle; **≈ 50 s per boot**; skipped unless `RAMAN_GUI_GOLDEN=1`. Last recorded green run: **30 passed** (`RESEARCH_NOTEBOOK.md`, 2026-07-17 entry, ~line 2409).
  - Named bug class: **the app does not build.** The fast suite never boots the app, so a widget-wiring change can crash the panel build to a blank napari welcome screen while every unit test passes (`RESEARCH_NOTEBOOK.md` ~line 520 and ~line 591: "a green fast suite never boots the app and a widget-wiring mistake can crash the panel build while every unit test passes").
- **Tier 4 — CI (apex).** `3` jobs from one matrix in `.github/workflows/ci.yml`: `ubuntu-latest` / Python 3.14, `windows-latest` / Python 3.14, and one `include` job on `ubuntu-latest` / Python 3.12 exercising the declared `requires-python` floor. Command: `pytest src -q --ignore=src/test_gui_golden.py --timeout=120`. First CI run: **972 passed in 43 s** (`docs/CLOUD_SETUP.md:52–53`).
  - Named bug class: **"works on my machine."** Until these jobs existed, CI never exercised the target OS (this is a Windows desktop app) and never exercised the declared Python support floor — both stated verbatim as the reason in the workflow's own comments (`.github/workflows/ci.yml`, matrix comment block).
- **Code under test (footer stat line).** `45,170` non-test lines (LOC) across `124` non-test modules in `src/raman/`; `77,154` total Python lines (LOC) across `269` files under `src/`. Test-to-code ratio ≈ **0.71** (31,954 test LOC : 45,170 source LOC).
- **The honest callout — what no tier caught.** A two-persona adversarial review (10-agent fan-out) found **5 real bugs the green suite missed**, including a Results panel that hardcoded the `greedy` strategy and therefore **exported an empty CSV that silently contradicted its own on-screen table**, and analysis results (`field_reconstruction_result`, `group_stats_result`, `ask_results`) leaking across wells on the restore path (`RESEARCH_NOTEBOOK.md`, 2026-07-19 entry, ~lines 1562–1580).
- **Mandatory honesty label on the geometry:** the tier widths are **ordering, not proportional counts** — 2,106 vs 8 vs 30 vs 3 on a linear width scale would render three tiers invisible. This must be stated on the figure.

**Layout**

Single panel, no sub-panels. Canvas 13.333 × 7.5 in. TITLE band at top (title left, `SOFTWARE` section tag right, `F79` in mono above it). BODY spans y = 1.30 → 6.55 in.

Left half — the stepped pyramid, occupying columns 1–6 (x = 1.15 → 6.05 in), centred on x = 3.60 in. Four **flat centred rectangles** (not trapezoids, not 3D), stacked bottom-to-top, each 0.92 in tall with 0.10 in vertical gaps, spanning y = 1.60 → 5.58 in. Widths, base → apex: **4.90 in · 3.85 in · 2.80 in · 1.75 in**. Each rectangle carries a 4 px left-edge accent bar (§6.11 architecture layer-block) and a 1 px `RULE` border. Inside each, left-aligned with 0.18 in padding: a HEAD-weight line `<count> <what>` then an ANNOTATION sub-line giving composition and cost.

Directly beneath the base rectangle, at y ≈ 5.70 in, one ANNOTATION line spanning the pyramid width: the code-under-test footer stat. At y ≈ 5.92 in, a second ANNOTATION line in `INK-2`: the width-is-not-proportional disclaimer.

Right half — the "what it catches" column, x = 6.45 → 12.60 in, four rows each **vertically centre-aligned with its tier rectangle** (row centres at y ≈ 5.12 / 4.20 / 3.28 / 2.36 in from base to apex, reading bottom-up to match the pyramid). Each row: a LABEL-weight bug-class line in `PROBLEM`, then 2 lines of ANNOTATION `INK-2` naming the concrete incident, then the enforcing file basename in ANNOTATION mono. A 1 px `RULE` hairline leader connects each tier rectangle's right edge to its row (four short horizontal hairlines).

Bottom-left, y = 6.05 → 6.45 in, x = 1.15 → 6.05 in — the honest callout: a 0.26 in filled `PROBLEM` rounded square with a white `!`, then LABEL `And what no tier caught`, then one ANNOTATION line.

Bottom-right — the LOCATOR INSET, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.45 in. **All 18 segments filled** `SOFTWARE` with a 1 px `INK` outline around the full run; caption `S01–S18 · ALL PHASES` (the verification net covers the whole workflow, not one stage).

TAKEAWAY strip from y = 6.65 in, 0.45 in tall, full width, 3 px left rule in `SOFTWARE` `#46618C`.

Reading order: pyramid base upward, then across to the matching right-hand row, then the bottom-left callout.

**Color & style application**

- Tier rectangle **fills** use the non-semantic `NEUTRAL` value ladder, light at the base → dark at the apex, so the stack survives greyscale on lightness alone: Tier 1 `NEUTRAL-1 #DDE1E7` · Tier 2 `NEUTRAL-2 #BFC6CF` · Tier 3 `NEUTRAL-3 #98A1AC` · Tier 4 `NEUTRAL-4 #6B7480`. Borders 1 px `RULE #C7CDD6`.
- The 4 px **left accent bar** carries the one semantic bit — *does this layer boot the real Qt app?* Tiers 1, 2 and 4 get `SOFTWARE #46618C` (pure / Qt-free). Tier 3 alone gets `UI-LAYER` stroke `#A8623C` — the deliberately human hue, because the golden is the only layer that touches the UI. This single colour break is what makes the expensive layer legible from 3 m.
- Bug-class headings and the honest-callout badge use `PROBLEM #C0392B`, which is reserved for exactly this (defect, failure, wrong number). The `!` badge follows motif §6.8 geometry.
- All body/incident text `INK-2 #5B6572`; tier numbers and headings `INK #1F2937`. Leader hairlines `RULE #C7CDD6`.
- Machine strings (`test_no_dangling_globals.py`, `group_stats.py`, `.github/workflows/ci.yml`, `RAMAN_GUI_GOLDEN=1`, `MAX_FN_LINES = 796`) in JetBrains Mono at the same pt size as the surrounding step.
- Motifs reused: architecture layer-block (§6.11) for the tier rectangles' left accent bar and 1 px border; problem badge (§6.8) for the honest callout; locator inset (§5).
- No `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS`, `SIG`, `FIX`, or `INSTRUMENT` anywhere — none of those meanings occurs in this figure. No gradients, no shadows, no 3D pyramid.

**Annotations & callouts**

Tier rectangles (HEAD line, then ANNOTATION sub-line):

- Base — `2,106 pure unit tests (n test functions)` / `136 test files · 31,954 test lines (LOC) · headless, no app boot · whole suite ≈ 43 s in CI`
- Second — `8 static structural guards (n files)` / `AST · symtable · regex over source text · dangling globals, missing self-attrs, function length, bare prints`
- Third — `30 whole-app golden checks (n collected)` / `24 test functions · 12 real app boots · 23 committed artifacts · 14 scenarios · ≈ 50 s per boot · needs a real desktop + GL`
- Apex — `3 CI jobs (n)` / `Ubuntu 3.14 · Windows 3.14 · Ubuntu 3.12 support floor · every push and PR · first run 972 passed in 43 s`

Under the pyramid:

- `45,170 non-test lines (LOC) under test · 124 modules · test-to-code ratio 0.71 (unitless)`
- `Widths show tier ordering, not proportional counts.`

Right column (bug-class line / incident / file), bottom to top:

- `Catches: wrong math on already-broken input` / `One NaN in the spectra made permutation_test report a manufactured significant band — "NaN >= x" is False, so the null counter never incremented and p_raw ≈ 1/(n_perm+1).` / `group_stats.py`
- `Catches: refactor-made NameError no test path reaches` / `_sample_points_for_cell was left in napari_explorer.py when the WITec band export moved to targeting_window.py — an unresolvable global that raises only at export. Invisible to the golden.` / `test_no_dangling_globals.py`
- `Catches: the app does not build` / `The fast suite never boots the app. A widget-wiring change can crash the panel build to a blank napari welcome screen with 2,092 tests green.` / `test_gui_golden.py`
- `Catches: "works on my machine"` / `CI ran only Ubuntu / Python 3.14 — never the Windows target OS, never the declared 3.12 floor. Both are now jobs.` / `.github/workflows/ci.yml`

Honest callout:

- `And what no tier caught`
- `A two-persona adversarial review found 5 real bugs the green suite missed — including a Results panel that exported an empty CSV contradicting its own on-screen table.`

Locator caption: `S01–S18 · ALL PHASES`

Takeaway strip: `Each layer catches a bug class the layer below structurally cannot — the cheap layers carry the volume, the app-boot layer is small and deliberately targeted.`

**Deliberately omitted**

- Per-package test counts as a bar chart — the tier composition sub-line carries it in one line.
- Code coverage percentage — `--cov` runs in CI but no committed number exists; a coverage figure would be an invented value.
- The list of all 14 scenario names — only the 3 boot-check-only ones matter to the claim, and they are named in the sub-line.
- Wall-clock time for the full golden suite — 12 boots × ≈ 50 s is arithmetic, not a measured figure; only the measured per-boot cost is shown.
- A "test pyramid" outline silhouette or any 3D shading — flat rectangles only, per the visual system.

**Data / assets needed**

None — fully schematic; every number is a count already verified in the repo. The presenter must **re-measure on the morning of the talk** (the repo moves daily), using:
- `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\` — `find src -name "test_*.py" | wc -l`, `grep -rho "^\s*def test_" --include="test_*.py" src | wc -l`, and the same for LOC.
- `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\test_gui_golden.py` and `...\src\gui_golden\` (artifact count).
- `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\raman\app\gui_capture.py` (`_SCENARIOS`, ~line 1233).
- `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\.github\workflows\ci.yml` (job matrix).
- `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\test_codebase_metrics.py` (`MAX_FN_LINES`, `MAX_SUBSCRIPTS`).
- Latest full-suite pass count: newest entry in `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\RESEARCH_NOTEBOOK.md` that reports "N passed".

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no 3D, no shadows, no gradients. Title top-left, 28 pt: "The verification pyramid: what actually checks this app"; right-aligned "SOFTWARE" and "F79" in grey `#5B6572`. Left half: four centred flat rectangles stacked as a stepped pyramid, each 0.92 in tall, widths bottom-to-top 4.90/3.85/2.80/1.75 in, fills `#DDE1E7`, `#BFC6CF`, `#98A1AC`, `#6B7480`, 1 px `#C7CDD6` borders, each with a 4 px left accent bar in `#46618C` — except the third rectangle, whose bar is `#A8623C`. Labels inside, 20 pt: "2,106 pure unit tests (n test functions)", "8 static structural guards (n files)", "30 whole-app golden checks (n collected)", "3 CI jobs (n)", each with a 13 pt grey sub-line. Right half: four short 1 px grey leader lines to four text rows aligned to each rectangle; each row has a 16 pt crimson `#C0392B` heading beginning "Catches:" and two 13 pt grey lines. Bottom-left: a 0.26 in crimson rounded square with a white "!" and the line "And what no tier caught". Bottom strip: a 3 px `#46618C` left rule and one 20 pt sentence in `#1F2937`.

---

### F80 — Proving the tests: plant a signal, then delete the fix

**Section:** Software · **Priority:** supporting · **Type:** two-panel: synthetic spectrum with the planted spike feeding a list of named assertions; beside it the fix-present-GREEN / fix-removed-must-be-RED loop with real examples

**Why this figure exists**
The statistics in this deck — per-wavenumber permutation tests with max-statistic FWER control — are the part of the platform a reviewer cannot check by eye, and "we have unit tests" is not an answer to "how do you know that code is right?" This figure gives the two concrete habits that make a green suite mean something. First, known-answer data: a difference is planted at three wavenumbers of a synthetic fixture, and the test demands it be found *there and nowhere else*, while pure noise must produce zero family-wise rejections — every assertion in view is a scientific property (detection, null calibration, monotonicity, estimator bounds), not a style check. Second, mutation: every new guard is re-run with the fix deleted and must go red, because a test that passes both with and without the bug certifies nothing. Without this slide, the software section reads as engineering hygiene; with it, the statistics section inherits an audit trail — including one real case where the mutation exposed a guard of ours that was itself blind.

**The one takeaway**
*A test that passes with and without the bug proves nothing: plant the answer, demand it be found only there, then delete the fix and require red.*

**What it must show**

Panel A — the known-answer fixture and what it is asked to prove. All from `src/raman/analysis/test_group_stats.py` (437 lines, 34 tests — verified by line/def count):

- The fixture, verbatim parameters (`test_group_stats.py:7–14`): `_planted()` — **20 cells per group**, **20 wavenumbers**, noise `N(0, 0.3)` everywhere, **shift +8.0 added to group B at indices (5, 6, 7) only**, `seed = 1`. The fixture's own default shift is `6.0`; the detection test calls it with `8.0`. Docstring: *"a real difference exists ONLY at sig_idx."*
- The test call: `permutation_test(spec, mask_b, n_perm = 2000, alpha = 0.05, seed = 0)`.
- Five named assertions, each with its scientific meaning:
  1. **Detection** — wavenumbers **5, 6, 7** FWER-significant; **15** not; `p_raw[6] < 0.01`, `p_raw[15] > 0.05` (`:17–27`).
  2. **Null calibration** — **60 cells × 25 wavenumbers** of pure `N(0, 1)`, **2 000 permutations** → `fwer_sig.sum() == 0` (`:99–105`).
  3. **Monotonicity** — every FWER-significant wavenumber is also raw-significant (FWER ⊆ raw) (`:91–96`).
  4. **Estimator bounds** — `p_raw = (count + 1) / (n_perm + 1)` → min ≥ `1/1001`, max ≤ `1` (`:83–88`; the estimator itself is `group_stats.py:89`).
  5. **A NaN cannot manufacture a band** — one non-finite cell is *dropped*, not turned into a false-positive `p ≈ 1/(n_perm+1)` band; the null wavenumber stays null **and** the planted signal is still detected (`:37–51`). Mechanism is written into the production comment: `NaN >= x` is False, so `count_ge` never increments (`group_stats.py:166–171`).

Panel B — the mutation loop and real examples. All from `RESEARCH_NOTEBOOK.md` (line numbers re-verified today; the numbers in the source card had drifted):

- The stated rule: *"Every new guard is mutation-proved RED on the bug it guards"* (`RESEARCH_NOTEBOOK.md:1014`).
- Three real examples, one per ledger row:
  - **Permutation NaN filter** — *"with the filter removed it reddens (the NaN wavenumber's `p_raw` drops below 0.05, a false positive), and it passes with the filter restored"* (`:4969–4973`, 2026-07-12). **This is assertion 5 of Panel A** — the two panels share one test.
  - **Seam de-duplication** — *"Mutation-proved twice over: reverting to the unconditional core rule turns 8 RED, and reverting either identity rule to bbox overlap turns 3 RED"* (`:698–699`, 2026-07-20).
  - **Stale label mask** — *"removing the clear turns four of them RED"* (of 10 tests) (`:1169`, 2026-07-20).
- The reject arm — a guard that was itself found defective (`:3124–3132`, 2026-07-16): replacing the moment estimator with the naive one turned the balanced-identity test red, *"but our recovery test still passed"* — at `var_err = 0.25`, 5 points/cell the naive bias is only **0.05 against a true 1.0**, inside tolerance. A discriminating fixture (`var_err = 4.0`, 2 points/cell) makes the naive estimator read **2.9935 against a true 1.0**. Notebook: *"A guard that cannot see the bias the estimator exists to remove is not a guard."*
- Honesty footnote: the fast suite (**2 003 passed, 41 skipped**, `:519–520`) **never boots the app**, so construction changes additionally get an offscreen GUI-harness run (`gui_capture --scenario coverage`) on a 1.6 GB acquired session (`:520–523`).
- Scale chip: **37** co-located `test_*.py` files in `src/raman/analysis/` alongside 39 non-test modules (verified by glob; the source card said 36).

Unverified / must be flagged: nothing in this figure. Every number above was read out of the cited file today.

**Layout**

Canvas 13.333 × 7.5 in. Margins L/R 0.55 in, top 0.45 in, bottom 0.40 in. Title band y 0.45–1.20 (`Proving the tests: plant a signal, then delete the fix`, TITLE 28 pt, left-aligned at x 0.55). Right margin, same baseline: section tag `SOFTWARE` in ANNOTATION caps, `INK-2`; above it `F80` in ANNOTATION mono, `INK-2`.

Body y 1.30–5.95 (4.65 in tall), split 6 + 6. **Panel A** x 0.55–6.55; **Panel B** x 6.85–12.78. Both `PANEL` fill with a 1 px `RULE` border, inner padding 0.18 in. Panel letters `A` and `B` at HEAD size outside each box, top-left, offset 0.10 in left / 0.02 in up. Reading order strictly A → B.

**Panel A** (top→bottom inside padding):
1. Heading (HEAD 20 pt): `Plant a difference at three wavenumbers`. Height 0.30 in.
2. **The fixture plot**, 5.64 × 1.50 in. x-axis = `Wavenumber index (0–19, unitless — synthetic fixture, not cm⁻¹)`, ticks at 0, 5, 10, 15, 19 only. y-axis = `Synthetic value (arbitrary units, unitless)`, range −1.5 to +9.5, ticks at 0, 4, 8. Two traces: **Group A** (20 cells, noise only) and **Group B** (same, +8.0 at indices 5, 6, 7). Left and bottom spines only, no grid, no plot frame. A shaded vertical band covers indices 5–7. Directly beneath the x-axis, a verdict row: **filled disks at 5, 6 and 7**, an **open ring at 15**, and plain 1 px baseline ticks at every other index (no verdict is drawn where the test asserts none). Small mono chip under the plot: `_planted(): 20 cells/group · 20 wavenumbers · N(0, 0.3) · shift +8.0 at (5, 6, 7) · seed 1`.
3. 0.18 in gap, then **five assertion rows**, each 0.46 in tall: a 0.20 in verdict glyph at the left, the assertion name in LABEL 16 pt, and its one-line meaning in ANNOTATION 13 pt `INK-2` beneath, with the source line range in ANNOTATION mono right-aligned in the row.

**Panel B** (top→bottom inside padding):
1. Heading (HEAD 20 pt): `Then delete the fix and demand red`. Height 0.30 in.
2. **The two-state loop**, 5.57 × 1.45 in. Left node: a 0.26 in `FIX` badge with a white `✓` plus the label `FIX IN PLACE — suite passes`. Right node: a 0.26 in `PROBLEM` badge with a white `!` plus `FIX DELETED — the test must fail`. A 2 px `INK` causality arrow (solid triangular head) runs left→right above, labelled `delete the fix`; a second 2 px `INK` arrow curves back underneath, labelled `restore, re-run`.
3. **A gate diamond**, 0.55 in across, centred beneath the right node: `Did it go RED?`. **PASS** arm exits right, solid `INK`, label `guard is bound to the bug`. **REJECT** arm exits down, dashed `PROBLEM` with a `✕`, label `the test was blind — it passes either way`, and immediately below it, in ANNOTATION, the two-line moment-estimator case.
4. **Ledger**, three rows × 0.42 in, each a mono module name plus a plain-English mutation result and the notebook line range.
5. One ANNOTATION footnote line at the panel's bottom edge, `INK-2`: the fast-suite / GUI-harness caveat.

**Cross-panel link:** a 1.5 px `FIX` hairline with a small ▸ runs from the right edge of Panel A's fifth assertion row, through the panel gutter, into Panel B's first ledger row, labelled `same test` in ANNOTATION. This is the only element that crosses the gutter.

**Locator inset:** bottom-right, 2.60 × 0.52 in, x 10.18–12.78, y 6.03–6.55. 18-segment rail, six phase groups `BENCH · REGISTER · PLAN · ACQUIRE · RE-JOIN · MODEL`, active segment = **S17**, caption `S17 · RE-JOIN` (statistics stage of the F19 master rail; confirm the index against F19 before export).

**Takeaway strip:** y 6.65–7.10, full width, 3 px left rule in `FIX` `#0F766E`, then the takeaway sentence in HEAD 20 pt weight 600, `INK`.

Element count: fixture plot, assertion list, loop, gate, ledger, cross-panel link, locator = 7.

**Color & style application**

- `PANEL` `#F5F7FA` fill + `RULE` `#C7CDD6` 1 px borders — both panel boxes. No shadow, no rounded card.
- `NEUTRAL-3` `#98A1AC`, 1.5 px solid — **Group A** trace. `INK` `#1F2937`, 1.5 px solid — **Group B** trace. Both directly labelled in place at their right ends; no legend. Group identity is non-semantic, so it uses the neutral ladder plus lightness, per §2.6.
- `SIG` `#6A3D9A` — **filled disks** at indices 5, 6, 7 (significant after max-statistic FWER). `NS` `#BFC6CF` — **open ring**, 1 px `NEUTRAL-3` stroke, at index 15. Redundantly encoded by fill state, not hue alone.
- `EQUIV` tint `#E1D8EC` — the shaded vertical band over indices 5–7 marking where the answer was planted. It is the only area fill in the plot.
- `FIX` `#0F766E` — the fix-present badge (§6.9 geometry), the cross-panel link hairline, the takeaway rule, and the active locator segment's neighbours are *not* teal (locator active stays `SOFTWARE` `#46618C` per §5).
- `PROBLEM` `#C0392B` — the fix-deleted badge (§6.8 geometry), the dashed reject arm and its `✕`, and the words `must fail`.
- `GATE` — `INK` outline diamond, `PANEL` fill (§6.10 geometry exactly).
- `INK` — causality arrows, axis lines, primary type. `INK-2` `#5B6572` — units, meanings, footnote, source line ranges.
- **Hard constraint for the designer:** do **not** colour anything "green" for a passing test. `RAMAN-532` `#17A81A` is reserved for 532 nm excitation and Raman-derived data and appears nowhere in this figure. The pass state is `FIX` teal with a `✓` and the word `passes`; the words GREEN/RED live only in the panel headings as practitioner idiom.
- Motifs reused: **fix badge** (§6.9), **problem badge** (§6.8), **gate/reject diamond** (§6.10), **causality arrow** (§6.7). No spectrum sparkline motif here — the plot is a synthetic index-space fixture, not a Raman spectrum, and must not be styled to look like one.

**Annotations & callouts**

- Title: `Proving the tests: plant a signal, then delete the fix`
- Panel A heading: `Plant a difference at three wavenumbers`
- Axis titles: `Wavenumber index (0–19, unitless — synthetic fixture, not cm⁻¹)` · `Synthetic value (arbitrary units, unitless)`
- In-plot direct labels: `Group A (20 cells)` · `Group B (20 cells, +8.0 at 5, 6, 7)` · band label `planted here` · `index 15 — asserted null`
- Fixture chip (mono): `_planted(): 20 cells/group · 20 wavenumbers · N(0, 0.3) · shift +8.0 at (5, 6, 7) · seed 1`
- Assertion rows (name / meaning / source):
  - `Detection` — `5, 6, 7 significant after FWER; 15 not. p_raw[6] < 0.01, p_raw[15] > 0.05` — `test_group_stats.py:17–27`
  - `Null calibration` — `60 cells × 25 wavenumbers of pure noise, 2 000 permutations → zero family-wise rejections` — `:99–105`
  - `Monotonicity` — `every FWER-significant wavenumber is also raw-significant (FWER ⊆ raw)` — `:91–96`
  - `Estimator bounds` — `p_raw = (count+1)/(n_perm+1) → min ≥ 1/1001, max ≤ 1` — `:83–88`
  - `A NaN cannot manufacture a band` — `one non-finite cell is dropped, not turned into a p ≈ 1/(n_perm+1) false positive` — `:37–51`
- Panel B heading: `Then delete the fix and demand red`
- Loop labels: `FIX IN PLACE — suite passes` · `delete the fix` · `FIX DELETED — the test must fail` · `restore, re-run`
- Gate: `Did it go RED?` · PASS arm `guard is bound to the bug` · REJECT arm `the test was blind — it passes either way`
- Reject-arm case (ANNOTATION, two lines): `Real case, 2026-07-16: the naive estimator slipped past our recovery test — bias 0.05 vs a true 1.0 at var_err 0.25, 5 points/cell.` / `A sparser fixture (var_err 4.0, 2 points/cell) exposes it: 2.9935 vs a true 1.0. Notebook:3124–3132`
- Ledger rows:
  - `permutation_test NaN filter` — `remove the filter and p_raw at the NaN wavenumber drops below 0.05 — a false positive` — `Notebook:4969–4973`
  - `Tiling-seam de-duplication` — `reverting the core rule turns 8 RED; reverting either identity rule turns 3 RED` — `Notebook:698–699`
  - `Stale label mask` — `removing the clear turns 4 of 10 RED` — `Notebook:1169`
- Cross-panel link label: `same test`
- Panel B footnote: `The fast suite (2 003 passed, 41 skipped) never boots the app — construction changes also get an offscreen GUI-harness run on a 1.6 GB acquired session.`
- Provenance line, ANNOTATION `INK-2`, under Panel A: `src/raman/analysis/test_group_stats.py — 437 lines, 34 tests · 37 co-located test files in src/raman/analysis/`
- Locator caption: `S17 · RE-JOIN`
- Takeaway: `A test that passes with and without the bug proves nothing: plant the answer, demand it be found only there, then delete the fix and require red.`

**Deliberately omitted**

- The other 29 tests in the same file (determinism at `seed = 42`, two-tailed negative shift, paired-NaN, empty-group `ValueError`) — five assertions is the readable ceiling.
- The cross-implementation check in `test_correlation.py` (per-wavenumber ρ matches `scipy.stats.spearmanr` to < 1e-9, and the directional-tail check) — a second module dilutes the single takeaway.
- Any pytest code beyond the one-line fixture chip — §7 caps literal code, and the assertion *names* carry the meaning.
- Coverage percentage and CI badges — coverage measures execution, not correctness, which is exactly this figure's argument.
- The permutation-FDR arm and the additive Cohen's *d* reporting — neither is what the five assertions in view constrain.

**Data / assets needed**

Effectively none — every number is in two repo files already cited. **Optional, preferred:** rather than hand-drawing the fixture, replot it for real; it is deterministic and five lines. Run `_planted(shift=8.0)` from `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\raman\analysis\test_group_stats.py:7–14` (`rng = np.random.default_rng(1)`; `b = rng.normal(0.0, 0.3, size=(40, 20))`; `b[20:, [5,6,7]] += 8.0`), plot the two group means, and label it `synthetic fixture, seed 1 — not experimental data`. If the curves are instead drawn by hand, the plot **must** carry `SCHEMATIC — NOT MEASURED` in `INK-2` inside the plot area with dashed strokes, per §1.8. Notebook quotations come from `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\RESEARCH_NOTEBOOK.md` at the line ranges given above (verified 2026-07-20; the file is append-newest-first, so re-grep the quoted phrase rather than trusting the line number if the file has grown). The presenter should confirm the locator index `S17` against F19's canonical S1–S18 rail.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light slide, white `#FFFFFF`, Inter type, no shadows, no 3D, no icons. Top-left title `Proving the tests: plant a signal, then delete the fix`; top-right `SOFTWARE` and `F80` in grey `#5B6572`. Two equal panels filled `#F5F7FA` with 1 px `#C7CDD6` borders, letters `A` and `B` outside their top-left corners. Panel A, headed `Plant a difference at three wavenumbers`, holds a small line plot: x-axis `Wavenumber index (0–19, unitless — synthetic fixture, not cm⁻¹)`, y-axis `Synthetic value (arbitrary units, unitless)`, two noisy traces — `Group A (20 cells)` in grey `#98A1AC`, `Group B (20 cells, +8.0 at 5, 6, 7)` in dark `#1F2937` with a tall spike at indices 5–7 under a pale lilac band `#E1D8EC` labelled `planted here`. Below the axis, filled purple `#6A3D9A` disks at 5, 6, 7 and one open grey ring at 15. Beneath, five two-line assertion rows: Detection, Null calibration, Monotonicity, Estimator bounds, A NaN cannot manufacture a band. Panel B, headed `Then delete the fix and demand red`, shows a two-state loop: a teal `#0F766E` ✓ badge `FIX IN PLACE — suite passes`, a dark arrow `delete the fix` to a crimson `#C0392B` ! badge `FIX DELETED — the test must fail`, and a return arrow `restore, re-run`. Below, an outlined diamond `Did it go RED?` with a dashed crimson reject arm `the test was blind — it passes either way`, then three small ledger rows of real examples. Bottom strip: 3 px teal rule and the sentence `A test that passes with and without the bug proves nothing.` Use no green.

---

> **REVISION: MERGE→F64** — F53 and F64 have near-identical takeaways; F81's governed split is the same gate from the loading side. Keep the ML copy because that is where G09's missing generalization estimate lands.

### F81 — One door for data: the governed split, and the four things it refuses

**Section:** Software · **Priority:** supporting · **Type:** hub-and-spoke gate: dataset in, one stamping gate, spokes to each fitting step, with the refusals as red stop-cards on the rim

**Why this figure exists**
The hardest question after any virtual-staining result is "how do you know you didn't leak?" — and the usual answer is a promise about discipline. This figure replaces the promise with architecture: one governed assembly step is *the only way any model run gets data* (`ml-tab-design.md` §13, line 254), so every downstream fitting step is served the same stamped partition and cannot see held-out cells. It also answers the quieter question of why the platform needs a model-development mode instead of a folder of notebooks: the mode exists to own this choke-point. Without the figure, the presenter is reduced to listing precautions, and a reviewer can reasonably assume the scaler or the self-supervised pretraining was fitted on everything. The figure must also carry its own honesty label: this is specified, not shipped.

**The one takeaway**
*Every fitting step draws its train/test partition from one governed choke-point, so leakage is structurally impossible rather than merely avoided.*

**What it must show**

- **The door itself**, drawn as an architecture layer-block, labelled in mono `raman.analysis.ml.splits` — the planned module path from `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` line 255 ("Create `src/raman/analysis/ml/baseline.py`, `ml/splits.py` (the governed split choke-point)"). One-line role beneath: `the only way any model run gets data`.
- **The stamp**: three membership chips inside the door — `TRAIN` · `VAL` · `TEST` — because the choke-point "decides and **stamps** train/val/test membership" and "records exactly which cells + labels went where" (`ml-tab-design.md` §13).
- **Six spokes, one partition.** The fitting steps that must draw the *same* split: `Preprocessing` · `Scaler` · `Feature selection` · `Hyperparameter search (nested)` · `Self-supervised pretraining` · `Artifact crop mask (cm⁻¹ intervals)`. The first five are the literal list in §13, line 254; the sixth is Task 0.9(c), which makes the in-fold crop mask "a first-class choke-point output, derived from train-only stained/unstained cells" (program plan §E.2). One brace over all six carries the rule `same partition · train fold only`.
- **Why pretraining is on the list** (one annotation): SSL is a fitting step — "if it sees the held-out test cells, downstream metrics are inflated" (`ml-tab-design.md` §6.3, line 94).
- **Four refusals as red stop-cards on the rim**, each reached by a struck-out dashed path:
  1. `n_batches = 1 → no generalization metric` — the choke-point "refuses to emit a 'generalization' metric when `n_batches == 1`", labelling the result *within-batch / optimistic* (§7, line 112). Constructive: it still shows the within-batch value (`2026-07-20-plate-plan-codebase-review.md` Part IV). Sub-line: `today n_batches = 1` (§7, "with one batch today, LOBO is impossible").
  2. `Target stain's FL is never an input` — FL-leak guard, hard rule; for a stain target the image token carries brightfield only (§3, line 54). Origin tag: `external review S8` (`docs/planning/EXTERNAL_REVIEW_2026-07-13.md:146`, a latent label-leak caught in the design).
  3. `Different wavenumber grids → resample or refuse to pool` — challenge A14, P0 for LOBO (program plan §E.1, line 406). Sub-line: `same length, different wavenumbers → wrong predictions, no crash`. Today's code asserts a shared axis only *within* one merge and never resamples (`src/raman/session/pointlist_results.py:97`, `:159` raises `wavenumber axis mismatch … bands must share one axis`).
  4. `An excluded cell never trains` (§13) — with the shipped precedent line.
- **The precedent, already built** (one footnote, not a spoke): `analysis_ingest.py` is the existing analysis choke-point — excluded ids "are dropped from EVERY output array … an excluded cell never reaches any viewer/statistic" (`src/raman/analysis/analysis_ingest.py:52–53`).
- **Build status, unmissable:** `SPECIFIED, NOT BUILT`. Verified 2026-07-20: there is no `src/raman/analysis/ml/` directory, no `splits.py` or `baseline.py`, and no `GroupKFold` / `cross_val` / `roc_auc` / `conformal` anywhere in `src/`.
- **Verification doctrine strip:** `Each guard must turn a test RED when violated` — FL-as-feature and batch-spanning split (program plan Task 0.9), leaking feature selection (gap 23, line 356), test-leaking crop-mask derivation (Task 0.9(c)).
- Quantities deliberately left open: number of cells entering the door = `[PLACEHOLDER — presenter to supply]`; the project canonical target grid in cm⁻¹ = `[PLACEHOLDER — presenter to supply]` (today's *preprocessing* crop is `370–3100 cm⁻¹`, `configs/config.yaml:60`, which is not the same object).

**Layout**
Single panel, no sub-panels. Body 1.30–6.55 in, left-to-right in three zones.

*Zone 1 — cols 1–3 (≈22 %), vertically centred at y ≈ 3.4 in.* One `PANEL` rectangle, 2.1 × 1.3 in, headed `Assembled cells` in LABEL, with three stacked ANNOTATION lines: `all wells · all batches`, `n = [PLACEHOLDER — presenter to supply] cells`, `n_batches = 1 (today)`. A 0.42 in cell glyph and a 4:1 spectrum sparkline sit inside as the payload motif. One 2 px dataflow arrow exits right into the door, riding the mono payload label `RamanDataset`.

*Zone 2 — cols 4–7 (≈33 %), the hub.* One architecture layer-block, 3.1 in wide × 2.4 in tall, centred at x ≈ 5.6 in, y ≈ 3.3 in: 4 px `SOFTWARE` left accent bar, mono LABEL title `raman.analysis.ml.splits`, ANNOTATION role line `the only way any model run gets data`. Below the title, three stamp chips in a row, each 0.72 × 0.34 in: `TRAIN`, `VAL`, `TEST`. A 4 px BUILD-STATUS stripe runs the full width of the block's bottom edge, vertical-hatched, with `SPECIFIED, NOT BUILT` in ANNOTATION caps at the block's bottom-right. Directly beneath the block, one ANNOTATION line: `Precedent, already shipped — analysis_ingest.py: an excluded cell reaches no viewer or statistic.`

*Zone 3 — cols 8–12 (≈33 %), the spoke comb.* Six chips stacked vertically from y = 1.45 to y = 4.3 in, each 2.5 × 0.36 in with 0.10 in gaps, right-aligned to the right margin. From the door's right edge, six 2 px dataflow arrows fan out, one per chip. A single 1 px vertical brace spans all six on their left, labelled once, rotated or set above: `same partition · train fold only`. Beneath the sixth chip, one ANNOTATION line: `pretraining is a fitting step — if it sees held-out cells, metrics inflate.`

*The rim.* Four stop-cards sit in a row along the bottom of the hub zone, y = 4.75–5.85 in, spanning cols 1–9, each 2.2 × 1.05 in. Each is reached from the door's lower rim by a short 2 px dashed forbidden-path arrow with a `✕` at its midpoint. Cards read left to right in the order R1…R4 above.

*Below.* A single-line verification strip at y ≈ 6.05 in, full live width, ANNOTATION. Locator inset bottom-right at the specified 2.60 × 0.52 in, MODEL-phase segments filled. Takeaway strip from y = 6.65 in.

Reading order: input block → door → spoke comb (up-to-down) → stop-cards (left-to-right) → verification strip. Roughly 8 primary object groups; nothing else may be added.

**Color & style application**
- Door block: `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 4 px `SOFTWARE` `#46618C` left accent — it is pure, Qt-free logic. Build-status stripe: vertical-hatched `NEUTRAL-3` `#98A1AC` = SPECIFIED, NOT BUILT (the only hatch angle licensed for "planned").
- One `FIX` `#0F766E` chip on the door's top-right corner containing `✓ GUARD` — the licensed use of FIX teal, and the only teal in the figure. The takeaway strip's 3 px left rule is also `FIX` teal.
- Stamp chips use the non-semantic ladder in value order, never hue: `TRAIN` `NEUTRAL-1` `#DDE1E7`, `VAL` `NEUTRAL-2` `#BFC6CF`, `TEST` `NEUTRAL-4` `#6B7480` with `PAPER` text. Distinguished by their words first, value second.
- Spoke chips: `PANEL` fill, 1 px `RULE` border, `INK` `#1F2937` LABEL text. No hue — they are not semantic categories.
- Stop-cards: `PANEL` fill with a 1.5 px `PROBLEM` `#C0392B` outline, each headed by the 0.26 in filled `PROBLEM` badge with a white `!`; card headline in `PROBLEM` at LABEL weight, sub-line in `INK-2` `#5B6572` ANNOTATION. Their inbound arrows are 2 px `PROBLEM` dashed (`4,3`) with a midpoint `✕`.
- Dataflow arrows (door → spokes, input → door): 2 px `INK-2` solid, open 30° V-head, mono payload labels. No causality arrows appear in this figure — do not mix heads.
- Motifs reused: architecture layer-block (§6.11) for the door; problem badge (§6.8) on each stop-card; struck-out forbidden path (§6.7) for each refusal; cell glyph with `CELL-EDGE` `#E8B10A` 2 px stroke and spectrum sparkline in `RAMAN-532` `#17A81A` inside the input block only. Green appears nowhere else, and never as a sibling shape to a crimson one.
- `[PLACEHOLDER — presenter to supply]` strings in `INK-2` ANNOTATION. Machine strings (`ml/splits.py`, `analysis_ingest.py`, `n_batches == 1`, `RamanDataset`, `cm⁻¹` intervals) in JetBrains Mono at their surrounding step. Flat only; no shadow, no gradient, no rounded card elevation.

**Annotations & callouts**
- Title: `One door for data: the governed split, and the four things it refuses`
- Section tag: `SOFTWARE` · Figure ID: `F81`
- Input block: `Assembled cells` / `all wells · all batches` / `n = [PLACEHOLDER — presenter to supply] cells` / `n_batches = 1 (today)`
- Input arrow payload: `RamanDataset`
- Door: `raman.analysis.ml.splits` / `the only way any model run gets data` / chip `✓ GUARD` / stamps `TRAIN` `VAL` `TEST` / stripe caption `SPECIFIED, NOT BUILT`
- Under door: `Precedent, already shipped — analysis_ingest.py: an excluded cell reaches no viewer or statistic.`
- Spoke brace: `same partition · train fold only`
- Spoke chips: `Preprocessing (arPLS · crop · L2)` / `Scaler` / `Feature selection` / `Hyperparameter search (nested)` / `Self-supervised pretraining` / `Artifact crop mask (cm⁻¹ intervals)`
- Under spokes: `Pretraining is a fitting step — if it sees held-out cells, metrics inflate.`
- Stop-card 1: `REFUSES a generalization metric` / `n_batches = 1 → labelled within-batch / optimistic; within-batch value still shown`
- Stop-card 2: `REFUSES the target stain as an input` / `FL-leak guard: scalar or image channel; image token = brightfield only`
- Stop-card 3: `REFUSES to pool mismatched grids` / `resample onto the canonical grid, or refuse — same length, different wavenumbers → wrong predictions, no crash`
- Stop-card 4: `REFUSES to train on an excluded cell` / `exclusions honored at the door, not downstream`
- Verification strip: `Each guard must turn a test RED when violated: FL-as-feature · batch-spanning split · leaking feature selection · test-leaking crop mask.`
- Locator caption: `[PLACEHOLDER — presenter to supply stage no.] · MODEL`
- Takeaway: `Every fitting step draws its train/test partition from one governed choke-point, so leakage is structurally impossible rather than merely avoided.`

**Deliberately omitted**
- The model zoo, HPO search space, and leaderboard — a different figure owns them; here HPO is only a consumer of the split.
- The full §10.1 stain-artifact two-test gate (permutation-FDR, TOST, Δ) — the crop mask appears here only as a spoke that must be derived in-fold.
- The MLflow run-fingerprint and registry contents — provenance, not leakage.
- Any AUC, ρ, or n number — none is a property of the choke-point, and inventing one would violate the deck's numbers rule.
- Cross-validation fold diagrams (LOBO rotation) — that geometry belongs to the validation figure, not the door.

**Data / assets needed**
None measured; fully schematic. Text sources to quote from, all read-only:
`C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project/docs/superpowers/specs/2026-07-15-ml-tab-design.md` (§3 line 54, §6.3 line 94, §7 line 112, §13 line 254);
`.../docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` (Task 0.9 line 254–255, gap 23 line 356, A14 line 406, §E.2 line 464);
`.../docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` (Part IV, constructive refusal);
`.../docs/planning/EXTERNAL_REVIEW_2026-07-13.md:146` (S8);
`.../src/raman/analysis/analysis_ingest.py:52–53` (shipped precedent);
`.../src/raman/session/pointlist_results.py:97,159` (today's within-merge axis assertion).
The presenter must supply only: the cell count entering the door, the project canonical grid range in cm⁻¹, and the F19 stage number for the locator caption.

**Prompt for a graphics AI**
Draw a flat 13.333 × 7.5 in vector slide, white `#FFFFFF`, Inter type, no shadows or gradients. Title top-left, 28 pt: "One door for data: the governed split, and the four things it refuses"; right-aligned tag "SOFTWARE" and "F81" above it in `#5B6572`. Left: a `#F5F7FA` box with 1 px `#C7CDD6` border reading "Assembled cells / all wells · all batches / n = [PLACEHOLDER — presenter to supply] cells / n_batches = 1 (today)", containing a small amber-outlined `#E8B10A` cell blob and a green `#17A81A` spectrum squiggle. A 2 px `#5B6572` open-headed arrow labelled "RamanDataset" enters a large centre block: `#F5F7FA` fill, 4 px `#46618C` left bar, mono heading "raman.analysis.ml.splits", subtitle "the only way any model run gets data", three grey chips "TRAIN/VAL/TEST" in `#DDE1E7`, `#BFC6CF`, `#6B7480`, a small teal `#0F766E` chip "✓ GUARD", and a vertically hatched grey bottom stripe captioned "SPECIFIED, NOT BUILT". Six arrows fan right to six stacked chips: Preprocessing, Scaler, Feature selection, Hyperparameter search (nested), Self-supervised pretraining, Artifact crop mask — braced once as "same partition · train fold only". Along the bottom, four crimson `#C0392B` outlined stop-cards, each with a filled crimson "!" badge, reached by dashed crimson arrows carrying an ✕: refuses a generalization metric at n_batches = 1; refuses the target stain as an input; refuses to pool mismatched wavenumber grids; refuses to train on an excluded cell. Bottom strip, 20 pt, with a 3 px teal left rule: "Every fitting step draws its train/test partition from one governed choke-point, so leakage is structurally impossible rather than merely avoided."

---

### G07 — The raw instrument file, drawn: WITec ASCII text → two readers → typed arrays

**Section:** Software · **Priority:** core · **Type:** annotated file-anatomy plate — two real instrument exports drawn line-faithfully with their parsed regions bracketed, a name-derivation chain closing the export→acquire→parse loop, over a two-row reader-contract table (returns / real shapes / what it refuses)

**Why this figure exists**

F71 walks the data path but enters it at a `.tiff` and re-enters it at `merged_per_cell_spectra.npz`; between those two artifacts sits the only object in the whole thesis the instrument actually produced, and the deck never shows it. That is the artifact a reviewer asks to see when they ask "what *is* your data" — and the artifact an auditor would open first. This figure prints it: a plain comma-separated ASCII text file, written by the WITec PC, whose first line is a list of column labels and whose remaining 1024 lines are numbers. Two named readers own that text — `raman_io.parse_witec_ascii` for the `[Header]`/`[Data]` **map** export and `pointlist_results.read_pointlist_result` for the marker-less **per-point band** export — and each declares a contract: which row means what, which encoding, which unit, and what happens when the file does not match. It also supplies the missing file-level anchor for the `c{cell_id}_p{sub}` name contract that F19 (S15) calls "the entire spectrum→cell identity link": the app writes that name into a point-list row, WITec hands it back inside a column label, and a regex turns it back into a cell id. Without this figure the deck asserts end-to-end traceability; with it, the claim is visible in the bytes.

**The one takeaway**

*Every spectrum in this thesis enters as comma-separated ASCII text — two named readers pin that text to a declared contract, and a file that breaks the contract is refused, not guessed.*

**What it must show**

All facts below were read out of the repository on 2026-07-21; no number here is inferred.

- **The two file formats are genuinely different, and that is why there are two readers.**
  - **Per-point band export** (the desktop app's live acquisition input): *no* `[Header]`/`[Data]` markers. Row 0 = column labels, row 1 = units, rows 2+ = numeric with column 0 the X axis (`pointlist_results.py:306–314`; format pinned against a real 469-point instrument export, `docs/superpowers/specs/2026-07-04-focal-z-banding-design.md:222–238`).
  - **Area-scan map export**: a literal first line `//Exported ASCII-File`, then a `[Header]` block of `key = value` lines, then `[Data]`, then the column-label line, then the unit line, then the numbers (`raman_io.py:2–20, 84–150`).
- **Panel A — the band export, drawn from the committed real fixture** `data/targeting/fixtures/band_09_result.csv` (band 09, focal offset z + 38.5 µm, from the acquisition behind `Save_Session_21`; a faithful 10-cell subset of an 18 MB original, 663,179 bytes on disk, provenance in `data/targeting/fixtures/README.md`):
  - Shape of the real file: **38 columns** (1 `X-Axis` + 37 point columns) × **1026 rows** (2 label/unit rows + **1024 data rows**).
  - Row 0, verbatim first three fields: `X-Axis,c780_p0--Spectrum--4055--Spec.Data 1,c780_p1--Spectrum--4056--Spec.Data 1`
  - Row 1, verbatim: `nm,CCD cts,CCD cts` — **the X axis is in nm, not Raman shift.**
  - Row 2, verbatim first two fields: ` 5.228066082E+02, 6.954000244E+02`
  - **One column = one spectrum.** 37 acquired points across 10 cells (ids 739, 740, 746, 760, 763, 780, 783, 785, 787, 798), 3–4 points per cell (`src/test_band_fixture.py:34–58`, re-verified today).
- **Panel A, the name-derivation chain — the file-level anchor for `c{cell_id}_p{sub}`.** Three steps, drawn left to right, each an exact string:
  1. the app writes a point-list row: `c739_p0,15.4582,4097.4440` (`Name,X[µm],Y[µm]`, no header — real row 1 of `data/targeting/fixtures/point_list_band_09.csv`);
  2. WITec returns the same name inside a column label: `c780_p0--Spectrum--4055--Spec.Data 1`; the reader strips `--Spectrum--.*$` (`_SPEC_SUFFIX_RE`, `pointlist_results.py:206, 209`) → `c780_p0`;
  3. `parse_point_name` anchors on `c(\d+)_p(\d+)$` (`:21, 34–51`) → **cell 780 · sub-point 0**, plus an optional gate-group prefix stripped off the front.
  - The same strip also recognises `blank_(\d+)$` and legacy `cell_(\d+)$` (`:22–23`). Three real names carry this: `c780_p0` (band-09 fixture), `blank_003` and `cell_2671` (the other committed real slice, `src/raman/session/testdata/pointlist_sample.csv`, 3 points × 6 rows).
- **Panel A, the unit branch (a scientific-data decision, stated on the canvas).** The reader sniffs row 1, column 0. If it starts with `nm`, the axis is converted with `witec_nm_to_shift` — `shift (cm⁻¹) = 1 × 10⁷ · (1/λ_laser (nm) − 1/λ (nm))` (`pointlist_results.py:300–303, 332–333`). A `rel. 1/cm` axis passes through unchanged (`test_pointlist_results.py:256–265`). λ_laser is **not hardcoded**: the app resolves it from `configs/config.yaml maps[0].laser_nm: 532` (`targeting_acquisition.py:2014, 2059`), and a regression test proves a 785 nm setting yields a different axis (`test_pointlist_results.py:268–277`). On the real band-09 file this converts the nm axis to **−330.54 … +3806.31 cm⁻¹**, 1024 (n wavenumbers), median step **3.988 cm⁻¹**; the first sample, 522.8066082 nm, lands at **−330.54 cm⁻¹** — negative, i.e. anti-Stokes, which is how you can tell by eye that the conversion ran.
- **Panel B — the map export, drawn from the real raw file** `Single Cell Area Scan 5_26_26/Raman Single Cell Area Scan Huh7.csv` (117,391,258 bytes; the map named in `configs/config.yaml:19–26`):
  - `[Header]` shown as a small key → coerced-type → value table, real values: `SizeX = 82`, `SizeY = 82`, `SizeGraph = 1024` (coerced to `int`, `raman_io.py:32`); `ScanWidth = 300`, `ScanHeight = 300`, `ScanOriginX = 0`, `ScanOriginY = 0`, `ScanOriginZ = 3.28999996185303` (coerced to `float`, `:33–36`); `ScanUnit = µm`, `XAxisUnit = rel. 1/cm`, `DataUnit = CCD cts` (left as strings).
  - `[Data]` block, two verbatim lines: label line `X-Axis,Raman Single Cell Area Scan Huh7(0/0),Raman Single Cell Area Scan Huh7(1/0),…` and unit line `rel. 1/cm,CCD cts,CCD cts,…`. **6,725 columns** = 1 `X-Axis` + **6,724 pixels** (82 × 82).
  - The pixel token `(0/0)` is parsed by `_PIXEL_RE = \((\d+)\s*/\s*(\d+)\)` (`raman_io.py:37, 124–130`) into the `xy` index array; physical µm are *derived*, never read — `x_µm = ScanOriginX + x_index · (ScanWidth / SizeX)` = 0 + index × 3.659 µm/px here (`raman_io.py:179–201`, convention `extent_over_size`, `config.yaml:32`).
  - **This export's axis is already `rel. 1/cm`, so no nm conversion happens on this path** — the branch in Panel A exists because the *point-list* export came back in nm.
- **Panel B, the encoding callout.** Both readers open with `encoding="latin-1"`, and this is load-bearing, not defensive: the real header line is `ScanUnit = \xb5m` — a raw **0xB5** byte (the micro sign) that raises a `UnicodeDecodeError` under UTF-8. The comment says exactly this (`raman_io.py:105–106`); `pointlist_results.py:316` matches it, and also `rstrip("\r\n")` because the instrument writes **CRLF** (verified: the raw map file's bytes are CRLF-terminated).
- **Panel C — the contract table, two rows, real shapes.** Columns: `READER` · `RETURNS` · `SHAPE / DTYPE (verified)` · `REFUSES, LOUDLY`.
  - `pointlist_results.read_pointlist_result` → `({point_name: spectrum}, wn)`; on band-09: 37 named spectra, `wn` shape (1024,) float64, values in CCD counts. Refuses: **`no point columns found in {file}`** when row 0 has fewer than 2 fields (`:319–320`) and **`{file}: {n} data columns vs {m} labels`** when the numeric block and the label row disagree (`:328–330`). Surfaced to the operator as `ERROR: could not read — …` (`targeting_acquisition.py:2065`) / `ERROR: merge failed — …` (`:2034`) behind the `Load Band Result` button.
  - `raman_io.parse_witec_ascii` → `(spectra, wavenumbers, xy, header)`; on the 5_26_26 map: `spectra` (6724, 1024) **float32** (`config.yaml:30 intensity_dtype`), `wavenumbers` (1024,) float64, `xy` (6724, 2) int32, `header` dict. Refuses: **`'[Data]' marker not found in {file}`** (`:119–120`), **`Could not parse pixel index from column label: …`** (`:129`), **`Pixel count mismatch: {n} data columns vs {m} column labels`** (`:145–149`). Its driver `tools/ingest.py` additionally reports `size_graph_match` against `expected_size_graph: 1024` (`tools/ingest.py:45–50, 207`; `config.yaml:31`).
  - Both refusals guard the same failure: a silently misaligned point↔spectrum (or pixel↔spectrum) join, which would put one cell's chemistry under another cell's id and never announce itself.
- **Status, stated plainly:** the **band-export reader is the app's live acquisition path**; the **map reader is the pilot/area-scan path**, driven by the `tools/ingest.py` CLI against `configs/config.yaml maps[]`, not by a button in the app. Both are BUILT and both are covered by tests on **real instrument data** (`src/test_band_fixture.py`, `src/raman/session/test_raman_io.py`, `src/raman/session/test_pointlist_results.py:241–277`).

**Layout**

Single canvas, 13.333 × 7.5 in. TITLE band 0.45–1.20 in: title at the left margin on one line; `SOFTWARE` in ANNOTATION caps and `G07` in ANNOTATION mono stacked at the right margin. BODY 1.30–6.02 in. Locator strip 6.03–6.55 in. TAKEAWAY strip from 6.65 in, height 0.45 in.

Two rows of panels on the 12-column grid.

**Row 1 (y 1.30–4.36, 3.06 in tall) — 7 + 5 split.**
- **Panel A**, x 0.55–7.61 (7 columns, 7.06 in), heading `A` outside top-left. Internally, three stacked zones with 0.18 in inner padding:
  - *Zone A1 (y 1.48–2.62)* — the file card: a `PANEL`-filled rectangle 6.70 in wide with a 4 px `INSTRUMENT` left accent bar, containing three literal lines of 13 pt JetBrains Mono, each truncated with a mono ellipsis `…` at the card's right edge, plus a fourth ANNOTATION line `⋮ 1024 data rows × 38 columns`. A 0.14 in gutter at the card's left holds row numbers `0` `1` `2` in ANNOTATION `INK-2`. Three bracket callouts hang off the card's right edge at 0.55 in: `LABELS`, `UNITS`, `NUMERIC — col 0 = X axis`.
  - *Zone A2 (y 2.74–3.32)* — the unit branch: a 2 px `INK-2` dataflow arrow leaves the unit row and forks once into two labelled arms, `nm →` (upper, carrying the conversion formula) and `rel. 1/cm →` (lower, carrying `passes through unchanged`). Not a gate diamond: neither arm is a rejection.
  - *Zone A3 (y 3.44–4.18)* — the name-derivation chain: three chips left→right joined by two 2 px `INK-2` dataflow arrows, each arrow carrying its transform in ANNOTATION mono (`strip --Spectrum--.*$`, `match c(\d+)_p(\d+)$`). Beneath the chain, one 0.22 in row of three small name chips (`c780_p0` · `blank_003` · `cell_2671`) showing the three accepted forms.
- **Panel B**, x 7.83–12.78 (5 columns, 4.95 in), heading `B` outside top-left. Two zones:
  - *Zone B1 (y 1.48–3.04)* — the `[Header]` table-graphic: 4 columns (`KEY` · `VALUE` · `UNIT` · `PARSED AS`), 7 visible rows plus a `+ 5 more` ANNOTATION row, 1 px `RULE` horizontal rules only, no vertical rules, no fill behind cells.
  - *Zone B2 (y 3.16–4.18)* — the `[Data]` card: same geometry as A1 (`PANEL` fill, 4 px `INSTRUMENT` left bar) with two literal mono lines and one ANNOTATION elision line `⋮ 1024 data rows × 6,725 columns`, plus a single 2 px `INK-2` arrow from the `(0/0)` token down to a 0.9 in `xy` index sketch: a 3 × 3 dot lattice with `(0/0)` labelled at its top-left corner and a dimension line reading `3.659 µm/px (derived: ScanWidth / SizeX)`.

**Row 2 (y 4.62–6.02, 1.40 in tall) — Panel C, full width** x 0.55–12.78, heading `C` outside top-left. A four-column table-graphic, column x-edges at 0.55 / 3.05 / 5.75 / 8.95 / 12.78: `READER` (2.50 in) · `RETURNS` (2.70 in) · `SHAPE / DTYPE (verified)` (3.20 in) · `REFUSES, LOUDLY` (3.83 in). One 0.26 in ANNOTATION-caps header row, two 0.52 in data rows separated by a 1 px `RULE` rule. Reader names in 16 pt mono; the exception strings in 13 pt mono.

**Locator strip (y 6.03–6.55).** LOCATOR INSET at the right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at 6.55 in: segments S14 and S15 filled `SOFTWARE` inside a 1 px `INK` outline, all others `NEUTRAL-1`; caption `S14–S15 · ACQUIRE → RE-JOIN`. To its left, two ANNOTATION provenance lines at the left margin.

Reading order: A1 → A2 → A3 (the whole life of one column label) → B1 → B2 → C → takeaway. Canvas share: Panel A ≈ 34 %, Panel B ≈ 24 %, Panel C ≈ 19 %, chrome + locator ≈ 23 %.

**Color & style application**

- **File cards are instrument artifacts, and are coloured as such:** `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 4 px **`INSTRUMENT` `#3A3F45`** left accent bar, the word `INSTRUMENT OUTPUT` in ANNOTATION caps `#3A3F45` at each card's bottom-right. No build stripe — an instrument file is not a software component. This is the only place the deck shows an artifact the software did not write.
- **Reader blocks** (the two names in Panel C's first column) use the architecture layer-block motif (§6.11): `PANEL` fill, 1 px `RULE` border, 4 px left accent bar `SOFTWARE` `#46618C` (both are pure and Qt-free — `pointlist_results.py:1–7` "Pure logic (parse + merge)"; `raman_io.py:8–20`), with a 4 px **solid `SOFTWARE` BUILD-STATUS stripe** along the bottom edge and `BUILT` in ANNOTATION caps at the bottom-right.
- **All arrows are the dataflow form** (§6.7): 2 px solid `INK-2` `#5B6572`, open 30° V-head, payload in ANNOTATION mono riding the arrow. There are no causality arrows on this canvas — nothing here is a claim about cause.
- **Literal machine strings** — every file line, column label, key, regex, exception message, filename — 13 pt JetBrains Mono in `INK` `#1F2937`. Plain-English glosses 13 pt Inter in `INK-2` `#5B6572`. Reader names and table column heads at their step sizes per §4.
- **One physical-register mark per relevant panel, and no more.** In Panel A, a single **spectrum sparkline** motif (1.5 px `RAMAN-532` `#17A81A` polyline, 0.60 × 0.15 in, no axis box, no fill) sits to the right of the numeric row with the direct label `one column = one spectrum`. In Panel C, the same sparkline prefixes the `RETURNS` cell of the band-export row. Nowhere else — green is not decoration.
- **The three name chips use fill state, not hue:** `c780_p0` = a filled `RAMAN-532` `#17A81A` disk at 0.09 in before the mono name (acquired target, §2.2 fill states); `blank_003` = the `BLANK` motif, no fill with a 1.5 px `#5B6572` dashed outline; `cell_2671` = `NEUTRAL-2` `#BFC6CF` outline with the direct label `legacy form`. Three encodings, three shapes, readable in greyscale.
- **The refusals are the guards.** Each of the two `REFUSES, LOUDLY` cells carries a 0.26 in **fix badge** (§6.9) — `FIX` `#0F766E` rounded square, white `✓`, the word `GUARD` in ANNOTATION caps `#0F766E` — followed by the exception text in mono `INK`. Directly beneath the table, one line in `PROBLEM` `#C0392B` at ANNOTATION size names what the guards prevent: `without these, a column/label mismatch silently shifts every spectrum onto the wrong cell id`. Crimson appears **only** in that one sentence and nowhere as an area fill, which keeps it clear of the green sparklines (§3 deuteranopia rule: green and crimson are never the two arms of one contrast here — green is a data mark, crimson is a consequence line).
- **The 0xB5 callout** in Panel B is set as a mono chip `ScanUnit = \xb5m` in `INK` with an ANNOTATION `INK-2` gloss `micro sign, byte 0xB5 → UTF-8 would raise; both readers open latin-1`. No colour: it is a fact about bytes, not a status.
- TAKEAWAY strip: 3 px left rule in `SOFTWARE` `#46618C` (the dominant semantic colour), text `INK`, HEAD weight 600.
- Dark variant: swap `PAPER`/`PANEL`/`RULE`/`INK`/`INK-2`/`NEUTRAL-*` and each semantic hue to its dark-column value; dashes, hatches, marker shapes and layout identical.

**Annotations & callouts**

- Title: `The raw instrument file, drawn: WITec ASCII text → two readers → typed arrays`
- Panel A heading: `A · Per-point band export — no markers, one column per acquired point` · sub-line in ANNOTATION: `data/targeting/fixtures/band_09_result.csv — real WITec output, 10-cell subset, 663,179 bytes`
- Panel A row brackets: `row 0 — LABELS` · `row 1 — UNITS` · `rows 2+ — NUMERIC (col 0 = X axis)`
- Panel A sparkline label: `one column = one spectrum · 37 points across 10 cells · 1024 (n wavenumbers)`
- Panel A unit branch, upper arm: `nm → shift (cm⁻¹) = 1 × 10⁷ · (1/λ_laser (nm) − 1/λ (nm)), λ_laser from config (532 nm)` then, beneath: `522.8066082 nm → −330.54 cm⁻¹ (anti-Stokes) · axis −330.54 … 3806.31 cm⁻¹ · median step 3.988 cm⁻¹`
- Panel A unit branch, lower arm: `rel. 1/cm → passes through unchanged`
- Panel A chain, three chips in order: `c739_p0,15.4582,4097.4440` (gloss: `what the app exported — Name, X (µm), Y (µm), no header`) → `c780_p0--Spectrum--4055--Spec.Data 1` (gloss: `what WITec handed back — the column label`) → `cell 780 · sub-point 0` (gloss: `parse_point_name(), pointlist_results.py:34`)
- Panel A chain arrows: `strip --Spectrum--.*$` · `match c(\d+)_p(\d+)$ (anchored — a gate-group prefix survives)`
- Panel A name chips: `c780_p0 — cell` · `blank_003 — blank / negative control` · `cell_2671 — legacy form, still parsed`
- Panel B heading: `B · Area-scan map export — [Header] block, then [Data]` · sub-line: `Raman Single Cell Area Scan Huh7.csv — 117,391,258 bytes · 82 × 82 pixels · read by tools/ingest.py, not by a button`
- Panel B header table rows (`KEY` · `VALUE` · `UNIT` · `PARSED AS`): `SizeX` `82` `(n px)` `int` · `SizeY` `82` `(n px)` `int` · `SizeGraph` `1024` `(n wavenumbers)` `int` · `ScanWidth` `300` `(µm)` `float` · `ScanHeight` `300` `(µm)` `float` · `ScanOriginZ` `3.28999996185303` `(µm)` `float` · `XAxisUnit` `rel. 1/cm` `—` `str` · then `+ 5 more keys kept as raw strings`
- Panel B encoding chip: `ScanUnit = \xb5m` + gloss `micro sign, byte 0xB5 → UTF-8 would raise; both readers open latin-1 (raman_io.py:105)`
- Panel B pixel callout: `(0/0) → xy index (int32)` and the dimension line `3.659 µm/px — DERIVED as ScanWidth / SizeX, never read from the file`
- Panel C header row: `READER` · `RETURNS` · `SHAPE / DTYPE (verified)` · `REFUSES, LOUDLY`
- Panel C row 1: `pointlist_results.read_pointlist_result` | ▁ sparkline + `({point_name: spectrum}, wn)` | `37 named spectra · wn (1024,) float64 · CCD counts` | `✓ GUARD` `no point columns found in {file}` · `{file}: {n} data columns vs {m} labels`
- Panel C row 2: `raman_io.parse_witec_ascii` | `(spectra, wavenumbers, xy, header)` | `spectra (6724, 1024) float32 · wn (1024,) float64 · xy (6724, 2) int32` | `✓ GUARD` `'[Data]' marker not found in {file}` · `Pixel count mismatch: {n} data columns vs {m} column labels`
- Consequence line under Panel C, in `PROBLEM`: `without these, a column/label mismatch silently shifts every spectrum onto the wrong cell id`
- Bottom-left provenance, two ANNOTATION lines: `Format pinned against a real 469-point instrument export (2026-07-04); both readers covered by tests on real data, not synthetic arrays (src/test_band_fixture.py, src/raman/session/test_raman_io.py).` and `Instrument software: WITec Control, version [PLACEHOLDER — presenter to supply]. Excitation recorded by the instrument as 531.885 nm; the axis conversion uses the configured 532 nm, a constant +4.06 cm⁻¹ offset on nm-axis exports only.`
- Locator caption: `S14–S15 · ACQUIRE → RE-JOIN`
- Takeaway strip: `Every spectrum in this thesis enters as comma-separated ASCII text — two named readers pin that text to a declared contract, and a file that breaks the contract is refused, not guessed.`

**Deliberately omitted**

- The **merge** (`merge_band_results`, shared-axis assertion, per-cell mean over sub-points, first-wins dedup) — that is the next hop and F71 hop 6 / F19 S15 own it. This figure stops the instant the text becomes arrays.
- **Preprocessing** (despike → crop [370, 3100] cm⁻¹ → arPLS → Savitzky–Golay → L2) and the ingest choke-point — a different contract entirely, owned elsewhere.
- **`write_merged_npz` / `read_merged_npz`**, the session `.zip`, and the float32 storage decision — persistence, not ingestion.
- The **point-list writer** (`pointlist_export.py`, band file naming `band_{NN}_z{+dd.d}.csv`, the manifest sidecar) — F76 owns the planner and export; here the exported row appears only as the left end of the name chain, because that is what proves the loop closes.
- **`build_pixel_metadata` / `save_interim` / `load_interim`** and the parquet metadata table — downstream of the parse, and only the µm-derivation rule is load-bearing for this takeaway.
- The full 6,725-column width and all 1024 rows drawn to scale — three lines and an elision row make the point; §7 forbids spending the canvas on listing.
- Acquisition settings that live on the instrument (grating 300 g/mm, detector temperature, accumulations × integration time) — real and available in the raw notes file, but they belong to the Experiment section, not to a parser contract.
- Any `blank`/background-subtraction semantics beyond showing that `blank_003` is an accepted name form.

**Data / assets needed**

Fully schematic — every literal string, count, shape, dtype and axis value above was read directly from the repository on 2026-07-21 and needs no new measurement. Sources, all read-only: `data/targeting/fixtures/band_09_result.csv` + its `README.md`, `data/targeting/fixtures/point_list_band_09.csv`, `src/raman/session/testdata/pointlist_sample.csv`, `Single Cell Area Scan 5_26_26/Raman Single Cell Area Scan Huh7.csv` (+ its `… Notes.txt`), `src/raman/session/{raman_io.py,pointlist_results.py}`, `src/raman/targeting/{targeting_acquisition.py,targeting_window.py}`, `tools/ingest.py`, `configs/config.yaml`, `src/test_band_fixture.py`.

Two items the presenter must supply or strike:

1. **The instrument software name and version** that writes these files. The repo records `System ID: 100-1200-1488`, `Configuration: Raman CCD1` and `User Name: Witec` in the raw notes, but no product version anywhere — so the canvas reads `WITec Control, version [PLACEHOLDER — presenter to supply]`.
2. **The excitation-line footnote.** The instrument's own notes file records `Excitation Wavelength [nm]: 531.885`, while the nm→shift conversion uses the configured `laser_nm: 532`; the difference is a constant **+4.06 cm⁻¹** on any nm-axis export (≈ one detector step, since the median step is 3.988 cm⁻¹) and **zero** on the map export, whose axis is already `rel. 1/cm`. This is arithmetic on two verified repo values, not a measurement — the presenter should confirm which number WITec means by "excitation wavelength" before the line goes on a slide, and strike the footnote if it is not the true laser line.

Optional: if the presenter wants Panel A's file card to be a genuine screenshot rather than typeset text, a 300 ppi crop of the first three lines of `band_09_result.csv` opened in a plain text editor with no window chrome — but typeset mono is preferred here, because live text survives the vector export and a screenshot does not.

**Prompt for a graphics AI**

Draw a flat, 13.333 × 7.5 in light-background figure, no shadows, no gradients, no icons, no 3D. Title top-left in Inter 28 pt: "The raw instrument file, drawn: WITec ASCII text → two readers → typed arrays"; "SOFTWARE" and "G07" stacked top-right in grey #5B6572. Set all file text, column labels, regexes and error messages in JetBrains Mono; everything else in Inter; nothing below 13 pt.

Top-left panel A (about 7/12 of the width), labelled "A · Per-point band export — no markers, one column per acquired point": a light card (#F5F7FA fill, 1 px #C7CDD6 border, 4 px #3A3F45 left bar, the words "INSTRUMENT OUTPUT" small at its bottom-right) holding three numbered lines of monospace text — `X-Axis,c780_p0--Spectrum--4055--Spec.Data 1,c780_p1--Spectrum--4056--Spec.Data 1…`, `nm,CCD cts,CCD cts…`, ` 5.228066082E+02, 6.954000244E+02…` — and a fourth grey line "⋮ 1024 data rows × 38 columns". Bracket the three rows on the right with the labels LABELS, UNITS, NUMERIC. Beside the numeric row put a small green (#17A81A) 1.5 px squiggle labelled "one column = one spectrum". Below the card, a 2 px grey open-headed arrow forks into two labelled arms: "nm → shift (cm⁻¹) = 1×10⁷·(1/λ_laser − 1/λ)" and "rel. 1/cm → passes through unchanged". Below that, three chips joined left to right by grey arrows carrying "strip --Spectrum--.*$" and "match c(\d+)_p(\d+)$": `c739_p0,15.4582,4097.4440` → `c780_p0--Spectrum--4055--Spec.Data 1` → "cell 780 · sub-point 0".

Top-right panel B (about 5/12 of the width), labelled "B · Area-scan map export — [Header] block, then [Data]": a small four-column table of header keys (SizeX 82, SizeY 82, SizeGraph 1024, ScanWidth 300 µm, ScanHeight 300 µm, ScanOriginZ 3.28999996185303 µm, XAxisUnit rel. 1/cm) with hairline row rules only, then a second instrument card holding two monospace lines (`X-Axis,Raman Single Cell Area Scan Huh7(0/0),…` and `rel. 1/cm,CCD cts,…`) and a grey arrow from the `(0/0)` token to a tiny 3 × 3 dot lattice labelled "3.659 µm/px — derived as ScanWidth / SizeX".

Bottom panel C, full width, labelled "C": a four-column table with the headers READER · RETURNS · SHAPE / DTYPE (verified) · REFUSES, LOUDLY and two rows — `pointlist_results.read_pointlist_result` returning "({point_name: spectrum}, wn)" at "37 named spectra · wn (1024,) float64", and `raman_io.parse_witec_ascii` returning "(spectra, wavenumbers, xy, header)" at "spectra (6724, 1024) float32 · xy (6724, 2) int32". In the last column of each row put a small teal (#0F766E) rounded square with a white ✓ and the word GUARD, followed by the literal error strings. Under the table, one crimson (#C0392B) sentence: "without these, a column/label mismatch silently shifts every spectrum onto the wrong cell id". Bottom-right, an 18-segment mini rail with segments 14 and 15 filled #46618C and the caption "S14–S15 · ACQUIRE → RE-JOIN". Bottom full-width strip: a 3 px #46618C left rule and the sentence "Every spectrum in this thesis enters as comma-separated ASCII text — two named readers pin that text to a declared contract, and a file that breaks the contract is refused, not guessed."

---

### G08 — Format evolution: one integer, a migration chain that is still a comment, and the zarr cutover

**Section:** Software · **Priority:** core · **Type:** three-panel: a two-lane version rail across the top (built vs specified-not-built hops), a read-gate decision panel bottom-left, a "2026 file / 2027 app" consequence ledger bottom-right

**Why this figure exists**

F77 shows the session `.zip` as a static object — what is inside it and how it is committed without a crash destroying the previous copy. It deliberately does not answer the question that follows it: *what happens to that file next year?* These session bundles are the only copies of scarce single-coverslip data. A coverslip is glued into a well, measured once, and cannot be re-measured after the plate is gone; the archived session is the record. So "a 2026 session opened by the 2027 app" is not an implementation detail, it is a data-custody answer, and right now it rests on one integer, one string comparison, and one warning that still lets the load proceed.

The figure also makes an honest architectural claim the deck otherwise cannot make. The code's own comment at `session_io.py:28–29` says a real migration chain *would* branch there once the layout changes — it has not been written. Meanwhile `session_zarr.py` is the declared successor, carries its own independent `schema_version`, and has zero production callers. Two version numbers exist in two namespaces; zero version-gated migrations exist. Showing that plainly is what earns the audience's trust when the next slide asks them to believe a five-year dataset.

And it surfaces the hazard that the version number does not even address: the analysis matrix `X` is **not stored**. It is recomputed on every load from the raw inputs plus the *current* preprocessing config. A future app can read every byte of a 2026 session correctly and still show different numbers — and the manifest records no app version, no git commit, and no preprocessing parameters that would let anyone notice.

**The one takeaway**

*Forward-compatibility today is one integer and a warning that still lets the load continue — the migration chain the code promises is a comment, its successor format has zero production callers, and the numbers themselves are recomputed on load from a config the file never recorded.*

**What it must show**

**Panel A — two version namespaces, and which hops are actually built.** A two-lane horizontal rail. All facts verified in the repo on 2026-07-20.

- **Upper lane, `.zip` bundle / manifest namespace.** Nodes `v1 · v2 · v3 · v4`.
  - `v3` is current and is the only node drawn as BUILT. Written from `_SESSION_SCHEMA_VERSION = 3` (`targeting_common.py:41`) into `manifest["schema_version"]` (`targeting_session.py:239`); read against `_KNOWN_SCHEMA_VERSION = 3` (`session_io.py:30`).
  - `v3`'s meaning is on the record: sessions became self-contained — the original FL tiff plus its filename and SHA-256 in the manifest, alongside the brightfield, plus the display block (`RESEARCH_NOTEBOOK.md`, entry `2026-06-23 — FL display layer, per-image brightness/contrast, self-contained sessions, in-Explore gate overlay`, §3 "Self-contained, auditable sessions (schema v3)").
  - **`v1` and `v2` are drawn as unlabelled grey nodes with the caption `[PLACEHOLDER — presenter to supply]`.** What those versions meant is not recoverable from this repository — the backup repo's initial commit already carries version 3, and `git log -S"_SESSION_SCHEMA_VERSION = "` returns only refactor moves.
  - **`v4` is drawn struck out.** It was fully specified — bump `_SESSION_SCHEMA_VERSION = 4` and add a read gate so the FL-identity migration runs only below v4 (`docs/superpowers/plans/2026-07-08-fl-channel-stable-id.md`, tasks 3.3 and 3.5) — then explicitly cancelled: the zarr-to-plate bridge lists "A3 — session-format v4 migrate-on-read gate" as **Superseded**, with the instruction "Don't build the .zip v4 gate" (`docs/superpowers/specs/2026-07-15-zarr-to-plate-bridge-design.md`, table row A3).
- **Lower lane, `.rmz` zarr store namespace.** Nodes `v1 · v2 · v3`, all SPECIFIED, NOT BUILT.
  - `session_zarr.SCHEMA_VERSION = 1` (`session_zarr.py:36`), stamped into `root.attrs["schema_version"]` at three writer sites (`:88` dataset, `:236` rasters, `:311` config).
  - The nesting the versions encode: `.rmz` well store (v1) → `.rmzx` experiment index (v2) → `.rmzp` project index (v3); "a v1 `.rmz` written by the zarr transition is a *complete well store*" — the plate adds levels above it and columns inside `obs/`, never a restructure (bridge design §B.1, §B.2).
  - v1→v2 is additive by design: `obs/batch_id`, `band_results/point_xy`, `band_results/point_region`, per-cell metadata columns `obs/<field>`, predicted-stain columns `obs/pred_<stain>` — an old v1 store opens under v2 unchanged and the migration supplies defaults (bridge §B.2).
- **The two namespaces are deliberately separate**, and the plan says so: the bundle carries the *manifest's* 3; the zarr store's `SCHEMA_VERSION` (1) drives only `migrate_zarr` (`docs/superpowers/plans/2026-07-15-zarr-transition-plan.md`, task Z1.4 and review item P2).
- **Between the lanes: the cutover arrow.** `.zip` **import stays working permanently** (transition plan Z6.1); the flip of the default save format to `.rmz` is Z6, unbuilt. Draw the import arrow solid (it is the retained path) and the default-flip arrow dashed/hatched.
- **The three named migration hooks, and their real status:**
  - `migrate_zarr(root, from=1)` — **does not exist.** `grep -rn "migrate_zarr" src/` returns nothing.
  - `migrate_bundle(bundle, from_manifest_version)` — **does not exist.** Specified as task Z1.5 (gap 9) to up-migrate a legacy `.zip` bundle before it is written as a store. `grep` returns nothing.
  - `fl_channels.migrate_fl_identity` (`fl_channels.py:324`) — **the one migration that is actually built**, and it is *not* a version hop. It is called unconditionally on every load: on per-cell FL readouts (`targeting_session.py:692, :699`) and on the gates dict (`:732`). Version-blind and idempotent, exactly because the version gate that would have scoped it was deferred: the plan records "migration is currently unconditional but idempotent". It maps a name-keyed FL dict to stable channel ids by exact name → `ch<N>` → single-channel fallback, and reports unmapped keys rather than dropping them silently. Draw it as a small BUILT chip hanging *below* the rail, connected to no version node — that visual orphan is the point.

**Panel B — what the code actually does with the number.** The entire version logic is one comparison; render it as a gate with three arms.

- The gate: `sv > _KNOWN_SCHEMA_VERSION ?` — the literal condition is `if isinstance(_sv, int) and _sv > _KNOWN_SCHEMA_VERSION:` (`session_io.py:643`). This is the **only** version comparison in the read path.
- **Arm 1 — newer file (forward-incompatible):** appends to `bundle["warnings"]` and logs a warning — `session schema v{sv} is newer than this app (v3); some data may not load — update the app to read it fully` (`session_io.py:644–645`) — surfaced to the user as an orange log line (`targeting_session.py:1189–1192`) — **and then the load proceeds**. Draw the detection as a `FIX` chip (`GUARD · detects`) immediately followed by an OPEN problem badge (`…and loads anyway`). Both, adjacent. That pairing is the honest encoding.
- **Arm 2 — same version:** loads silently. Unremarkable, drawn thin.
- **Arm 3 — older, missing, or non-integer version: there is no arm.** Nothing branches. The bundle is read best-effort because every sub-dataset is already optional and guarded, which means an absent member and a member the future layout renamed are indistinguishable — both silently become "not present". Draw this as a dangling stub arrow ending in a `PROBLEM` `✕` labelled `no branch exists`.
- **The comment that is this whole figure**, quoted once, in mono, attributed to `session_io.py:28–29`: "a real migration chain would branch here on version once the layout changes".
- **Test coverage, exactly two tests** (`test_session_io.py:259` and `:267`): `test_read_session_records_current_schema_without_warning` (v3 → `warnings == []`) and `test_read_session_warns_on_newer_schema` (v99 → flagged, `"newer than this app"`). There is no third test for an older-version load, because there is no code path for it to exercise.
- Scale context, one ANNOTATION line: `session_io.py` is 1,059 lines and hands the bundle to 13 `_restore_*(bundle, manifest, names, path)` methods in `targeting_session.py` — the format swap is designed as a dispatch at two choke-points that leaves all of them unchanged (transition plan, Architecture).

**Panel C — a 2026 session, opened by the 2027 app: what is protected and what is not.** A consequence ledger, four rows, each with a status badge in the right-hand column.

1. **The bytes survive.** BUILT. The write path is genuinely hardened: hash-gated copy-forward, `tmp` → CRC `testzip()` verify → atomic `os.replace`, plus a `ConcurrentWriteError` revision guard (`session_incremental.py`, 158 lines). One line, in `FIX`: `the write path is hardened; the read path is versioned by one integer`.
2. **A newer file still loads.** OPEN. Designed and not built: gap 12 of the transition plan requires that "a store whose schema is **newer than the app** hard-refuses to load (not a warning)", plus keeping the original as `.bak` on the first `.zip → .rmz` upgrade (never overwrite in place) and a documented downgrade / export-to-`.zip` path one version back.
3. **An older file loads with no migration.** OPEN. `migrate_zarr` v1→v2 is specified with an equivalence gate — write a v1 store, migrate, assert the rebuilt art (`X`, `ids`, `point_spectra`, `gate_group`) is bit-identical and `validate_or_raise` passes (gap 10) — and does not exist.
4. **The numbers are recomputed, not read.** OPEN, and the heaviest row. `X` is not persisted: the session stores the raw inputs, and the analysis matrix is rebuilt on every load from `band_results` + `labels` + `subtract_background` + the excluded ids + FL + **the preprocessor config** + `um_per_px`, through `analysis_ingest.build_art_from_merged` (transition plan, Architecture; review finding P0-1: "Bundle-equal cannot prove identical science"). And the manifest cannot say which build produced the original: it carries `app`, `created`, `schema_version` and **no app version, no git commit, and no preprocessing parameters** (`docs/CODEBASE_HEALTH.md` P3, flagged *high for the paper*; `docs/planning/refactor/SESSION_LOG.md:248`). Consequence line, in `PROBLEM`: `a future app can read every byte correctly and still print different numbers`.
- A closing `FIX`-outlined note, because the design does answer this: the transition's correctness criterion is deliberately not file equality but **art-and-stat identity** — build the art from both formats and assert `X`, `ids`, `point_spectra`, `gate_group`, `fl`, `area` bit-identical, then match one Group-Stats permutation result bit-for-bit (transition plan invariant 2, phase Z2). Status: SPECIFIED, NOT BUILT.

**Layout**

13.333 × 7.5 in. Title band 0.45–1.20 in; body 1.30–5.95 in; locator inset 6.03–6.55 in; takeaway strip from 6.65 in.

- **Panel A — full width, top.** x = 0.55–12.78 in, y = 1.30–3.34 in (≈40 % of body area). `PANEL` fill, 1 px `RULE` border, 4 px `SOFTWARE` left accent bar; inner padding 0.18 in.
  - A 1.05 in lane-name gutter at the left (x = 0.73–1.78), two names right-aligned in LABEL caps +40/1000: `.zip MANIFEST` (upper) and `.rmz STORE` (lower).
  - Two horizontal rails at y = 2.02 and y = 2.86, drawn as 1 px `RULE` baselines. Version nodes are 0.62 × 0.42 in rectangles centred on the rail, spaced 1.55 in apart from x = 2.05. Upper lane: `v1`, `v2`, `v3`, `v4`. Lower lane: `v1`, `v2`, `v3`, offset 0.30 in right so the two lanes do not read as columns of one table.
  - Each node carries a 4 px BUILD-STATUS stripe along its bottom edge (§6.11): solid `SOFTWARE` on `.zip v3` only; vertical-hatched `NEUTRAL-3` on `.rmz v1/v2/v3` and on `.zip v1/v2`; `.zip v4` additionally struck through corner-to-corner with a 2 px `PROBLEM` line.
  - Node sub-captions in ANNOTATION beneath each node, 0.62 in wide, max two lines: `current`, `[PLACEHOLDER — presenter to supply]`, `SUPERSEDED`, `well store`, `+ experiment index`, `+ project index`.
  - Between the lanes, at x ≈ 8.4 in, two vertical arrows: a 2 px solid `INK-2` dataflow arrow upward-to-downward labelled `.zip import — retained permanently`, and a 2 px dashed `NEUTRAL-3` arrow labelled `default save flips to .rmz — Z6, not built`.
  - The orphan chip: a 1.55 × 0.44 in `PANEL` box with a `FIX` 4 px left bar hanging at y = 3.34's inner edge below the upper rail at x ≈ 3.6 in, connected to the rail by a 1 px dotted `RULE` leader that touches **no node**. Text: `migrate_fl_identity — BUILT, version-blind`.
- **Panel B — bottom-left, columns 1–5.** x = 0.55–4.85 in, y = 3.60–5.95 in (≈24 %). A `GATE` diamond 0.55 in across at the top-left, three arms:
  - right arm (solid `INK`, `PASS`) into a 1.90 × 0.50 in box `same version → load`;
  - upper-right arm into a two-box sequence `warn` → `load anyway`, with a 0.26 in `FIX` badge above the first and a 0.26 in OPEN badge (PANEL fill, 1.5 px `PROBLEM` outline) above the second;
  - downward arm: a 2 px `PROBLEM` dashed stub, 0.55 in long, ending in a `✕`, labelled `older / missing → no branch exists`.
  - Beneath, a 4.00 × 0.60 in mono quotation block, `PANEL` fill, 1 px `RULE` border, holding the single code comment line and its attribution.
  - Beneath that, one ANNOTATION line for the two-test coverage.
- **Panel C — bottom-right, columns 6–12.** x = 5.15–12.78 in, y = 3.60–5.95 in (≈32 %). Four rows, 0.44 in tall, 0.10 in apart, each a full-width three-cell strip: a 3.6 in claim cell (LABEL), a 3.0 in consequence cell (ANNOTATION, `INK-2`, or `PROBLEM` on row 4), and a 0.90 in right-flush status badge. A 1 px `RULE` hairline between rows. Row 1 badge `FIX`+`✓ BUILT`; rows 2–4 OPEN badges. Beneath the table, a 7.4 × 0.40 in note strip with a 1.5 px `FIX` outline (not fill) carrying the art-and-stat criterion and its `SPECIFIED, NOT BUILT` status word in ANNOTATION caps at bottom-right.
- **Locator inset** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at 6.55 in. This overlaps Panel C's footprint horizontally, so Panel C's bottom edge is held at 5.95 in and nothing enters the strip.
- Reading order: A (which versions exist and which hops are real) → B (what the code does with the number) → C (what that means for a file opened next year). Canvas share: A ≈ 40 %, B ≈ 24 %, C ≈ 32 %, chrome ≈ 4 %.

**Color & style application**

- `SOFTWARE` `#46618C` is the format machinery: the 4 px accent bar on all three panels, the version-node strokes, the BUILT status stripe, and the active locator segments. This is pure, Qt-free code — **no `UI-LAYER` hue appears anywhere on this canvas**.
- Build status is carried by §6.11's stripe vocabulary, never by hue alone: solid `SOFTWARE` = BUILT · vertical-hatched `NEUTRAL-3` `#98A1AC` = SPECIFIED, NOT BUILT. Every not-built object also carries a dashed 1.5 px border and its status word in ANNOTATION caps, so the distinction survives greyscale and the hatch angle rule (vertical = planned/not-built) is respected.
- `PROBLEM` `#C0392B` appears only as: the strike-through on `v4`, the dashed stub arrow with its `✕` in Panel B, the three OPEN badge outlines, and the row-4 consequence text. Badges and struck-out paths only — never a same-shape sibling of another mark.
- `FIX` `#0F766E` appears only as filled chips containing `✓` (the newer-file detector; the `migrate_fl_identity` orphan chip; row 1's BUILT badge) and as the 1.5 px outline of the closing note strip. It never fills an area that could read as a mask.
- **No `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE` or `NUCLEUS` on this canvas.** Nothing here is a physical object; the payload is named in mono type (`band_results.npz`, `bf.png`, `fl_gates.json`) rather than drawn as a sparkline or a fluorescence tile. This is deliberate: with no green present, the crimson objects have no deuteranopia sibling to be confused with.
- `NEUTRAL-1..4` carries the non-semantic ladder: rail baselines and node fills for the unbuilt versions, value-ordered, each also differentiated by hatch and by its printed status word.
- Motifs reused verbatim: architecture layer-block with BUILD-STATUS stripe (§6.11) for the version nodes and the panels; gate/reject diamond (§6.10) in Panel B; problem and fix badges (§6.8, §6.9); dataflow vs causality arrows (§6.7) — dataflow for the format-cutover arrows with the artifact name riding them, causality nowhere on this canvas.
- Type: Inter throughout; JetBrains Mono for every literal machine string — `schema_version`, `_KNOWN_SCHEMA_VERSION`, `_SESSION_SCHEMA_VERSION`, `SCHEMA_VERSION`, `migrate_zarr`, `migrate_bundle`, `migrate_fl_identity`, `session_io.py`, `session_zarr.py`, `.rmz`, `.rmzx`, `.rmzp`, `obs/batch_id` — at the same size as its surrounding step. Nothing below 13 pt.
- Dominant semantic colour of the figure is `PROBLEM` (the finding is an absence), so the takeaway strip's 3 px left rule is `PROBLEM` `#C0392B`.

**Annotations & callouts**

- Title: `Format evolution: one integer, a migration chain that is still a comment, and the zarr cutover`
- Section tag (right, ANNOTATION caps): `SOFTWARE` · Figure ID: `F##` — assign on insertion into the deck
- Panel A head: `A  Two version namespaces · one built hop` · sub-line: `manifest schema_version (3) and zarr store SCHEMA_VERSION (1) are separate by design`
- Upper-lane node captions: `v1 [PLACEHOLDER — presenter to supply]` · `v2 [PLACEHOLDER — presenter to supply]` · `v3 current — self-contained: FL tiff + sha256 + display block (2026-06-23)` · `v4 SUPERSEDED — "Don't build the .zip v4 gate"`
- Lower-lane node captions: `v1 .rmz well store — SCHEMA_VERSION = 1, zero production callers` · `v2 .rmzx experiment index — additive obs columns` · `v3 .rmzp project index`
- Cutover arrows: `.zip import — retained permanently (Z6.1)` · `default save flips to .rmz — Z6, not built`
- Orphan chip: `migrate_fl_identity — BUILT, but version-blind: it runs on every load, gated by nothing`
- Panel A footnote (ANNOTATION, `INK-2`): `migrate_zarr and migrate_bundle are named in the plans and absent from src/ — grep returns nothing.`
- Panel B head: `B  The entire version logic` · sub-line: `session_io.py:643 — one comparison, three outcomes, two of them unwritten`
- Gate text: `schema_version > 3 ?`
- Arms: `PASS → same version, load` · `NEWER → warn` → `…and load anyway` · `REJECT → older / missing: no branch exists`
- Badges: `✓ GUARD · forward-incompatible load is detected` · `! OPEN · detection does not stop the load`
- Warning string, mono, ANNOTATION: `session schema v{sv} is newer than this app (v3); some data may not load` *(surfaced orange to the user)*
- Quotation block, mono, with attribution: `"a real migration chain would branch here on version once the layout changes"` — `session_io.py:28–29`
- Panel B footnote: `Two tests pin this behaviour (v3 → no warning; v99 → flagged). There is no third: there is no older-version path to test.`
- Panel C head: `C  A 2026 session, opened by the 2027 app` · sub-line: `what is protected, and what is not`
- Row 1: `The bytes survive` / `hash-gated copy-forward → CRC verify → atomic os.replace; concurrent-write guard` / `✓ BUILT`
- Row 2: `A newer file still loads` / `designed: hard-refuse, not warn; keep the original as .bak; a documented one-version downgrade path` / `! OPEN`
- Row 3: `An older file loads with no migration` / `migrate_zarr v1→v2 is specified with a bit-identical-art equivalence gate — and does not exist` / `! OPEN`
- Row 4: `The numbers are recomputed, not read` / `X is never stored; it is rebuilt on load from band_results + labels + excluded ids + FL + the preprocessing config — and the manifest records no app version, no git commit, no preprocessing parameters` / `! OPEN`
- Row 4 consequence line, `PROBLEM`, LABEL weight: `a future app can read every byte correctly and still print different numbers`
- Closing note strip: `The transition's correctness test is not file equality — it is art-and-stat identity: X, ids, point_spectra, gate_group, fl, area bit-identical, and one permutation result matching bit-for-bit.` + `SPECIFIED, NOT BUILT`
- Locator caption: `S01–S18 · ALL PHASES` (matching F77 — the session bundle is written and re-read at every stage)
- Takeaway strip: `Forward-compatibility is one integer and a warning that still lets the load continue — the migration chain is a comment, its successor format has zero production callers, and X is recomputed on load from a config the file never recorded.`

**Deliberately omitted**

- The contents of the session `.zip` — the 29 member names, the compression badges, the commit rail. F77 owns all of it; this figure shows only the version stamp on it.
- The zarr store's internal layout (`analysis/X`, CSR-flattened `point_spectra`, chunking, sharding, zstd) and the Z0–Z6 phase breakdown. The rail shows *which* versions exist, not how a store is built.
- The three zarr P0 review findings (bundle-equality, lossy decoded images, atomicity-before-wiring) beyond the one that bears on version evolution (P0-1, row 4). The others belong with the zarr transition figure.
- The 337 GB scratch-extract incident and the session-scratch lifetime rules — a different figure's subject.
- The `revision` field and `ConcurrentWriteError` mechanics: `revision` is a *concurrency* counter, not a *format* version, and conflating them on a version rail would be actively misleading. It appears in Panel C row 1 as one clause and nowhere else.
- The plate/ML program's Phase-0 challenge table (A0–A13) and the critical-path diagram — planning-section material.
- Every `_restore_*` method name; the count alone carries the scale point.

**Data / assets needed**

None — fully schematic; every version number, constant, file path, message string, and status claim above was read out of the repository. Sources, all read-only on 2026-07-20: `src/raman/session/session_io.py` (`:26–30` comment + `_KNOWN_SCHEMA_VERSION`, `:641–647` the read gate), `src/raman/session/session_zarr.py` (`:36`, `:88`, `:236`, `:311`), `src/raman/targeting/targeting_common.py:41`, `src/raman/targeting/targeting_session.py` (`:239` manifest write, `:692/:699/:732` the FL migration calls, `:1189–1192` warning surfacing), `src/raman/imaging/fl_channels.py:324`, `src/raman/session/test_session_io.py:259, :267`, `src/raman/session/session_incremental.py`, `docs/ZARR_MIGRATION.md`, `docs/superpowers/plans/2026-07-15-zarr-transition-plan.md`, `docs/superpowers/specs/2026-07-15-zarr-to-plate-bridge-design.md`, `docs/superpowers/plans/2026-07-08-fl-channel-stable-id.md`, `docs/superpowers/specs/2026-07-08-fl-channel-stable-id-design.md`, `docs/CODEBASE_HEALTH.md`, `docs/planning/refactor/SESSION_LOG.md`, `docs/planning/REFACTORING_PLAN.md`, `RESEARCH_NOTEBOOK.md` (2026-06-23 schema-v3 entry).

Two items the presenter must supply or accept as blank: **what schema `v1` and `v2` meant** — unrecoverable here, the backup repo's initial commit already carries v3 — and, if a live figure is wanted for how many archived sessions currently sit at v3 versus anything older, a count from Herb's own session directory (`python -c "import zipfile,json,glob;print([json.loads(zipfile.ZipFile(p).read('manifest.json'))['schema_version'] for p in glob.glob(r'<sessions>/*.zip')])"`). Both are drawn as `[PLACEHOLDER — presenter to supply]` in ANNOTATION `INK-2` unless supplied. Line counts and line numbers verified 2026-07-20 and will drift: `session_io.py` 1,059 · `session_zarr.py` 331 · `session_incremental.py` 158 · 13 `_restore_*(bundle, manifest, names, path)` methods.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light-background (`#FFFFFF`) technical slide, Inter type, machine strings in JetBrains Mono, no shadows, no gradients, no 3D, no rounded elevated cards. Title top-left at 28 pt: "Format evolution: one integer, a migration chain that is still a comment, and the zarr cutover"; "SOFTWARE" and the figure ID top-right in grey `#5B6572`.

Top panel, full width: a `#F5F7FA` box with a 1 px `#C7CDD6` border and a 4 px `#46618C` left bar, containing two horizontal version rails. Left gutter labels in small caps: ".zip MANIFEST" above, ".rmz STORE" below. Upper rail: four small rectangles labelled v1, v2, v3, v4. Only v3 is solid — `#F5F7FA` fill, `#46618C` border, a 4 px solid `#46618C` stripe along its bottom edge and the caption "current — self-contained: FL tiff + sha256 + display block". v1 and v2 are grey, vertical-hatched, dashed-bordered, captioned "[PLACEHOLDER — presenter to supply]". v4 is grey, vertical-hatched, dashed, and struck corner-to-corner with a 2 px crimson `#C0392B` line, captioned "SUPERSEDED — Don't build the .zip v4 gate". Lower rail: three rectangles v1, v2, v3, all grey vertical-hatched with dashed borders and the caption word "SPECIFIED, NOT BUILT", labelled ".rmz well store", ".rmzx experiment index", ".rmzp project index". Between the rails, one solid grey arrow labelled ".zip import — retained permanently" and one dashed grey arrow labelled "default save flips to .rmz — not built". Hanging below the upper rail on a dotted leader that touches no node, a small box with a 4 px teal `#0F766E` left bar reading "migrate_fl_identity — BUILT, version-blind".

Bottom-left panel: a diamond gate labelled "schema_version > 3 ?" with three exits — right, solid dark arrow to "same version, load"; upper right, to "warn" then "…and load anyway", with a small teal `#0F766E` check badge over the first and a white badge with a crimson outline and "!" over the second; downward, a short dashed crimson arrow ending in a ✕ labelled "older / missing → no branch exists". Beneath it, a bordered monospace quotation block: "a real migration chain would branch here on version once the layout changes" — session_io.py:28–29.

Bottom-right panel: a four-row ledger, each row a claim on the left, a consequence in grey in the middle, and a right-flush status badge — row 1 teal "✓ BUILT" ("The bytes survive"), rows 2–4 white-with-crimson-outline "! OPEN" ("A newer file still loads", "An older file loads with no migration", "The numbers are recomputed, not read"). Row 4's consequence text is crimson: "a future app can read every byte correctly and still print different numbers". Below the rows, a strip outlined 1.5 px teal, not filled, ending in the small caps words "SPECIFIED, NOT BUILT".

Bottom-right above the takeaway, an 18-segment grey mini rail with a caption. Full-width bottom strip with a 3 px crimson `#C0392B` left rule and one 20 pt sentence.

---

### G13 — The application, as it actually renders: segmentation, gate, results

**Section:** Software · **Priority:** core · **Type:** Annotated screenshot triptych (real captures, deck-drawn callouts)

**Why this figure exists**
Thirteen software figures in this deck argue about layer boundaries, Qt-free choke-points, build-status stripes and provenance without once showing the thing being argued about. Raman Explorer is a real, running napari/PySide6 desktop application and one of the thesis deliverables; a committee that never sees it has to take the architecture diagrams on faith, which is exactly the "architecture astronomy" reading an external reviewer flagged. This figure rescues the whole Software block by putting one verifiable artifact underneath it — three panels captured from a real session bundle by the repo's own deterministic offscreen harness, not by alt-tabbing and pressing PrtScn. It is also the deck's first sight of a measured mean spectrum and a real segmented brightfield mosaic, so it partly discharges the "all schematics, no data" complaint on its own.

**The one takeaway**
*The architecture figures describe a program that runs: here it is, segmenting, gating and reporting on a real session.*

**What it must show**
- **Panel A — Targeting Setup, segmentation overlay.** The real brightfield mosaic of a coverslip well with Cellpose outlines and centroids drawn over it, plus the left control column. Verified control labels present in the current build (`src/raman/targeting/targeting_window.py`): group boxes `Load Bright Field Image`, `Load Fluorescence Channel Image`, `Display`, `Pipeline Parameters`, `Segment Cells`, `Segment Nuclei (Brightfield, aiSEGcell)`, `Landmarks: Pixel ↔ WITec Stage Coordinates (in µm)`, `Collection Coverage`, `Focal Z-Banding`, `Export WITec Coordinates`. Buttons/checkboxes to be legible: `Segment Cells`, `Show cell outlines`, `Exclude cells (click to remove artifacts)`, `Compute Per-Cell Readouts`, `Load Band Result`. (The plural `Load Band Results` and `Load Raman Scan File` were removed 2026-07-22 — do not draw them.)
- The overlay's own colour meanings, from `targeting_window.py:1238` tooltip and `targeting_display.py`: yellow = Cellpose cell boundaries, green dots = centroids, purple = manually excluded cells, cyan = hand-drawn nuclei / per-cell sample points. Landmark markers and the blanks squares also appear.
- The session-derived status strings that render live in that panel, e.g. `✓ Readout Computed: 6422 Cells` — reproduce whatever the capture prints, do not retype the number from this brief if the presenter's bundle differs.
- **Panel B — Explore, the gating dot plot.** The `Two-Band Scatter` (`explore_window.py:2156`) with one dot per in-scan cell, axes `Mean Intensity in Band A` (x) and `Mean Intensity in Band B` (y), the `Bands (cm⁻¹)` group with `Band A:  center` = 1440 and `Band B:  center` = 2900 (both ± 50), and the gating row `Polygon Gate` · `Clear Gate` · `Name This Group` · `Reset Groups` · `Clear Selection`. Header reads `Explore — targeted Raman`; the counts label reads `Cells imaged: … · Cell spectra: …` (`explore_window.py:487`).
- **Alternative for Panel B if the presenter prefers the FL gate:** the cells-mode dot plot, x = `Cell Area (µm²)`, y = `Fluorescence: <channel>`, with the draggable orange threshold line and the `Fluorescence Gate` group (`Channel:`, `negative`/`positive` name fields, `exclude` / `target` checkboxes). This mode renders only when the session carries segmentation + FL readouts and **no** band results (`_maybe_autobuild`, `explore_window.py:1849`). Which of the four bundles in `data/targeting/sessions/` is in that state is **[PLACEHOLDER — presenter to supply]**.
- **Panel C — Results → Band Assignments.** The session mean spectrum with cited literature band overlays plus the linked, filterable table, captured by a scenario that hard-fails if the table does not populate. Results tab strip, in real order (`src/raman/analysis/analysis_panel.py:74–91`): `Ask` · `Clustering` · `Heatmap` · `Group Stats` · `Band Assignments` · `Field Reconstruction` · `Shape Clusters`.
- **A menu-bar strip** across the top of the body, showing the real mode actions in real order: `File` · `Experiment` · `Targeting Setup` · `Explore` · `Results` · `Help` (`napari_explorer.py:1105–1123`). Note for the deck: the catalog's older note says the menubar is File/Targeting Setup/Explore/Results/Help — **`Experiment` has since been added**, and File is napari's own menu, which now also carries Save/Load Session.
- **Provenance line** naming the session bundle, the harness, and the capture size actually recorded — 2564 × 1479 px per `out/gui_final/report.md`.

**Layout**
Twelve-column body, 1.30–6.55 in. A full-width menu-bar strip sits at the very top of the body, 0.34 in tall, spanning columns 1–12: the real captured menubar crop, 1 px `RULE` border, with the six mode names legible; the active mode (`Targeting Setup`) is the one the app styles as active — leave that styling exactly as captured.

Below it, three panels in a 5 + 3.5 + 3.5 column split with 0.30 in gutters, tops aligned at 1.78 in, bottoms at 5.55 in.

- **A** (columns 1–5, ≈4.0 in wide): the Targeting Setup capture, cropped so the left control column keeps its full width and the mosaic fills the rest. If the mosaic must be trimmed, trim from the right, never crop the control column out.
- **B** (columns 6–8.5, ≈2.9 in): the Explore capture cropped to the **right-hand control/plot column only** (the panel's left half is the BF view and is not the subject here). Crop from the `Explore — targeted Raman` header down through `Clear Selection`.
- **C** (columns 9–12, ≈2.9 in): the Results capture cropped to the tab strip plus the Band Assignments plot + table.

Each panel has its letter `A` / `B` / `C` at HEAD 600 outside the top-left corner, and a one-line LABEL-weight panel head above the image: `A  Targeting Setup — segment`, `B  Explore — gate`, `C  Results — report`.

Callouts hang **below** each panel in a 0.55 in band (5.60–6.15 in), each a short LABEL line with a 1 px `INK-2` leader to the control it names. Two callouts per panel, six total. No callout may overlap the screenshot.

Provenance footnote in ANNOTATION `INK-2` on one line at y = 6.20 in, left margin.

Locator inset bottom-right per §5. No plotted axes are authored in this figure — every axis visible is inside a raster and keeps the app's own rendering.

**Color & style application**
- Screenshots are **raster evidence and are never recoloured, inverted, or restyled**, in either the light or the dark export. Each gets a 1 px `RULE` border (`#C7CDD6` light / `#39414B` dark) so it does not float on the dark field. The app's own greys, its orange threshold line, and the Ask tab's green/red/blue significance legend all stay as the program draws them — that is the point of the figure.
- Deck-drawn chrome only: `PAPER` canvas, `PANEL` fill behind each panel head, `RULE` hairlines, `INK` for panel letters and callout text, `INK-2` for leader lines, the provenance footnote and units.
- Callout leader dots take a semantic hue **only** where the control they point at is a semantic object: `CELL-EDGE` `#E8B10A` for the `Show cell outlines` callout (cell-boundary stroke, its one licensed meaning); `EXCLUDED` `#98A1AC` with 45° hatch and an `✕` for the `Exclude cells` callout; `FL1` `#2E74D9` for `Compute Per-Cell Readouts`; `RAMAN-532` `#17A81A` for the mean-spectrum callout in Panel C. The remaining two callouts (`Polygon Gate`, tab strip) use plain `INK-2` dots — they are software controls, not physical objects, and get no hue.
- Takeaway strip left rule in `SOFTWARE` `#46618C` (this is a Software-section figure).
- Locator inset: active run filled `SOFTWARE` `#46618C`, inactive segments `NEUTRAL-1` `#DDE1E7`.
- Motifs reused: architecture layer-block styling is **not** used here (no BUILD-STATUS stripe — everything shown is built and running). Type: Inter throughout; JetBrains Mono only for the capture command and file names in the provenance line.

**Annotations & callouts**
Title: `The application, as it actually renders: segmentation, gate, results`
Section tag (right): `SOFTWARE` · Figure ID: `G13`

Panel heads:
- `A  Targeting Setup — segment`
- `B  Explore — gate`
- `C  Results — report`

Menu-bar strip label (ANNOTATION, `INK-2`, left of the strip): `Mode bar (as captured)`

Callouts, verbatim:
- A1 — `"Segment Cells" runs Cellpose on the loaded brightfield; "Show cell outlines" draws the yellow boundaries and green centroids.`
- A2 — `"Exclude cells (click to remove artifacts)" — a purple click writes an audit-log row and drops that cell from every downstream analysis.`
- B1 — `"Two-Band Scatter": one dot per imaged cell, axes Mean Intensity in Band A / Band B, from the "Bands (cm⁻¹)" spinners.`
- B2 — `"Polygon Gate" → "Name This Group": the gate is the selection; named groups are what the statistics tabs compare.`
- C1 — `Session mean spectrum, Raman shift (cm⁻¹), with cited literature band overlays.`
- C2 — `Results tabs: Ask · Clustering · Heatmap · Group Stats · Band Assignments · Field Reconstruction · Shape Clusters.`

Provenance footnote (ANNOTATION, `INK-2`, mono for the machine strings):
`Captured offscreen by src/raman/app/gui_capture.py from data/targeting/sessions/[PLACEHOLDER — presenter to supply].zip; grabs are 2564 × 1479 px; no window is ever shown (Qt.WA_DontShowOnScreen).`

Locator caption: `[PLACEHOLDER — presenter to supply] · PLAN–MODEL`

**Deliberately omitted**
- The `Experiment` and `Help` mode captures — five panels would break the ≤9-object rule and neither carries data.
- The napari GL canvas — no live mode shows it any more, so a canvas panel would misrepresent the current UI.
- Any redrawn/"cleaned-up" mock of the UI — a redraw would forfeit the only thing this figure buys.
- Line counts, module names and layer stripes — F94-F97 and the other Software figures already carry them.
- Cursor arrows, scrollbars and window title bar — cropped away; only the mode bar is kept, because modes are the subject.

**Data / assets needed**
**This figure CAN be produced from the app today, with no code changes.** Everything below is a real path in the repo.

1. **Do not reuse the two existing images. Both are stale — verified, not assumed.**
   - `docs/images/overlay.png` shows the old numbered, lowercase section headings `1. Load Bright Field image`, `2. Landmarks (pixel ↔ stage µm)`, `4. Pipeline parameters`, plus `Load multichannel FL tiff…`, `Rotate FL 90°`, `FL colour`, `Flat-field correct`, `Segment cells`, `Mirror H` / `Flip V`. The current build renders `Load Bright Field Image`, `Landmarks: Pixel ↔ WITec Stage Coordinates (in µm)`, `Pipeline Parameters`, `Load Fluorescence Channel Image`, `Rotate Fluorescence Image 90°`, `Fluorescence Color`, `Apply Flatfield Correction`, `Segment Cells`, `⇄ Mirror Horizontal` / `⇅ Flip Vertical`. **Re-capture.**
   - `docs/images/analysis.png` shows a `Log fluorescence axis` checkbox that was **removed** — see the comment at `src/raman/app/explore_window.py:504` ("The 'Log fluorescence axis' option was removed (operator request): the axis is always linear") — plus the old casings `Refresh from current scan` and `Name this group` (now `Refresh From Current Scan`, `Name This Group`). Its plots are also completely empty. **Re-capture; showing it would put a control on the slide that no longer exists.**

2. **Read first:** `docs/GUI_HARNESS.md` (the whole file, 84 lines) and `src/raman/app/gui_capture.py` (`CENTRAL_MODES` at line 22, `_SCENARIOS` at line 1233, `run_capture` at 1251, `main` at 1355).

3. **Panels A and B — the static tour, with a long settle.** From the repo root:
   ```
   python src/raman/app/gui_capture.py \
     --session data/targeting/sessions/Save_Session_21_Date_7_7_26.zip \
     --out out/G13 --settle-ms 20000
   ```
   Writes `out/G13/{experiment,targeting_setup,explore,results,help}.png`, matching `*.tree.txt`, and `report.md`. Panel A = `out/G13/targeting_setup.png`.
   **The long `--settle-ms` is load-bearing.** The default is 2500 ms, and entering Explore triggers an *async* build (`_maybe_autobuild` → `_build_from_band_results(sync=False)`, `explore_window.py:1829`). That is why the committed golden `src/gui_golden/explore.png` shows the header, the band spinners and `Cells imaged: 2051 · Cell spectra: 5330` but **empty plots**. Confirm from `out/G13/explore.png` that the `Two-Band Scatter` actually has dots before placing it; if it is still empty, raise `--settle-ms` again. Session load alone takes ~24–26 s on the recorded runs (`out/gui_final/report.md`).

4. **Panel B alternative (FL/area gate).** Same command, pointed at a bundle that has segmentation + FL readouts but no band results — that is the only state in which the cells-mode dot plot (`Cell Area` × `Fluorescence`, orange threshold line, `Fluorescence Gate` group) renders. Candidates live in `data/targeting/sessions/`: `Save_Session_21_Date_7_7_26.zip`, `Save_Session_22_Date_7_15_26.zip`, `Save_Session_23_Date_7_20_26.zip`. **Which one is in that state is [PLACEHOLDER — presenter to supply]** — check by loading each and reading the Explore header: `Explore — cells (Bright Field + Fluorescence, no Raman yet)` is the cells-mode header (`explore_window.py:1081`).

5. **Panel C — the Results capture, via the self-verifying scenario:**
   ```
   python src/raman/app/gui_capture.py \
     --session data/targeting/sessions/Save_Session_21_Date_7_7_26.zip \
     --out out/G13_results --scenario band_assignments --settle-ms 8000
   ```
   Writes `out/G13_results/results_band_assignments.png` + `.tree.txt`. This scenario switches to Results through the **real** `ModeRouter`, selects the `Band Assignments` tab, and **raises** if the table has zero rows or if the tab is not immediately right of `Group Stats` — so a successful run is itself proof the panel populated on real data.

6. **The menu-bar strip needs one extra step.** `gui_capture` grabs `qtw.centralWidget()`, so the menubar is **not** in any of the PNGs above. Capture it with `gui_probe` from inside a capture callback (`docs/GUI_HARNESS.md` §Interaction shows the pattern):
   ```python
   from raman.app import gui_probe as gp
   gp.save_grab(objs["viewer"].window._qt_window.menuBar(), "out/G13/menubar.png")
   ```
   Crop to `File … Help`. If this step is skipped, redraw the strip in deck type and label it `mode bar redrawn — not a capture`; do **not** present a redrawn strip as a screenshot.

7. **Resolution.** Grabs come out at the live window size — 2564 × 1479 px on the recorded runs, i.e. ~657 ppi at the ≈3.9 in placed width, comfortably over the 300 ppi floor. Re-check the `size` column in `out/G13/report.md` after the run; if the window came up smaller, maximise it before re-running rather than upscaling the PNG.

8. **Do not run this on a headless box.** The harness uses the *native* Qt platform with `WA_DontShowOnScreen` (real fonts, real GPU, no visible window) and needs a real desktop session; `QT_QPA_PLATFORM=offscreen` renders blank text and errors the canvas.

9. Optional, only if the committee asks to see reactive behaviour: `--scenario band_a_1700` drives `Band A: center` 1440 → 1700 and the scatter's x-axis relabels to `Mean Intensity in Band A: 1700 ± 50 cm⁻¹` (golden: `src/gui_golden/explore_band_a_1700.png`). That belongs in speaker notes, not on this slide.

**Prompt for a graphics AI**
Compose a 13.333 × 7.5 in flat, light-background slide (`#FFFFFF`) titled "The application, as it actually renders: segmentation, gate, results" in 28 pt Inter semibold, top-left; `SOFTWARE` in 13 pt caps at the top right with `G13` above it in mono, both `#5B6572`. Across the top of the body place a thin 0.34 in horizontal crop of a real desktop application menu bar reading `File · Experiment · Targeting Setup · Explore · Results · Help`, with a 1 px `#C7CDD6` border. Beneath it place three unretouched application screenshots side by side, tops aligned, each with a 1 px `#C7CDD6` border and a 16 pt semibold heading above: a wide left panel `A Targeting Setup — segment` showing a grey brightfield cell mosaic with yellow cell outlines and green centroid dots plus a left control column; a narrow middle panel `B Explore — gate` showing a scatter plot of many small grey dots with buttons beneath; a narrow right panel `C Results — report` showing a tab strip, a line spectrum and a data table. Do not recolour, stylise or redraw the screenshots. Below each, one 16 pt callout line in `#1F2937` joined to its control by a 1 px `#5B6572` leader, with a small marker dot: amber `#E8B10A`, grey hatched, blue `#2E74D9`, green `#17A81A`, and two plain `#5B6572`. Bottom: a 13 pt monospace provenance line in `#5B6572`, a small 18-segment progress rail bottom-right, and a full-width takeaway strip with a 3 px `#46618C` left rule reading "The architecture figures describe a program that runs: here it is, segmenting, gating and reporting on a real session." in 20 pt semibold `#1F2937`.

---

### G15 — The archival unit behind one published number

**Section:** Software · **Priority:** core · **Type:** Evidence ledger (table-graphic with one embedded composition bar), built from a real archived session

**Why this figure exists**
The deck already claims reproducibility: it shows that a saved statistical result carries a git commit, a preprocessing block and a seed. That is the *stamping* half. This figure is the *deposit* half — it takes one real number out of the one real archived session on Herb's machine and asks the only question a reader actually cares about: could you hand me everything needed to regenerate it? The answer, checked file by file, is no — two of five links are missing today. It is also the first figure in the catalog that opens an actual artifact rather than drawing a schematic of one, so it rescues the "all schematics" criticism directly at the point where the deck's credibility is highest-stakes. It pairs with, and honestly qualifies, whichever figure currently shows the provenance stamp.

**The one takeaway**
*The number is stamped but not depositable: the raw instrument exports live only on the acquisition PC, and the commit its own stamp names is not in the repository.*

**What it must show**

The published number (header):
- `62 of 668 wavenumbers separate Dead (n = 102) from Live (n = 1,319)` — real, read from `display.ask_results[0]` of `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`. (134 of 668 under permutation-FDR; the figure uses the FWER number.)
- Method line, all real from the same stamp: `Ask · Compare · two-tailed permutation, 10,000 permutations, max-statistic FWER, α = 0.05, FWER threshold p ≤ 0.01283`, `saved_at 2026-07-05T15:55:22`, wavenumber span `374.0 – 3096.8 cm⁻¹`.

The five links, each with its real location, real size, and one archival status:

1. **Raw instrument export** — six WITec per-band result CSVs (bands `04, 09, 11, 12, 13, 15`; from `manifest["display"]["bands_collected"]`). Full band-09 export is **18 MB** (stated in `data/targeting/fixtures/README.md`); six bands ⇒ order 100 MB. Exact six-band total: `[PLACEHOLDER — presenter to supply]`. **Status: NOT ARCHIVED.** They are in no repo, no bundle, and not in `output/`. What the repo does hold is a deliberate 10-cell downsample of band 09 only: `data/targeting/fixtures/band_09_result.csv`, **663,179 B**, force-added as a documented test fixture.
2. **Session bundle** — `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`, **1,600,752,705 B (1.60 GB)**, **21 members**, `schema_version 3`, created `2026-07-19T21:03:59`. Composition (compressed bytes, from `ZipInfo.compress_size`): `fluorescence.tif` 1,185,951,911 B (**74.1 %**) · `bright_field.tif` 395,325,607 B (**24.7 %**) · `band_results.npz` 13,904,940 B (**0.87 %**) · all 18 other members 5,568,001 B (**0.35 %**). **Status: ONE COPY · NOT DEPOSITED.** `.gitignore` states the backup scope is source code only; `README.md` "Repository scope" repeats it; `docs/CLOUD_SETUP.md` Step 1 is an S3 upload of this exact file that is a CI runbook step assigned to Herb, not a deposit, and is not marked done.
3. **Saved statistics result + its stamp** — rides *inside* the bundle, in `manifest.json` (2,185,977 B uncompressed) at `display.ask_results[0]`. Present: `git_commit "d1e4327"`, `saved_at`, `correction "fwer"`, `n_perm 10000`, `alpha 0.05`, `n_a 102`, `n_b 1319`, `fwer_threshold 0.012828170529937706`, plus the co-primary `raw` block. **Status: STAMP INCOMPLETE.** No `preprocessing` block (that fix landed 2026-07-09, commit `d90d75a`, `src/raman/core/provenance.py`; this result was saved 2026-07-05 and predates it), no `effect_size` (landed `79af176`, 2026-07-13), and **no `seed` field at all** — the permutation seed is hard-coded `seed=0` at `src/raman/analysis/ask_panel.py:242` and `src/raman/analysis/group_stats_panel.py:206`. (Field Reconstruction already does it right: `"seed": int(cfg.seed)` at `src/raman/analysis/field_reconstruction_panel.py:411`.)
4. **The code at that commit** — mirrored to the private GitHub backup `Herbert-Fountain/Raman-Explorer-Desktop-App`; **470 tracked files, 12.4 MB** (298 `.py`, 4.1 MB). **Status: COMMIT NOT FOUND.** `git cat-file -t d1e4327` → `Not a valid object name`; the object does not exist among the **1,077** commits reachable from all refs, nor anywhere in the object database, and the clone is not shallow. Most likely cause (a rebased or discarded branch) is `[PLACEHOLDER — presenter to supply]`; the checkable fact is the absence.
5. **Environment + configuration** — `requirements.txt` (**24 pinned `==` versions**, header records Python 3.14.3 as of 2026-07-05) and `configs/config.yaml` (the preprocessing crop/baseline the spectra were built with). Both tracked in git. **Status: ARCHIVED.**

One footnote line, real and load-bearing:
- The bundle's `exclusions_log.csv` member is **98 B — one record** (cell 579, 2026-07-07), while `output/exclusions_log.csv` on the same machine holds **483 records** dating from 2026-07-05. Which one is the audit trail for the archived cells cannot be determined from the deposit alone.
- The bundle records the fluorescence source filename as `tmp82onrc7r.tif` (manifest `fluorescence.filename`) — a session-scratch temp name; the sha256 still pins the bytes, but the original acquisition filename is gone. The bright field kept its real name, `HDF7_2D_26_Brightfield.tif`, 13,294 × 14,375 px.

**Layout**

Canvas 13.333 × 7.5 in. Body 1.30–6.02 in.

- **Panel A — the number.** Full live width (x 0.55 → 12.78), y 1.30 → 2.00. `PANEL` fill, 1 px `RULE` border, 3 px `SIG` left accent bar. Line 1 at LABEL 16/500, `INK`: the claim sentence. Line 2 at ANNOTATION 13/400, `INK-2`: the method string. Right-aligned inside the panel at ANNOTATION mono, `INK-2`: `Save_Session_21_Date_7_7_26.zip → manifest.json → display.ask_results[0]`.
- **Panel B — the ledger.** Full live width, y 2.26 → 6.02. `PANEL` fill, 1 px `RULE` border, inner padding 0.18 in. Four columns, fixed: **LINK** x 0.55–3.35 · **WHERE IT IS** x 3.45–7.65 · **SIZE** x 7.75–9.35 (numbers right-aligned) · **STATUS** x 9.45–12.78. Column header row 0.30 in tall at HEAD-caps 13 pt +40/1000 letterspacing, `INK-2`, with a 1 px `RULE` under it.
  Five rows, top→bottom in chain order 1→5. Rows 1, 3, 4, 5 are 0.50 in tall; **row 2 is 1.10 in tall** to carry the composition bar. 1 px `RULE` hairline between rows. Each row: a 3 px left-edge accent bar (see colour section), the link name at LABEL 16/500 `INK`, the path at ANNOTATION 13 mono `INK-2` in column 2, one sub-line at ANNOTATION 13 `INK-2` where noted, the size at LABEL 16/500 `INK` in column 3, and the status badge + word in column 4.
  **Composition bar** (row 2 only): a single 100 %-stacked horizontal bar, x 3.45 → 9.35 (5.90 in), height 0.22 in, four segments in size order, no gaps, 1 px `RULE` outer border. Segment widths are the real percentages: 74.1 · 24.7 · 0.87 · 0.35. The two thin segments get leader lines up to their labels (they are 0.05 in and 0.02 in wide and cannot hold text). No axis, no ticks, no legend — every segment is directly labelled.
- **Footnote strip.** x 0.55 → 9.90, y 5.62 → 5.96 inside Panel B, two lines at ANNOTATION 13, `INK-2`, the second in `PROBLEM` for the `tmp82onrc7r.tif` clause.
- **Locator inset.** Bottom-right, x 10.18 → 12.78, y 6.03 → 6.55. All 18 segments filled `SOFTWARE` `#46618C` with a 1 px `INK` outline around the whole run — the deposit is the output of the entire workflow, not one stage. Caption: `S01–S18 · BENCH → MODEL`.
- **Takeaway strip.** y 6.65, height 0.45 in, 3 px left rule in `PROBLEM` `#C0392B` (the figure's dominant semantic colour), takeaway sentence at HEAD 20/600 `INK`.

**Color & style application**

- `SIG` `#6A3D9A` — Panel A's left accent only. The number is a significance result; this is the one place the statistical register appears, and it carries no data mark.
- `PROBLEM` `#C0392B` — solid 3 px row accent + solid problem badge (§6.8, 0.26 in rounded square, white `!`) on rows 1 and 4 (missing links); **dashed** 3 px row accent (dash `4,3`) + OPEN badge (§6.9: `PANEL` fill, 1.5 px `PROBLEM` outline, `PROBLEM` `!`) on rows 2 and 3 (partial links). Also the footnote's second line.
- `FIX` `#0F766E` — solid 3 px row accent + fix badge (white `✓`) on row 5 only.
- Redundant encoding, per §3: three archival states are carried by **stroke style** (solid / dashed / solid-teal), **badge fill state** (filled / outline / filled), **glyph** (`!` / `!` / `✓`) and the **status word** in caps. Grayscale note: `PROBLEM` L*≈46 and `FIX` L*≈43 are same-shape badges and fail the ≥25 L* fill test on colour alone — the glyph and the word are what carry it, deliberately, and no badge may ever appear without its word.
- Composition bar, the figure's only physical-register marks and confined to this inset per §2: `FL1` `#2E74D9` at 35 % tint with a 1 px `#2E74D9` border (the fluorescence stack — the manifest names its one channel `Live & Dead`) · `BF` fill `#E9EBEE` with 1 px `#8C9196` stroke (the bright-field mosaic) · `RAMAN-532` `#17A81A` solid (`band_results.npz` — the spectra) · `NEUTRAL-2` `#BFC6CF` (the 18 remaining members).
- All machine strings — paths, member names, `d1e4327`, `tmp82onrc7r.tif`, JSON keys — in **JetBrains Mono** at ANNOTATION 13, `INK-2`. Everything else Inter.
- Panels: `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, flat, no shadow. Dark variant swaps base tokens per §8 and lightens hues only.

**Annotations & callouts**

Title: `The archival unit behind one published number`
Section tag: `SOFTWARE` · Figure ID: `G15`

Panel A:
- `62 of 668 wavenumbers separate Dead (n = 102) from Live (n = 1,319)`
- `Ask · Compare · two-tailed permutation, 10,000 permutations · max-statistic FWER · α = 0.05 · FWER threshold p ≤ 0.01283 · saved 2026-07-05T15:55:22 · 374.0 – 3096.8 cm⁻¹`
- `Save_Session_21_Date_7_7_26.zip → manifest.json → display.ask_results[0]`

Ledger column headers: `LINK` · `WHERE IT IS` · `SIZE` · `STATUS`

Row 1 — `Raw instrument export`
- `six WITec band-result CSVs (bands 04, 09, 11, 12, 13, 15) — acquisition PC only`
- sub-line: `in the repo: a 10-cell subset of band 09 — data/targeting/fixtures/band_09_result.csv`
- size: `≈ 18 MB per band` / sub: `subset 663,179 B`
- status: `NOT ARCHIVED`

Row 2 — `Session bundle`
- `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip — 21 members, schema_version 3`
- size: `1,600,752,705 B` / sub: `1.60 GB`
- status: `ONE COPY · NOT DEPOSITED`
- bar segment labels: `fluorescence.tif · 1.19 GB · 74.1 %` (sub, in `PROBLEM`: `source filename recorded as "tmp82onrc7r.tif"`) · `bright_field.tif · 395 MB · 24.7 %` · `band_results.npz · 13.9 MB · 0.87 %` · `18 other members · 5.6 MB · 0.35 %`
- callout under the bar: `The spectra are 0.87 % of the bundle. 98.8 % is two image files.`

Row 3 — `Saved result + provenance stamp`
- `inside the bundle: manifest.json (2,185,977 B) → display.ask_results[0].params`
- sub-line: `has git_commit, n_perm, α, FWER threshold — no preprocessing block, no effect size, no seed field (seed = 0 is hard-coded, ask_panel.py:242)`
- size: `2.19 MB`
- status: `STAMP INCOMPLETE`

Row 4 — `The code at that commit`
- `stamp names commit d1e4327 — Herbert-Fountain/Raman-Explorer-Desktop-App`
- sub-line: `git cat-file -t d1e4327 → "Not a valid object name"; absent from all 1,077 reachable commits`
- size: `470 files · 12.4 MB`
- status: `COMMIT NOT FOUND`

Row 5 — `Environment + configuration`
- `requirements.txt (24 pinned versions, Python 3.14.3) + configs/config.yaml`
- size: `~12 KB`
- status: `ARCHIVED`

Footnote (2 lines):
- `The bundle carries 1 exclusion record (98 B); output/exclusions_log.csv on the same machine holds 483. Which documents the archived cells is not decidable from the deposit.`
- `.gitignore, line 3: backup scope is SOURCE CODE ONLY. There is no data-deposit plan in the repository — no DOI, no repository name, no data-availability statement.`

Takeaway strip:
- `The number is stamped but not depositable: the raw instrument exports live only on the acquisition PC, and the commit its own stamp names is not in the repository.`

**Deliberately omitted**

- The full 21-member file list — four members carry 99.65 % of the bytes; the rest is noise.
- The 668-point spectrum of Δ and p — that belongs to the statistics section, not the deposit ledger.
- Any depiction of napari or Qt window chrome — the figure is about files on disk, not a mode.
- A proposed deposit plan (repository choice, DOI, embargo) — this figure states the gap; the remedy is a separate planning figure.
- Session 22 and 23 (`1.65 GB`, `1.65 GB`) — one worked example is the point; three bundles is a storage figure.

**Data / assets needed**

Every number above is reproducible today, read-only, from the repo root — **no app launch, no pytest, no write**. Nothing here is a mock.

1. **Bundle members and sizes** (Panel B row 2 and the composition bar):
   `python tools/inspect_session.py "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip"` for the summary, and for the exact bytes:
   `python -c "import zipfile;z=zipfile.ZipFile(r'data/targeting/sessions/Save_Session_21_Date_7_7_26.zip');[print(i.file_size,i.compress_size,i.filename) for i in sorted(z.infolist(),key=lambda i:-i.compress_size)]"`
   File size on disk: `ls -la data/targeting/sessions/` → `1600752705`.
2. **The published number and its stamp** (Panel A, row 3):
   `python -c "import zipfile,json;z=zipfile.ZipFile(r'data/targeting/sessions/Save_Session_21_Date_7_7_26.zip');a=json.loads(z.read('manifest.json'))['display']['ask_results'][0];print(json.dumps(a['params'],indent=2));print('FWER sig',sum(a['fwer_sig']),'of',len(a['fwer_sig']),'| FDR sig',sum(a['fdr_sig']));print('params keys',sorted(a['params']))"`
   Confirms `62 / 668`, `134` FDR, `git_commit d1e4327`, and that `preprocessing`, `effect_size` and `seed` are absent.
3. **The broken code link** (row 4): `git cat-file -t d1e4327` (expect `fatal: Not a valid object name`), `git rev-list --all --count` (expect `1077`), `ls .git/shallow` (expect absent). Tracked size: `git ls-files | wc -l` → 470.
4. **The raw-export gap** (row 1): `ls -la output/` shows only the six *point lists* sent **to** the instrument (`point_list_band_09_z+38.5.csv`, 30,248 B, etc.) — no band results. `ls -la data/targeting/fixtures/` gives the 663,179 B subset; `cat data/targeting/fixtures/README.md` gives the 18 MB full-export figure and the downsampling provenance.
5. **Scope statements** (footnote): `.gitignore` lines 1–6; `README.md` § *Repository scope*; `docs/CLOUD_SETUP.md` § *Step 1 — upload the 1.6 GB session file to S3 [YOU]*.
6. **Environment link** (row 5): `grep -c "==" requirements.txt` → 24; header comment records Python 3.14.3.
7. **Optional evidence inset** (only if the presenter wants a screenshot rather than a ledger row for Panel A): launch the app on this session and go **Results → Ask**; the saved record is the one written by the **`Save → Session`** button (`src/raman/analysis/ask_panel.py:1291`). A 0.6 in crop of the Ask result header is sufficient; do not screenshot the whole window.
8. **Fill before presenting:** the exact six-band total in MB (link 1) and the cause of the missing commit (link 4) are the two `[PLACEHOLDER — presenter to supply]` items. Both are answerable only from the acquisition PC / Herb's memory, not from this repo.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light slide, white `#FFFFFF`, Inter type, machine strings in JetBrains Mono. Top-left title in 28 pt: "The archival unit behind one published number"; right-aligned tag "SOFTWARE" and ID "G15" in 13 pt `#5B6572`. Beneath, a full-width `#F5F7FA` panel with a 1 px `#C7CDD6` border and a 3 px `#6A3D9A` left bar, containing in 16 pt `#1F2937`: "62 of 668 wavenumbers separate Dead (n = 102) from Live (n = 1,319)", with a 13 pt grey method line under it. Below, a taller full-width panel holding a five-row ledger with columns LINK / WHERE IT IS / SIZE / STATUS. Each row has a 3 px left accent: solid `#C0392B` on rows 1 and 4, dashed `#C0392B` on rows 2 and 3, solid `#0F766E` on row 5, with matching 0.26 in rounded-square badges — filled crimson "!", outlined crimson "!", filled teal "✓" — beside the words NOT ARCHIVED, ONE COPY · NOT DEPOSITED, STAMP INCOMPLETE, COMMIT NOT FOUND, ARCHIVED. Row 2 is double height and contains one 100 %-stacked horizontal bar split 74.1 / 24.7 / 0.87 / 0.35 in `#2E74D9` at 35 % tint, `#E9EBEE`, `#17A81A`, `#BFC6CF`, each segment directly labelled. No shadows, no icons, no legend. Bottom-right: an 18-segment mini rail, all filled `#46618C`, captioned "S01–S18 · BENCH → MODEL". Bottom takeaway strip with a 3 px `#C0392B` left rule, 20 pt bold.

---
