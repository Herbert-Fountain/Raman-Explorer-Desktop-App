# Perplexity-GIF session gallery — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Auto-name exported perplexity-animation GIFs, and let the user curate keeper GIFs into the session save file itself — replayable, settings-restorable, and loadable from other session files — via a lazy, backend-swappable store.

**Architecture:** Metadata for saved GIFs lives in the live `AppState` (`tsne_gif_store`, a `ZipGifStore`); GIF *bytes* are fetched lazily from the session zip member or a scratch file (never resident), so dozens scale fine. All storage sits behind a `GifStore` seam so the coming zarr migration swaps the backend without touching the panel. Serialization rides the existing session-zip `_add(..., stored=True, copyforward=True)` rails.

**Tech Stack:** Python 3.12, numpy, matplotlib (Agg) + Pillow (GIF), PySide6/qtpy + pyqtgraph (panel), `zipfile` (session), pytest.

**Spec:** `docs/superpowers/specs/2026-07-15-perplexity-gif-session-gallery-design.md`

---

## File structure

- **Modify** `src/raman/core/tsne_animation.py` — change 2 defaults; add pure `suggested_gif_name`.
- **Modify** `src/raman/analysis/sweep_gif.py` — add `render_gif_bytes` (render→bytes) + `unique_gif_path`.
- **Create** `src/raman/session/gif_store.py` — `GifStore` protocol + `ZipGifStore` (lazy, disk-backed) + `gif_sha256`, `GIF_MANIFEST`, `gif_member`.
- **Create** `src/raman/session/test_gif_store.py`.
- **Modify** `src/raman/session/session_io.py` — serialize the store on save; rebuild it on load; add `read_tsne_gifs_meta`.
- **Modify** `src/raman/targeting/targeting_session.py` — bridge `tsne_gif_store` ↔ session on save/load.
- **Modify** `src/raman/analysis/clustering_panel.py` — add `tsne_gifs_accessors`; inject the store getter into the panel.
- **Modify** `src/raman/analysis/perplexity_animation_panel.py` — auto-named export; "Save to session" button + handler; "Saved animations" gallery (View/Apply/Delete); "Open from another session…" + Import.
- **Modify tests** `test_tsne_animation.py`, `test_sweep_gif.py`, `test_session_io.py`, `test_perplexity_animation_panel.py`.

Test command throughout (Git Bash): `cd "C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project" && PYTHONPATH=src python -m pytest <path> -q`. Always confirm branch is `main` before committing: `git rev-parse --abbrev-ref HEAD`.

---

## Task 1: New defaults (FPS 10, perplexity-stop 10)

**Files:**
- Modify: `src/raman/core/tsne_animation.py` (`default_settings`)
- Test: `src/raman/core/test_tsne_animation.py` (`test_default_values`)

- [ ] **Step 1: Update the failing test**

In `test_default_values`, change the expectations:

```python
    assert (d["perp_start"], d["perp_stop"], d["perp_step"]) == (2, 10, 1)   # Herb's defaults
    assert d["fps"] == 10
```

- [ ] **Step 2: Run it, verify it fails**

Run: `PYTHONPATH=src python -m pytest src/raman/core/test_tsne_animation.py::test_default_values -q`
Expected: FAIL (asserts 10, code still 20).

- [ ] **Step 3: Change the defaults**

In `default_settings()`: `"perp_start": 2, "perp_stop": 10, "perp_step": 1,` and `"fps": 10, "tween": 15, ...`.

- [ ] **Step 4: Run it, verify it passes**

Run: same as Step 2 → PASS. Also run the whole file: `... test_tsne_animation.py -q`.

- [ ] **Step 5: Commit**

```bash
git add src/raman/core/tsne_animation.py src/raman/core/test_tsne_animation.py
git commit -m "feat(analysis): default perplexity animation to 10 fps, perp-stop 10"
```

---

## Task 2: `suggested_gif_name(settings, counter=None)`

Pure, deterministic, filesystem-safe name derived from the settings.

**Files:**
- Modify: `src/raman/core/tsne_animation.py`
- Test: `src/raman/core/test_tsne_animation.py`

- [ ] **Step 1: Write failing tests**

Append to `test_tsne_animation.py`:

```python
def test_suggested_gif_name_band_threshold():
    s = ta.sanitize({"coloring_mode": "band", "color_sub": "threshold", "band_lo": 2850,
                     "band_hi": 2960, "threshold_pct": 10, "threshold_mode": "both",
                     "perp_start": 2, "perp_stop": 10, "fps": 10})
    assert ta.suggested_gif_name(s) == "tsne_band_2850-2960_top-bottom-10pct_p2-10_10fps.gif"


def test_suggested_gif_name_fl_continuous_and_counter():
    s = ta.sanitize({"coloring_mode": "fl", "color_sub": "continuous", "cmap": "magma",
                     "perp_start": 2, "perp_stop": 10, "fps": 10})
    assert ta.suggested_gif_name(s) == "tsne_fluorescence_continuous_magma_p2-10_10fps.gif"
    assert ta.suggested_gif_name(s, counter=2) == "tsne_fluorescence_continuous_magma_p2-10_10fps_2.gif"


def test_suggested_gif_name_is_filesystem_safe():
    s = ta.sanitize({"coloring_mode": "area", "color_sub": "continuous"})
    name = ta.suggested_gif_name(s)
    import re
    assert name.endswith(".gif")
    assert re.fullmatch(r"[A-Za-z0-9._-]+", name)          # no spaces/slashes/unicode
```

- [ ] **Step 2: Run, verify fail**

Run: `PYTHONPATH=src python -m pytest src/raman/core/test_tsne_animation.py -q -k suggested_gif_name`
Expected: FAIL (`AttributeError: module ... has no attribute 'suggested_gif_name'`).

- [ ] **Step 3: Implement**

Add to `tsne_animation.py` (after `from_json`):

```python
_MODE_NAMES = {"fl": "fluorescence", "area": "area", "band": "band"}
_THRESH_NAMES = {"both": "top-bottom", "positive": "top", "negative": "bottom"}


def _fs_safe(text: str) -> str:
    import re
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text)).strip("-.")
    return re.sub(r"-{2,}", "-", text)


def suggested_gif_name(settings: dict, *, counter=None) -> str:
    """A descriptive, filesystem-safe default filename for a GIF export, derived from the
    settings so the user never has to invent one. Pure + deterministic. Example:
    ``tsne_band_2850-2960_top-bottom-10pct_p2-10_10fps.gif``. `counter` (>=2) appends `_N`."""
    s = sanitize(settings)
    mode = _MODE_NAMES.get(s["coloring_mode"], s["coloring_mode"])
    parts = ["tsne", mode]
    if s["coloring_mode"] == "band":
        parts.append(f"{s['band_lo']:.0f}-{s['band_hi']:.0f}")
    if s.get("color_sub") == "threshold":
        parts.append(f"{_THRESH_NAMES.get(s['threshold_mode'], s['threshold_mode'])}-"
                     f"{s['threshold_pct']:.0f}pct")
    else:
        parts.append("continuous")
        parts.append(s["cmap"])
    parts.append(f"p{s['perp_start']}-{s['perp_stop']}")
    parts.append(f"{s['fps']}fps")
    stem = _fs_safe("_".join(parts))
    if counter and int(counter) >= 2:
        stem = f"{stem}_{int(counter)}"
    return f"{stem}.gif"
```

- [ ] **Step 4: Run, verify pass**

Run: same as Step 2 → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/raman/core/tsne_animation.py src/raman/core/test_tsne_animation.py
git commit -m "feat(analysis): settings-derived auto-name for perplexity GIF export"
```

---

## Task 3: `render_gif_bytes` + `unique_gif_path` in sweep_gif

`render_gif_bytes` renders frames straight to GIF bytes (for in-memory save-to-session); `unique_gif_path` resolves the first free `_N` filename so a loose export never silently overwrites.

**Files:**
- Modify: `src/raman/analysis/sweep_gif.py`
- Test: `src/raman/analysis/test_sweep_gif.py`

- [ ] **Step 1: Write failing tests**

Append to `test_sweep_gif.py`:

```python
def test_render_gif_bytes_is_a_gif(tmp_path):
    frames = np.zeros((2, 5, 2)); colors = np.tile([1.0, 0.0, 0.0, 1.0], (5, 1))
    data = sg.render_gif_bytes(frames, colors, dpi=70, fps=10, perplexities=[4, 6])
    assert isinstance(data, (bytes, bytearray)) and bytes(data[:6]) in (b"GIF87a", b"GIF89a")
    from PIL import Image
    import io
    with Image.open(io.BytesIO(data)) as g:
        assert g.n_frames == 2 and g.info.get("loop", 1) == 0


def test_unique_gif_path_appends_counter(tmp_path):
    stem = "tsne_area_continuous_viridis_p2-10_10fps"
    p1 = sg.unique_gif_path(str(tmp_path), stem)
    assert p1.endswith(f"{stem}.gif")
    open(p1, "wb").close()                                   # occupy it
    p2 = sg.unique_gif_path(str(tmp_path), stem)
    assert p2.endswith(f"{stem}_2.gif")
    open(p2, "wb").close()
    assert sg.unique_gif_path(str(tmp_path), stem).endswith(f"{stem}_3.gif")
```

- [ ] **Step 2: Run, verify fail**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_sweep_gif.py -q -k "gif_bytes or unique_gif_path"`
Expected: FAIL (attributes missing).

- [ ] **Step 3: Implement**

Add to `sweep_gif.py`:

```python
def render_gif_bytes(frames, colors, *, dpi=200, fps=15, loop=0, **render_kw) -> bytes:
    """Render frames and assemble a looping GIF entirely in memory (no file). `render_kw` is passed
    through to :func:`render_frames` (perplexities/show_label/colorbar/show_axes/show_grid/highlight).
    Used by 'Save to session' to stage GIF bytes without writing a loose file."""
    import io
    imgs = render_frames(frames, colors, dpi=dpi, **render_kw)
    buf = io.BytesIO()
    write_gif(imgs, buf, fps=fps, loop=loop)
    return buf.getvalue()


def unique_gif_path(directory: str, stem: str) -> str:
    """First free path `<directory>/<stem>.gif`, else `<stem>_2.gif`, `_3.gif`, … so a loose
    export never silently overwrites an existing file."""
    import os
    stem = stem[:-4] if stem.lower().endswith(".gif") else stem
    cand = os.path.join(directory, f"{stem}.gif")
    n = 2
    while os.path.exists(cand):
        cand = os.path.join(directory, f"{stem}_{n}.gif")
        n += 1
    return cand
```

**Fix `write_gif` for file objects (REQUIRED — `render_gif_bytes` feeds a `BytesIO`).** Pillow infers the `GIF` format from a `.gif` *path* extension, but a `BytesIO` has no extension, so `.save(buf, ...)` raises `ValueError: unknown file extension`. Add an explicit `format="GIF"` (harmless for the path case too):

```python
    pil[0].save(path, format="GIF", save_all=True, append_images=pil[1:], duration=duration,
                loop=int(loop), disposal=2, optimize=False)
```

Also update the docstring: "`path` is a `.gif` path **or** a writable binary file object."

- [ ] **Step 4: Run, verify pass**

Run: same as Step 2 → PASS. Then the whole file: `... test_sweep_gif.py -q`.

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/sweep_gif.py src/raman/analysis/test_sweep_gif.py
git commit -m "feat(analysis): render GIF to bytes + collision-safe export path helper"
```

---

## Task 4: `gif_store.py` — the `ZipGifStore`

The lazy, disk-backed store + backend seam.

**Files:**
- Create: `src/raman/session/gif_store.py`
- Test: `src/raman/session/test_gif_store.py`

- [ ] **Step 1: Write failing tests**

Create `src/raman/session/test_gif_store.py`:

```python
import os
import zipfile
import pytest
from raman.session import gif_store as gs


def _entry(gid, name="a"):
    return {"id": gid, "name": name, "settings": {"fps": 10}}


def test_put_get_roundtrip_and_metadata(tmp_path):
    st = gs.ZipGifStore(scratch_dir=str(tmp_path / "scratch"))
    st.put(_entry("g1"), b"GIF89a-one")
    got = st.list_entries()
    assert len(got) == 1 and got[0]["id"] == "g1"
    assert got[0]["n_bytes"] == len(b"GIF89a-one") and got[0]["sha256"] == gs.gif_sha256(b"GIF89a-one")
    assert "settings" in got[0] and "gif_bytes" not in got[0]          # metadata only
    assert st.get_bytes("g1") == b"GIF89a-one"


def test_get_bytes_is_lazy_and_reads_only_the_asked_member(tmp_path):
    # A store backed by a zip with a small + a huge member: fetching the small one must not
    # require reading the huge one (random-access read, nothing resident).
    zp = tmp_path / "s.zip"
    big = b"X" * (5 * 1024 * 1024)
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr(gs.gif_member("small"), b"tiny")
        z.writestr(gs.gif_member("big"), big)
    meta = [{"id": "small", "name": "s", "settings": {}, "sha256": gs.gif_sha256(b"tiny"),
             "n_bytes": 4}]
    st = gs.ZipGifStore(source_zip=str(zp), meta=meta)
    assert st.get_bytes("small") == b"tiny"                            # never touches 'big'


def test_integrity_check_rejects_corrupt_bytes(tmp_path):
    zp = tmp_path / "s.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr(gs.gif_member("g1"), b"corrupted")
    meta = [{"id": "g1", "name": "s", "settings": {}, "sha256": gs.gif_sha256(b"original"),
             "n_bytes": 8}]
    st = gs.ZipGifStore(source_zip=str(zp), meta=meta)
    with pytest.raises(ValueError):
        st.get_bytes("g1")


def test_delete_removes_metadata_and_staged_file(tmp_path):
    st = gs.ZipGifStore(scratch_dir=str(tmp_path / "scratch"))
    st.put(_entry("g1"), b"one")
    st.delete("g1")
    assert st.list_entries() == []
    with pytest.raises(KeyError):
        st.get_bytes("g1")


def test_entries_for_save_carries_loaded_entry_forward(tmp_path):
    # An entry backed by the source zip must be re-serializable via entries_for_save WITHOUT the
    # caller re-supplying bytes (produce() reads the source member).
    zp = tmp_path / "s.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr(gs.gif_member("g1"), b"loaded-bytes")
    meta = [{"id": "g1", "name": "s", "settings": {}, "sha256": gs.gif_sha256(b"loaded-bytes"),
             "n_bytes": 12}]
    st = gs.ZipGifStore(source_zip=str(zp), meta=meta)
    out = list(st.entries_for_save())
    assert len(out) == 1
    m, produce, src_hash = out[0]
    assert m["id"] == "g1" and src_hash == gs.gif_sha256(b"loaded-bytes")
    assert produce() == b"loaded-bytes"
```

- [ ] **Step 2: Run, verify fail**

Run: `PYTHONPATH=src python -m pytest src/raman/session/test_gif_store.py -q`
Expected: FAIL (module missing).

- [ ] **Step 3: Implement**

Create `src/raman/session/gif_store.py`:

```python
"""gif_store.py — lazy, disk-backed store for perplexity-animation GIFs (no Qt).

Metadata (id/name/settings/sha256/n_bytes) is held in memory; GIF BYTES are read on demand from a
source session-zip member or a staged scratch file, so dozens of multi-MB GIFs cost ~nothing
resident. `ZipGifStore` is today's backend; a future `ZarrGifStore` can implement the same surface
(list_entries/get_bytes/put/delete/entries_for_save) and the panel/bridge won't change.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
import zipfile

GIF_MANIFEST = "tsne_gifs.json"


def gif_member(gif_id: str) -> str:
    return f"tsne_gifs/{gif_id}.gif"


def gif_sha256(data: bytes) -> str:
    return hashlib.sha256(bytes(data)).hexdigest()


class ZipGifStore:
    """Lazy GIF store. `source_zip` backs entries loaded from a saved session (read on demand);
    `put` stages new/imported GIFs as files under a scratch dir (created lazily if not given).
    `meta` is the ordered list of metadata dicts."""

    def __init__(self, *, source_zip=None, scratch_dir=None, meta=None):
        self._source_zip = source_zip
        self._scratch_dir = scratch_dir
        self._meta = [dict(m) for m in (meta or [])]
        self._staged = {}                       # id -> scratch file path (put this session)

    # ---- metadata -----------------------------------------------------
    def list_entries(self) -> list:
        return [dict(m) for m in self._meta]

    def _find(self, gif_id):
        for m in self._meta:
            if m["id"] == gif_id:
                return m
        raise KeyError(gif_id)

    # ---- bytes (lazy) -------------------------------------------------
    def get_bytes(self, gif_id: str) -> bytes:
        m = self._find(gif_id)
        if gif_id in self._staged:
            with open(self._staged[gif_id], "rb") as f:
                data = f.read()
        elif self._source_zip is not None:
            with zipfile.ZipFile(self._source_zip, "r") as z:
                data = z.read(gif_member(gif_id))
        else:
            raise KeyError(f"no bytes available for gif {gif_id!r}")
        want = m.get("sha256")
        if want and gif_sha256(data) != want:
            raise ValueError(f"gif {gif_id!r} failed its integrity check")
        return data

    # ---- mutation -----------------------------------------------------
    def put(self, entry: dict, gif_bytes: bytes) -> dict:
        entry = dict(entry)
        entry["sha256"] = gif_sha256(gif_bytes)
        entry["n_bytes"] = len(gif_bytes)
        entry.pop("gif_bytes", None)
        if self._scratch_dir is None:
            self._scratch_dir = tempfile.mkdtemp(prefix="gifstore_")
        os.makedirs(self._scratch_dir, exist_ok=True)
        path = os.path.join(self._scratch_dir, f"{entry['id']}.gif")
        with open(path, "wb") as f:
            f.write(gif_bytes)
        self._staged[entry["id"]] = path
        self._meta = [m for m in self._meta if m["id"] != entry["id"]] + [entry]
        return entry

    def delete(self, gif_id: str) -> None:
        self._meta = [m for m in self._meta if m["id"] != gif_id]
        path = self._staged.pop(gif_id, None)
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass

    # ---- serialization seam ------------------------------------------
    def entries_for_save(self):
        """Yield (metadata_dict, produce_bytes, source_hash) for each entry. `produce_bytes` is a
        zero-arg callable returning that GIF's bytes (from scratch or the source zip); `source_hash`
        lets session_incremental copy an unchanged member forward instead of re-serializing."""
        for m in self._meta:
            gid = m["id"]
            yield dict(m), (lambda _g=gid: self.get_bytes(_g)), m.get("sha256", "")
```

- [ ] **Step 4: Run, verify pass**

Run: `PYTHONPATH=src python -m pytest src/raman/session/test_gif_store.py -q` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/raman/session/gif_store.py src/raman/session/test_gif_store.py
git commit -m "feat(session): ZipGifStore — lazy, disk-backed GIF store (zarr-ready seam)"
```

---

## Task 5: session_io — serialize the store on save, rebuild on load, `read_tsne_gifs_meta`

**Files:**
- Modify: `src/raman/session/session_io.py` (save loop near line 327; load near line 749; new top-level helper)
- Test: `src/raman/session/test_session_io.py`

- [ ] **Step 1: Write failing tests**

Append to `test_session_io.py` (follow the file's existing import/style; it uses `zipfile` + `json`):

```python
def test_session_gif_store_roundtrips(tmp_path):
    from raman.session import gif_store as gs
    from raman.session import session_io as sio
    # Build a store with two GIFs, ask session_io to write ONLY the gif members+manifest into a zip,
    # then read them back lazily and confirm bytes survive.
    store = gs.ZipGifStore(scratch_dir=str(tmp_path / "sc"))
    store.put({"id": "g1", "name": "one", "settings": {"fps": 10}}, b"GIF89a-one")
    store.put({"id": "g2", "name": "two", "settings": {"fps": 20}}, b"GIF89a-two")
    zp = tmp_path / "sess.zip"
    sio.write_gif_members(str(zp), store)                     # test helper writes manifest+members
    meta, reader = sio.read_tsne_gifs_meta(str(zp))
    ids = sorted(m["id"] for m in meta)
    assert ids == ["g1", "g2"]
    assert reader("g1") == b"GIF89a-one" and reader("g2") == b"GIF89a-two"


def test_read_tsne_gifs_meta_absent_is_empty(tmp_path):
    from raman.session import session_io as sio
    import zipfile
    zp = tmp_path / "empty.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", "{}")
    meta, reader = sio.read_tsne_gifs_meta(str(zp))
    assert meta == []
```

> Note: `write_gif_members` is a small standalone writer added for testability; the real save path
> (Task 5 Step 3) calls the same member-building code inside `write_session_zip`.

- [ ] **Step 2: Run, verify fail**

Run: `PYTHONPATH=src python -m pytest src/raman/session/test_session_io.py -q -k "gif"`
Expected: FAIL (`write_gif_members` / `read_tsne_gifs_meta` missing).

- [ ] **Step 3: Implement**

(a) Add a module-level helper + reader to `session_io.py` (top level, Qt-free):

```python
def _gif_manifest_bytes(store):
    import json as _json
    from raman.session.gif_store import gif_member
    metas, members = [], []
    for meta, produce, src_hash in store.entries_for_save():
        metas.append({"id": meta["id"], "name": meta.get("name", meta["id"]),
                      "settings": meta.get("settings", {}),
                      "sha256": meta.get("sha256", ""), "n_bytes": int(meta.get("n_bytes", 0))})
        members.append((gif_member(meta["id"]), produce, src_hash))
    return _json.dumps(metas, indent=2).encode("utf-8"), members


def write_gif_members(zip_path, store):
    """Standalone writer (used by tests): write the gif manifest + members into `zip_path`."""
    import json as _json, zipfile as _zip
    from raman.session.gif_store import GIF_MANIFEST
    mbytes, members = _gif_manifest_bytes(store)
    with _zip.ZipFile(zip_path, "a", _zip.ZIP_STORED) as z:
        if "manifest.json" not in set(z.namelist()):
            z.writestr("manifest.json", "{}")
        z.writestr(GIF_MANIFEST, mbytes)
        for name, produce, _h in members:
            z.writestr(name, produce())


def read_tsne_gifs_meta(zip_path):
    """Return (list_of_metadata, reader) for a session zip's saved GIFs WITHOUT loading the whole
    session. `reader(gif_id) -> bytes` reads a member lazily. Absent manifest -> ([], reader)."""
    import json as _json, zipfile as _zip
    from raman.session.gif_store import GIF_MANIFEST, gif_member, gif_sha256
    meta = []
    with _zip.ZipFile(zip_path, "r") as z:
        if GIF_MANIFEST in set(z.namelist()):
            try:
                meta = _json.loads(z.read(GIF_MANIFEST).decode())
            except Exception as _e:
                _log.warning("tsne gif manifest parse skipped: %s", _e)
                meta = []

    def reader(gif_id, _p=zip_path):
        with _zip.ZipFile(_p, "r") as z:
            data = z.read(gif_member(gif_id))
        want = next((m.get("sha256") for m in meta if m["id"] == gif_id), "")
        if want and gif_sha256(data) != want:
            raise ValueError(f"gif {gif_id!r} failed its integrity check")
        return data

    return meta, reader
```

(b) In `write_session_zip`, inside the save-assembly (right after the json-block loop near line 330), add the gif members via the existing `_add` (so incremental copy-forward applies):

```python
    if data.get("tsne_gifs") is not None:                    # a ZipGifStore
        _gmeta_bytes, _gmembers = _gif_manifest_bytes(data["tsne_gifs"])
        _add("tsne_gifs.json", (lambda _b=_gmeta_bytes: _b))
        for _mname, _mproduce, _mhash in _gmembers:
            _add(_mname, _mproduce, _mhash, stored=True, copyforward=True)
```

(c) In `read_session` (after the `tsne_animation` block near line 756), record the gif metadata and source path so the bridge can build a store:

```python
        bundle["tsne_gifs_meta"] = []
        if "tsne_gifs.json" in names:
            try:
                bundle["tsne_gifs_meta"] = _json.loads(z.read("tsne_gifs.json").decode())
            except Exception as _ge:
                bundle["skipped"].append("tsne_gifs")
                _log.warning("tsne_gifs manifest parse skipped: %s", _ge)
```

(`bundle["path"]` already holds the zip path, so the bridge has the lazy source.)

- [ ] **Step 4: Run, verify pass**

Run: `PYTHONPATH=src python -m pytest src/raman/session/test_session_io.py -q -k "gif"` → PASS.
Then the whole file: `... test_session_io.py -q`.

- [ ] **Step 5: Commit**

```bash
git add src/raman/session/session_io.py src/raman/session/test_session_io.py
git commit -m "feat(session): bundle perplexity GIFs into the session zip (lazy read-back)"
```

---

## Task 6: targeting_session bridge (`tsne_gif_store` ↔ session)

**Files:**
- Modify: `src/raman/targeting/targeting_session.py` (save dict near line 292; load near line 653)

- [ ] **Step 1: Wire the SAVE side**

After line 292 (`"tsne_animation": ...,`) add:

```python
            "tsne_gifs": self._state.get("tsne_gif_store") or None,
```

- [ ] **Step 2: Wire the LOAD side**

After the `tsne_animation` restore block (line 655), add:

```python
        if bundle.get("tsne_gifs_meta"):
            from raman.session.gif_store import ZipGifStore
            from raman.session import session_io as _sio_gif
            self._state["tsne_gif_store"] = ZipGifStore(
                source_zip=bundle.get("path"),
                scratch_dir=getattr(_sio_gif, "_scratch_dir", None),
                meta=bundle["tsne_gifs_meta"])
```

- [ ] **Step 3: Add an integration test**

Append to `test_session_io.py` a full save→load of a store through `write_gif_members` +
`read_tsne_gifs_meta` + `ZipGifStore` rebuild (proves the bridge shape without Qt):

```python
def test_gif_store_rebuilt_from_loaded_session_reads_lazily(tmp_path):
    from raman.session import gif_store as gs
    from raman.session import session_io as sio
    store = gs.ZipGifStore(scratch_dir=str(tmp_path / "sc"))
    store.put({"id": "g1", "name": "one", "settings": {"fps": 10}}, b"GIF89a-one")
    zp = tmp_path / "sess.zip"
    sio.write_gif_members(str(zp), store)
    meta, _reader = sio.read_tsne_gifs_meta(str(zp))
    rebuilt = gs.ZipGifStore(source_zip=str(zp), meta=meta)     # no scratch: bytes come from the zip
    assert rebuilt.get_bytes("g1") == b"GIF89a-one"
    m, produce, _h = next(iter(rebuilt.entries_for_save()))     # re-save carries it forward
    assert produce() == b"GIF89a-one"
```

- [ ] **Step 4: Run**

Run: `PYTHONPATH=src python -m pytest src/raman/session/test_session_io.py -q` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/raman/targeting/targeting_session.py src/raman/session/test_session_io.py
git commit -m "feat(session): bridge tsne_gif_store through save/load"
```

---

## Task 7: `tsne_gifs_accessors` + inject the store into the panel

**Files:**
- Modify: `src/raman/analysis/clustering_panel.py` (add accessor near line 35; inject at line 387)
- Modify: `src/raman/analysis/perplexity_animation_panel.py` (constructor)
- Test: `src/raman/analysis/test_clustering_panel.py`

- [ ] **Step 1: Write failing tests**

Append to `test_clustering_panel.py`:

```python
def test_tsne_gifs_accessor_returns_live_store_from_app_state():
    from raman.analysis.clustering_panel import tsne_gifs_accessors
    from raman.session.gif_store import ZipGifStore
    import types
    st = AppState()
    ctx = types.SimpleNamespace(app_state=st)
    get_store = tsne_gifs_accessors(ctx)
    store = get_store()                                  # creates + stashes an empty store
    assert isinstance(store, ZipGifStore)
    assert st.get("tsne_gif_store") is store             # same object session save will read
    assert get_store() is store                          # idempotent


def test_tsne_gifs_accessor_falls_back_without_app_state():
    from raman.analysis.clustering_panel import tsne_gifs_accessors
    from raman.session.gif_store import ZipGifStore
    import types
    ctx = types.SimpleNamespace()
    store = tsne_gifs_accessors(ctx)()
    assert isinstance(store, ZipGifStore)
    assert getattr(ctx, "tsne_gif_store") is store
```

- [ ] **Step 2: Run, verify fail**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_clustering_panel.py -q -k tsne_gifs_accessor`
Expected: FAIL (function missing).

- [ ] **Step 3: Implement the accessor**

In `clustering_panel.py`, after `tsne_anim_accessors`:

```python
def tsne_gifs_accessors(ctx):
    """Return a `get_store()` that yields the live perplexity-GIF `ZipGifStore`, held on the shared
    AppState under key "tsne_gif_store" (the SAME object the session save/restore chain reads/writes
    via targeting_session). Creates + stashes an empty store the first time. When AppState is absent
    (no BF loaded / bare test ctx), it falls back to a ctx attribute so the gallery still works
    in-session (scratch-only)."""
    def _get_store():
        from raman.session.gif_store import ZipGifStore
        st = getattr(ctx, "app_state", None)
        if st is not None:
            store = st.get("tsne_gif_store")
            if store is None:
                store = ZipGifStore()
                st["tsne_gif_store"] = store
            return store
        store = getattr(ctx, "tsne_gif_store", None)
        if store is None:
            store = ZipGifStore()
            setattr(ctx, "tsne_gif_store", store)
        return store
    return _get_store
```

- [ ] **Step 4: Inject into the panel**

In `_add_perplexity_animation` (near line 369), add beside the settings accessors:

```python
            _get_gif_store = tsne_gifs_accessors(ctx)
```

and pass it into the constructor (line 387):

```python
            panel = PerplexityAnimationPanel(
                ctx=ctx, entry=entry,
                get_settings=_get_anim_settings, set_settings=_set_anim_settings,
                get_gif_store=_get_gif_store,
                cluster_palette=self._cluster_palette, run_task=_qt_worker.run_task,
                on_active=_on_anim_active)
```

In `perplexity_animation_panel.py` `__init__`, add the keyword-only param + store it (default a
lambda returning a fresh in-memory store so existing tests that omit it still build):

```python
    def __init__(self, *, ctx, entry, get_settings, set_settings, cluster_palette,
                 run_task, on_active=None, parent=None, get_gif_store=None):
        ...
        self._get_gif_store = get_gif_store if callable(get_gif_store) else self._default_gif_store
```

and add:

```python
    @staticmethod
    def _default_gif_store():
        from raman.session.gif_store import ZipGifStore
        if not hasattr(PerplexityAnimationPanel, "_fallback_store"):
            PerplexityAnimationPanel._fallback_store = ZipGifStore()
        return PerplexityAnimationPanel._fallback_store
```

- [ ] **Step 5: Run + verify existing panel tests still pass, commit**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_clustering_panel.py src/raman/analysis/test_perplexity_animation_panel.py -q` → PASS.

```bash
git add src/raman/analysis/clustering_panel.py src/raman/analysis/perplexity_animation_panel.py src/raman/analysis/test_clustering_panel.py
git commit -m "feat(analysis): live GIF-store accessor wired into the perplexity panel"
```

---

## Task 8: Auto-named export

Use `suggested_gif_name` + `unique_gif_path` as the export dialog default.

**Files:**
- Modify: `src/raman/analysis/perplexity_animation_panel.py` (`_on_export`, near line 699)

- [ ] **Step 1: Change the default filename**

In `_on_export`, replace the hardcoded dialog default:

```python
        settings = self._current_settings()
        import os as _os
        from raman.core.tsne_animation import suggested_gif_name as _suggest
        _default_dir = _os.path.expanduser("~")
        from raman.analysis import sweep_gif as _sg0
        _default = _sg0.unique_gif_path(_default_dir, _suggest(settings)[:-4])
        path, _sel = QFileDialog.getSaveFileName(
            self.root, "Export animation GIF", _default, "GIF image (*.gif)")
```

(Everything below — `render_frames`/`write_gif` — is unchanged.)

- [ ] **Step 2: Manual/spot check via harness (no new unit test needed here)**

`suggested_gif_name`/`unique_gif_path` are already unit-tested (Tasks 2–3). Confirm the panel still
builds: `PYTHONPATH=src python -m pytest src/raman/analysis/test_perplexity_animation_panel.py -q`.

- [ ] **Step 3: Commit**

```bash
git add src/raman/analysis/perplexity_animation_panel.py
git commit -m "feat(analysis): auto-name the perplexity GIF export from its settings"
```

---

## Task 9: "Save to session" button + handler

**Files:**
- Modify: `src/raman/analysis/perplexity_animation_panel.py` (`_build_buttons` line 297; new `_on_save_to_session`)
- Test: `src/raman/analysis/test_perplexity_animation_panel.py`

- [ ] **Step 1: Write a failing test**

Append to `test_perplexity_animation_panel.py` (extends the `_on_ready` pattern already there):

```python
def test_save_to_session_puts_entry_in_store(_app):
    import numpy as np
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel

    ids = np.arange(6)
    store = ZipGifStore()
    ctx = SimpleNamespace(get_data=lambda: (_spec(6), ids), wavenumbers=np.linspace(400, 3100, 6),
                          area=np.arange(6, dtype=float), fl=None, fl_cid={}, ids=ids, selected=set())
    entry = {"dots": MagicMock(), "ids": ids}
    panel = PerplexityAnimationPanel(
        ctx=ctx, entry=entry, get_settings=lambda: ta.default_settings(),
        set_settings=lambda d: None, cluster_palette=[(200, 0, 0, 255)],
        run_task=lambda *a, **k: MagicMock(), get_gif_store=lambda: store)
    panel._on_ready({"frames": np.zeros((2, 6, 2)),
                     "colors": np.tile([1.0, 0.0, 0.0, 1.0], (6, 1)),
                     "perplexities": np.array([4.0, 6.0]), "colorbar": None,
                     "highlight": np.array([True] * 6)})
    panel._on_save_to_session()
    entries = store.list_entries()
    assert len(entries) == 1
    assert entries[0]["settings"]["fps"] == ta.default_settings()["fps"]
    assert store.get_bytes(entries[0]["id"])[:6] in (b"GIF87a", b"GIF89a")   # real GIF bytes stored
```

- [ ] **Step 2: Run, verify fail**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_perplexity_animation_panel.py::test_save_to_session_puts_entry_in_store -q`
Expected: FAIL (`_on_save_to_session` missing).

- [ ] **Step 3: Implement**

In `_build_buttons`, add a button next to Export:

```python
        self._btn_save_sess = QPushButton("Save to session"); self._btn_save_sess.setEnabled(False)
        self._btn_save_sess.clicked.connect(self._on_save_to_session)
        row.addWidget(self._btn_gen); row.addWidget(self._btn_play)
        row.addWidget(self._btn_export); row.addWidget(self._btn_save_sess); row.addStretch(1)
```

In `_on_ready`, enable it once frames exist (beside `self._btn_export.setEnabled(True)`):

```python
        self._btn_save_sess.setEnabled(True)
```

Add the handler:

```python
    def _on_save_to_session(self):
        if self._frames is None:
            return
        import uuid
        from raman.analysis import sweep_gif as _sg
        from raman.core.tsne_animation import suggested_gif_name as _suggest
        s = self._current_settings()
        try:
            data = _sg.render_gif_bytes(
                self._frames, self._colors, dpi=int(s["dpi"]), fps=int(s["fps"]),
                perplexities=self._perps, show_label=bool(s["show_label"]),
                colorbar=self._colorbar, show_axes=bool(s["show_axes"]),
                show_grid=bool(s["show_grid"]), highlight=self._highlight)
        except Exception as e:
            self._status.setText("Save to session failed — see log.")
            _logger.warning("perp save-to-session render failed: %r", e)
            return
        store = self._get_gif_store()
        entry = {"id": uuid.uuid4().hex, "name": _suggest(s)[:-4], "settings": s}
        store.put(entry, data)
        self._refresh_gallery()                 # Task 10
        self._status.setText(f"Saved to session: {entry['name']}")
```

(`_refresh_gallery` is defined in Task 10; until then, add a temporary `def _refresh_gallery(self): pass` so this task's test runs — Task 10 replaces it.)

- [ ] **Step 4: Run, verify pass**

Run: same as Step 2 → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/perplexity_animation_panel.py src/raman/analysis/test_perplexity_animation_panel.py
git commit -m "feat(analysis): 'Save to session' stores the current animation in the GIF store"
```

---

## Task 10: "Saved animations" gallery — list / View / Apply settings / Delete

**Files:**
- Modify: `src/raman/analysis/perplexity_animation_panel.py` (build a gallery group; `_refresh_gallery`, `_view_gif`, `_apply_entry_settings`, `_delete_entry`)
- Test: `src/raman/analysis/test_perplexity_animation_panel.py`

- [ ] **Step 1: Write failing tests**

```python
def test_apply_entry_settings_restores_controls(_app):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    captured = {}
    ctx = SimpleNamespace(get_data=lambda: (_spec(6), np.arange(6)),
                          wavenumbers=np.linspace(400, 3100, 6), area=np.arange(6.0),
                          fl=None, fl_cid={}, ids=np.arange(6), selected=set())
    panel = PerplexityAnimationPanel(
        ctx=ctx, entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(),
        set_settings=lambda d: captured.update(d), cluster_palette=[(200, 0, 0, 255)],
        run_task=lambda *a, **k: MagicMock(), get_gif_store=lambda: ZipGifStore())
    # distinct-from-default values so a wrong binding can't hide
    panel._apply_entry_settings({"settings": {"coloring_mode": "band", "perp_stop": 7, "fps": 24}})
    assert panel._current_settings()["coloring_mode"] == "band"
    assert panel._current_settings()["perp_stop"] == 7 and panel._current_settings()["fps"] == 24


def test_delete_entry_removes_from_store_and_gallery(_app):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    store = ZipGifStore()
    store.put({"id": "g1", "name": "one", "settings": ta.default_settings()}, b"GIF89a-x")
    panel = PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: store)
    panel._delete_entry("g1")
    assert store.list_entries() == []
```

- [ ] **Step 2: Run, verify fail**

Run: `... -q -k "apply_entry_settings or delete_entry"` → FAIL (methods missing).

- [ ] **Step 3: Implement**

Build the gallery group in the panel layout (in the method that assembles the root layout — beside
`_build_buttons`; if the root is assembled in `__init__`/`_build`, add `self._gallery_box`):

```python
    def _build_gallery(self):
        from qtpy.QtWidgets import QGroupBox, QVBoxLayout, QPushButton
        box = QGroupBox("Saved animations"); box.setCheckable(True); box.setChecked(True)
        lay = QVBoxLayout(box); lay.setContentsMargins(6, 6, 6, 6)
        self._gallery_list = QVBoxLayout(); self._gallery_list.setSpacing(3)
        lay.addLayout(self._gallery_list)
        btn_open = QPushButton("Open from another session…")
        btn_open.clicked.connect(self._on_open_other_session)   # Task 11
        lay.addWidget(btn_open)
        self._gallery_box = box
        self._refresh_gallery()
        return box
```

Replace the temporary `_refresh_gallery` with:

```python
    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)

    def _refresh_gallery(self):
        if getattr(self, "_gallery_list", None) is None:
            return
        from qtpy.QtWidgets import QWidget, QHBoxLayout, QLabel, QPushButton
        self._clear_layout(self._gallery_list)
        for m in self._get_gif_store().list_entries():
            row = QWidget(); rl = QHBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0)
            kb = max(1, int(m.get("n_bytes", 0)) // 1024)
            rl.addWidget(QLabel(f"{m['name']}  ({kb} KB)")); rl.addStretch(1)
            for label, slot in (("View", lambda _c, i=m["id"]: self._view_gif(i)),
                                ("Apply settings", lambda _c, e=m: self._apply_entry_settings(e)),
                                ("Delete", lambda _c, i=m["id"]: self._delete_entry(i))):
                b = QPushButton(label); b.clicked.connect(slot); rl.addWidget(b)
            self._gallery_list.addWidget(row)

    def _apply_entry_settings(self, entry):
        from raman.core import tsne_animation as _ta2
        s = _ta2.sanitize(entry.get("settings") or {})
        self._set_settings(s)
        self._apply_settings_to_widgets(s)     # push into the controls (see below)

    def _delete_entry(self, gif_id):
        self._get_gif_store().delete(gif_id)
        self._refresh_gallery()

    def _view_gif(self, gif_id):
        from qtpy.QtCore import QBuffer, QByteArray
        from qtpy.QtGui import QMovie
        from qtpy.QtWidgets import QDialog, QVBoxLayout, QLabel
        try:
            data = self._get_gif_store().get_bytes(gif_id)
        except Exception as e:
            self._status.setText("Could not read GIF — see log."); _logger.warning("view gif: %r", e)
            return
        dlg = QDialog(self.root); dlg.setWindowTitle("Saved animation")
        lay = QVBoxLayout(dlg); label = QLabel(); lay.addWidget(label)
        buf = QBuffer(dlg); buf.setData(QByteArray(data)); buf.open(QBuffer.ReadOnly)
        mv = QMovie(); mv.setDevice(buf); label.setMovie(mv); mv.start()
        self._view_keep = (buf, mv)            # keep alive while the dialog is open
        dlg.resize(560, 480); dlg.exec_()
```

Add `_apply_settings_to_widgets(self, s)` that sets each control from `s`. Follow the widgets built
in `_build_*` (fps/tween/dpi spins, checkboxes, cmap combo, radio buttons, band spins, threshold
combo, perp spins). Concretely:

```python
    def _apply_settings_to_widgets(self, s):
        try:
            self._sp_fps.setValue(int(s["fps"])); self._sp_tween.setValue(int(s["tween"]))
            self._sp_dpi.setValue(int(s["dpi"]))
            self._chk_label.setChecked(bool(s["show_label"]))
            self._chk_axes.setChecked(bool(s["show_axes"])); self._chk_grid.setChecked(bool(s["show_grid"]))
            self._sp_blo.setValue(float(s["band_lo"])); self._sp_bhi.setValue(float(s["band_hi"]))
            self._sp_flpct.setValue(float(s["threshold_pct"]))
            # perplexity range spins + coloring-mode radios + cmap/threshold combos:
            self._set_combo_data(self._cmb_cmap, s["cmap"])
            self._set_combo_data(self._cmb_flmode, s["threshold_mode"])
            if hasattr(self, "_sp_pstart"): self._sp_pstart.setValue(int(s["perp_start"]))
            if hasattr(self, "_sp_pstop"): self._sp_pstop.setValue(int(s["perp_stop"]))
            if hasattr(self, "_sp_pstep"): self._sp_pstep.setValue(int(s["perp_step"]))
        except Exception:
            _logger.debug("apply settings to widgets: some controls not present", exc_info=True)

    @staticmethod
    def _set_combo_data(combo, value):
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)
```

> Implementer note: open `perplexity_animation_panel.py` and match the EXACT widget attribute
> names for the perplexity-range spins + coloring-mode radios (some are created in `_build_*`
> helpers). The names above (`_sp_pstart/_sp_pstop/_sp_pstep`, `_cmb_cmap`, `_cmb_flmode`,
> `_sp_flpct`) reflect the current file; verify with grep before finalizing. `_current_settings()`
> already reads these back, so the test in Step 1 (which asserts through `_current_settings()`) is
> the real guard — make `_apply_settings_to_widgets` set whatever `_current_settings` reads.

Finally, call `self._build_gallery()` where the root layout is assembled (add its widget below the
buttons), and ensure `_gallery_list`/`_gallery_box` are initialized to `None` in `__init__` so
`_refresh_gallery` is safe before the gallery is built.

- [ ] **Step 4: Run, verify pass**

Run: `... test_perplexity_animation_panel.py -q` → PASS (all, including Task 9's).

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/perplexity_animation_panel.py src/raman/analysis/test_perplexity_animation_panel.py
git commit -m "feat(analysis): Saved-animations gallery (view / apply settings / delete)"
```

---

## Task 11: "Open from another session…" + Import

**Files:**
- Modify: `src/raman/analysis/perplexity_animation_panel.py` (`_on_open_other_session`, `_import_foreign_gif`)
- Test: `src/raman/analysis/test_perplexity_animation_panel.py`

- [ ] **Step 1: Write a failing test (import path, no dialog)**

```python
def test_import_foreign_gif_copies_into_current_store(_app, tmp_path):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.session import gif_store as gs, session_io as sio
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    # a foreign session zip with one saved gif
    foreign = gs.ZipGifStore(scratch_dir=str(tmp_path / "f"))
    foreign.put({"id": "fg", "name": "foreign", "settings": ta.default_settings()}, b"GIF89a-foreign")
    zp = tmp_path / "other.zip"; sio.write_gif_members(str(zp), foreign)
    meta, reader = sio.read_tsne_gifs_meta(str(zp))
    dest = gs.ZipGifStore(scratch_dir=str(tmp_path / "d"))
    panel = PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: dest)
    panel._import_foreign_gif(meta[0], reader)
    out = dest.list_entries()
    assert len(out) == 1 and out[0]["name"] == "foreign"
    assert out[0]["id"] != "fg"                       # fresh id
    assert dest.get_bytes(out[0]["id"]) == b"GIF89a-foreign"
```

- [ ] **Step 2: Run, verify fail**

Run: `... ::test_import_foreign_gif_copies_into_current_store -q` → FAIL.

- [ ] **Step 3: Implement**

```python
    def _import_foreign_gif(self, meta, reader):
        import uuid
        data = reader(meta["id"])
        entry = {"id": uuid.uuid4().hex, "name": meta.get("name", "imported"),
                 "settings": meta.get("settings", {})}
        self._get_gif_store().put(entry, data)
        self._refresh_gallery()

    def _on_open_other_session(self):
        from qtpy.QtWidgets import (QFileDialog, QDialog, QVBoxLayout, QHBoxLayout,
                                    QWidget, QLabel, QPushButton)
        path, _sel = QFileDialog.getOpenFileName(
            self.root, "Open session file", "", "Session (*.zip)")
        if not path:
            return
        from raman.session import session_io as _sio
        try:
            meta, reader = _sio.read_tsne_gifs_meta(path)
        except Exception as e:
            self._status.setText("Could not read that session — see log.")
            _logger.warning("open other session: %r", e); return
        dlg = QDialog(self.root); dlg.setWindowTitle("Animations in that session")
        lay = QVBoxLayout(dlg)
        if not meta:
            lay.addWidget(QLabel("That session has no saved animations."))
        for m in meta:
            row = QWidget(); rl = QHBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0)
            rl.addWidget(QLabel(m["name"])); rl.addStretch(1)
            bview = QPushButton("View"); bview.clicked.connect(
                lambda _c, mm=m, rd=reader: self._view_foreign(mm, rd))
            bimp = QPushButton("Import"); bimp.clicked.connect(
                lambda _c, mm=m, rd=reader: self._import_foreign_gif(mm, rd))
            rl.addWidget(bview); rl.addWidget(bimp); lay.addWidget(row)
        dlg.resize(460, 360); dlg.exec_()

    def _view_foreign(self, meta, reader):
        # reuse the QMovie viewer with foreign bytes
        from qtpy.QtCore import QBuffer, QByteArray
        from qtpy.QtGui import QMovie
        from qtpy.QtWidgets import QDialog, QVBoxLayout, QLabel
        try:
            data = reader(meta["id"])
        except Exception as e:
            self._status.setText("Could not read GIF — see log."); _logger.warning("view foreign: %r", e); return
        dlg = QDialog(self.root); dlg.setWindowTitle(meta.get("name", "animation"))
        lay = QVBoxLayout(dlg); label = QLabel(); lay.addWidget(label)
        buf = QBuffer(dlg); buf.setData(QByteArray(data)); buf.open(QBuffer.ReadOnly)
        mv = QMovie(); mv.setDevice(buf); label.setMovie(mv); mv.start()
        self._view_keep = (buf, mv); dlg.resize(560, 480); dlg.exec_()
```

- [ ] **Step 4: Run, verify pass**

Run: `... test_perplexity_animation_panel.py -q` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/perplexity_animation_panel.py src/raman/analysis/test_perplexity_animation_panel.py
git commit -m "feat(analysis): open + import saved animations from other session files"
```

---

## Task 12: Full suite, golden re-bless, adversarial review, notebook

**Files:**
- Modify: `RESEARCH_NOTEBOOK.md`; re-bless Results golden if drifted.

- [ ] **Step 1: Full fast suite**

Run: `PYTHONPATH=src python -m pytest src -q`
Expected: green (watch `MAX_FN_LINES`/`MAX_SUBSCRIPTS` — the panel grew; if a length gate trips,
extract a helper, don't raise the ratchet without cause). Fix any red before continuing.

- [ ] **Step 2: Re-bless the Results GUI golden (new "Saved animations" section drifts it)**

Run (Windows-font box): `RAMAN_GUI_GOLDEN=1 PYTHONPATH=src python -m pytest <results golden test> -q`
to see the drift, then `RAMAN_GUI_BLESS=1 PYTHONPATH=src python -m pytest <results golden test> -q`
to re-bless. Inspect the blessed image/tree diff to confirm only the gallery was added.

- [ ] **Step 3: Adversarial review workflow**

Run a 4-lens review (correctness / regression / lazy-store-lifetime / test-rigor) over the diff, then
verify each finding, per the project's adversarial-review pattern. Fix confirmed findings; re-run the
suite.

- [ ] **Step 4: Research notebook entry**

Append a dated entry to `RESEARCH_NOTEBOOK.md` (newest first): motivation (loose GIFs get orphaned),
what (auto-name + opt-in Save-to-session + lazy `GifStore` bundled in the session zip + gallery +
cross-session import), methodological note (display/deliverable only; sha256-checked bytes; nothing
quantitative changes), verification (unit + golden + adversarial + full suite counts).

- [ ] **Step 5: Commit + push**

```bash
git rev-parse --abbrev-ref HEAD          # must be main
git add -A
git commit -m "docs(notebook): perplexity-GIF session gallery + auto-named export"
git push origin main
```

---

## Self-review notes (author)

- **Spec coverage:** defaults (T1), auto-name+counter (T2, T8), render-to-bytes (T3), lazy store +
  zarr seam (T4), zip serialization + `read_tsne_gifs_meta` (T5), bridge (T6), accessor+inject (T7),
  Save-to-session (T9), gallery View/Apply/Delete (T10), open-other-session + Import (T11), golden +
  review + notebook (T12). All spec sections mapped.
- **Type consistency:** `ZipGifStore` methods (`list_entries`/`get_bytes`/`put`/`delete`/
  `entries_for_save`), `gif_member`/`gif_sha256`/`GIF_MANIFEST`, `read_tsne_gifs_meta` (→ `(meta,
  reader)`), AppState key `tsne_gif_store`, session data key `tsne_gifs`, bundle key
  `tsne_gifs_meta`, panel dep `get_gif_store` — used consistently across tasks.
- **Known verification point for the implementer:** in T10, confirm the exact perplexity-range /
  coloring-widget attribute names against the live file before wiring `_apply_settings_to_widgets`;
  the test asserts through `_current_settings()`, which is the source of truth.
