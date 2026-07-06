# Display-layer controls (Sub-project A) — Design

**Date:** 2026-07-06
**Status:** Design approved (Herb, 2026-07-06).
**Part of:** the manual mask-editing feature, decomposed into three sub-projects:
- **A (this spec)** — display controls: per-layer toggle + opacity + color, session-saved.
- **B (later)** — manual cell mask editing + auto/manual provenance.
- **C (later)** — manual nucleus mask editing + auto/manual provenance.

Each ships and specs independently. A is first: it's the foundational, low-risk piece, and
its panel is the home the B/C edit tools plug into.

## Motivation

The AI/ML segmentation is imperfect (e.g. the aiSEGcell run found only ~0.6% nuclear on the
current image), so masks need to be seen clearly and, later, corrected by hand. Step one is
letting the user control how each highlight layer is drawn — show/hide it, dim it, recolor it
— and have those choices persist in the session.

## Non-goals (A)

- **No editing tools yet** — drawing/redrawing/removing cell or nucleus masks is B and C.
  A only builds the panel *structure* (Cells / Nuclei sections) those tools will occupy.
- **No drag-to-reorder** — layer stacking order stays fixed (confirmed: not wanted now or later).
- **Fluorescence and focal-band overlays are out of scope** — they keep their existing
  controls (the FL overlay already has its own opacity slider). This panel governs exactly
  the five segmentation-highlight layers below.

## The five controlled layers

On the Targeting Setup canvas the only item that tints cell *interiors* is the coverage
overlay (`_coverage_item`: measured=green, remaining=red, not-targeted=grey) — that is the
red/green "cell fills" the user sees. (`_redraw_bf_fills` is a separate Explore-canvas item
and is not in scope.)

| Layer | pyqtgraph item(s) | Toggle | Opacity | Color |
|-------|-------------------|--------|---------|-------|
| Cell fills (measured/remaining status) | `_coverage_item` | ✓ | ✓ | — (semantic: green/red/grey status) |
| Cell outlines | `_mosaic_outlines_item` (+ `_mosaic_excl_outlines_item`, `_mosaic_region_outlines_item`) | ✓ | ✓ | ✓ (sets the main/yellow pen; excluded=purple & region=grey stay semantic) |
| Centroids | `_mosaic_cells_item` | ✓ | ✓ | ✓ |
| Nucleus overlay | `_nucleus_overlay_item` | ✓ | ✓ | ✓ (rebuilds its RGBA at the new hue) |
| Raman points | `_nucleus_points_item` | ✓ | ✓ | — (semantic: magenta=nuclear / cyan=cytoplasm) |

Color is offered only where a single hue is meaningful. The two semantic layers (fills, Raman
points) get toggle + opacity only — a single color would erase the information their colors carry.

## Architecture — three units

### 1. `src/layer_display.py` (new, pure, unit-tested)

The settings model + validation + serialization. No Qt.

```python
LAYER_KEYS = ("cell_fills", "cell_outlines", "cell_centroids",
              "nucleus_overlay", "raman_points")

def default_settings() -> dict:
    """{layer_key: {"visible": bool, "opacity": float, "color": [r,g,b] | None}}.
    Defaults: all visible, opacity 1.0 (= 'as currently drawn'), color = each
    layer's current hue for the color-capable layers, None for the semantic ones
    (cell_fills, raman_points)."""

def sanitize(settings) -> dict:
    """Merge an arbitrary (e.g. loaded) dict onto default_settings(): every
    LAYER_KEY present, opacity clamped to [0.0, 1.0], color validated to a
    [r,g,b] of ints 0..255 (else the layer's default), unknown keys dropped.
    Forward/backward compatible — a session missing a layer gets its default."""

def to_json(settings) -> str            # json.dumps(sanitize(settings))
def from_json(text) -> dict             # sanitize(json.loads(text))
```

**Opacity semantics (decided):** `opacity = 1.0` means "as the app currently draws the layer"
(its existing baked alpha / brush alpha is untouched). The slider is a *dimmer* from there
toward transparent, applied with `item.setOpacity(frac)` — a QGraphicsItem-level multiplier,
so **no RGBA rebuild is needed for opacity**. This keeps the default look identical to today
and avoids double-applying alpha. (Color changes on the nucleus overlay *do* rebuild its RGBA,
which is cheap.)

### 2. GUI "Display layers" panel (`src/napari_explorer.py`, Targeting Setup)

A collapsible `QGroupBox("Display layers")` in the left panel, organized into two subsections
so B/C nest under them:

- **Cells** — rows: Cell fills · Cell outlines · Centroids. *(B will add its cell edit tools here.)*
- **Nuclei** — rows: Nucleus overlay · Raman points. *(C will add its nucleus edit tools here.)*

Each row: `[✓ checkbox] Label [opacity QSlider 0–100] [color swatch button, where applicable]`.
The color button opens `QColorDialog`; the swatch shows the current color.

**Consolidation:** the existing scattered checkboxes — `chk_show_outlines`, `chk_show_nuclei`,
`chk_show_nuc_points` — are **moved into this panel** (removed from their old locations) so the
panel is the single source of truth for these layers' visibility. Their special guards are
preserved inside the apply step (nucleus overlay only shows when a mask exists; Raman points
only when point-labels exist). Centroids and cell fills gain a toggle they didn't have before.

`_apply_layer_display()` reads `_state["layer_display"]` and, per layer, calls
`setVisible(row.visible AND data-present-guard)`, `setOpacity(row.opacity)`, and applies color
(`setPen`/`setBrush`, or rebuild the nucleus RGBA). It runs on any control change and once after
a session restore.

### 3. Session persistence

`_state["layer_display"]` is added to the session save data dict and written to the zip as
`layer_display.json` (mirroring `fl_gates.json` / `blank_ids.json`); on load it is read into the
bundle, `sanitize`d, stored, and `_apply_layer_display()` is called. A pre-feature session (no
`layer_display.json`) falls back to `default_settings()` — nothing breaks.

## Data flow

```
user moves a control ──► update _state["layer_display"][layer][field]
                          └─► _apply_layer_display() ──► item.setVisible/setOpacity/color
session save  ──► layer_display.json (sanitize)
session load  ──► from_json ──► _state["layer_display"] ──► _apply_layer_display()
```

## Error handling / edge cases

- **Missing item / layer not yet built** (e.g. no nucleus mask, no Raman points): the toggle
  row still exists; `_apply_layer_display()` guards each `setVisible` on the data being present,
  so toggling a not-yet-populated layer is a no-op, not a crash.
- **Loaded settings malformed** (hand-edited JSON, older schema): `sanitize` merges onto
  defaults and clamps, so the panel always has a valid, complete state.
- **Opacity 0** hides the layer visually while the toggle stays on — acceptable and reversible.

## Testing

- **`src/test_layer_display.py`** (pure module): `default_settings` has all LAYER_KEYS with the
  right shape; `sanitize` clamps opacity above 1 / below 0, fills a missing layer from defaults,
  drops an unknown layer key, replaces a malformed color with the default; `to_json`/`from_json`
  round-trip a valid settings dict.
- **GUI:** `py_compile` + a static free-variable scope check on the panel/apply closures; manual
  smoke test (toggle each layer; drag each opacity; recolor outlines/centroids/nucleus; save →
  reopen and confirm the look is restored).

## File structure

- Create `src/layer_display.py`, `src/test_layer_display.py`.
- Modify `src/napari_explorer.py` — the "Display layers" panel (Cells/Nuclei sections),
  `_apply_layer_display()`, removal of the three consolidated checkboxes, and the
  save/read/apply of `layer_display.json`.
