# ZoomFigure behaviour contract

Purpose: enough detail to rebuild ZoomFigure inside Raman Explorer (Python, PySide6) without losing anything the user loves, and to see what multichannel images would add.

Source read in full: `E:\11_2_26 Date\Zoom_Figure_Tool\ZoomFigure.html` (3021 lines by split, 3020 by `wc -l`), `tests\test_zoomfigure.py` (2683 lines), `README.md`, `examples\NOTES.txt`, `examples\A2_reference_side_by_side.png`, `examples\P5_wells_A2_B2_C2_example.zoomfigure.json`.

Line references: `L123` is ZoomFigure.html line 123. `T123` is test_zoomfigure.py line 123.

Confidence marks: **[M]** measured by running something, **[R]** read in the code, **[I]** inferred.

Classes: **(a)** pure maths or logic that can move to Python as is. **(b)** browser plumbing that disappears. **(c)** UI behaviour needing a Qt equivalent; the Qt piece is named.

## 0. How this was checked, and what was not

Everything below was done read-only. Scripts and outputs are in `C:\Users\herbe\AppData\Local\Temp\claude\C--Users-herbe--claude-spares-spare-cTTkv2\e6a5a8d2-7028-4fde-abeb-47c142a1de8c\scratchpad\zoom_tab_research\`:

| File | What it does |
|---|---|
| `count_sections.py`, `sections_tests.json` | JS line counts by section; test enumeration by AST, without importing the test module |
| `core_probe.js`, `probe\probe_out.json`, `probe\stdout.txt` | Runs the real `zoomCore()` from the HTML under Node 24 against real TIFFs, to get golden values |
| `port_check.py`, `probe\port_report.json` | A throwaway NumPy port of geometry, layout, drawing list, resampling and contrast, compared against the JS outputs |
| `coverage_probe.py`, `test_categories.json` | Which controls the tests never name; PNG/SVG sample facts; odd TIFFs through tifffile; per-test classification |
| `qt_png_probe.py`, `qt_text_probe.py` | Offscreen and windows-platform Qt: PNG DPI chunk, font metrics, Qt text against the text in the user's exported PNG |

Not checked:
- **The 155 tests were not run.** Importing the test module creates `tests\out\synthetic` and running it writes files there (T34-46), which the read-only rule forbids. `tests\out` is currently empty, so the perf file `perf_761mb.json` (T1224) is not on disk either, and no browser timing or memory numbers could be read. Whether the suite passes today is unverified here.
- Chrome was not driven. Pointer behaviour, hit-testing and DOM behaviour are from reading the code and tests. Only `zoomCore()` was executed.
- The merged overlay `20x_XY01_Overlay_fullres.tif` on the OneDrive Desktop was not opened, to avoid any chance of a OneDrive hydration. Its refusal was reproduced with a hand-built header using the same compression tag. The colour-cast result in section 16 is on simulated data, so it is inferred for the real overlay.
- Illustrator and Inkscape: not tried (README L54 says the same).

## 1. Line counts, for sizing a port [M]

Whole file: CSS 103 lines (L8-110), HTML body 216 (L114-329), `zoomCore` script 917 (L331-1247), application script 1767 (L1251-3017). JS total 2684 lines, 2578 of them code by a simple filter. Lines are dense: longest 272 characters.

| Script | Section | Lines | Code | Class | Rebuild note |
|---|---|---|---|---|---|
| zoomCore | preamble, error classes (L331-341) | 11 | 9 | b | |
| zoomCore | TIFF parsing (L342-528) | 187 | 180 | b | tifffile replaces it; the wording of refusals is worth keeping where a refusal survives |
| zoomCore | streaming scan: overview, histogram (L529-587) | 59 | 57 | a | |
| zoomCore | resampling (L588-699) | 112 | 110 | a | |
| zoomCore | contrast (L700-786) | 87 | 82 | a | |
| zoomCore | well label (L787-799) | 13 | 11 | a | |
| zoomCore | box geometry (L800-888) | 89 | 82 | a | |
| zoomCore | figure layout, scale bar, drawing list (L889-1002) | 114 | 107 | a | |
| zoomCore | PNG and ZIP helpers (L1003-1047) | 45 | 43 | b | Qt writes pHYs itself [M]; `zipfile` replaces the zip code |
| zoomCore | sources and engine (L1048-1247) | 200 | 199 | b, c | message protocol goes; caches, cancel and read pool need `QThreadPool` equivalents |
| app | preamble: defaults, normalize, ui (L1251-1301) | 51 | 48 | a, c | |
| app | messages and progress (L1302-1343) | 42 | 37 | c | |
| app | engine client (L1344-1419) | 76 | 74 | b | |
| app | sources: contrast keys, shared logic (L1420-1496) | 77 | 73 | a | |
| app | history (L1497-1533) | 37 | 34 | a, c | |
| app | preview painting (L1534-1634) | 101 | 100 | c | |
| app | legibility, selection overlay, refine (L1635-1736) | 102 | 100 | a, c | |
| app | figure interaction (L1737-1870) | 134 | 128 | c | hit-test numbers are pure |
| app | opening images (L1871-1960) | 90 | 86 | c | |
| app | sidebar sync: rows, boxes, panels (L1961-2208) | 248 | 238 | c | contains copy-sizes and typed-box rules, which are pure logic |
| app | contrast UI (L2209-2423) | 215 | 208 | c | histogram axis is pure |
| app | scale bar UI (L2424-2548) | 125 | 121 | c | |
| app | style UI (L2549-2593) | 45 | 43 | c | |
| app | export UI (L2594-2670) | 77 | 74 | c | |
| app | export pipeline (L2671-2892) | 222 | 217 | a, c | SVG builder and job snapshot are pure |
| app | project save and load (L2893-2973) | 81 | 78 | a, c | |
| app | master sync (L2974-2981) | 8 | 6 | c | |
| app | test hooks (L2982-3010) | 29 | 27 | b | |
| app | start (L3011-3017) | 7 | 6 | b | |

Rough split **[I]**: about 470 lines of `zoomCore` plus about 350 lines of the app are pure logic (a); about 550 JS lines plus the 319 lines of CSS and HTML vanish (b), though the CSS and HTML must be replaced by Qt layout code; about 1300 lines are UI to redo in Qt (c).

Measured porting ratio **[M]**: the throwaway port's `make()` (geometry + layout + drawing list, 217 lines) covers 203 JS lines, and its pixel helpers (96 lines) cover the resampling and mapping paths. So the pure core is close to 1:1 in lines. Estimate **[I]**: 500 to 700 lines of Python core plus 1500 to 2000 lines of Qt, before any multichannel work.

## 2. Classification by area

| Area | Class | Qt piece, when (c) |
|---|---|---|
| State model and defaults | a | none: plain dict or dataclass, JSON |
| Rows list | a + c | row widgets in a `QVBoxLayout` inside `QScrollArea`: `QLineEdit` label, `QLabel` with `QFontMetrics.elidedText(Qt.ElideMiddle)`, `QToolButton` up, down, remove |
| Opening files, drop | c | `QFileDialog.getOpenFileNames`, `setAcceptDrops`, `dropEvent`; a single-slot FIFO for the open queue |
| Box geometry | a | none |
| Box drawing, moving, resizing | c, numbers a | custom `QWidget` in `QScrollArea`: `mousePress/Move/ReleaseEvent`, `setMouseTracking(True)`, `setCursor` (Cross, SizeAll, SizeFDiag, SizeBDiag, Arrow) |
| Selection overlay | c | same widget's `paintEvent`, `QPen.setDashPattern` |
| Layout, drawing list | a | none |
| Crop arithmetic | a | none |
| Area average, bilinear, nearest | a | NumPy |
| File reads | b | tifffile (pinned 2026.5.15 at pyproject.toml:56) with imagecodecs present in the venv [M] |
| Background work, cancel, staleness | b + c | `QThreadPool` + `QRunnable` or a `QThread`, signals back to the GUI thread, a cancel flag per job, a generation token per panel, `QTimer` for the 110 ms debounce |
| Histogram maths | a | none |
| Histogram widget | c | custom `QWidget`: `paintEvent`, mouse events |
| Contrast mapping, gamma, invert | a | none |
| Shared contrast | a | none |
| Channel tabs, Link | c | checkable `QToolButton`s in a `QButtonGroup`, `QCheckBox` |
| Labels from file names | a | none |
| Scale bar maths | a | none |
| Scale bar UI | c | `QLineEdit` or spin box, `QComboBox`, `QCheckBox`es; `QSettings` replaces localStorage |
| Legibility hints | a + c | a `QFrame` with `QLabel` and `QPushButton` |
| Annotation rendering | c | `QImage` + `QPainter`: `fillRect`, `drawText(QPointF, text)` |
| PNG with DPI | c | `QImage.setDotsPerMeterX/Y(round(dpi/0.0254))` then `save`; pHYs lands before IDAT [M] |
| SVG | a | string building; `base64` + PNG bytes |
| Single panels, zip | a | `zipfile.ZIP_STORED` |
| Save destination | c, new | `QFileDialog.getSaveFileName`; the browser just dropped files in Downloads |
| Export busy state | c | disable the tab's central widget at once; show `QProgressDialog` or an overlay after 200 ms with a Cancel button |
| Project JSON | a | none |
| Relink dialog | c | `QDialog` with a file list and a `QFileDialog` button |
| Undo, redo | a + c | snapshot stack; `QShortcut` plus an event filter on number fields (section 22) |
| Keyboard nudge | c | `keyPressEvent`, `focusPolicy` |
| Messages | c | stacked `QFrame` rows with a dismiss button |
| Status bar | c | `QLabel` or `QStatusBar`, `QTimer` 7000 ms |
| Dirty prompt | c | `closeEvent` plus `QMessageBox`, and probably a tab-leave guard |
| Worker fallback, inert, blob URLs, `beforeunload`, page-shift fix, `file://` | b | none |

## 3. State model [R]

`S` is the whole document. It is plain JSON with no pixels in it (L1264-1275). A deep JSON copy of it is the undo snapshot and the project body.

```
S = {
  app: "ZoomFigure", version: 1,
  nPanels: 4,                  // integer, 2..6 (L1284, L2150, L2156)
  panel1Mode: "whole",         // "whole" | "square" | "custom"
  zoomAspect: 1,               // w/h of zoom panels, 0.2..5 (L2174)
  interp: "bilinear",          // "bilinear" | "nearest"
  sameContrast: true,
  contrastSource: "first",     // "first" | "pooled"
  shared: {},                  // { contrastKey: Contrast }
  autoPct: [0.1, 99.9],
  pixelLinked: true,
  pixelSize: null,             // um/px, never defaulted, never read from a file
  style: {
    frameColors: ["#000000","#ff0000","#ffff00","#ffff00","#ffff00","#ffff00"],
    frameT: 0.8, boxT: 0.7, gap: 0.7, margin: 1,   // all percent of panel height
    bg: "#ffffff", rowAlign: "right",              // "right" | "left"
    label: { size: 7, inset: 5, corner: "tl", color: "#ffffff", bold: true },
    scale: { mode: "auto", lengthUm: null, panels: "last", color: "#ffffff",
             thick: 1.4, textSize: 9, margin: 5, gap: 3 }
  },
  export: { panelH: 1200, dpi: 300 },
  rows: [Row], nextId: 1
}
Row = { id, fileName, fileSize, width, height,
        channels: 1|3, dtype: "uint8"|"uint16"|"float32", bits,
        label, chain: [{x,y,w,h}, ...],   // length nPanels, integers, native pixels
        contrast: Contrast, pixelSize: null, minIsWhite?: true }
Contrast = { min: [..], max: [..],        // one per channel, raw units
             gamma: 1, invert: bool,      // one per row, NOT per channel
             linked: false, auto: true, full: bool }
```

Not in the document, so neither undone nor saved (L1297-1299): `activeRow=0`, `selIdx=1`, `channel=0`, the drag, hover, layout, and preview slots.

Runtime per file, keyed `name|size|lastModified` and never closed by the app (`Engine.call('close')` is never issued; the only `close` is the engine handler at L1226): `{srcId, file, meta, overview, f, ovW, ovH, hist, range}` (L1425-1433). `rowSrc` maps row id to that source, one source per row (L1422, L1448). This is why undo and redo can bring back a removed row at once.

`normalizeState` (L1276-1294): merges over defaults at each nesting level, clamps `nPanels`, pads `frameColors` to 6 with yellow, reseeds or extends or trims each `chain` to `nPanels`. It does NOT validate chain contents against image bounds, and it does not read `version`.

## 4. All default values and limits

Defaults are in section 3. Fields:

| Field | Id | HTML min/max (spinner only) | Effective limit in code | Default | When out of range |
|---|---|---|---|---|---|
| Box X, Y | bx, by | step 1 | clamped into parent | seed | shows value in effect, note in `boxInfo` |
| Box Width, Height | bw, bh | min 1 | 16 min, parent max, aspect locked (panel 1 not locked) | seed | same |
| Custom aspect | zoomAspectCustom | 0.2..5 step 0.01 | 0.2..5 | | clamps, flash |
| Min, Max | cMin, cMax | step 1, or any for float | Min < Max by 1 (float 1e-9) (L2326-2327) | from histogram | clamps, flash if off by > 0.5 |
| Gamma | cGamma | 0.1..5 step 0.05 | 0.1..5 | 1 | clamps, flash; non-positive refused |
| Lower pct | pctLo | 0..50 step 0.05 | >= 0 and < upper | 0.1 | refused, flash |
| Upper pct | pctHi | 50..100 | <= 100 and > lower | 99.9 | refused, flash |
| Pixel size | pixelSize | min 0, any | > 0 or blank | blank | blank, flash |
| Scale length | scaleLen | min 0 | > 0 or blank | | blank; sidebar says automatic length is used |
| Bar % | scaleThick | 0.1..10 | **0.05..20** (L2515) | 1.4 | keeps old, flash |
| Text % | scaleText | 1..30 | **0.5..40** (L2516) | 9 | same |
| Margin % | scaleMargin | 0..30 | 0..30, but 0 still renders 1 px (L892, L959) | 5 | same |
| Gap % | scaleGap | 0..30 | 0..30 | 3 | same |
| Frame | frameT | 0..10 | **0..20** (L2571) | 0.8 | same; 0 means no frame |
| Box line | boxT | 0.05..10 | **0.05..20** (L2572) | 0.7 | same; always at least 1 px |
| Gap | gap | 0..20 | **0..30** (L2573) | 0.7 | same |
| Margin | margin | 0..20 | **0..30** (L2574) | 1 | same |
| Label size | labelSize | 1..40 | **0.5..50** (L2575) | 7 | same |
| Label inset | labelInset | 0..50 | **0..60** (L2576) | 5 | same |
| Panel height | expH | 16..8000 | 16..8000, rounded | 1200 | same |
| DPI | expDpi | 1..4800 | 1..4800, rounded | 300 | same |

The bold ones differ from the HTML attributes: the spinner arrows stop earlier than a typed value would. **Trap for Qt** [I]: `QSpinBox` and `QDoubleSpinBox` refuse an out-of-range value while it is typed, so the user would never see "Width 5 was limited to 16". Use `QLineEdit` with a loose validator, or a spin box with a very wide range and the real check in `editingFinished`.

Constants:

| Constant | Value | Line |
|---|---|---|
| Sidebar width, stage padding | 316 px, 12 px | L16, L31 |
| Overview target | longest side <= 2048, factor `max(1, ceil(max(w,h)/2048))` | L531 |
| Float accumulator when | dtype float32 or f >= 256 | L534 |
| Histogram bins | 256 for uint8; 65536 for uint16 and float32 | L530, L536 |
| Read concurrency | 4 blocks | L1127, L1147 |
| Tile cache | 400 MB LRU; used only when a read spans < 200 MB | L1097, L1126 |
| Raw panel cache | 800 MB LRU, keyed crop + output size + interp | L2675, L2716 |
| `MIN_BOX` | 16 native px | L801 |
| `ASPECT_TOLERANCE` | 0.0025 | L890 |
| History depth | 300 | L1504 |
| Refine debounce | 110 ms | L1705 |
| Refine needed when | `f>1 && crop.w/outW < 2f` | L1547 |
| Preview height search | 24..6000, binary | L1541 |
| Drag threshold | 3 device-independent px | L1819 |
| Status note | 7000 ms | L1324 |
| Key or tab highlight | 1500 ms, then a repaint at 1600 ms | L1864-1866, L2072 |
| Legibility threshold | 20 gray levels | L1657 |
| Upsampled when | ratio < 0.9995 | L2629 |
| Large figure hint | >= 100 MP | L2640 |
| Canvas limits (b) | 65535 px per side, 2^28 px | L2738 |
| Busy overlay delay | 0.2 s | L101 |
| Frame swatch palette | black, white, red, yellow, green, cyan, magenta, blue | L2550 |
| Zoom aspect presets | 1, 4:3, 3:2, 16:9, 3:4, 2:3, custom | L160-166 |

## 5. Rows and panels [R]

A figure is rows x panels. **A row is exactly one file.** A panel is one link of that row's zoom chain: panel `i` shows `chain[i]`, and the box drawn in panel `i` is `chain[i+1]`.

- *Open image* replaces the figure: rows and shared cleared, `pixelSize` set to null, style and panel count kept (L1920). A new figure never inherits a pixel size.
- *Add row* appends; selection stays on the row being edited (L1930), so "Copy box sizes" still copies from it.
- If a chosen file name matches a row still missing its image, it fills that row instead of adding or replacing (L1897-1898, L1913-1919).
- Several files open strictly one after another, in order (L1874-1884), so a slow open cannot wipe a later Add row (T2523).
- A failure on one of several files shows a message and continues; a single file also rethrows (L1908-1912).
- A file that cannot be read never half-opens: no row is added and the figure stays as it was (T399).
- Row list item: editable label, middle-ellipsis file name (keeps the end, 62% tail, L1990-1995), dims line `11576 x 11275 · 16-bit gray`, up, down, remove. Red "Image needed: click to select" when missing.
- Move and remove call `refreshShared(false)`, so shared Auto values follow (L2046, L2054). Remove also deletes unused shared keys (L2052-2053).
- Panels button: 2 to 6. Plus seeds a new child in every row (L2152). Minus truncates chains and filters `scale.panels` (L2158-2160).
- Panel 1 mode: whole, centred square `floor((W-s)/2)`, custom (L819-823). Changing mode refits descendants in all rows. Typing a real change into panel 1's fields switches to custom (L2122).

## 6. Box nesting, constraints and resize rules (a) [R, M]

Invariant: every box is whole native pixels and lies inside its parent; panel 1's parent is the image. **Selected box `i` has parent `chain[i-1]`.** Zoom boxes are always aspect locked to `zoomAspect`; panel 1 is not.

```
clamp(v,a,b): v<a ? a : v>b ? b : v          // a wins when a > b
fitSize(want, aspect, maxW, maxH, min=16):
  minW = round(aspect>=1 ? min*aspect : min)
  w = min(max(round(want), minW), maxW)
  h = max(1, round(w/aspect))
  if h > maxH: h = maxH; w = max(1, min(maxW, round(h*aspect)))
  return max(1,w), max(1,h)
clampIntoParent(b,p): b.w=min(b.w,p.w); b.h=min(b.h,p.h); clamp x into [p.x, p.x+p.w-b.w]; y likewise
seedChild(p, a): want = min(p.w, p.h*a)/3; s = fitSize(want,a,p.w,p.h);
                 centred: x=round(p.x+(p.w-s.w)/2), y likewise; clampIntoParent
refitDescendants(chain,i,a): for j>i, p=chain[j-1], c=chain[j]:
   if c.w>p.w or c.h>p.h: drop to seed size (min(p.w,p.h*a)/3) keeping c's centre:
       x=round(cx-s.w/2), y likewise
   clampIntoParent(c,p)
moveChain(orig,i,dx,dy): clamp round(b.x+dx) into parent, same for y; add the applied delta
                         to box i AND ALL descendants, so they travel rigidly
boxFromAnchor(ax,ay,px,py,parent,a):
   direction from sign of pointer minus anchor (>= counts as positive)
   maxW,maxH = distance from anchor to the parent edge in that direction
   want = max(|px-ax|, |py-ay|*a)
   s = fitSize(want,a,max(1,maxW),max(1,maxH))
   smin = fitSize(0,a,parent.w,parent.h); if s.w<smin.w or s.h<smin.h: s = smin
   x = round(dirX>0 ? ax : ax-s.w), y likewise; clampIntoParent
resizeChain(orig,i,box,a): rounded box, clampIntoParent, then refitDescendants. Descendants stay put if they fit.
drawChain(orig,i,box,a):   descendants first shift by round(new centre - old centre), then refitDescendants.
changeAspect(chain,a): for i>=1: keep area, w=sqrt(b.w*b.h*a), keep centre, fit into parent.
```

Golden seed for A2 (11576 x 11275, default) **[M]**: `0,0,11576,11275` / `3909,3759,3758,3758` / `5162,5012,1253,1253` / `5580,5430,418,418`.

Every drag recomputes from the chain as it was at pointer-down (`orig`, L1792), so clamping never accumulates and a drag is one undo step.

Typed fields (`onBoxField`, L2093-2127; pure logic that lives in the app section):
- Panel 1 X or Y moved past its far edge: keeps the far edge, so X, Y, Width, Height can be typed in tab order starting from the whole image (L2104-2107, T2646).
- Zoom box Height: `want = val*aspect`, then `fitSize`.
- Limited note fires when `|got - val| > (i>0 and a != 1 ? 1 : 0)`.

Copy box sizes (L2133-2148): for each other row, for `i>=1`: `fitSize(src.chain[i].w, a, parent)`, kept at that row's own centre, clamped; then refit. Positions and panel 1 are not copied. Being limited by a smaller parent is silent.

## 7. Pointer interaction (c, numbers a) [R]

All distances are multiplied by `devicePixelRatio`. `hitPanel` uses half-open ranges (L1748).

`hitBox(panel, pos)` order (L1757-1774), for the box `chain[panel+1]` in panel coordinates:
1. Last panel: `none` (no box lives there). Cursor default.
2. `side = min(boxW, boxH)`, `tiny = side < 12`. If tiny and pointer within box expanded by 3: `inside`.
3. Corner tolerance `tiny ? 10 : min(8, max(3, side/3))`, tested as a square around each corner, order nw, ne, sw, se: `corner`.
4. Inside the box: if the box spans >= 0.9 of the panel on both axes, `empty` (it has nowhere to move, so a drag draws a new one, T2043); otherwise `inside`.
5. Otherwise `empty`.

Cursor: crosshair on empty, move on inside, nwse for nw and se, nesw for ne and sw, default elsewhere. Pressing selects that row and that box, even without moving. Only the left button counts. Movement below 3 px is ignored; once exceeded, every move repaints the chain from the overview and refines afterwards. Moving: `moveChain` by native delta. Corner: anchor is the opposite corner. Empty: anchor is the press point rounded. Pointer capture keeps the drag alive beyond the panel; Qt grabs the mouse automatically during a press.

Selection overlay, on screen only (L1682-1701): shown while dragging, hovering the figure, within 1500 ms of a key or tab click, or while a box field has focus. Dashed 1 px, pattern 4,3, white then black offset 3.5. 8 px square handles, white with black outline, sitting outside the box when the box is under 12 px. Never reaches an export (T532).

Status bar while hovering (L1814): `A2  |  panel 2  |  x 123, y 456 px  (72.5, 268.8 µm)  |  3.13 native px per screen px`. The µm part appears only with a pixel size. The ratio uses 0 decimals at >= 10, otherwise 2.

Panel 1's crop cannot be drawn on the figure: only typed, or nudged in custom mode (L1860).

## 8. Layout arithmetic (a) [R, M]

```
pctPx(H, pct, allowZero=false):
   if not pct>0: return allowZero ? 0 : 1
   return max(1, round(H*pct/100))

H = max(1, round(panelH))
gap = pctPx(H,gap,true); margin = pctPx(H,margin,true)
frame = pctPx(H,frameT,true); box = pctPx(H,boxT)        // box is never 0
widthOf(row,i): own = c.w/c.h
                ratio = (i==0 or |own/zoomAspect - 1| > 0.0025) ? own : zoomAspect
                max(1, round(H*ratio))
rowWidth = 2*margin + (n-1)*gap + sum widthOf
W = max rowWidth over rows
for each row: x = margin + (rowAlign=="left" ? 0 : W-rowWidth(row))
   panels left to right: {x, y, w, h:H, crop:chain[i]}, x += w+gap
   y += H+gap
Figure height = y - gap + margin
```

Consequences: all rows share one panel height. Panel 1 width follows each image's shape. Right alignment puts zoom panels in columns and lets the left edge differ by a few pixels. Frames and boxes do not change crop geometry (T515).

A small crop that differs from nominal aspect by more than 0.25% takes its own shape rather than being stretched (21 x 16 at 4:3, T2396).

Golden layouts for A2 with the seed chain **[M]**:

| H | gap | margin | frame | box | panel x positions | panel widths | figure |
|---|---|---|---|---|---|---|---|
| 1200 | 8 | 12 | 10 | 8 | 12, 1252, 2460, 3668 | 1232, 1200, 1200, 1200 | 4880 x 1224 |
| 437 | 3 | 4 | 3 | 3 | 4, 456, 896, 1336 | 449, 437, 437, 437 | 1777 x 445 |

Checks against the user's samples: three-well example 4880 x 3640 = 3x1200 + 2x8 + 2x12 high. A2 reproduction 4867 wide with panel 1 at 1219.

Preview panel height (L1537-1546): the largest H in 24..6000 with `L.W <= available width * dpr`, and also `L.H <= available height * dpr` only when there is one row. So several rows fit the width and scroll vertically. One canvas pixel is one device pixel; each panel is resampled to exactly its pixel size, never scaled by the canvas, and smoothing is off. **Keep this in Qt** [I]: draw at `devicePixelRatioF()` scale with `QPixmap.setDevicePixelRatio`, and do not let `QPainter` rescale panels.

## 9. The drawing list (a) [R, M]

`figureOps(st, L)` (L963-1001) is shared by preview, PNG and SVG so they cannot disagree. **This single list is the most important thing to preserve.** Per row, in order:

1. All panels: `image`.
2. For each panel left to right: `stroke box` (if a child exists) in `frameColors[i+1]`, then `stroke frame` (if frame > 0) in `frameColors[i]`. That colour rule is the look: a box takes the colour of the panel it opens into.
3. `text label` on panel 1 if the row has a label.
4. For each panel where the scale bar is shown and fits: `fill scalebar`, `text scaletext`.

Box rectangle, from the layout (L972-975): `sx=p.w/c.w`, `sy=p.h/c.h`, `x0=round((b.x-c.x)*sx)`, `x1=round((b.x+b.w-c.x)*sx)`, same for y; `w=max(1,x1-x0)`. Rounding both edges keeps nested boxes on the same pixels as their crops.

Stroke rendering: drawn **inside** the rectangle, so the outer edge of a box line marks exactly the region shown in the next panel, and frames sit over the image edge. Canvas: four fillRects (L1583-1584). If `2t >= w or h`: solid fill. SVG: `rect` at `x+t/2,y+t/2`, size `w-t,h-t`, `stroke-width t`; solid fill in the same degenerate case.

Label (L979-984): `size=pctPx(H,7)`, `ins=pctPx(H,5,true)`; left corners `x=p.x+ins` anchor start, right corners `x=p.x+p.w-ins` anchor end; top `y=p.y+ins+round(size*0.72)`, bottom `y=p.y+p.h-ins`. Baseline positioning; 0.72 approximates cap height. Arial, bold by default, white by default.

Golden drawing list, A2 seed, pixel size 0.5895 **[M]** (full list in `probe\probe_out.json`):

| H | Red box in panel 1 | Label | Bar | Scale text |
|---|---|---|---|---|
| 1200 | 428,412 400x400 t8 | `A2` size 84 at 72,132 | 4565,1135 243x17 (50 µm, 243.50 exact) | size 108 anchor middle at 4657,1077 |
| 437 | 156,150 145x145 t3 | `A2` size 31 at 26,48 | 1662,413 89x6 (88.67 exact) | size 39 at 1696,392 |

## 10. Crop arithmetic and whole pixels (a) [R]

Everything in state is whole native pixels. Fractions exist only while resampling and in the 3-px drag math. Crops are clamped to the image at read time (L1142): `x,y` into range, `w,h` to at least 1 and at most the remainder.

Native per output pixel: `ratio = min(c.w/p.w, c.h/p.h)` (L2597). Under 0.9995 is upsampled and shows `1/ratio`. `noUpsampleHeight` starts at `max(16, floor(min chain[i].h over all rows and panels))` and steps down until every ratio is >= 1 (L2599-2610). Default A2: panel 4 is upsampled 2.87x at 1200, and the fix gives 418 (T1499, T1504).

## 11. Reduction and upsampling (a) [R, M]

`resample(x,y,w,h,outW,outH,mode)` (L1140-1159):

- If `w >= outW and h >= outH`: **streaming true area average.** Per source index `k` of `len` mapping to `outN` cells, using exact integers: `a=k*outN`, `o=min(outN-1, floor(a/len))`, `edge=(o+1)*len`, `frac = (k+1)*outN <= edge ? 1 : (edge-a)/outN`. The sample adds `frac` to cell `o` and `1-frac` to `o+1`. Sum over both axes in Float64, multiply by `(outW/w)*(outH/h)`, store Float32 (L651-698). Blocks are read 4 at a time, so memory stays low on whole-well panels. No value is rounded here: 8-bit happens later.
- Otherwise: read the crop into memory, then `resampleWindow` separably, each axis on its own (L591-648). Scale `s=len/outN`.
  - `s >= 1` on that axis: box filter with fractional edges (so one axis can be reduced while the other is enlarged; "mixed_axes" below).
  - `nearest`: `floor(start+(o+0.5)*s)`, clamped to crop.
  - `bilinear`: centre aligned `c=start+(o+0.5)*s-0.5`, `i0=floor(c)`, `t=c-i0`, clamped so it never reads outside the crop and never extrapolates.
  - **Float32 intermediates matter**: the horizontal pass stores Float32 and the vertical pass accumulates into Float32.

Nearest applies only where an axis is enlarged.

**Proven portable [M]**: a NumPy port against Node's JS on real A2 crops:

| Case | Crop to output | Float max diff | 8-bit mismatches, Float32-faithful | Plain Float64 pipeline | `astype(uint8)` truncation |
|---|---|---|---|---|---|
| box_a2_panel2 | 3600 to 1200 | 0.0 | 0 of 1,440,000 | 0 | 720,068 |
| box_a2_fraction | 5111 to 613 | 0.0 | 0 of 375,769 | 0 | 187,908 |
| up_a2_panel4, bilinear | 612 to 1200 | 0.0 | 0 of 1,440,000 | 7 pixels, off by 1 | 720,771 |
| near_a2_panel4 | 612 to 1200 | 0.0 | 0 of 1,440,000 | 0 | 721,725 |
| mixed_axes | 900x300 to 450x450 | 0.0 | 0 of 202,500 | 7 pixels, off by 1 | 101,224 |

Those numbers are for Full range contrast; gamma 1.7 plus invert also gave 0 mismatches. So byte-identical export pixels are achievable. Plain Float64 is off by 1 level on a handful of pixels, which nobody could see; truncating the final cast would darken half of all pixels by 1 level, so that one matters.

## 12. Preview pipeline (c, with a) [R]

On open, the whole file is scanned once for a raw-unit overview and an exact histogram (L532-586). `finishScan` divides by true cell area, so edge cells are correct, and rounds to the data type.

`ensurePanel` (L1554-1568): when crop or size changes, cancel the slot's in-flight read, bump its token, immediately resample from the overview (bilinear when `f>1`, otherwise the chosen interpolation), and mark `overview` or `raw`. 110 ms after painting, `refine` requests the raw crop; results with a stale token are dropped; a failure sets `raw` to stop retries (L1712-1720).

Important consequences:
- Preview buffers hold **raw values in Float32**, not 8-bit. Contrast changes only re-map (`colourPanel` caches by a contrast string), and never read the file (T1271). Dragging a histogram handle is therefore instant. This is a major part of the feel.
- A panel that needs no refinement (`crop.w/outW >= 2f`, typically panel 1) stays on the overview on screen. Exports never use the overview (T542).
- During a drag, zoom panels show the overview at once and sharpen after (T1677).
- A missing image draws `#dcdcda` with "Image needed" at 90% of panel 1's height; frames, boxes and labels still draw (L1622-1626).

## 13. Histograms and starting contrast (a) [R, M]

Binning (L536-566): uint8 256 bins, value = bin. uint16 65536 bins, value = bin. float32 65536 bins over the file's own `[lo,hi]` across all channels, `bin = clamp(round((v-lo)*(bins-1)/(hi-lo)))`; a constant float file gets `hi=lo+1` (L1185). `binValue(bin) = range[0] + bin*(range[1]-range[0])/(bins-1)`. Every pixel of the file is counted, per channel.

**Zero spike** `histIgnoreZero` (L732-740): true only when `h0 > 0`, not everything is zero, `h0 > 20*max(h[1],h[2],h[3])`, and `h0 > 0.0002*total`. Then bin 0 is excluded from percentiles and from the drawn histogram. It is stitching padding.

**Percentile** (L741-748): target `total*pct/100`; the first bin where the running sum reaches target and the bin is non-empty.

**Auto** (L749-762): per channel independently, `lo` and `hi` from `autoPct`. If not `hi > lo`, use the full data range, so a dim constant image stays dim (T2447).

**Full range** (L764-773): per channel, first and last non-empty bin, starting at bin 1 when `range[0]==0` (so exact zero is ignored for integers; for floats bin 0 is the lowest real value). Empty or constant: full data range.

**Bright background** (L776-785): only when **exactly one channel** and `range[0]==0`. `nonZero` = pixels above bin 0. False if there are none, or `nonZero < total/2`. True when the median bin of the non-zero pixels is `>= 0.6*lastNonEmptyBin`. Then the image opens on Full range (`auto:true, full:true`), otherwise Auto (L1437-1441). **RGB is never bright**, by the first test.

Measured on the user's files **[M]**:

| File | w x h | Channels | Tiles | f | Overview | Bright | Auto | Full | Bin-0 ignored | Exact zeros |
|---|---|---|---|---|---|---|---|---|---|---|
| A2_lyophilized | 11576 x 11275 | 1 | 529 | 6 | 1930x1880 | yes | 14254..53304 | 5641..56284 | yes | 1,496,605 |
| C2_lyophilized | 11559 x 11264 | 1 | 506 | 6 | 1927x1878 | yes | 3677..54426 | 1889..56987 | yes | 1,325,054 |
| B1_Actin_Positive_Control | 11043 x 11214 | 1 | 484 | 6 | 1841x1869 | no | 13308..65535 | 7206..65535 | yes | 735,961 |
| B2_P21_PC_DIC | 11079 x 11290 | 1 | 506 | 6 | 1847x1882 | no | 15130..65535 | 9175..65535 | yes | 1,358,365 |
| B1_Actin_PC_Hoechst | 11014 x 11167 | 3 | 484 | 6 | 1836x1862 | no (RGB) | R,G 0..65535; B 6..65535 | R,G 0..65535; B 1..65535 | R,G no; B yes | R,G 122,993,338 (all); B 121,605,275 (98.87%) |

All are BigTIFF, tiled, little-endian, uint16, single page. Hand-made rule checks are in `probe\probe_out.json`, including the 60% boundary exactly (600 of last 1000 true, 599 false).

Histogram widget (L2227-2275): 70 px high, full sidebar width. Axis: `[0.01%, 99.99%]` of the shown channel, padded by `max(12% of span, 0.05% of range)`, widened to include current min and max, and **frozen during a handle drag** so the handle does not run away. Counts summed per pixel column, height `log1p(n)/log1p(max)*(H-2)`. Bin 0 omitted when ignored. Gray `#8a8a86`; RGB channel colours `#b23a3a #3a8a3a #3a5fb2` at 0.9, or all three at 0.45 when linked. Outside the handles, a 62% white wash. Handles: black line with a triangle at the top. Pressing anywhere grabs the **nearer** handle and moves it immediately. Commit on release only.

## 14. Contrast mapping, gamma, invert (a) [R, M]

`mapContrast` (L702-730), for each sample:

```
t = clip((v-min)/max(1e-30, max-min), 0, 1)
if gamma != 1: t = t ** (1/gamma)     // above 1 brightens mid-tones
if invert:     t = 1-t
out = t*255   // written to a Uint8ClampedArray: clamps, then rounds half to even
```

Gray writes the same value to R, G and B. RGB maps each channel by its own min and max, with one gamma and one invert for all three.

Exact rounding **[M]**: `Uint8ClampedArray` gives 0.5 to 0, 1.5 to 2, 2.5 to 2, 3.5 to 4, 254.5 to 254, so `np.rint` is the exact match. The gray no-gamma path computes `(v-a)*255/(max-a)`, a slightly different expression; the port reproduced it for 0 mismatches.

Inverted by default when the TIFF photometric is 0 (MinIsWhite), and such rows get a separate shared key (L1436, L1440). Only min or max edits end Auto; gamma and invert apply on top (L2318-2321).

## 15. Shared contrast keys across rows (a) [R]

`contrastKey(row) = channels + ":" + dtype + (minIsWhite ? ":white" : "")`, for example `1:uint16`, `3:uint16` (L1436). `S.shared[key]` is used for a row when `sameContrast` is on and the entry exists; otherwise `row.contrast` (L1491-1494).

- `row.contrast` is set at open and left alone while shared is in use. Unticking reveals it; re-ticking restores the shared value exactly (L2358-2363, T2175).
- "Values from" `first` or `pooled` drives only values still marked `auto`. Pooled sums histograms per bin across the group (L1452-1462). Rows with a different float range are **silently left out of the pool** (L1458); no test covers this.
- `refreshShared(false)` recomputes `auto` entries when rows are added, moved, removed or the source changes; hand-set values stay (L1476-1490). `refreshShared(true)` only fills missing keys, used on relink, and it may not overwrite. With a missing image in the group it keeps what it has (L1483).
- The drawn histogram, when shared, is the **source's** histogram, not the active row's (L2214-2226).

The `auto` and `full` state machine, easy to lose:

| Event | auto | full |
|---|---|---|
| Open, bright image | true | true (follows rows on Full range) |
| Open, other image | true | false |
| Press **Auto** | true | false (leaves Full range for good, T2320) |
| Press **Full range** | **false** | **false** (values are then "Fixed", they do not follow rows, T2350) |
| Type or drag min or max | false | false |
| Gamma or invert | unchanged | unchanged |
| Type a percentile while auto | true | false (via `runAuto`, so it also leaves Full range; **untested for bright images**) |
| Type a percentile while not auto | unchanged, with flash "Percentile saved. Press Auto to apply it." | unchanged |

Note text (L2305-2312): `Full range, from the first row. Applied to every panel of all rows. Raw units.` / `Auto, from all rows pooled. ...` / `Fixed values, not from a row. Press Auto to take them from the first row. Applied to every panel of all rows. Raw units.` / `Applied to every panel of this row. Other rows keep their own setting. Raw units.`, plus ` Rows with a different bit depth, channel count or polarity keep a separate setting.` when groups differ.

Older project files have no `full` field (the example `.zoomfigure.json` does not); the code tolerates it via `!!base.full` (L1488). A port must too.

## 16. Per-channel contrast and RGB today [R, M]

`channels = spp>=3 ? 3 : 1` (L442). Samples 4 and up are skipped by stride. **[M]** `spp=2` is accepted and read as gray from the first sample (no test); `spp=5` is refused. A photometric 0 or 1 file with 3 samples is treated as RGB.

For an RGB row: three histograms, three min and max values, unlinked by default. A Channel row with R, G, B tabs and a Link checkbox appears (L2285-2299). `pickChannel` starts on the first channel with any non-zero value above bin 0, so the Hoechst file opens on B rather than on an empty histogram (L1977-1987). The tabs only choose **which channel the controls edit** (L2293). Panels always draw all three. Link copies the current channel's values to all, makes edits apply to all, and makes Auto and Full range use one range across channels (L2352-2357, L2374-2377).

**Colour-cast finding** [M on simulated data, I for the real overlay]: with R==G brightfield and B the same plus 1% stain, Auto or Full range per channel stretches blue over a wider range than red and green. A neutral gray pixel (40000,40000,40000) maps to **(127,127,70)** under Auto and **(120,120,86)** under Full range: a visibly yellow background. Because RGB also never takes the bright rule, this is what a merged overlay would look like on opening, if it could be opened. Only ticking Link avoids it.

## 17. Label parsing from file names (a) [R, M]

`detectWellLabel` (L788-798): strip extension; split on whitespace `_ - . , ( ) [ ]`; a token matches `^[A-Oa-o]0?[0-9]{1,2}$` with number 1..24. Uppercase candidates are tried first, then lowercase. Normalised as `B02` to `B2`, `a3` to `A3`. Never P, so `P5`, `P10`, `P21` are safe. A blank label beats a wrong one.

Measured **[M]**: `20x_XY01_Overlay_fullres.tif` gives **blank**; `XY01.tif` blank; `G2_arrest.tif` gives `G2` and `B12_vitamin.tif` gives `B12` (false positives accepted); `a03_B2.tif` gives `B2` (uppercase wins); `O24` yes, `O25`, `A00`, `B025` blank; `A1A2.tif` blank; `d2.TIF` gives `D2`.

## 18. Scale bar (a for maths, c for UI) [R, M]

Rule: **never guess the pixel size.** Blank means no bar, and the sidebar says so. `Open image` clears it. localStorage remembers the last typed value and offers it only as a button `Use last value: 0.37 µm/px` (L2425-2435, T981). The user's unconfirmed Keyence value (measured 0.59 against 0.346 implied by the A2 figure bar) makes this rule live, not historical.

```
px = pixelLinked ? S.pixelSize : row.pixelSize   // must be > 0
L  = (mode=="manual" and lengthUm>0) ? lengthUm : niceBarLength(0.25*crop.w*px)
barPx = L/px*(panelW/crop.w)                     // kept exact for reporting
niceBarLength(t): e=floor(log10(t)); candidates m*10^k, m in 1,2,5, k in e-1..e+1,
                  each tidied with toPrecision(3); smallest |ln(c/t)|, first wins
formatLength(L): L>=1000 and L%1000==0 ? (L/1000)+" mm" : Number(L.toPrecision(6))+" µm"  // U+00B5
m=pctPx(H,5), w=max(1,round(barPx)), thick=pctPx(H,1.4), tsize=pctPx(H,9), gap=pctPx(H,3,true)
fits = w <= p.w-2m      // otherwise not drawn, and the sidebar names every row and panel
x1=p.x+p.w-m; x0=x1-w; y1=p.y+H-m; y0=y1-thick
approx=tsize*0.56*len(label); cx=min((x0+x1)/2, p.x+p.w-m-approx/2)
text anchor middle at x=round(cx), y=y0-gap-round(tsize*0.2)  // gap measured to ink bottom
```

The auto length is per panel and per row, so rows with different crop widths can show different bars. With automatic length, the bar is 15.8% to 39.5% of panel width **[I, from the 1/2/5 midpoints]**. Golden picks **[M]**: 0.24 to 0.2, 2.9 to 2, 3.1 to 2, 7 to 5, 7.1 to 10, 25 to 20, 31.6 to 20, 45 to 50, 90.2 to 100, 1414 to 1000, 3162 to 2000. Labels: 1000 is `1 mm`, 1500 is `1500 µm`, 123.4 is `123.4 µm`, 0.123456789 is `0.123457 µm`.

Show on: `"last"` or an array of indices. Unticking to only the last panel normalises back to `"last"` (L2540). `"last"` follows when the panel count changes. An empty array means nowhere. Switching to *Enter length* pre-fills the current automatic length so the bar does not jump (L2495-2499). Colour control is White or Black only; state can hold any colour, and the control then shows White (L2526). Per-row pixel sizes when unlinked; link and unlink copy values sensibly (L2451-2456).

Sidebar status under the field (L2458-2491): `Panel 4: 50 µm = 243 px at export`, plus warnings listed in section 24.

## 19. Legibility hints (a + c) [R]

After each paint (L1658-1681), for each label and bar: mean displayed gray of the region under it, from the preview buffer through the current contrast (RGB by 0.299, 0.587, 0.114). Label region width is `size*0.62*len`, height `size*0.72`. If `|mean - gray(colour)| < 20`: yellow hint naming the rows, with a one-click `Use black` or `Use white`, which sets all labels or all bars. This matters most because Auto pushes bright wells close to white, and it is what makes white labels safe. Tested for label and bar (T2339, T2364).

## 20. Export paths [R, M]

All exports work from a job: **a deep copy of the state taken in the same tick**, with each row's source. Nothing later reads live state (L2672-2697). Every file therefore has layout, crops, contrast and labels that belong together. Input is blocked at once; the card appears after 0.2 s; Cancel promises no file arrives (checked again after encoding, L2797). A missing image refuses with a keyed message. Exports refuse while an image is opening.

Pixels: `rawPanel` from file at final size, then `mapContrast`, then `putImageData`, then the non-image ops on top (L2787-2800).

**PNG figure**: 8-bit RGBA (**[M]** colour type 6 in both samples, pHYs at byte 37, IDAT at 58, 11811 ppm for 300 dpi). DPI is metadata only and never changes pixels. `ppm = round(dpi/0.0254)`. Name `ZoomFigure_<labels joined by ->.png`, at most 6 labels, `safeName` keeps `[A-Za-z0-9._-]`, otherwise `figure`.

**Qt equivalent [M]**: `QImage.setDotsPerMeterX/Y(11811)` plus `save` gives pHYs at 37, IDAT at 58, the same ppm; `Format_RGB32` and `RGB888` write colour type 2, `RGBA8888` writes type 6. So `addPngPhys` can go.

**Text [M]**: Qt with real Arial lands on the same ink bounding box as Chrome in the user's own PNG: label `A2` at size 84 is (72,72)-(174,131) in both; scale text `100 µm` at size 108 is (4458,999)-(4800,1097) in both. IoU 0.951 and 0.894 at a coarse threshold. So the look carries over.

**SVG**: same list, images as base64 PNG without pHYs. Structure **[M]** from the sample: `<?xml...>`, `<svg width height viewBox>`, `<title>ZoomFigure</title>`, `<rect id="background">`, `<image id="row1_panel1" preserveAspectRatio="none" xlink:href=...>`, `<rect class="box|frame|scalebar">`, `<text class="label|scaletext" font-family="Arial, Helvetica, sans-serif" font-size font-weight text-anchor fill>`. Sample counts, 3 rows x 4 panels: 12 images, 12 frames, 9 boxes, 3 bars, 3 labels, 3 scale texts. 22.9 MB. Pixels of the SVG equal the PNG within text AA in Chrome (T1454).

**Single panels**: row dropdown plus P1..Pn buttons. Raw crop with contrast, at the size that panel has in the figure at the current panel height, no annotations, with DPI. Name `<label or file>_panel<i>.png`.

**All rows zip**: every panel. Name `<figure>_panels.zip`, entries `<label or rowN>_row<r>_panel<i>.png`, stored not deflated, UTF-8 flag.

Sidebar: `Figure: 4880 x 1224 px (16.27 x 4.08 in at 300 dpi)`; a Native/output table per row and panel, 1 decimal at >= 10 else 2, bold for upsampled; warnings; a `Set height so nothing is upsampled` button.

The 268 MP and 65535 px limits and the out-of-memory read-back (L2738-2762) are canvas-specific. `QImage` has no such cap: `QImage(70000,70000,RGB32)` returned non-null here **[M]**, so memory is the real limit and a null image is the failure signal **[I]**. Qt 6 `QImageReader` has an allocation limit for reading large files back **[I, from Qt docs memory, not checked here]**.

## 21. Project file and missing images (a + c) [R, M]

Format: `{"app":"ZoomFigure","version":1,"state":S}`, `JSON.stringify(.., null, 1)`, name `<figure>_project.json`. `S` repeats `app` and `version`. **Images are not stored; paths are not stored**, because the browser cannot see paths. Only `fileName`, `fileSize`, dimensions, channels, dtype, bits.

Load (L2896-2911): needs `state` or `rows`; `app` must be ZoomFigure if present. Otherwise `<file> could not be loaded as a ZoomFigure project (<error>).`. Then normalize, relink any already open file by name **and size**, reset undo, mark clean, open the dialog if anything is missing. The old row id is never trusted: a link stands only if name and size match (L1522-1527, T1595).

Missing images:
- Dialog: `A project stores boxes, contrast and style, not the images. Select these files; they are matched by name.`, a list of unique names with `(loaded)`.
- Closing is not a dead end: `Select missing images...` under Images, the red row text, Add row, or Open image with the same name all link it (T2252, T2286).
- Export refuses with `Row "A2" has no image yet. Use Select missing images under Images to choose <file>.`, and the message clears itself when nothing is missing.
- A chosen file not in the project is ignored with a warning.
- Size mismatch warns but links. Dimension mismatch warns and adapts: whole and square follow the new size, custom is clamped, children refit, and contrast resets if the channel count changed (L2931-2949).
- **Minor bug**: `dtype` updates only inside the dimension-mismatch branch and `bits` never does, so a same-size file of another type leaves a stale key **[R]**.

In the app, full paths can be stored too, which would remove most of this flow **[I]**.

## 22. Undo, redo, dirty (a + c) [R]

`commit()` pushes `JSON.stringify(S)` if different; truncates redo; caps at 300 (L1500-1507). Restore replaces `S` and rewrites every field. Selection is not part of it (it is clamped). Project load resets the stack; *Open image* does not, so opening a new figure can be undone.

One undo step per: finished drag, histogram drag, arrow press, committed field, button. Colour pickers preview on input and commit on change. Rows are looked up by id in every handler, because undo replaces the objects (L2023, T2063).

Dirty: rows exist and JSON differs from the last clean snapshot. Save and open-replace mark clean; export does not. Reload prompts only when dirty (T2632).

Field sync (L1964-1971): ordinary refreshes do not overwrite a focused field; a commit, blur or undo forces every field to the value in effect. Several tests defend this, and it has a direct Qt analogue: `QSignalBlocker`, a `hasFocus` check, `editingFinished`.

**Trap for Qt [I]**: `QLineEdit` and spin boxes take Ctrl+Z themselves through ShortcutOverride. The tool's rule is that Ctrl+Z in a number field means *figure* undo (T2115), while in a text field (the label) it means text undo (L1853). That needs an event filter. Similarly for rebuilding widgets on blur, which is what swallowed clicks here (T2164).

## 23. Keyboard shortcuts (c) [R]

| Key | Effect | When |
|---|---|---|
| Ctrl+Z, Cmd+Z | Undo | not in a text input; number fields included |
| Ctrl+Y, Ctrl+Shift+Z, Cmd equivalents | Redo | same |
| Arrows | Move selected box 1 native px, with descendants | focus not in a field (checkbox, button, color count as not a field) |
| Shift+Arrows | 10 native px | same |
| any | ignored | during export |

Arrows require a box selected, or panel 1 in custom mode (L1860). Each press is one undo step and shows the overlay for 1500 ms. After opening, focus goes to the figure so arrows work at once (T2542). Enter in a field commits through `change`. Napari's own keybindings in the same window could conflict **[I]**.

## 24. Every message

Channels: **E** red bar, dismissable; **W** yellow bar, dismissable; **F** status-bar note, 7 s; **S** sidebar text; **P** progress. Identical text is not duplicated (L1305). Keyed messages clear with their cause (L1316).

TIFF refusals (E, from `UserError`). `<f>` is the file name. `reSave` = `Please re-save it as an uncompressed TIFF (in ImageJ/Fiji: File > Save As > Tiff).`:

| Line | Text |
|---|---|
| L372 | `<f> is not a readable TIFF (the file header is not recognised).` |
| L386 | `<f> looks truncated: its image directory is missing.` |
| L390 | `<f> looks damaged: its image directory is not valid.` |
| L402 | `<f> looks truncated: a required tag points past the end of the file.` |
| L414 | `<f> has no image size in its header, so it cannot be read.` |
| L418 | `<f> uses <name> compression, which ZoomFigure cannot read. ` + reSave. Names: CCITT fax, LZW, old-style JPEG, JPEG, Deflate (zip), PackBits, JPEG 2000, LZMA, Zstandard, WebP, JPEG XL, `type N` |
| L421 | `<f> is a palette (indexed colour) TIFF, which ZoomFigure cannot read. Please re-save it as an uncompressed grayscale or RGB TIFF (in ImageJ/Fiji: File > Save As > Tiff).` |
| L422 | `<f> uses an unsupported colour model (photometric type N; only grayscale and RGB work). ` + grayscale-or-RGB reSave |
| L424 | `<f> stores its colour channels in separate planes (planar separate), which ZoomFigure cannot read. ` + reSave |
| L425 | `<f> has N samples per pixel. ZoomFigure reads grayscale (1), RGB (3) or RGB with an extra channel (4).` |
| L428 | `<f> has a different bit depth per channel, which ZoomFigure cannot read. ` + reSave |
| L438 | `<f> is B-bit <signed integer, floating point, unsigned integer>. ZoomFigure reads 8-bit and 16-bit unsigned, and 32-bit float. ` + reSave |
| L446, L448 | `<f> says it is tiled but lists no tile positions, so it cannot be read.`; `<f> lists fewer tiles than its size requires, so it cannot be read.` |
| L453, L495 | `<f> looks truncated: tile N of M lies past the end of the file.`; `<f> looks truncated: tile N holds less data than its size requires.` |
| L456, L460, L468 | `<f> lists no image data positions, so it cannot be read.`; `<f> lists fewer strips than its size requires, so it cannot be read.`; `<f> looks truncated: strip N of M lies past the end of the file.` |
| L1056, L1057 | `Could not read <f> from disk. The file may have been moved or the drive disconnected.`; `<f> looks truncated: a read returned less data than the file header promises.` |
| L1068, L1074 | `<f> could not be decoded. ZoomFigure reads uncompressed TIFF, PNG and JPEG files.`; `<f> (W x H) is too large for the browser to decode as PNG/JPEG. Save it as an uncompressed TIFF instead.` |
| L1217, L1222 | `That image is no longer open.` |

Application messages:

| Line | Ch | Text |
|---|---|---|
| L1319 | E | `<prefix or "Something went wrong">: <message>` for non-user errors; prefixes `Could not open <f>`, `Could not read part of the image`, `Export failed` |
| L1330-1331 | E | `Unexpected problem: <message>` |
| L1387 | E | `The background reader stopped unexpectedly[: msg]. Reload the page and try again.` |
| L1449 | W | `<f> has more than one page; only the first page is used.` |
| L2934 | W | `<f> is N bytes but the project was saved with a M byte file of that name. Check that it is the same image.` |
| L2937 | W | `<f> has different dimensions than when the project was saved; boxes were clamped to fit.` |
| L2955 | W | `<f> is not part of this project, so it was ignored.` |
| L2689 | E, keyed | `Row "<x>" has no image yet. Use Select missing images under Images to choose <f>.` |
| L2741 | E, S | `The figure would be W x H px, too large for the browser to build (the limit is about 268 megapixels). Lower the panel height.` |
| L2747, L2764 | E | `The browser could not allocate a W x H px image (out of memory?). Lower the panel height.`; `The browser could not encode the image (out of memory?). Lower the panel height.` |
| L2908 | E | `<f> could not be loaded as a ZoomFigure project (<err>).` |
| L2125 | S | `<X, Y, Width, Height> N was limited to M (minimum 16 px, inside its parent).` |
| L2147 | F | `Copied box sizes from <name> to N other row[s].` |
| L2173, L2175 | F | `Aspect ratio must be a positive number.`; `Aspect ratio A was limited to B.` |
| L2336 | F | `<Min, Max> V was limited to X, because Min must stay below Max.` |
| L2346, L2348 | F | `Gamma V was limited to X.`; `Gamma must be a positive number.` |
| L2369 | F | `Your contrast values are kept. Press Auto to take new ones from this source.` |
| L2395 | F | `That percentile is not valid: it must be at least 0 and below the upper one.` or `...at most 100 and above the lower one.` |
| L2399 | F | `Percentile saved. Press Auto to apply it.` |
| L2444 | F | `Pixel size must be a positive number, so it was left blank.` |
| L2510 | F | `<field name> must be between A and B, so it stays at C.` |
| L2710 | F | `Export cancelled. No file was saved.` |
| L2883 | F | `An image is still opening. Export when it has finished.` |
| L2466 | S | `No scale bar is drawn while the pixel size is blank. These TIFFs carry no calibration, so ZoomFigure will not guess: enter the value from your microscope settings.` |
| L2468 | S | `No scale bar on <names>: pixel size is blank for that row.` |
| L2476 | S | `Panel N: <label> = P px at export`, joined with `; ` |
| L2487 | S | `A bar this long does not fit <row panel, ...> and is not drawn there. Enter a shorter length.` |
| L2488 | S | `The length is blank, so the automatic length is used.` |
| L2619 | S | `Figure: W x H px (X x Y in at D dpi)` |
| L2631, L2637 | S | `Beyond native resolution: <nm> panel N is upsampled F x; .... The export still works; pixels in those panels are interpolated.` |
| L2640 | S | `Large figure: N megapixels. Export needs about X GB of memory for the canvas alone.` |
| L1676 | S | `The label on <names> is hard to see on this background.` / `The scale bar on <names> ...`, button `Use black` or `Use white` |
| L2081-2084 | S | `<note> W x H native px = A x B µm, at x = C, y = D µm. Drag on the figure, or use arrow keys (Shift = 10 px).`; panel 1 adds `Typing here switches panel 1 to a custom crop.` |
| L2018, L2030 | S | `No images open.`; `Image needed: click to select`; `W x H · B-bit RGB|gray` |
| L2062 | S | `Copy <row>'s box sizes to other rows` or `Copy box sizes to all rows`; `rowName` adds `(row N)` when labels repeat |
| L2434 | S | `Use last value: V µm/px` |
| L2920, L2926 | S | Relink text; `(loaded)` |
| L1779 | status | `Drag in a panel to draw its box. Drag inside a box to move it, or a corner to resize. Arrow keys nudge the selected box.` |
| L1625 | canvas | `Image needed` |
| L1173, L1196, L1906-1907 | P | `Finding the value range`; `Reading N of M tiles` or `blocks`; `(i/n) Opening <f>`; `<f>: <msg> (P%)` |
| L2778, L2838 | P | `Exporting <label> panel N from raw pixels (K of M)`; `Exporting <label> panel N from raw pixels` |
| L316-318 | busy | `Exporting`; `Editing is paused until the file is ready.`; `Cancel export` |
| L300-308 | empty | `Open a microscope image to start`, then the five numbered steps |
| L176, L238, L240, L279, L282 | hints | Upsampling, frame-colour, percent-of-height, single-panel and project hints |

Tooltips carry meaning too: L118-119, L124-125, L145, L147, L149, L192, L196, L200-205, L230-233, L248, L291-292.

## 25. Refusals in one place [R, M]

Refused at open: anything not uncompressed; palette; CMYK and other models; planar separate; `spp>4`; mixed bit depth; signed integers; 32-bit integers; 64-bit float; 1-bit; damaged or truncated headers. Accepted with loss: multi-page (first page, warning), `spp=4` (extra channel ignored), `spp=2` (first sample, **silently**), orientation tag (ignored), float NaN and Inf become 0 (L525), sparse tiles become zeros (L489). PNG and JPEG **are accepted** through `createImageBitmap`, decoded to 8-bit, held in memory, all-equal RGB detected as gray (L1076-1080).

With tifffile plus imagecodecs in the app's venv, most of the compression and format refusals can simply stop being refusals **[I for most; M for `SampleFormat=4` and short edge tiles, both read correctly]**.

Refused during editing: see the F messages. Refused at export: missing image, while opening, over the canvas limit.

## 26. Port traps, in order of how much they would hurt

1. **`Math.round` is not Python `round`.** Measured on 2000 random cases of each kind:

   | Function | `floor(x+0.5)` | Python `round()` |
   |---|---|---|
   | fitSize | 4000/4000 | 3861/4000 |
   | seedChain | 2000/2000 | **375/2000** |
   | boxFromAnchor | 2000/2000 | 1925/2000 |
   | resizeChain | 2000/2000 | 1977/2000 |
   | drawChain | 2000/2000 | 1537/2000 |
   | moveChain | 2000/2000 | 2000/2000 |
   | changeAspect | 2000/2000 | **643/2000** |
   | computeLayout | 2000/2000 | 1912/2000 |
   | figureOps | 2000/2000 | 1576/2000 |

   Layout sizes with default style differ at 42 of 7985 panel heights, for example H=1250: margin 13 in JS, 12 with `round()`. The chief cause is `.5` at every odd-sized centring. It would silently move every saved project's boxes.
2. **The final 8-bit step is round-half-even with clamp**, `np.rint(np.clip(...))`. A truncating `astype(uint8)` changes about half of all pixels.
3. **Fonts are fake under `QT_QPA_PLATFORM=offscreen`** **[M]**, which is how the repo's tests run (`src/conftest.py:29`). Metrics are exactly `size x chars` wide with cap height equal to size, and text renders nothing like Arial: IoU 0.03 against the sample. **`QFontDatabase.addApplicationFont(r"C:\Windows\Fonts\arial.ttf")` and `arialbd.ttf` fix it** (bounding boxes match; IoU 0.951 and 0.894). A figure rendered without doing this would be wrong and a test would not notice unless it checks. CI machines without Arial need a decision **[I]**.
4. **Spin boxes eat the "limited" messages** (section 4).
5. **Ctrl+Z focus rule** (section 22).
6. `toPrecision` and number-to-string: `f"{x:.2e}"` and shortest repr match here; JS prints `1e-7` where Python prints `1e-07`. A trivial formatter handles it. The scratch port does.
7. **`clamp(v,a,b)`** returns `a` when `a>b`, while `np.clip` returns `b`. This only matters for degenerate parents, but the geometry should use the same small `clamp` function, not `np.clip`.
8. **Preview buffers must stay raw Float32** or instant contrast is lost.
9. **Text placement heuristics** (0.56, 0.62, 0.72, 0.2 of size) should stay, even though Qt offers real metrics, or every label moves.
10. **No GIL in a Web Worker; there is one in Python.** The worker keeps the page responsive with no effort (T1230 gates a main-thread gap under 500 ms). In Python, reductions must stay in NumPy calls that release the GIL, or the GUI will stall **[I]**. The repo already records the mirror problem: `src\raman\app\test_gui_flows.py:432` says `QTest.qWait` holds the GIL and starves the `qt_worker` thread, measured there at 22-27 s against 0.12-0.19 s. So QT-category tests of refinement and export must wait on a condition, not on `qWait`. Python-level per-pixel loops, which are what JS does, are not an option at these sizes: the scratch port used `np.add.at` and ran the five real-pixel cases in about 3 s total **[M, whole script]**; a true per-tile streaming version was not timed.

## 27. Untested or subtle behaviour likely to get lost

Nothing in the tests pins these down, or they are easy to break:

| Behaviour | Line | Test status |
|---|---|---|
| Nearest-neighbour pixels | L606-607 | **Never asserted**: T1858 sets it only to make a state differ. Checked in this spike |
| Label corners other than top-left, size, inset, colour control, bold control | L981-983 | **No test names the controls**. `labelBold`, `labelColor`, `labelCorner`, `labelInset`, `labelSize` absent; only a bold attribute check at T1055 |
| Scale controls: Bar, Text, Margin, Gap, Colour | L2515-2518 | Controls never named. T2657 pins defaults, through state only |
| `rowAlign`, `pctLo` controls | L2581, L2402 | Controls never named; state path tested |
| Redo button | L2980 | Never clicked; Ctrl+Y tested once (T733); Ctrl+Shift+Z never |
| Multi-page warning | L1449 | **No test** |
| `spp=2` read as gray | L442 | **No test** |
| `mm` label | L939 | **No test** |
| Large-figure hint, 100 MP | L2640 | **No test** |
| History cap at 300 | L1504 | No test |
| Pooling silently skips differing float ranges | L1458 | No test. Float files have no contrast test at all; only raw reads (T305) |
| NaN, Inf to 0 | L525 | No test |
| Degenerate stroke, `2t >= w` | L1582, L2824 | No test |
| Dropping a `.json` loads a project | L1956-1957 | No test (T1637 is PNG only) |
| Percentile typed on Full range leaves Full range | L2399 | No test |
| Copy sizes clamped by a smaller parent, silently | L2140 | No test |
| Scale margin 0 still draws 1 px; box line never 0 | L892, L922, L959 | No test |
| Effective field limits wider than HTML | section 4 | Two touched (T2588-2590) |
| Hist axis frozen during drag; padding | L2230, L2244 | No direct test |
| `Math.round` half-up everywhere | throughout | Implicit only |
| Overview never used for export | L2713-2731 | Tested (T542) but easy to break |
| Single drawing list for all outputs | L963 | T1454 compares SVG to PNG; keep it structurally |
| Box lines inside the box, so the outer edge is the region | L1583, L2825 | T477 partly; NOTES call this out as where the tool beats the reference |
| Drag from `orig`, no accumulated clamp | L1792, L1824 | Indirect |
| Rigid descendants on move, refit on resize, centre-follow on draw | L853, L870, L876 | Tested (T604, T655, T2019); three different rules, not one |
| Child drops to 1/3 when it no longer fits, not to parent size | L838-841 | Tested; the reason is in the comment |
| Export snapshot in the same tick; names computed before the first await | L2889, L2684 | Tested (T1867) |
| Open queue strictly ordered | L1872-1884 | Tested (T2523) |
| Adding a row keeps the active row | L1930 | Tested (T2003) |
| Middle ellipsis keeps the end of similar names | L1990 | Tested (T2617) |
| Rows with the same label get `(row N)` in names | L2091 | No test |
| Row list and tabs not rebuilt on unrelated change, so focus and clicks survive | L2008-2016, L2063-2065 | Tested (T2086, T2164) |
| Stale `dtype` after a same-size relink | L2936-2938 | A latent bug, no test |

Tests depend on real TIFFs in the parent folder (T36-41), so a repo version cannot use them as they are. Their reference maths (T162-223) is independent and directly reusable, but needs scipy; synthetic fixtures would replace the real files.

Controls never named in tests, from the 117 ids: `btnRedo`, `labelBold`, `labelColor`, `labelCorner`, `labelInset`, `labelSize`, `pctLo`, `rowAlign`, `scaleColor`, `scaleGap`, `scaleMargin`, `scaleText`, `scaleThick`, `panelCount`, `expSize`, plus layout containers. Full list: run `coverage_probe.py`.

## 28. Tests: which become what

Totals **[M, count; I, judgement]**: 155 cases from 108 functions, matching the brief.

| Category | Meaning | Functions | Cases |
|---|---|---|---|
| **PX** | Asserts maths, pixels, file contents or state. Re-expressible as plain Python tests without a window (some need `QImage` and `QPainter` only) | 41 | 72 |
| **QT** | Asserts behaviour through real input. Re-expressible with `PySide6.QtTest.QTest` under the repo's offscreen setup. Neither `pytest-qt` nor `qtbot` is in pyproject.toml; `QTest` is already used in repo tests such as `src\raman\app\test_explore_window.py:422`, and `src\conftest.py:29` sets the offscreen platform | 59 | 64 |
| **CH** | The rule changes on purpose. Re-express with new expectations | 2 | 9 |
| **BR** | Browser-specific, disappears | 6 | 10 |

So 145 of 155 cases assert behaviour that survives a rebuild. BR is: `test_blocked_local_storage_does_not_break_the_tool`, `test_worker_is_used_on_file_url`, `test_inline_fallback_gives_identical_results`, `test_worker_failure_falls_back`, `test_r1_clicking_file_labels_never_shifts_the_page` (x5), `test_r1_full_project_load_by_mouse_leaves_the_figure_on_screen`.

CH is: `test_unsupported_tiff_gives_clear_message` (x8), since tifffile should read most of these, and `test_r1_figures_over_16000_px_export_and_real_limit_warns_early`, where the over-16000 half stays and the 268 MP limit goes.

Caveats: `test_svg_renders_equal_to_png_and_is_vector` rasterises in Chrome, and a Python version needs another renderer (QtSvg is in the venv, [M]). `test_large_rgb_opens_and_renders_with_low_memory` gates (< 0.6 of file size growth, < 500 ms main-thread gap) need new baselines. `test_r1_default_scale_bar_matches_reference_proportions` depends on real Arial (trap 3). Of the 59 QT functions, **[M, by scanning each test's source]** 19 use the mouse on the figure or by coordinates, 35 drive widgets by key or click only, and 5 use neither. Many could be split so the logic is PX and only a thin part is QT **[I]**.

Per-test table is at the end of this file.

## 29. What the tool lacks for multichannel images, from the code

A grep of the HTML finds no `merge`, `composite`, `pseudo`, `LUT`, `colormap`, `hyperstack`, `registration` or `channelName` at all **[M]**. `Overlay` appears only as the selection overlay (L1630, L1682); `toggle` only as CSS class toggles.

| Question | Answer | Evidence |
|---|---|---|
| Merge separate files into one image? | **No.** A row has exactly one source | `rowSrc` L1422; `makeRow` L1442-1451; each file becomes one row at L1921; `ensurePanel` L1555 |
| Recolour a channel? | **No.** Gray goes to R=G=B and channel c goes to output c, always | `mapContrast` L708, L714, L725. `CH_COLORS` L2236 colours only the histogram bars |
| Toggle a channel on or off? | **No.** R, G, B tabs choose which channel the controls edit; panels always draw every channel | L2293 sets `ui.channel` only; `colourPanel` L1575 maps all; `Contrast` has no visibility field L1440 |
| Show separate channel panels next to a merge? | **No.** A panel is a chain level. Every panel in a row uses that row's one source and one contrast | `crop:row.chain[i]` L915; `figureOps` image op L968; L1617-1619 |
| Different gamma or invert per channel? | **No.** One gamma and one invert per row, though min and max are per channel | `mapContrast` L703; `newContrast` L1440 |
| More than 3 channels? | **No.** `spp > 4` refused; only the first 3 of 4 are used | L425, L442; `accumulateBoxBlock` hard-codes 3 at L680-684 (`resampleWindow` is general) |
| ImageJ hyperstack or OME multi-page? | **First page only**, with a warning | L1449 |
| Compressed merged overlays? | **Refused** by name | L416-419. `20x_XY01_Overlay_fullres.tif` would get the Deflate message [M, reproduced by tag] |
| Sensible start for merged RGB? | **No.** Bright rule never applies to RGB; channels stretch separately; neutral gray turns yellow | L777, L749-760, section 16 |
| Same region across channels? | **No.** Each row's chain is independent. Copy copies sizes, not positions | L2139-2142 |
| Registration between files of different size? | **None.** Coordinates are native to each file. Siblings differ: Actin gray 11043 x 11214, Actin RGB 11014 x 11167 [M] | No concept in the code |
| Channel names or stain identity? | **None.** The label is a well ID from the name, and overlay names give blank | L788; `20x_XY01_Overlay_fullres.tif` gives blank [M] |
| Keep DIC and a stain on separate contrast? | **Not by default.** Key is `channels:dtype`, so all gray uint16 rows share one setting when *Use same contrast* is on, which is the default | L1436, L1266 |
| Per-channel exports? | **No.** Single panels export the row as displayed | L2732-2736 |
| Output depth | 8-bit only | canvas |

The nearest workaround, one row per single-channel file, gives gray rows only, sharing contrast unless unticked, with independently placed boxes, and misaligned by the file size differences.

What already works and helps: per-channel min and max with signal-first tab selection; per-channel histograms from the whole file; area averaging that never mixes channels; a 3-channel Float32 pipeline from file to canvas; rows of different channel counts in one figure with separate contrast groups (T1651); luminance-aware legibility (L1652).

**Where multichannel plugs in [I]**:
- `mapContrast` plus its two callers (`colourPanel` L1575, `panelImageData` L2734) is the only place raw values become colour. Replace it with: per-channel map, multiply by colour, add, clip. Everything downstream is unchanged.
- `Row` to source becomes `Row` to channel set: per-channel file reference, colour, visibility, contrast, gamma, invert. Per-channel `hist` and overview already follow.
- The preview slot key (L1549) and raw cache key (L2716) gain a channel component. Buffers per channel, composite on contrast change without reading.
- A row list with **rows sharing one chain** gives "channel panels": `computeLayout` needs no change if Merge, DIC and Hoechst are rows with the same crops, because each row is already a different view with the same panel height. A chain-sharing link is the new part. A *columns of channels at one zoom level* layout is a real layout change.
- `contrastKey` becomes per channel identity (for example, stain name plus dtype), so Hoechst is shared across wells while DIC is not.
- Start contrast per channel: brightfield and DIC can use the bright rule on their own channel, fluorescence Auto. This disappears for already-merged RGB, unless it is linked by default.
- `detectWellLabel` needs another source for overlay names.

## 30. The target look

From `A2_reference_side_by_side.png`: white background, one row of four panels at equal height, panel 1 slightly wider following the well's aspect, about 3 px gaps at 437 px height, frames black, red, yellow, yellow, about 3 px. A red box in panel 1 and yellow boxes in panels 2 and 3, each outlining what the next panel shows. White bold `A2` top left of panel 1. White regular `50 µm` above a white bar at the bottom right of panel 4. Soft gray tonal range. NOTES.txt gives correlation with the reference of 0.92, 0.98, 0.97, 0.96. The visible difference in the red box is deliberate: the reference's box was placed by hand, and the tool's is exactly the region shown.

Test T2657 records the proportions taken from that reference: bar 6 px, text 34 px, gap 13 px, margin 22 to 23 px at 437 px.

## 31. Per-test classification

PX, QT, CH, BR as in section 28. Line is the `def` in test_zoomfigure.py.

| Line | Test | Cases | Category |
|---|---|---|---|
| T269 | `test_raw_reads_match_tifffile` | 2 | PX |
| T310 | `test_synthetic_tiff_reads` | 13 | PX |
| T367 | `test_partial_tiles_written_short` | 1 | PX |
| T390 | `test_unsupported_tiff_gives_clear_message` | 8 | CH |
| T403 | `test_truncated_tiff_gives_clear_message` | 1 | PX |
| T419 | `test_not_an_image_gives_clear_message` | 1 | PX |
| T430 | `test_panels_match_python_area_average_gray` | 2 | PX |
| T436 | `test_panels_match_with_gamma_invert_and_custom_boxes` | 1 | PX |
| T451 | `test_upsampled_panel_matches_bilinear` | 1 | PX |
| T462 | `test_panels_match_python_area_average_rgb` | 1 | PX |
| T477 | `test_figure_png_contains_exact_panels_and_annotation_colours` | 1 | PX |
| T515 | `test_frames_do_not_change_crop_geometry` | 1 | PX |
| T532 | `test_nothing_of_the_edit_highlight_reaches_export` | 1 | QT |
| T542 | `test_export_pixels_equal_at_different_entry_points_and_no_preview_upscale` | 1 | PX |
| T572 | `test_drag_draws_expected_box` | 1 | QT |
| T590 | `test_drag_draws_upward_left` | 1 | QT |
| T604 | `test_move_parent_carries_children` | 1 | QT |
| T624 | `test_moving_box_clamps_to_parent` | 1 | QT |
| T643 | `test_drawn_box_clamps_when_pointer_leaves_panel` | 1 | QT |
| T655 | `test_resize_corner_and_shrinking_parent_fits_children` | 1 | QT |
| T684 | `test_minimum_box_size` | 1 | QT |
| T701 | `test_keyboard_nudge_numeric_inputs_and_undo` | 1 | QT |
| T738 | `test_cursor_feedback` | 1 | QT |
| T758 | `test_seed_boxes_and_panel_count` | 1 | QT |
| T783 | `test_panel1_modes_and_aspect` | 1 | QT |
| T801 | `test_copy_box_sizes_to_all_rows` | 1 | PX |
| T847 | `test_scale_bar_width_matches_formula` | 6 | PX |
| T875 | `test_scale_bar_manual_length` | 3 | PX |
| T897 | `test_no_scale_bar_when_pixel_size_blank_and_ui_says_why` | 1 | QT |
| T919 | `test_real_image_scale_bar_with_distinct_colour` | 1 | PX |
| T944 | `test_scale_bar_panels_selection` | 1 | QT |
| T961 | `test_pixel_size_per_row_when_unlinked` | 1 | QT |
| T981 | `test_last_pixel_size_is_a_suggestion_only` | 1 | QT |
| T1000 | `test_blocked_local_storage_does_not_break_the_tool` | 1 | BR |
| T1033 | `test_well_labels_ten_files` | 1 | PX |
| T1043 | `test_well_label_on_figure_is_editable` | 1 | QT |
| T1078 | `test_project_round_trip_is_identical` | 1 | PX |
| T1113 | `test_set_state_get_state_identity` | 1 | PX |
| T1122 | `test_project_warns_on_size_mismatch_and_missing_export` | 1 | QT |
| T1174 | `test_large_rgb_opens_and_renders_with_low_memory` | 1 | QT |
| T1235 | `test_worker_is_used_on_file_url` | 1 | BR |
| T1240 | `test_inline_fallback_gives_identical_results` | 1 | BR |
| T1256 | `test_worker_failure_falls_back` | 1 | BR |
| T1271 | `test_contrast_change_does_not_read_the_file` | 1 | PX |
| T1286 | `test_tile_cache_stays_under_cap_and_only_needed_tiles_are_read` | 1 | PX |
| T1299 | `test_stale_refinements_never_overwrite_newer_ones` | 1 | QT |
| T1326 | `test_auto_contrast_uses_percentiles_ignoring_padding` | 1 | PX |
| T1337 | `test_same_contrast_default_on_and_comparable_between_rows` | 1 | PX |
| T1366 | `test_histogram_handles_drag` | 1 | QT |
| T1385 | `test_rgb_contrast_per_channel_and_link` | 1 | QT |
| T1404 | `test_real_downloads_png_svg_panel_zip` | 1 | PX |
| T1454 | `test_svg_renders_equal_to_png_and_is_vector` | 1 | PX |
| T1493 | `test_upsample_warning_and_fix` | 1 | QT |
| T1511 | `test_png_and_jpeg_inputs` | 1 | PX |
| T1536 | `test_no_horizontal_scroll_and_resize_keeps_figure` | 1 | QT |
| T1561 | `test_rows_share_panel_height_and_panel1_width_varies` | 1 | PX |
| T1572 | `test_row_alignment` | 1 | PX |
| T1586 | `test_new_figure_does_not_inherit_pixel_size` | 1 | QT |
| T1595 | `test_loading_a_project_never_reuses_a_wrong_image` | 1 | PX |
| T1612 | `test_high_dpi_drag_and_export` | 1 | QT |
| T1637 | `test_drop_files_on_the_window` | 1 | QT |
| T1651 | `test_mixed_gray_and_rgb_rows_keep_separate_shared_contrast` | 1 | PX |
| T1664 | `test_removing_every_row_returns_to_empty_state` | 1 | QT |
| T1677 | `test_drag_shows_overview_at_once_then_refines` | 1 | QT |
| T1698 | `test_remove_row_and_undo_restores_it` | 1 | QT |
| T1712 | `test_style_changes_apply` | 1 | PX |
| T1734 | `test_geometry_at_reference_scale` | 1 | PX |
| T1801 | `test_r1_editing_during_a_real_export_cannot_change_the_file` | 6 | QT |
| T1867 | `test_r1_every_export_uses_a_snapshot_taken_when_it_starts` | 8 | PX |
| T1892 | `test_r1_export_blocks_the_ui_and_can_be_cancelled` | 1 | QT |
| T1939 | `test_r1_clicking_file_labels_never_shifts_the_page` | 5 | BR |
| T1961 | `test_r1_full_project_load_by_mouse_leaves_the_figure_on_screen` | 1 | BR |
| T1994 | `test_r1_copy_box_sizes_keeps_the_tuned_row_and_names_its_source` | 1 | QT |
| T2019 | `test_r1_drawing_a_small_parent_keeps_a_usable_child` | 1 | QT |
| T2035 | `test_r1_typing_a_small_parent_keeps_a_usable_child` | 1 | QT |
| T2043 | `test_r1_drag_inside_a_child_that_fills_its_panel_draws_a_new_box` | 1 | QT |
| T2063 | `test_r1_label_field_still_works_after_undo` | 1 | QT |
| T2086 | `test_r1_first_click_on_another_rows_label_keeps_focus` | 1 | QT |
| T2104 | `test_r1_box_fields_show_the_value_in_effect` | 1 | QT |
| T2120 | `test_r1_contrast_and_aspect_fields_show_the_value_in_effect` | 1 | QT |
| T2135 | `test_r1_undo_updates_focused_pixel_size_and_dropdown` | 1 | QT |
| T2156 | `test_r1_blur_resyncs_a_field_left_with_unsaved_text` | 1 | QT |
| T2164 | `test_r1_clicking_a_box_tab_right_after_typing_is_not_lost` | 1 | QT |
| T2175 | `test_r1_retick_and_values_from_keep_a_manual_shared_contrast` | 1 | QT |
| T2208 | `test_r1_shared_auto_contrast_follows_row_removal_and_reorder` | 1 | QT |
| T2252 | `test_r1_closing_the_relink_dialog_is_not_a_dead_end` | 1 | QT |
| T2286 | `test_r1_open_image_with_a_missing_file_links_it_too` | 1 | QT |
| T2301 | `test_bright_wells_open_on_full_range_with_a_readable_label` | 1 | PX |
| T2328 | `test_dim_and_sparse_images_keep_auto_contrast` | 1 | PX |
| T2339 | `test_r1_full_range_preset_and_label_hint` | 1 | QT |
| T2364 | `test_r1_scale_bar_hint_on_a_light_background` | 1 | QT |
| T2377 | `test_r1_bar_that_does_not_fit_is_reported_for_every_row` | 1 | QT |
| T2396 | `test_r1_small_non_square_crops_are_not_stretched` | 1 | PX |
| T2421 | `test_r1_relink_to_a_larger_image_keeps_panel1_whole` | 1 | PX |
| T2447 | `test_r1_constant_images_show_their_true_level` | 4 | PX |
| T2458 | `test_r1_sample_format_4_is_read_as_unsigned` | 1 | PX |
| T2477 | `test_r1_figures_over_16000_px_export_and_real_limit_warns_early` | 1 | CH |
| T2496 | `test_r1_polarity_keeps_a_separate_shared_contrast` | 1 | PX |
| T2512 | `test_r1_box_position_is_given_in_um` | 1 | QT |
| T2523 | `test_r1_add_row_during_a_slower_open_is_not_lost` | 1 | QT |
| T2542 | `test_r1_arrow_keys_work_after_opening_and_after_a_checkbox` | 1 | QT |
| T2559 | `test_r1_tiny_box_is_moved_by_dragging_it` | 1 | QT |
| T2583 | `test_r1_rejected_and_blank_inputs_say_so` | 1 | QT |
| T2603 | `test_r1_new_percentile_applies_while_contrast_is_auto` | 1 | QT |
| T2617 | `test_r1_similar_file_names_can_be_told_apart` | 1 | QT |
| T2632 | `test_r1_reload_prompt_only_with_unsaved_edits` | 1 | QT |
| T2646 | `test_r1_panel1_crop_typed_in_tab_order` | 1 | QT |
| T2657 | `test_r1_default_scale_bar_matches_reference_proportions` | 1 | PX |
