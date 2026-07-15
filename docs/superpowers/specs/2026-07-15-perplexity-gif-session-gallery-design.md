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

- No new top-level "Animations" area; the gallery lives inside the existing perplexity panel
  (Results → clustering → t-SNE tab).
- No thumbnails/scrubbing beyond a simple `QMovie` replay.
- Export still writes a real `.gif` file (the deliverable). "Save to session" is independent of it.
- No automatic pruning — the user hoards keepers deliberately; the design just has to *scale* to
  dozens (see the lazy store below), not cap them.

## Scale + zarr-readiness (drives the storage design)

The user expects to accumulate **dozens** of saved GIFs per session, and the whole app is migrating
to a **zarr** session format soon. Both push the same way: **do not hold GIF bytes resident in
memory, and hide the storage backend behind a small interface.**

- **Lazy, disk-backed.** `AppState` holds only lightweight *metadata* per GIF (`id`, `name`,
  `settings`) — never the bytes. Bytes are fetched **on demand** (only when a GIF is viewed,
  exported, or re-saved) from the session zip member, or from a scratch file for a just-saved GIF.
  Dozens of multi-MB GIFs then cost ~nothing in RAM and don't re-serialize on every unrelated save.
- **Backend behind an interface.** A `GifStore` protocol (below) is the *only* thing the panel and
  session bridge talk to. Today's implementation is `ZipGifStore` (zip members); the zarr migration
  supplies a `ZarrGifStore` with the same methods and touches nothing else. The lazy `get_bytes(id)`
  contract maps directly onto zarr's chunked/lazy array reads, and the metadata record is
  backend-neutral (plain JSON-able dict), so it serializes identically to a zip manifest or a zarr
  group's attributes.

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

### Data model — metadata in `AppState`, bytes in a store

`AppState` gains key `"tsne_gifs"`: a list of **metadata-only** entries (JSON-able, backend-neutral,
**no bytes**):

```python
{
  "id":       "<uuid4 hex>",         # stable key into the store
  "name":     "tsne_band_..._10fps", # display name / suggested filename stem (no extension)
  "settings": { ...tsne_animation... }, # exact settings that produced it (sanitized)
  "sha256":   "<hex>",               # of the GIF bytes (integrity check on read)
  "n_bytes":  12345,                 # size, for the gallery to show without reading the blob
}
```

The bytes live in a **`GifStore`** (below), keyed by `id`, and are never held in `AppState`.

### `GifStore` — the storage interface (zarr-ready seam)

A small module `session/gif_store.py` defining the protocol the panel + bridge depend on:

```python
class GifStore(Protocol):
    def list_entries(self) -> list[dict]: ...           # metadata dicts (no bytes)
    def get_bytes(self, gif_id: str) -> bytes: ...       # LAZY: read on demand, verify sha256
    def put(self, entry: dict, gif_bytes: bytes) -> None:# stage a new/imported GIF
    def delete(self, gif_id: str) -> None: ...
    def entries_for_save(self) -> Iterable[tuple[dict, bytes]]:  # (metadata, bytes) to serialize
```

- **`ZipGifStore`** (this project, now). Backed by (optional) a source session `zip` path +
  the managed per-load **scratch dir**. `get_bytes` reads `tsne_gifs/<id>.gif` on demand — from a
  staged scratch file if present, else from the source zip member (random-access `ZipFile.read`,
  no eager extraction, nothing resident). `put` writes the bytes to a scratch file and records
  metadata. `entries_for_save` yields every current entry's `(metadata, bytes)` by resolving each
  source (scratch file or carried-forward source-zip member — the same "copy the stale bundle
  forward" pattern `band_results.npz` already uses).
- **`ZarrGifStore`** (future, documented not built). Same methods over a zarr group
  `tsne_gifs/<id>` (bytes as a uint8 array or a bytes-codec blob; metadata in the group/array
  attributes). Because the panel only calls the protocol and the metadata record is already
  backend-neutral, the migration is: implement this class + point the bridge at it. No panel or
  gallery change.

### Session-zip serialization (the `ZipGifStore`'s on-disk form)

On **save** (`session_io.save`), when `data.get("tsne_gifs")` (a store or its `entries_for_save`):
- Write `tsne_gifs.json` — the manifest list of metadata dicts (`id/name/settings/sha256/n_bytes`).
- Write one binary member `tsne_gifs/<id>.gif` per entry (`stored=True`, like `results.npz`),
  pulled lazily from `entries_for_save`.

On **load** (`session_io.read_session`), when `tsne_gifs.json` is present:
- Parse the manifest into `bundle["tsne_gifs_meta"]` (metadata only) and hand the **source zip
  path** to the store so bytes stay lazy. Members missing at read time / failing sha256 are dropped
  with a warning — never fatal.

New helper `session_io.read_tsne_gifs_meta(zip_path) -> (list[meta], reader)` returns a foreign
zip's gallery **metadata** plus a lazy `reader(id) -> bytes`, without loading the whole session —
powers "Open from another session…" (bytes read only when the user Views or Imports).

### Persistence bridge (mirrors `tsne_animation`)

- `targeting_session` **save** (near line 292): hands the live `GifStore` (or its metadata +
  a bytes resolver) to `session_io` as `data["tsne_gifs"]`.
- `targeting_session` **load** (near line 653): builds a `ZipGifStore` bound to the loaded zip +
  scratch dir, seeded with `bundle["tsne_gifs_meta"]`, and stores it on `AppState` (metadata list on
  `_state["tsne_gifs"]`, the store handle on `_state` for the panel to reach).
- Panel accessors `tsne_gifs_accessors(ctx) -> (list_meta, get_store)` (in `clustering_panel.py`,
  beside `tsne_anim_accessors`): read the metadata list + the `GifStore` from `ctx.app_state`,
  falling back to an in-memory `ZipGifStore` (scratch-only, no source zip) when there is no
  `AppState`, so the gallery works in-session before the first save. Wired via constructor DI like
  `get_settings`/`set_settings`.

### Two independent actions (both act on the current, generated animation)

1. **Export GIF…** (existing): auto-named file dialog → `render_frames` + `write_gif` to the chosen
   path. Unchanged except the default name (Part B) and collision counter. Loose deliverable file;
   does *not* touch the gallery.
2. **Save to session** (new button, next to Export; enabled only once an animation is generated):
   renders the current frames to GIF bytes (same pipeline, `write_gif` to a `BytesIO`), computes
   `sha256`/`n_bytes`, builds a metadata entry `{id, name=suggested stem, settings=current, …}`, and
   calls `store.put(entry, bytes)` (bytes → scratch file, metadata → `AppState["tsne_gifs"]`), then
   refreshes the gallery. Curation is manual — the user only saves keepers.

### Gallery UI — "Saved animations"

A collapsible `QGroupBox` in the perplexity panel (below the buttons), rebuilt from the metadata
list on panel build / after save / after a session load. Each row (metadata only — no blob read):

- **name** + size label,
- **View** → `store.get_bytes(id)` (lazy) → a modal dialog playing the GIF via `QMovie` fed from a
  `QBuffer` over the bytes,
- **Apply settings** → `sanitize` the entry's settings and push them into the controls, so the user
  can regenerate/tweak and re-export,
- **Delete** → `store.delete(id)` + drop the metadata + refresh.

Footer: **Open from another session…** → `QFileDialog` for a `.zip` → `read_tsne_gifs_meta(path)` →
a modal list of that file's animations (metadata) with **View** (lazy read via the foreign reader),
**Apply settings**, and **Import** (`store.put` a copy into the current store with a new `id`).
Import is the only way a foreign GIF enters the current session's save.

### Load behavior

On session load the existing chain restores `tsne_animation` (last plot settings); the new bridge
additionally rebuilds the `GifStore` + metadata so the gallery repopulates (lazily — no bytes read
until a View). The panel refreshes both when it is (re)built for the loaded session.

---

## Testing

**Pure (no Qt):**
- `suggested_gif_name`: fl/area/band × continuous/threshold produce the documented stems; illegal
  chars sanitized; counter suffix appended; always ends `.gif`.
- `unique_gif_path`: returns the first free `_N` name given existing files (tmp_path).
- `ZipGifStore` (tmp_path): `put` then `get_bytes` round-trips exact bytes and verifies sha256;
  `get_bytes` is **lazy** (reading a member does not require every member resident — a large
  synthetic member alongside a small one is not read when only the small one is fetched);
  `list_entries` returns metadata with no bytes; `delete` drops it; `entries_for_save` carries a
  loaded-from-zip entry **forward** without the caller re-supplying bytes; a missing/hash-mismatched
  member is skipped, not fatal.
- `session_io`: save (from a store) then `read_session` yields the metadata + a lazy reader that
  reproduces the bytes; `read_tsne_gifs_meta` returns a foreign zip's metadata + working reader.

**Qt panel:**
- `tsne_gifs_accessors` bridge (metadata list + store through `AppState`, in-memory fallback) —
  mirrors the existing `tsne_anim_accessors` tests.
- Save-to-session `put`s an entry (bytes to scratch, metadata to `AppState`); the gallery lists it;
  `get_bytes` returns the same bytes.
- Apply-settings restores the controls from an entry (distinct values so a wrong binding can't
  hide).
- Delete removes both the metadata and the stored bytes.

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
- **Scales to dozens**: metadata in `AppState`, bytes lazy in a `GifStore` (never resident).
- **Zarr-ready**: the `GifStore` protocol + backend-neutral metadata isolate the storage backend;
  the zarr migration adds a `ZarrGifStore` and re-points the bridge, changing nothing in the panel.
