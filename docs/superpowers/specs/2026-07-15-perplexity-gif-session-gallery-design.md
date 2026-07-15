# Perplexity-animation: auto-named export + session-bundled GIF gallery

**Date:** 2026-07-15
**Status:** Design — awaiting approval
**Related:** [[project_perplexity_animation]]; builds on `perplexity_animation_panel.py`,
`sweep_gif.py`, `core/tsne_animation.py`, `session/session_io.py`, `targeting/targeting_session.py`.

## Motivation

Exported perplexity-sweep GIFs are currently loose files on disk with a hardcoded default name
(`perplexity_sweep.gif`). Two problems follow:

1. **They get orphaned.** A loose GIF gets moved or renamed and every reference to it breaks
   ("It looks like the file was moved or renamed"). The animation — and the exact settings that
   produced it — is effectively lost. This keeps happening.
2. **Naming is manual.** The user has to invent a descriptive filename each time, or accept an
   uninformative default and overwrite the previous export.

Fix: (a) auto-name the export from the settings, and (b) let the user *curate* keeper animations
into the **session save file itself**, so they travel with the session, can be replayed, and can
have their exact settings restored — including GIFs saved from *other* session files.

## Goals

- Change two defaults: FPS `20 → 10`, perplexity-stop `20 → 10`.
- Auto-name the exported GIF from its settings (with a counter so nothing silently overwrites).
- An explicit **"Save to session"** action that stores the current animation (GIF bytes + its
  settings) inside the session zip. Saving is *opt-in per animation* — not every generated GIF is
  worth keeping.
- A **"Saved animations"** gallery in the perplexity panel: View (replay), Apply settings
  (restore the controls), Delete.
- **Open from another session…**: browse any session `.zip` and View / Apply / Import its saved
  animations into the current session.
- Load restores the session's saved animations and the last-used plot settings.

## Non-goals (YAGNI)

- No pruning/streaming of GIF bytes (they live in memory in `AppState`; a few MB each is fine for a
  handful — revisit only if it becomes a real problem).
- No new top-level "Animations" area; the gallery lives inside the existing perplexity panel
  (Results → clustering → t-SNE tab).
- No thumbnails/scrubbing beyond a simple `QMovie` replay.
- Export still writes a real `.gif` file (the deliverable). "Save to session" is independent of it.

---

## Part A — Defaults

`core/tsne_animation.py::default_settings()`: `fps` `20 → 10`, `perp_stop` `20 → 10`. Update
`test_tsne_animation.py` (`test_default_values`).

## Part B — Auto-named export

New pure function `core/tsne_animation.py::suggested_gif_name(settings, *, counter=None) -> str`.
Builds a filesystem-safe, descriptive stem from the settings:

- coloring mode: `fluorescence` / `area` / `band`
- sub-mode: `continuous` (+ cmap) or `<mode>-<pct>pct` threshold (e.g. `top-bottom-10pct`)
- band range if band mode: `2850-2960`
- perplexity range: `p{start}-{stop}`
- frame rate: `{fps}fps`
- optional `_{counter}` suffix

Examples:
- `tsne_band_2850-2960_top-bottom-10pct_p2-10_10fps.gif`
- `tsne_fluorescence_continuous_magma_p2-10_10fps.gif`

Rules: lowercase; replace any non-`[A-Za-z0-9._-]` with `-`; collapse repeats; always end `.gif`.
Deterministic and unit-tested. The export `QFileDialog` uses this (with the panel's collision
counter — see below) as the default filename instead of the hardcoded string.

**Collision counter.** For **loose-file export**, when the auto-name would collide with an existing
file on disk, append `_2`, `_3`, … before `.gif`. A pure helper `unique_gif_path(dir, stem)` in
`sweep_gif.py` resolves the first free name, so re-exporting the same settings never silently
overwrites a file. **Gallery** entries are keyed by a unique `id` (uuid), so their display `name`
may repeat harmlessly — no counter needed there.

## Part C — Session-bundled GIF gallery

### Data model

`AppState` gains key `"tsne_gifs"`: a list of entries, each:

```python
{
  "id":       "<uuid4 hex>",        # stable member key
  "name":     "tsne_band_..._10fps",# display name / suggested filename stem (no extension)
  "settings": { ...tsne_animation... }, # the exact settings that produced it (sanitized)
  "gif_bytes": b"...GIF89a...",     # the rendered looping GIF (in memory)
}
```

### Session-zip layout (mirrors the `.npz` binary pattern)

On **save** (`session_io.save`), when `data.get("tsne_gifs")`:
- Write `tsne_gifs.json` — the manifest: a list of `{id, name, settings, sha256, bytes}` for every
  entry (**no** raw bytes in the JSON).
- Write one binary member `tsne_gifs/<id>.gif` per entry (`stored=True`, like `results.npz`).

On **load** (`session_io.read_session`), when `tsne_gifs.json` is present:
- Parse the manifest; for each entry read `tsne_gifs/<id>.gif` back into `gif_bytes`; drop entries
  whose member is missing or whose sha256 mismatches (best-effort, log a warning — never fail the
  whole load). Put the reconstructed list on `bundle["tsne_gifs"]`.

New helper `session_io.read_tsne_gifs(zip_path) -> list[entry]`: opens a session zip and returns
*only* its gallery entries (manifest + bytes), without loading the whole session — powers
"Open from another session…".

### Persistence bridge (mirrors `tsne_animation`)

- `targeting_session` **save** (near line 292): `data["tsne_gifs"] = self._state.get("tsne_gifs") or None`.
- `targeting_session` **load** (near line 653): `if bundle.get("tsne_gifs") is not None: self._state["tsne_gifs"] = bundle["tsne_gifs"]`.
- Panel accessors `tsne_gifs_accessors(ctx)` (in `clustering_panel.py`, beside `tsne_anim_accessors`):
  get/set `ctx.app_state["tsne_gifs"]`, falling back to a `ctx` attribute when no `AppState`
  (bare/no-BF ctx), so the gallery works in-session before a save. Wired into the panel via
  constructor DI, exactly like `get_settings`/`set_settings`.

### Two independent actions (both act on the current, generated animation)

1. **Export GIF…** (existing): auto-named file dialog → `render_frames` + `write_gif` to the chosen
   path. Unchanged except the default name (Part B) and collision counter. Writes a loose
   deliverable file; does *not* touch the gallery.
2. **Save to session** (new button, next to Export; enabled only once an animation is generated):
   renders the current frames to GIF **bytes** in memory (same pipeline, `write_gif` to a
   `BytesIO`), builds an entry `{id, name=suggested stem, settings=current, gif_bytes}`, appends it
   to `AppState["tsne_gifs"]`, and refreshes the gallery. Confirms with a short status message.
   Curation is manual — the user only saves keepers.

### Gallery UI — "Saved animations"

A collapsible `QGroupBox` in the perplexity panel (below the buttons), rebuilt from
`AppState["tsne_gifs"]` on panel build / after save / after a session load. Each row:

- **name** label,
- **View** → opens a small modal dialog that plays the stored GIF via `QMovie` fed from the bytes
  (a `QBuffer` over the `gif_bytes`),
- **Apply settings** → `sanitize` the entry's settings and push them into the controls
  (`_set_settings` + refresh widgets), so the user can regenerate/tweak and re-export,
- **Delete** → remove the entry from `AppState["tsne_gifs"]` and refresh.

Footer: **Open from another session…** → `QFileDialog` for a `.zip` → `read_tsne_gifs(path)` → a
modal list of that file's animations with **View**, **Apply settings**, and **Import** (append a
copy into the current `AppState["tsne_gifs"]`, new `id`). Import is the only way a foreign GIF
enters the current session's save.

### Load behavior

On session load the existing chain already restores `tsne_animation` (last plot settings); the new
`tsne_gifs` bridge additionally repopulates the gallery. The panel refreshes both when it is
(re)built for the loaded session.

---

## Testing

**Pure (no Qt):**
- `suggested_gif_name`: fl/area/band × continuous/threshold produce the documented stems; illegal
  chars sanitized; counter suffix appended; always ends `.gif`.
- `unique_gif_path`: returns the first free `_N` name given existing files (tmp_path).
- `session_io`: a save with `tsne_gifs` then `read_session` round-trips bytes + settings; a missing
  or hash-mismatched member is dropped, not fatal; `read_tsne_gifs` returns a foreign zip's entries.

**Qt panel:**
- `tsne_gifs_accessors` bridge (get/set through `AppState`, ctx-attr fallback) — mirrors the
  existing `tsne_anim_accessors` tests.
- Save-to-session appends an entry with bytes + current settings; the gallery lists it.
- Apply-settings restores the controls from an entry (distinct values so a wrong binding can't
  hide).
- Delete removes it.

**Golden:** the new "Saved animations" section changes the Results panel tree/image → re-bless the
Results golden.

**Full fast suite** green; length/subscript ratchets green (watch `render_frames`/panel method
sizes).

## Methodological note

Display/deliverable feature only — no quantitative value, spectrum, position, or color is affected.
GIF bytes stored in the session are exactly what `render_frames`/`write_gif` produce for the saved
settings; the manifest records a sha256 so a corrupted member is detected on load.

## Decisions (resolved)

- **Save is an explicit button, opt-in per animation** (not an export-time checkbox) — not every
  generated GIF is worth keeping.
- **Opening a saved GIF = View + restore its settings.**
- **Auto-name includes a counter** so re-exporting identical settings never silently overwrites.
