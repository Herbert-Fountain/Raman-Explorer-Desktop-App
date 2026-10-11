# Spec: scale-invariant, geometry-based Raman measurement point placement (A–G)

Herb's specification, 2026-10-02, verbatim below the line, followed by the decisions he made when asked.
The prototype figure (eight synthetic scenarios: ideal, tilted nucleus, off-axis nucleus, curved cell, large
nucleus/short cell, thin process, branched cell, crescent nucleus) and `robust_results.py` came with it;
`raman_point_rules.py` (the prototype's rules) was not provided — this spec supersedes it.

## Decisions (Herb, 2026-10-02, after the codebase inspection)

1. The bright field **is DIC** microscopy.
2. **Store the cell ↔ nucleus link**, so nuclear data stays tied to the cell it belongs to (the segmenter
   used to discard it). This overrides the constraint below "Do not modify the segmentation code" to the
   extent needed to keep the link.
3. **Adapt the existing point planner** rather than building a parallel model: the A–G rules replace the old
   placement rules inside the existing sampler (same Points per Cell control, preview, WITec point-list
   files and names `c<id>_p<k>` with A = p0 … G = p6, manifest). The old rules remain only so sessions
   already exported with them reopen with the positions actually used.
4. Cells **cut by the well wall count as touching the border** (skipped, reason recorded).
5. **Visit order: keep A→G per cell** (no within-cell shuffle). The priority order of which letters are
   returned for n_points < 7 is as defined in R9.
6. **Units**: placement must not depend on µm or pixel size. µm values MAY be reported next to the points
   (distances, QC notes such as neighbours closer than the laser spot or the landmark-fit error) for Herb's
   judgement; they never move a point.
7. **B halfway between C and E** (amends R7, after seeing real A1 cells where B sat half a nuclear radius
   past C, crowded against it): E, F and G stay where R7 puts them ("nuclear": E and F divide the span from
   `b_offset_rn * r_n` to G evenly; "fraction": S/2, 3S/4, S), then B moves to the arc midpoint of C and E.
   In fraction mode that is R7's own S/4. Typical A1 cell (S ≈ 11.5 r_n): B 0.5 → 2.1 r_n from C.
8. **Keep B in short cells** (amends R8): the drop order stays G, then F, then E; B is never dropped. When
   C–B itself is shorter than `min_spacing_rn * r_n` (every fraction-mode fallback with the defaults), B is
   kept and acquired, and the cell still carries "insufficient cytoplasm length" whenever B is returned.
9. **"Keep G in the cell body"** (amends R3; ruleset version 3; after QC overlays of Well A1 where G ran out
   to the tip of long thin processes). R3's `g_edge_frac` guard (edge distance >= 0.25 h_max) only kept G
   out of processes whose half-width is under 0.25 h_max; wider ones held G at their tip. The **body** is what a disk
   of radius `body_frac * h_max` can reach while staying inside the cell, attached to the nucleus: the
   CORE is where such a disk fits (`edt >= body_frac * h_max`); a core piece is kept when its disks reach
   the nucleus (within the disk radius plus a 1.5 px rasterisation tolerance of a nuclear pixel), so a wide
   lobe beyond a narrow neck is not body; the body is every cell pixel within the disk radius of a kept
   core pixel (a morphological opening by the disk, restricted to the nucleus' part). R3's candidates are
   usable pixels **in the body** with edge distance >= `g_edge_frac * h_max`; the farthest one and the
   ambiguity check run over them. The fallbacks, in order: (a) when the body holds no such deep pixel but
   the cell does (no disk of that size near the nucleus, or the nucleus covers the body's deep part),
   version 2's deep candidates anywhere in the cell; (b) when NOTHING in the cell is that deep, depth is
   relaxed **inside the body first** — the body's usable pixels, "G edge distance relaxed" — and (c) only
   a body with no usable pixel at all sends G to any usable pixel. **"G body rule relaxed"** is noted
   exactly when the chosen G lies outside the body. (Review, 2026-10-02: the first build dropped the body
   rule together with the depth rule, so a process too thin to be deep drew G to its tip while a slightly
   wider, deep one kept G in the body — the thinner, more process-like arm was the one G ran out along;
   and it raised "G body rule relaxed" whenever depth was relaxed, even at `body_frac = 0`. Neither
   fallback fires on any Well A1 cell, so the fix moved no real point.) Still open for Herb: in case (a) a
   deep pixel outside the body is preferred to a shallow usable pixel inside it. The R4 path still runs
   through the whole cell; B..F as in decision 7. Scale-free (a ratio of `h_max`); `body_frac = 0`
   reproduces version 2, notes included. **Default `body_frac = 0.5`** — "the part of the cell at
   least half as wide as its widest part" — chosen on all 375 cells of Well A1 40x (343 placed) through the
   app's own adapter: version 2 put G where the cell is less than half its widest in 230 of 343 cells.
   Sweeping 0.3 / 0.4 / 0.5 / 0.6 / 0.7, G moved in 31 / 54 / 67 / 77 / 85 % of cells, median S fell from
   10.0 r_n (version 2) to 9.0 / 7.9 / 7.1 / 6.5 / 5.4, R8 failures went 5 -> 5 / 5 / 6 / 7 / 8 (the one
   extra at 0.5 is a cell its nucleus nearly fills, S 1.5 -> 1.1 r_n) and no cell needed the fallback.
   By eye, 0.5 is the smallest value that takes G out of the processes of the four long-process cells of
   the reviewed overlay (at 0.4 two still end in the neck of their process), and the largest that leaves
   spindles alone: the 18 solid elongated cells (solidity >= 0.80, axis ratio >= 4) keep a median S of
   1.00 x version 2's at 0.5 (7 moved; worst 0.55, a cell with a thin arm), against 0.94 at 0.6 and 0.66
   at 0.7; round cells barely move at any value. Evidence: `C:/Code/Raman Analysis Archive/2026-10-02 A-G
   point placement/G in body/` (sweep table, per-cell CSV, montages, the reviewed field before and after).
   Herb's four QC fields re-rendered through the app's export with version 3 (same windows, same cells):
   `.../app path v3 (G in body)/`. G is in the body in all 343 placed cells; no "G body rule relaxed".
   Still open for Herb: G is "the body's far end", so in 120 of 343 cells (10 of 19 in the long-process
   field) it moved to the other side of the nucleus from version 2's G and the A→G path now points the
   other way. The other reading of his words, cutting version 2's path where it leaves the body, would
   keep the direction but put G at the root of the process.

---

# Task: Implement scale-invariant, geometry-based Raman measurement point placement

## Context
I run single-cell Raman microspectroscopy on primary human dermal fibroblasts.
My codebase already segments cells and nuclei from DIC images. For each cell, I
need up to 7 measurement points (A to G) placed along a path from the nucleus
into the cytoplasm. The current rules fail for tilted nuclei, curved cells,
branched cells, cells with thin processes, large nuclei in short cells, and
irregular nuclei. Replace them with the geodesic ruleset below.

Attached is a prototype (`raman_point_rules.py`, `robust_results.py`) that
implements an earlier version of these rules. Use it as a reference for the
algorithm only. It uses physical units (microns), which this task explicitly
forbids. The rules below supersede it.

## Core design requirement: scale invariance
The ruleset must work identically across magnifications, resolutions, and cell
sizes. No parameter may be expressed in physical units (microns) or as an
absolute pixel count that represents a size. Every length is a ratio of one of
three reference lengths computed per cell from its own geometry:

- r_n   = nuclear equivalent radius = sqrt(nucleus_area_px / pi)
- h_max = cell maximum half-width = max of the cell's internal Euclidean
          distance transform (px)
- S     = path length from C to the path end (px), defined in R4/R7

Pixels may appear only as numerical tolerances for rasterization (for example,
"within 1 px of the boundary"), never as a measure of size. Do not read or use
the image's physical pixel size anywhere in this module. Converting pixel
coordinates to stage coordinates stays wherever it already happens in the
codebase.

## Before writing code
1. Inspect the codebase and report back:
   - where cell and nucleus masks are produced, and their format (label images,
     per-cell boolean masks, polygons, etc.)
   - how nuclei are associated with cells
   - where the current point-placement logic lives and how its output is
     consumed (for example, a coordinate file for the Raman stage)
2. Propose where the new module plugs in. Wait for my confirmation before
   making changes outside the new module.
3. Ask me if anything about data formats is ambiguous. Do not guess.

## Constraints
- Do not modify the segmentation code.
- Coordinate convention: arrays are indexed [row, col]. Report points as
  (row, col) in pixels. Be consistent about x = col and y = row anywhere x/y
  appear.
- Deterministic output: same inputs give the same points.
- For performance, crop each cell to its bounding box plus padding before
  running distance transforms or path searches. Express the padding as a
  fraction of h_max with a small px floor.
- Follow existing code style. Use type hints and docstrings.

## Parameters (dimensionless ratios, configurable, defaults shown)
- edge_margin_frac = 0.10     # usable cytoplasm: edge distance >= edge_margin_frac * h_max
- g_edge_frac      = 0.25     # preferred path end: edge distance >= g_edge_frac * h_max
- b_mode           = "nuclear" # "nuclear" or "fraction"
- b_offset_rn      = 0.5      # B at b_offset_rn * r_n from C when b_mode = "nuclear"
- min_spacing_rn   = 0.25     # adjacent points along the path >= min_spacing_rn * r_n
- centerline_weight = 0.25    # see R4
- centerline_eps   = 0.05     # see R4
- branch_ambiguity = 0.9      # see R3
- curved_threshold = 0.95     # straightness below this raises a note
- n_points         = 7        # how many points to return, in priority order (R9)

## Ruleset
Process one cell at a time. Inputs: a boolean cell mask and a boolean nucleus
mask (nucleus clipped to the cell). Compute r_n and h_max first.

R0 Preconditions. Skip the cell and record the reason if any of these hold:
   - it does not contain exactly one nucleus
   - it touches the image border
   - it has no usable cytoplasm (R2)

R1 Point A. Use the nuclear centroid. If the centroid falls outside the nuclear
   mask, use the pixel with the maximum value of the nucleus's internal distance
   transform, and add the note "A moved to deepest nuclear point".

R2 Usable cytoplasm. Pixels that are in the cell, not in the nucleus, and whose
   distance to the cell edge (scipy.ndimage.distance_transform_edt, in px) is
   >= edge_margin_frac * h_max.

R3 Path end.
   - Compute geodesic distance from all nucleus pixels through the cell mask
     using skimage.graph.MCP_Geometric. Cost is 1 inside the cell and negative
     (impassable) outside.
   - Candidates are usable pixels with edge distance >= g_edge_frac * h_max. If
     none exist, fall back to all usable pixels and add the note
     "G edge distance relaxed".
   - The path end is the candidate with the greatest geodesic distance.
   - Ambiguity check: among candidates whose geodesic distance is at least
     branch_ambiguity times the maximum, compute each one's geodesic distance
     to the chosen end. If any is more than 0.5 times the maximum geodesic
     distance away, they lie on a different branch. Add the note
     "ambiguous branch" and record the runner-up end point.

R4 Path. Find the least-cost route from the nucleus pixels to the path end with
   MCP_Geometric, using a dimensionless centerline cost inside the cell:
       cost = 1 + centerline_weight / (edge_distance_px / h_max + centerline_eps)
   and negative (impassable) outside. Convert the route to (row, col) floats
   and compute arc length along it in px.

R5 Point C. The last path pixel that is inside the nucleus. It lies on the
   nuclear perimeter by construction.

R6 Point D. The arc-length midpoint of the shortest route from A to C that
   stays inside the nucleus (MCP_Geometric restricted to the nucleus mask).
   For convex nuclei this equals the straight-line midpoint.

R7 Points B, E, F, G. Let s be arc length from C along the path, and S the
   total path length from C to the path end.
   - G is at s = S.
   - If b_mode == "nuclear": B is at s = b_offset_rn * r_n, and E and F evenly
     divide the span between B and G. If b_offset_rn * r_n >= S / 2, fall back
     to "fraction" mode and add a note.
   - If b_mode == "fraction": B, E, F, G are at s = S/4, S/2, 3S/4, S.
   Interpolate positions along the path by arc length.

R8 Minimum spacing. If any adjacent pair among C, B, E, F, G is closer than
   min_spacing_rn * r_n along the path, drop points from the distal end
   (G first, then F, then E) until spacing is satisfied, and add a failure flag
   "insufficient cytoplasm length".

R9 Priority. Always compute all positions first, then return the first
   n_points in this order: A, B, C, D, E, F, G. A given letter must mean the
   same position regardless of n_points.

R10 Metadata. For each point, record:
   - cell_id, point label, priority index
   - row, col (px)
   - compartment ("nucleus" or "cytoplasm")
   - arc distance from the nuclear edge, in units of r_n (negative for A and D,
     measured inward from C)
   - normalized position along the C-to-G path (0 to 1; blank for A and D)
   - distance to the cell edge, in units of h_max
   - path straightness (straight-line C-to-G distance divided by S)
   - r_n and h_max in px (so I can convert to physical units later if needed)
   - all flags and notes for the cell

## QC
Failures (point excluded from the output for acquisition unless I override):
- a cytoplasm point outside the cell or inside the nucleus
- D outside the nucleus
- C more than 1 px from the nuclear boundary (numerical tolerance)
- B, E, F, G not strictly increasing in arc length
- insufficient cytoplasm length (R8)

Notes (informational):
- A moved to deepest nuclear point
- G edge distance relaxed
- ambiguous branch
- curved path (straightness < curved_threshold)
- fallback from nuclear to fraction B mode

## Outputs
1. A pure function, for example
   place_points(cell_mask, nucleus_mask, params) -> (points, path, flags)
   with no file I/O and no pixel-size argument.
2. A batch function that runs over all cells in an image and writes a CSV with
   one row per point (R10 fields), plus whatever coordinate format the Raman
   acquisition step currently consumes. Match that format exactly.
3. A QC overlay image per field:
   - cell outline in white, nucleus outline in black
   - the path as a thin dashed line
   - points as markers with their letter label next to each one, colored
     nearest to farthest with: A #3D358B, D #3E9BFE, C #20EAAC, B #A1FD3D,
     E #F6C33A, F #F05B12, G #A11201
   - failed points drawn with a different marker shape (an X), not just a
     different color
   - each cell's flags printed next to it

## Tests
Write pytest tests using synthetic masks like the prototype's scenarios: an
ideal ellipse, a tilted nucleus, an off-axis nucleus, a curved cell, a large
nucleus in a short cell, a thin process, a branched cell, and a crescent
nucleus. For each, assert:
- no failure flags
- A and D inside the nucleus; C within 1 px of the nuclear boundary
- B, E, F, G inside usable cytoplasm and strictly increasing in arc length
- G edge distance >= g_edge_frac * h_max when such pixels exist
- adjacent spacing >= min_spacing_rn * r_n
- identical output on repeated runs

Scale-invariance test (required): render each synthetic scenario at three
scales (for example 0.5x, 1x, and 2x the base size) and check that:
- the same flags are raised at every scale
- normalized positions and r_n-relative distances agree across scales within
  a small tolerance (allow for rasterization error at the smallest scale)
- after rescaling coordinates to the base scale, each point lands within a few
  px of its base-scale position

Also test the edge cases: no usable cytoplasm, two nuclei in one cell, a cell
touching the image border, a nucleus touching the cell edge, a very small cell,
and n_points values from 1 to 7.

Confirm by inspection or a test that no physical units or pixel-size metadata
are referenced anywhere in the module.

## When done
Report what you changed and where, show the test results (including the
scale-invariance test), and generate QC overlays for 3 to 5 real fields from
my data so I can review the placements.
