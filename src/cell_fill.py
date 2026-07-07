"""Per-cell coverage-status classification for the vector status fills. Pure — no Qt.

The Targeting canvas fills each segmented cell by its collection status. Historically
this was a downsampled RGBA ImageItem (blocky when stretched over the full-res image);
the canvas now fills the cells' stored outline polygons directly as vector paths, one
path per status colour. This module owns the (pure) status decision + the colour table
so it can be unit-tested and kept in sync with the renderer.

Status codes (0 is never drawn):
  0 background / unknown   1 measured (green)   2 remaining, targeted (red)
  3 segmented, not targeted (gray)   4 manually excluded (purple)
  5 otherwise excluded (grey)
"""

# RGBA fill per status. Mirrors the legacy _build_coverage_rgba palette so the look
# is unchanged — only the rendering (raster -> vector) differs.
STATUS_COLORS = {
    1: (0, 180, 0, 110),      # measured — green
    2: (224, 40, 40, 110),    # remaining (targeted, not yet measured) — red
    3: (150, 150, 150, 60),   # segmented, not targeted — gray
    4: (170, 40, 220, 120),   # manually excluded — purple
    5: (150, 150, 150, 120),  # otherwise excluded — grey
}


def cell_status(cid, excluded, excl_reason, measured, target, present):
    """Coverage status (0..5) for one cell.

    Precedence: an excluded cell is coloured by its exclusion (manual -> 4, any other
    reason -> 5) regardless of measurement; otherwise measured (1) beats targeted-but-
    remaining (2) beats segmented-but-not-targeted (3); a cell in none of the sets is
    hidden (0). `measured`/`target`/`present` are id containers (sets)."""
    if excluded:
        return 4 if excl_reason == "manual" else 5
    if cid in measured:
        return 1
    if cid in target:
        return 2
    if cid in present:
        return 3
    return 0
