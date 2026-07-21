# Display-layer controls (Sub-project A) — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-06
**Status:** Design approved (Herb, 2026-07-06); refined 2026-07-06.
**Part of:** the manual mask-editing feature, decomposed into three sub-projects:
- **A (this spec)** — display controls: per-layer toggle + opacity/size + color/thickness, session-saved.
- **B (later)** — manual cell mask editing + auto/manual provenance.
- **C (later)** — manual nucleus mask editing + auto/manual provenance.

Each ships and specs independently. A is first: foundational, low-risk, and its panel is the
home the B/C edit tools plug into.

## Motivation

The AI/ML segmentation is imperfect (the aiSEGcell run found ~0.6% nuclear on the current
image), so masks must be seen clearly and, later, corrected by hand. Step one: let the user
control how each highlight layer draws — show/hide, dim, recolor, re-thickness/re-size — and
persist those choices in the session.

## Non-goals (A)

- **No editing tools yet** — drawing/redrawing/removing masks is B and C. A builds the panel
  *structure* (Cells / Nuclei sections) those tools will occupy.
- **No drag-to-reorder** — layer stacking order stays fixed (confirmed: not wanted, ever).
- **Fluorescence and focal-band overlays are out of scope** — they keep their existing controls.

## The controlled layers, grouped

The panel is a collapsible `QGroupBox("Display layers")` with two subsections so B/C nest under
them. Each layer row shows only the controls listed.

### Cells section
| Layer | item(s) | Controls |
|-------|---------|----------|
| **Cell fills** (per-cell status tint) | `_coverage_item` | toggle · opacity |
| **Cell outlines** | `_mosaic_outlines_item` (+ `_mosaic_excl_outlines_item`, `_mosaic_region_outlines_item`) | toggle · opacity · color · thickness |
| **Centroids** | `_mosaic_cells_item` | toggle · opacity · color · size |

### Nuclei section
| Layer | item(s) | Controls |
|-------|---------|----------|
| **Nucleus overlay** (outline + fill) | `_nucleus_overlay_item` (fill) + new `_nucleus_outline_item` (contour) | toggle · opacity · color · thickness |
| **Raman points** | `_nucleus_points_item` | toggle · size · color |

Notes:
- **Cell fills = the coverage overlay**, extended (see below) to a **unified per-cell status
  fill**: green=measured, red=remaining, **purple=manually excluded, grey=auto-excluded**
  (out of coordinate bounds, or inside a drawn exclusion gate / outside an include gate).
  Its colors are semantic → toggle + opacity only.
- **Cell outlines**: color sets the main (yellow) pen; the excluded (purple) and region (grey)
  outline variants keep their semantic status colors. Thickness = pen width, applied to all three.
- **Nucleus overlay** renders as **contour + fill**: a new `_nucleus_outline_item`
  (`PlotCurveItem`) draws each nucleus boundary (thickness = its pen width); the existing
  `_nucleus_overlay_item` keeps the translucent fill (opacity). One color drives both.
- **Raman points**: keep the two-color nuclear/cytoplasm scheme, with defaults chosen to
  contrast with the fills (nuclear = magenta, cytoplasm = cyan — both read against green/red
  fills); size = dot diameter; color = the two swatches (nuclear, cytoplasm).

## Architecture — four units

### 1. `src/layer_display.py` (new, pure, unit-tested)

The settings model + validation + serialization. No Qt. Per-layer field sets are heterogeneous
(each layer carries only its own controls).

```python
LAYER_KEYS = ("cell_fills", "cell_outlines", "cell_centroids",
              "nucleus_overlay", "raman_points")

def default_settings() -> dict:
    """Nested {layer_key: {field: value}} with each layer's own fields:
      cell_fills:      {visible=True, opacity=1.0}
      cell_outlines:   {visible=True, opacity=1.0, color=[255,255,0], thickness=1.0}
      cell_centroids:  {visible=True, opacity=1.0, color=[0,220,0],   size=6}
      nucleus_overlay: {visible=True, opacity=1.0, color=[200,0,200], thickness=1.5}
      raman_points:    {visible=True, size=5, color_nuclear=[230,30,230],
                        color_cytoplasm=[0,190,210]}
    opacity=1.0 means 'as currently drawn' (a setOpacity dimmer, no RGBA rebuild)."""

def sanitize(settings) -> dict:
    """Merge an arbitrary dict onto default_settings(): every LAYER_KEY present with
    exactly its own fields; opacity clamped to [0,1]; thickness clamped to [0.5,12];
    size clamped to [1,40] (int); every color validated to [r,g,b] ints 0..255 (else
    that field's default); unknown layers and unknown fields dropped. Forward/backward
    compatible — a session missing a layer/field gets the default."""

def to_json(settings) -> str            # json.dumps(sanitize(settings))
def from_json(text) -> dict             # sanitize(json.loads(text))
```

**Opacity semantics:** `opacity=1.0` = "as the app currently draws it"; the slider is a
`item.setOpacity(frac)` dimmer (QGraphicsItem-level multiplier, no RGBA rebuild). Color and
thickness *do* rebuild/repen the relevant item, which is cheap.

### 2. GUI "Display layers" panel + apply (`src/napari_explorer.py`, Targeting Setup)

A collapsible group box with the **Cells** and **Nuclei** subsections above. Row widgets per
control: `QCheckBox` (toggle), `QSlider` (opacity 0–100), `QSlider`/`QSpinBox` (size,
thickness), and a color-swatch `QPushButton` opening `QColorDialog`. Raman points show two
swatches (nuclear, cytoplasm).

**Consolidation:** the existing scattered checkboxes — `chk_show_outlines`, `chk_show_nuclei`,
`chk_show_nuc_points` — move into this panel (removed from their old spots) so it is the single
source of truth. Their guards are preserved in the apply step (nucleus layer only shows when a
mask exists; Raman points only when point-labels exist).

`_apply_layer_display()` reads `_state["layer_display"]` and per layer:
- **cell_fills** → `_coverage_item.setVisible/​setOpacity`.
- **cell_outlines** → the three outline items `setVisible/​setOpacity`; `setPen(color,width)` on
  the main item, `setPen(width=…)` (keep semantic color) on excluded/region.
- **cell_centroids** → `_mosaic_cells_item.setVisible/​setOpacity/​setBrush(color)/​setSize(size)`.
- **nucleus_overlay** → fill item `setVisible/​setOpacity` + rebuild RGBA at `color`; outline
  item `setVisible/​setOpacity/​setPen(color,thickness)`.
- **raman_points** → `_nucleus_points_item.setVisible/​setSize`; rebuild its per-point brushes
  from `color_nuclear`/`color_cytoplasm` (feeds `_refresh_nucleus_points`).

It runs on any control change and once after a session restore.

### 3. Coverage overlay extension → unified status fill (`_build_coverage_rgba`)

Extend the coverage RGBA builder to color **excluded** cells too:
`excl_reason=="manual"` → purple, any other exclusion (`region`, `outside_include`,
out-of-bounds) → grey — in addition to the existing measured=green / remaining=red /
not-targeted=grey. The caller (`_show_coverage_image`) passes the manual-excluded and
auto-excluded cell-id sets (derived from the `mosaic_cells` `excluded`/`excl_reason` fields
the app already maintains). This makes "Cell fills" the complete per-cell status map.

### 4. Nucleus contour rendering (`_nucleus_outline_item`)

A new `PlotCurveItem` on the Targeting canvas (z just above the fill). When the nucleus mask is
set/restored, extract boundaries once with `skimage.measure.find_contours(mask, 0.5)` into a
single NaN-separated polyline (cache it in `_state["nucleus_contours"]` so thickness/color
changes don't re-extract), and draw it. Import guarded — if skimage is unavailable the fill
still renders and the outline is simply skipped (logged once).

### 5. Session persistence

`_state["layer_display"]` is added to the session save data dict and written to the zip as
`layer_display.json` (mirroring `fl_gates.json`); on load it is read, `sanitize`d, stored, and
`_apply_layer_display()` runs. A pre-feature session (no file) → `default_settings()`.

## Data flow

```
user moves a control ─► update _state["layer_display"][layer][field] ─► _apply_layer_display()
session save ─► layer_display.json (sanitize)
session load ─► from_json ─► _state["layer_display"] ─► _apply_layer_display()
mask set/restored ─► extract + cache nucleus contours ─► draw _nucleus_outline_item
```

## Error handling / edge cases

- **Missing item / not-yet-populated layer** (no mask, no Raman points): the row exists; apply
  guards each `setVisible` on data presence, so toggling is a no-op, never a crash.
- **skimage missing**: nucleus outline skipped (fill still shows); logged once.
- **Malformed loaded settings**: `sanitize` merges onto defaults and clamps every field.
- **Opacity 0 / size small**: visually hides but the toggle stays on — reversible.

## Testing

- **`src/test_layer_display.py`** (pure module): `default_settings` has all LAYER_KEYS each with
  exactly its own fields; `sanitize` clamps opacity (>1→1, <0→0), thickness (→[0.5,12]) and size
  (→[1,40] int), replaces a malformed/short color with the field default, fills a missing
  layer/field from defaults, drops unknown layers and unknown fields; `to_json`/`from_json`
  round-trip a valid dict.
- **GUI:** `py_compile` + static free-variable scope checks on the panel/apply closures; manual
  smoke test (toggle each layer; drag opacity/size/thickness; recolor outlines/centroids/nucleus
  and both point colors; confirm excluded cells fill purple/grey and nuclei show a contour;
  save → reopen and confirm the look is restored).

## File structure

- Create `src/layer_display.py`, `src/test_layer_display.py`.
- Modify `src/napari_explorer.py` — the "Display layers" panel (Cells/Nuclei sections),
  `_apply_layer_display()`, the `_build_coverage_rgba` status extension, the
  `_nucleus_outline_item` contour rendering, removal of the three consolidated checkboxes, and
  the save/read/apply of `layer_display.json`.
