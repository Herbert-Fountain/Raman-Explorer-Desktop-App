# Multi-well experiments — per-well images, shared captures, cross-well comparison

**Status:** Phase 1 IMPLEMENTED (2026-07-26). Phases 2–3 designed, not built.
See §15 for the three places the build deviated from this design, and why.
**Date:** 2026-07-26
**Author:** Herb + design session
**Supersedes/completes:** milestone **M3** of
`docs/superpowers/specs/2026-07-20-phase1-container-design-decisions.md` (designed, never built)
**Builds on:** `docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md` (§6 file
model, §7 Experiment tab, §8 colour library)

---

## 1. Motivation

The Experiment tab presents a 24-well plate, but the application can only ever hold **one** well. Herb
has bright-field and fluorescence images for wells **A1, A3 and A5** and no way to put them into one
experiment: the plate's "Open in Targeting →" is permanently disabled for every well but A1, and there
is no action anywhere that attaches an image to a well.

Two further requirements were stated during design and are folded in here rather than retrofitted:

- **Cross-well comparison.** Wells must eventually be viewable side by side (Herb has already done this
  once out-of-app — see the A1 vs A3 comparison viewer).
- **Shared multi-well captures.** In future a single image will cover **N wells at once**, deliberately,
  so that fluorescence values are comparable across those wells by construction. That image must then be
  split into per-well images.

The second requirement is not a convenience — it is the fix for a known open gap. The existing A1 vs A3
result ("A1 ≈ 1.5× A3 fluorescence") is caveated *exposure/gain unverified*. Imaging both wells in one
exposure removes that caveat at the source. §9 shows that the naive implementation would silently
leave the very property that makes it work uncorrected, which is why it is designed in now.

---

## 2. Why the app is stuck on one well (verified)

| # | Blocker | Anchor |
|---|---|---|
| 1 | The experiment is bootstrapped from the currently-open session and the well id is **hardcoded to `A1`** | `napari_explorer.py:799` — `import_legacy_session(path, well_id="A1")` |
| 2 | There is **no experiment file**. The plate map is serialised into `experiment_meta` *inside the loaded session's `.zip`* — the plate lives inside one of its own wells, so it cannot reference siblings | `targeting_session.py:211`, `app_state.py:34` |
| 3 | There is **no per-well image-attachment action**. Bright field and fluorescence load only through Targeting Setup's "Add Tiff File" buttons, straight into the single shared `AppState` | `targeting_window.py:334`, `targeting_display.py:852` |
| 4 | A well is "acquired" **iff `bundle_path` is set** — there is no state for *has images, no spectra*, which is where all three of Herb's wells are | `experiment.py:36-43` |

What is **already built and reusable unchanged**: the `Experiment`/`WellHandle` container
(`session/experiment.py`), the three-tier metadata cascade, named well-groups, colour-by, and the entire
active-well swap machine — `swap_active` plus `WellSwapDriver` (dirty guard, in-flight-save wait,
worker quiesce, per-well Explore state capture/restore). The swap works; it simply has nothing to swap
*to*.

**The gap is a file-model gap, not a UI gap.** A "load BF for A3" button without a container would have
nowhere to put the result but the shared `AppState`, i.e. on top of A1.

---

## 3. Decisions (settled with Herb, 2026-07-26)

| # | Decision | Rejected alternative |
|---|---|---|
| D1 | An experiment is a **folder**, created up front via `File ▸ New Experiment…` (name + location) | Lazy "save on first write"; linking scattered `.zip`s in place (breaks when files move) |
| D2 | Images are attached **one well at a time**, picking bright field and fluorescence explicitly | Batch import with well ids parsed from filenames; batch import with a hand-filled assignment table |
| D3 | After attaching images the user **stays on the plate** | Jumping straight into Targeting Setup |
| D4 | A multi-well capture is split by **virtual crop** — the well stores `(capture, roi)` and crops on load — plus an explicit `Export well images…` action | Physically writing per-well tiffs (loses the parent link, see §9); always writing both |
| D5 | **Phase 1 now** (§11): folder, index, per-well image import, open/swap, view records. Captures and the comparison viewer are additive later | Building the comparison viewer or capture splitting in the same pass |
| D6 | A capture's per-well regions are **freely sized** — the operator frames each well to fit what is in it. Unequal sizes raise a non-blocking notice, never a refusal | Forcing all regions to one size so crops are directly stackable (restrictive when cells sit off-centre or spread unevenly) |
| D7 | Adopting a legacy session **copies** its plate metadata into `experiment.json` and leaves the source `.zip` **byte-for-byte untouched** | Also stripping the now-vestigial `experiment_meta` key from the old bundle (tidier, but writes to an existing session file) |

---

## 4. On-disk model

An experiment is a self-contained, movable folder:

```
Dox dose-response #3.rexp/
├── experiment.json          the index — small, fast to read, the display authority
├── wells/
│   ├── A1.zip               a normal session bundle — today's exact format
│   ├── A3.zip
│   └── A5.zip
└── views/
    ├── A1.npz               the cross-well comparison record (§8)
    ├── A3.npz
    └── A5.npz
```

**Why a folder of bundles rather than one archive.** Each well bundle is written by today's
`write_session_zip` and read by `_read_session_impl`, unchanged — so save, load and swap reuse the
existing path verbatim. Saving one well never rewrites the other 23, which matters at ~1.6 GB per well.
Wells stay independently openable and shareable. This is the "plate-over-zip first, fold zarr in later"
decision from the Phase-1 decisions doc (Decision #2), now realised.

All internal paths are **relative to the experiment folder**, so the folder can be moved or copied
without breaking. Source image paths (§5, `kind: "file"`) are the one exception — they point outside and
are stored absolute, with graceful handling when missing (§10).

### 4.1 `experiment.json`

```jsonc
{
  "schema": 1,
  "experiment_id": "…uuid…",          // stable; survives renames
  "name": "Dox dose-response #3",
  "plate_meta":  { /* cascade tier 1 */ },
  "groups":      { /* cascade tier 2 — name -> {wells, metadata} */ },
  "captures": {                        // §9; empty until multi-well captures are used
    "cap_001": {
      "bf": "…/plate_scan_BF.tif",
      "fl": "…/plate_scan_FL.tif",
      "acquired_at": "2026-08-02T14:10:00",
      "um_per_px": 0.62,
      "flatfield": { "method": "local", "fitted_on": "capture" }
    }
  },
  "wells": {
    "A3": {
      "metadata": { /* cascade tier 3 — this well's own overrides */ },
      "source":   { "kind": "file", "bf": "…/A3_BF.tif", "fl": "…/A3_FL.tif" },
      "bundle":   "wells/A3.zip",      // null until real work is saved into the well
      "view":     "views/A3.npz",      // null until first save
      "status":   "imaged",            // cached — see §6
      "stamp":    { "mtime": 1785…, "size": 1690123456 }   // of `bundle`, for cache validation
    }
  }
}
```

`experiment_meta_dict` / `apply_experiment_meta` (`experiment.py:173,186`) already produce and consume
`name` + `plate_meta` + `wells{metadata}` + `groups`. This schema is that shape plus `captures`,
`source`, `bundle`, `view`, `status` and `stamp` — an extension, not a replacement.

### 4.2 `WellHandle` additions

```python
@dataclass
class WellHandle:
    well_id: str
    bundle_path: str | None = None
    source: dict = field(default_factory=dict)   # {"kind": "file"|"crop", …} — see §5
    view_path: str | None = None                 # the comparison record (§8)
    status: str = "empty"
    metadata: dict = field(default_factory=dict)
    handle_transient: dict | None = None
```

Still lightweight — no `bf_img`, no `labels`, no fluorescence arrays. Twenty-four handles remain trivial.

---

## 5. A well's image source has a *kind*

```jsonc
{ "kind": "file", "bf": "<abs path>", "fl": "<abs path>|null" }
{ "kind": "crop", "capture": "cap_001", "roi": [x, y, w, h] }
```

Both resolve through **one** `materialize(handle)` interface that yields a bright-field array, an
optional fluorescence array, `um_per_px`, and — for crops — the well's **parent-frame origin** `(x, y)`.

What Herb has today is `kind: "file"`. The future multi-well capture is `kind: "crop"`. Building the
`kind` seam in Phase 1 costs almost nothing and is what makes §9 additive instead of a rewrite. The
`origin` field is carried through Phase 1 as `(0, 0)` for file-sourced wells, so no consumer needs to
learn about it twice.

**Wells sharing a capture form an FL-comparable set.** This is recorded structurally, not remembered by
the operator, and §9 explains why that matters.

---

## 6. Well status — derived from content, cached in the index

The ladder gains a rung:

```
empty  →  configured  →  imaged  →  in progress  →  acquired
```

| Status | Meaning |
|---|---|
| `empty` | nothing recorded |
| `configured` | has own metadata, or belongs to a named group (unchanged from today) |
| **`imaged`** | **has an image source — bright field present, no spectra** |
| `in progress` | targets exported / partial merge |
| `acquired` | band results merged |

Today `well_status()` returns `acquired` the instant `bundle_path` is set (`experiment.py:36-43`). That
becomes **wrong** as soon as a bundle can contain images and no spectra — which is the normal state of
every well between setup and acquisition. Status must therefore be derived from **content** (does the
bundle hold band results?), not from the bundle's existence.

Opening 24 zips to paint a plate is unacceptable, so:

- The index caches each well's `status`, written whenever that well is saved.
- The bundle's `(mtime, size)` is cached alongside as `stamp`. On load, a cheap `stat` per well
  validates the cache; on mismatch that well's status is recomputed from the bundle.
- **The index is the authority for display; the bundle is the authority on open.**

This keeps a bundle edited outside the app from leaving a lying plate, at the cost of one `stat` per
well.

---

## 7. Attaching images to a well

A new plate action, **"Set up well…"**, enabled when exactly one well is selected and that well is not
already `acquired`:

```
Set up well A3
  Bright field image:   [ …/A3_BF.tif ]   [Browse…]
  Fluorescence image:   [ …/A3_FL.tif ]   [Browse…]   (optional)

                                        [Cancel]  [Add]
```

On **Add**:

1. **Validate.** Bright field is readable. If fluorescence is given, its pixel dimensions must match the
   bright field — reusing the check the existing fluorescence loader already enforces
   (`targeting_display.py:852`), so a mismatch is caught at import rather than surfacing later as a
   silent misalignment.
2. Record `source = {"kind": "file", …}` on the handle; status → `imaged`.
3. Write `experiment.json`.
4. Repaint the plate. **Stay on the plate** (D3).

**No bundle is written yet.** A well with only images is a lightweight reference; its `.zip` is created
the first time that well is opened and real work is saved into it. Loading three wells' images therefore
costs three small index writes, not three ~700 MB archives.

A secondary entry point, **"Set up well… ▸ From existing session"**, adopts an existing `.zip` as a
well — the migration path for today's single-session work (§10).

---

## 8. Materializing a well, and the contamination guard

`swap_active` (`experiment.py:230`) already handles the hard parts. Two changes:

- **Precondition.** Today: `if not dest.bundle_path: raise`. Becomes: a well is openable if it has a
  bundle **or** an image source.
- **`_materialize_destination`** — the seam already reserved for exactly this in `well_swap.py:169` —
  gains a second branch:
  - *has a bundle* → today's `_load_session_path` + forced synchronous rebuild. **Unchanged.**
  - *images only* → **fresh-well materialize**: reset the shared `AppState`, then run the existing
    bright-field and fluorescence load paths on the resolved source.

The post-condition callers depend on — the destination's art is fully built on return — is preserved in
both branches.

### 8.1 The guard (load-bearing, scientific integrity)

The fresh-well branch is the one place this design can silently corrupt data, and **this codebase already
carries the scar**. From `test_session_carryover.py:413-419`: loading well B's plain bright field over
well A left A's nucleus mask, A's hand-drawn nuclei and A's `{cell_id: status}` map resident, with A's
outlines drawn on B's image. The session-load path is safe only because `_restore_*` runs behind it and
overwrites everything; a bare bright-field load has nothing running after it.

The consequence is not cosmetic. A stranded label map would **attribute well A1's cells to well A3**, and
excluding a cell drops its Raman from every downstream statistic at the ingest choke-point.

**Requirement.** Fresh-well materialize clears state through **one explicit reset** over `SAVABLE_KEYS`
(`app_state.py:27-37`) — never by relying on the loaders to overwrite. In particular it must clear
`labels`, `mosaic_cells`, `nucleus_mask`, `nucleus_manual_mask`, `nucleus_cell_status`, `region_polys`,
`include_polys`, `band_results`, `band_results_npz`, `measured_ids`, `landmarks`, `blank_*` and
`acquisition_sessions`.

The reset covers **every** `SAVABLE_KEY` — the enumeration above names the dangerous ones, it does not
narrow the set. Two keys are experiment-scoped rather than well-scoped and are handled deliberately
rather than by omission: `experiment_meta` is cleared (the plate map now lives in `experiment.json`, §11,
so the state key is vestigial), and `ml_runs` is cleared (a run's leaderboard belongs to the well whose
spectra trained it). Deriving the reset *from* `SAVABLE_KEYS` rather than from a hand-copied list is
load-bearing: a key added to the frozenset later must be cleared automatically, not silently missed.

**Guard test.** Swap a segmented A1 → an images-only A3 and assert zero cells, zero labels, no nucleus
mask, no nucleus status map, no band results, no landmarks. **Mutation-test it** — remove one key from
the reset and confirm the test goes red — per the project's guard-verification discipline.

---

## 9. Multi-well captures — and the flat-field rule (Phase 2, designed now)

### 9.1 The concept

One image covers N wells; each well is a rectangular region of it:

```
      capture cap_001  (one exposure, one gain, one instant)
   ┌──────────────────────────────────────────┐
   │   ┌────────┐        ┌────────┐           │
   │   │   A1   │        │   A3   │           │      A1 → roi [ 120,  80, 900, 900]
   │   └────────┘        └────────┘           │      A3 → roi [1380,  80, 900, 900]
   └──────────────────────────────────────────┘
```

Splitting is an ROI-drawing view over the parent (`pg.ROI`, already precedented in this codebase as
`_ScaleBarROI`, `targeting_surface.py:191`): draw a region, assign it a well id, repeat. Each assignment
writes `source = {"kind": "crop", "capture": …, "roi": …}`. Adjusting a well's framing later is an ROI
edit, not a re-export.

Regions are **freely sized** (D6) — each is framed to fit what is actually in that well. When a
capture's regions differ in size the split view shows a non-blocking notice, because unequal crops
are not directly stackable for the Phase-3 comparison view and any per-area normalisation must then be
explicit. It is a notice, never a refusal: cells sitting off-centre or spreading unevenly is the normal
case, and forcing one size would misframe wells to satisfy the viewer.

`Export well images…` writes per-well tiffs on demand for figures or external tools. It is an **export**,
never the storage model (D4).

### 9.2 The flat-field trap — METHODOLOGICAL, affects quantitative data

`estimate_flatfield` (`fl_channels.py:389`) fits an illumination model **from whatever image it is
handed**, and `flatfield_divisor` (`fl_channels.py:476`) normalises that model by `model["mean"]` — the
mean of the fitted field *over that same image*. `compute_readouts_dual` (`fl_channels.py:525`) calls
`estimate_flatfield(image, …)` on whatever fluorescence image is resident in the `AppState`.

Therefore, if wells are cropped out of a shared capture and each crop is flat-fielded independently,
**each well's background is normalised to its own illumination level, so the BETWEEN-well
difference is left exactly where it was.** Measured on a synthetic capture whose illumination rises
1x to 3x across the field, holding two wells of *equal* true intensity: uncorrected they read 1.910x
apart, per-crop correction leaves them 1.910x apart — identical to three decimal places, i.e. no
better than applying no correction at all — and a model fitted over the whole capture brings them to
1.102x against a truth of 1.000. Per-crop correction removes the gradient *within* each well and
nothing between them, so a spurious difference survives and a real one can stay masked, while
`provenance.applied` reports success either way.

**The rule.** For crop-sourced wells the illumination model is fitted **once, on the parent capture**,
stored on the capture, and each well's cells look up the divisor at **parent-frame coordinates**
(cell centroid + the well's ROI origin). Never per crop.

**Implementation.** `compute_readouts_dual` gains an optional injected `model` plus a coordinate
`origin`, instead of unconditionally fitting on the image it is passed. Small and surgical: these are
pure functions with existing tests, and the dual `raw`/`active` + provenance contract
(`fl_channels.py:538` — "the raw readout is preserved alongside the corrected one, and the modification
is recorded") is untouched. The well carries its `origin` from §5.

**Corollary — the case for virtual crops (D4).** If splitting wrote independent per-well tiffs, the ROI
origin and the parent link would be gone and the correct lookup would be unreconstructable. Storing
`(capture, roi)` makes comparability **structural**: the well cannot forget which exposure it came from.

**Guard test.** Build a synthetic capture with a known illumination gradient and two wells of *equal*
true intensity sitting at different positions. Assert (a) parent-fitted correction recovers equal
readouts, and (b) per-crop correction does **not** — the failing arm is what documents the trap.

**Reporting requirement.** A cross-well fluorescence comparison states whether the wells share a capture.
Different captures → uncontrolled exposure/gain → the comparison is flagged, exactly as the current A1 vs
A3 result is caveated.

---

## 10. Cross-well comparison — the seam built in Phase 1

Only one well is resident in RAM, by decision, and that is not negotiable (~1.6 GB each; 24 wells is
tens of GB). But comparison does not need a live `AppState` — it needs each well's *display* image and
its per-cell table.

So **every well save also writes a small view record**, `views/<well>.npz`:

| Contents | Size |
|---|---|
| downsampled bright field + fluorescence | ~MB |
| `um_per_px`, image shape, parent-frame origin, capture id | bytes |
| per-cell obs table: `id, x, y, area, fl_raw, fl_active, flatfield_applied, gate_group` | ~KB |
| the canonical staleness signature of the inputs | bytes |

A comparison view is then a pure consumer of N view records, materialising nothing. This is what the
plate architecture already committed to for pooled analysis: *stream per-well tables from the on-disk
stores, never from 24 live `AppState`s* (plate design §6).

**Writing view records from day one is the entire retrofit-avoidance.** The Phase-3 viewer adds a
window; it adds no storage.

Each record is keyed by the **canonical staleness signature** of its inputs — the single content/
provenance token specified in `docs/superpowers/specs/2026-07-20-canonical-staleness-signature-design.md`,
covering band-results content, preprocessing config, the excluded-cell set, and fluorescence/round scope.
A path-keyed or mtime-keyed record would be unsafe here: excluding a cell changes the obs table without
touching any file path. **A signature mismatch means recompute, never display** — so a stale thumbnail or
obs table can never misrepresent re-segmented or re-excluded data. If that unified signature has not
landed when Phase 1 is built, the view record stores the inputs it can hash and the comparison viewer
(Phase 3) must refuse to render on a miss rather than fall back to the stale record.

**Same-capture special case.** Wells from one capture have a strictly better comparison than
side-by-side: show the **parent image itself** with each well's ROI outlined. That is not two views
placed next to each other — it is the original single measurement, with no registration, no rescaling
and no exposure difference to argue about. Phase 3 should offer it whenever the wells share a capture.

---

## 11. Persistence, migration, backward compatibility

- **Menu.** `File ▸ New Experiment…` (name + location) and `File ▸ Open Experiment…`, alongside the
  existing `Open Session` / `Save As`.
- **Save Experiment** writes `experiment.json`, and saves the active well's bundle + view record if it
  is dirty. Swapping away from a dirty well already prompts (the existing dirty guard).
- **`Open Session` on a lone `.zip` keeps working exactly as today** — wrapped as a one-well experiment,
  as it already is.
- **Migration (D7).** Plate metadata currently lives in the session's `experiment_meta` key. On adopting
  a legacy session into an experiment, that dict is **copied** into `experiment.json`; the source `.zip`
  is **never written to** — `experiment_meta` stays in the bundle, vestigial and ignored. One-time,
  strictly non-destructive, no schema bump. If adoption fails part-way the original session is provably
  unchanged, which is the property that makes the migration safe to retry.
- **Missing source images.** A `kind: "file"` well whose tiff has moved reports `imaged (source
  missing)` on the plate and offers *Relocate…* on open. It never fails silently and never opens with a
  blank image.

### 11.1 Phasing

| Phase | Scope | Rationale |
|---|---|---|
| **1 — now** | Experiment folder, index, per-well image import (`kind: "file"`), status ladder, open/swap + contamination guard, **view records**, menu, migration | Unblocks A1/A3/A5 today; lays both seams |
| **2** | Captures, ROI-splitting UI, **capture-scoped flat-field**, `Export well images…` | When multi-well captures begin |
| **3** | Side-by-side comparison viewer, incl. the same-capture parent view | Pure consumer of Phase-1 view records |

---

## 12. Testing

**Pure / Qt-free**

- `experiment.json` round-trip: metadata, groups, sources, captures, view refs.
- Folder is movable: relative paths resolve after the folder is renamed and copied.
- Status derivation across all five rungs; `stamp` invalidation recomputes.
- `source` resolution for both kinds; crop yields the correct sub-array **and** origin.
- Flat-field: parent-fitted vs per-crop on a synthetic gradient (§9.2) — the failing arm is the point.

**Qt / offscreen**

- "Set up well…" validation: unreadable bright field; fluorescence/bright-field size mismatch.
- **Cross-well contamination guard** (§8.1), mutation-tested.
- Plate repaint: `imaged` wells render on the new rung; `Open` enables on an images-only well.
- A boot/`gui_capture` pass, since widget construction changes.

**Discipline reminders for the implementer**

- Re-run `test_codebase_metrics` (function-length ceiling) — `main()` is already at it.
- Keep the widget class names `_ExperimentPanel` / `_PlateWidget` exactly; the a11y golden keys on them.
- Use `raman.core.qt_wait.wait_for`, never a tight `QTest.qWait` poll.
- Append a dated `RESEARCH_NOTEBOOK.md` entry — §9.2 in particular is methods-section material — and
  run `python tools/notebook_toc.py`.

---

## 13. Out of scope

- **Two wells resident simultaneously.** Comparison reads view records; it never holds two `AppState`s.
- **Cross-well pooled statistics.** That is the modular analysis surface (plate design §9–§10); this
  design supplies the per-well tables it will consume, and nothing more.
- **Automatic well detection** in a multi-well capture (circle finding). ROIs are drawn by hand.
- **Cross-plate / Project level.** Unchanged — still designed, still deferred.

## 14. Open questions

- Downsample factor for view-record images — fixed, or sized to a target pixel budget?
- Whether `in progress` is derivable in Phase 1 or waits for acquisition state (it is already noted as
  deferred in `experiment.py:37`).

*(Resolved 2026-07-26 and moved to §3: region sizing → D6, legacy-session adoption → D7.)*

---

## 15. Implementation notes — where the build deviated (2026-07-26)

Three deliberate departures from the design above, recorded so the spec and the code do not drift.

**15.1 The index stores `has_spectra`, not a cached `status` string.** §4.1 and §6 specify caching the
derived *status* per well. The build caches the underlying **fact** instead — does this bundle hold
Raman? — with the same `(mtime, size)` stamp, and lets `well_status()` derive the display value on
demand. Storing a derived string beside the facts it is derived from invites the two to disagree, and
the expensive part (opening the bundle) is the fact, not the derivation. The design's actual
requirement — painting the plate opens no bundles — is met unchanged.

`has_spectra` is tri-state, which the design did not anticipate: `None` means *not yet determined*
(what a legacy import records, having deliberately not opened the bundle) and is a different claim
from `False`, *determined to hold none*. Only `False` demotes a bundled well to `imaged`; an
unreadable bundle stays `None` rather than being reported to the operator as an unmeasured well.

**15.2 View records are written when LEAVING a well, not on save.** §10 says "every well save also
writes a view record". The build writes it when the operator leaves the active well — returning to the
plate, or opening a different one — which needs no hook into `_save_session` at all. That moment is
strictly better: it is exactly when the well is still resident and about to stop being, it also
captures wells whose work was never saved, and it keeps the save path untouched. A failure is logged,
never raised: losing a thumbnail must not block a well swap.

The store adopts bundles the same way — `sync_wells()` notices `wells/<id>.zip` appearing in the
folder rather than hooking the save. Opening a well points `session_path` at its canonical slot, so
the ordinary Save writes there with no prompt and no bespoke save path.

**15.3 The crop branch is closed, and says why.** §5 and §9 describe crop sources fully, and the data
model, index and resolver all support them — that is the seam. But `WellSwapDriver._materialize_fresh_well`
**refuses** a crop with an explicit `NotImplementedError` naming the flat-field reason, rather than
reading it with the per-crop correction that §9.2 shows leaves the between-well difference entirely
uncorrected. **(Now BUILT — see §16.)** A guard test pins the refusal, and
mutation-testing confirms that forcing the branch open makes that test fail.

### 15.4 Also worth recording

- **The swap protocol takes the handle, not a path.** `driver.load(path)` became
  `driver.materialize(handle)`: only the handle says whether to load a bundle or build a fresh well
  from images, and a never-saved well has no path to pass. The bundle always wins when a well has
  both — it carries segmentation and exclusions the images know nothing about.
- **The reset surface is wider than `SAVABLE_KEYS`** (§8.1 said "over `SAVABLE_KEYS`). It is every
  routed key except the in-flight flags, unioned with the savable set, derived from the routing table
  rather than hand-listed. `um_per_px` is the motivating case: re-derived, so not savable, but
  carrying one well's calibration into another misplaces every coordinate.
- **`main()` was over its function-length ceiling** after the menu wiring, so the File-menu assembly
  was extracted to a module-level `_build_file_menu`. The ceiling was not raised — that guard exists
  to stop exactly this growth.
- **Not boot-verified.** The implementation session had no OpenGL context; a bare `napari.Viewer()`
  fails identically with none of this code involved. The static structural guards that catch the
  corresponding failure class all pass, but a real launch is still outstanding.

---

## 16. Phase 2 — capture-scoped flat-field (BUILT 2026-07-26)

The correction now has a **scope**, and it is recorded per readout.

`compute_readouts_dual(..., field=None)` takes an optional
`{"model", "shape", "origin"}`: a model already fitted over the shared capture, plus this well's
parent-frame origin. When supplied, the per-image fit is skipped and `provenance["scope"]` is
`"capture"`; otherwise the historical per-image fit runs and the scope is `"image"`.
`correct_readouts(..., origin=(0, 0))` adds the offset that bridges a crop's well coordinates to the
capture-indexed model — omitting it looks every cell up at the wrong place in the illumination field,
which is worse than not correcting.

`_read_fl_arrays(path, bf_hw, rot, roi=None, parent_hw=None)` fits that model over the **whole**
capture before cropping and returns it as `capture_field`; `_read_bf_arrays(path, roi=None)` crops
after the grayscale conversion so the overview and contrast percentiles are computed over the well
rather than the plate (otherwise a bright neighbouring well sets this well's contrast). The driver
keeps each colour's capture-scoped model in that colour's own channel record — deliberately NOT under a
well-independent state key, which is how one crop well's model used to reach the next well's readouts
(`well_swap._build_fresh`) — and stores the well's parent-frame origin on the state as `crop_origin`
(one name shared with `capture_split.write_slide_wells`; it was `well_origin` until 2026-09-17). The
readout call site passes the field through and logs which scope was used.

**Rotation is refused for a crop.** Per-well regions are recorded in the capture's own frame, so
rotating before cropping would take the wrong pixels. `_read_fl_arrays` raises rather than silently
mis-cropping.

`fl_capture_field` is runtime-only and re-derived on every materialize — deliberately not savable, so
a stale model can never outlive the capture it was fitted on.

### 16.1 The measurement that justifies all of it

Synthetic capture, illumination rising 1× → 3× across the field, two wells of **equal** true
intensity, one on each side:

| strategy | well A (dim) | well B (bright) | B/A | truth |
|---|---|---|---|---|
| uncorrected | 687.6 | 1313.0 | **1.910** | 1.000 |
| per-crop | 687.4 | 1312.9 | **1.910** | 1.000 |
| capture-fitted | 934.7 | 1030.3 | **1.102** | 1.000 |

Per-crop correction is indistinguishable from no correction for a between-well comparison. Pinned by
`test_per_crop_flatfield_leaves_the_between_well_difference_uncorrected` (which asserts the ratio does
**not** move — the test exists because that is the surprising part) and
`test_a_capture_fitted_flatfield_recovers_two_equally_bright_wells`.

**Correction to §9.2 as first written.** That section originally claimed per-crop correction *erases*
a real between-well difference, flattening it toward 1.0. That was wrong in direction and has been
rewritten. The mechanism is a **failure to remove** a spurious difference, not the erasure of a real
one — which also means a real difference can stay masked when the gradient opposes it. The conclusion
(fit once on the parent) is unchanged; the reasoning was corrected by the measurement above, not by
argument.

---

## 17. Phase 2 UI + Phase 3 comparison (BUILT 2026-07-26)

### 17.1 Captures and splitting

`session/capture_split.py` (Qt-free) registers a capture and cuts wells out of it;
`app/capture_split_dialog.py` is the drawing surface. Three rules live in the pure layer, not the
widget:

- **Regions are stored in the parent's full-resolution frame.** The operator draws on a downsampled
  preview; `display_to_parent` scales back, rounding the origin down and the far edge up so a cell on
  a boundary stays inside the well it was drawn into rather than being clipped out of both.
- **Assignment is all-or-nothing.** A partial split would leave some wells cut from the capture and
  others not, with no record of which half succeeded. A well that already holds measurements is
  refused outright.
- **Unequal regions are a notice, never a refusal** (D6). The dialog additionally will not accept an
  unnamed region, or the same well claimed twice.

The panel gains **"Add Multi-Well Capture…"**. The capture is registered only once the split
succeeds, so an abandoned dialog leaves no orphan capture behind.

### 17.2 Comparing wells

`session/well_compare.py` (Qt-free) pools view records; `app/well_compare_dialog.py` shows them. The
design decision is that **the verdict leads**: two images side by side imply comparability whether or
not it holds, so the banner states it, and a ratio is labelled *descriptive only* when the wells were
not imaged together.

| situation | verdict |
|---|---|
| wells share a `capture_id`, corrected at capture scope | comparable |
| wells share a `capture_id`, corrected per image | comparable **with a caveat** — the between-well illumination difference was never removed |
| different captures, or imaged separately | not comparable — exposure and gain unverified |

The middle row is why the view record now carries `flatfield_scope`. A shared exposure is necessary
but **not sufficient**: if each well's correction was fitted on its own crop, §16.1's measurement
applies and the difference between the wells is still entirely uncorrected.

An unreadable record is skipped and reported rather than taking the whole comparison down. The viewer
reads only view records — it never materialises a well, so the one-well-resident rule is untouched.

### 17.3 Verified against the running application

`scripts/verify_multiwell.py` covers all three phases end to end — 14 checks, all passing. It includes
the flat-field measurement run through the **real** pipeline, on a capture with a true 1x -> 3x
gradient and two wells of equal intensity:

```
truth 1.000 | raw 1.833 | per-crop 1.833 | capture-fitted 1.206
```

Per-crop is indistinguishable from raw; the capture-fitted model pulls the wells together. Same result
as the synthetic bench in §16.1, reproduced through the actual readers and swap driver.
