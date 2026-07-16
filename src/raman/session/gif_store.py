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

    @property
    def source_zip(self):
        """On-disk session zip these entries lazily read from (None until saved/loaded). Its
        directory is the sessions folder — used to anchor 'open from another session' dialogs."""
        return self._source_zip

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

    def retarget(self, new_source_zip) -> None:
        """After a SUCCESSFUL session save, point lazy reads at the just-written zip (which now
        holds every current member) and drop the scratch staging. Without this, a store loaded from
        A.zip keeps reading A.zip after a Save As to B.zip — so moving/deleting A later breaks
        viewing/re-saving previously-loaded GIFs. Call only on save success (all entries are in the
        new zip then)."""
        self._source_zip = new_source_zip
        self._staged = {}

    # ---- serialization seam ------------------------------------------
    def entries_for_save(self):
        """Yield (metadata_dict, produce_bytes, source_hash) for each entry. `produce_bytes` is a
        zero-arg callable returning that GIF's bytes (from scratch or the source zip); `source_hash`
        lets session_incremental copy an unchanged member forward instead of re-serializing."""
        for m in self._meta:
            gid = m["id"]
            yield dict(m), (lambda _g=gid: self.get_bytes(_g)), m.get("sha256", "")
