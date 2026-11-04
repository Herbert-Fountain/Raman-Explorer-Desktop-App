"""session_incremental.py — write a session .zip with hash-gated copy-forward.

Pure zip/file I/O + hashing (no Qt) — unit-testable. Speeds up saving OVER an
existing session by copying an unchanged big artifact's bytes forward from the prior
zip instead of re-serializing it, and stores already-compressed binaries with no
extra DEFLATE. See docs/superpowers/specs/2026-07-05-incremental-session-save-design.md.

SAFETY (this is the point):
  * fail safe toward re-saving — copy-forward ONLY when the prior manifest's stored
    source-hash exactly matches this entry's source_hash AND the prior zip has the
    entry; anything else (no prior, old-format, corrupt prior, mismatch) → produce().
  * self-verifying — the decision compares a freshly-supplied source hash to the one
    recorded at the last save, never a remembered "dirty" flag.
  * atomic — writes to ``out_path + '.tmp'`` then ``os.replace`` over the target, so a
    crash / a failing produce() leaves the previous session fully intact.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import zipfile

from raman.core.safe_replace import replace_retrying


def read_manifest_hashes(zip_path) -> dict:
    """``{entry_name: source_hash}`` recorded in a session's manifest, or ``{}`` if
    the file is missing / not a zip / an old-format session without ``entry_hashes``."""
    try:
        if not zip_path or not os.path.exists(zip_path):
            return {}
        with zipfile.ZipFile(zip_path) as z:
            if "manifest.json" not in z.namelist():
                return {}
            man = json.loads(z.read("manifest.json").decode("utf-8"))
        return dict(man.get("entry_hashes") or {})
    except Exception:
        return {}


def read_manifest_revision(zip_path) -> int:
    """The monotonic ``manifest["revision"]`` recorded in a session (0 if absent / unreadable / no
    file). Used to detect a concurrent write: a re-acquisition commit re-reads this just before the
    atomic replace and refuses if it advanced past the revision the session was loaded at (crit-5)."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            if "manifest.json" not in z.namelist():
                return 0
            man = json.loads(z.read("manifest.json").decode("utf-8"))
            return int(man.get("revision", 0) or 0)
    except Exception:
        return 0


class ConcurrentWriteError(RuntimeError):
    """Raised when a session's on-disk revision advanced since it was loaded — another process saved
    it, so committing our copy would silently clobber that write. The caller must reload + re-apply."""


def refuse_if_revision_advanced(expected_revision, ondisk_revision):
    """Raise :class:`ConcurrentWriteError` iff ``ondisk_revision > expected_revision`` — the on-disk
    session was written by someone else since we loaded it. Equal (unchanged) or lower (shouldn't
    happen) revisions pass. Pure; the write path calls it just before the atomic replace."""
    if int(ondisk_revision) > int(expected_revision):
        raise ConcurrentWriteError(
            f"session was modified concurrently: on-disk revision {ondisk_revision} advanced past the "
            f"revision {expected_revision} it was loaded at. Reload and re-apply your changes so the "
            f"other write is not lost.")


def _zinfo(name, ctype):
    zi = zipfile.ZipInfo(name)            # default date_time (1980) → deterministic
    zi.compress_type = ctype
    return zi


#: Chunk size for every streamed copy and hash: big enough that a ~1 GB whole-slide image moves in ~128
#: reads, small enough that no member is ever held in memory whole.
FILE_CHUNK = 8 * 1024 * 1024


def file_sha256(path, chunk_size=None) -> str:
    """SHA-256 hex digest of the file at ``path``, read in ``FILE_CHUNK`` pieces (never whole)."""
    size = int(chunk_size or FILE_CHUNK)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            buf = f.read(size)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def _stream_file_into(zout, zinfo, source_path, expected_sha256):
    """Copy ``source_path`` into the open zip as ``zinfo``, in chunks, hashing as it goes.

    The manifest (written first) already records ``expected_sha256`` for this file, so the bytes that
    land in the zip MUST be the bytes that were hashed. A file changed between the hash and the copy —
    an export still being written, a sync client replacing it — raises instead of committing a bundle
    whose manifest describes different pixels than it holds."""
    h = hashlib.sha256()
    with open(source_path, "rb") as src, zout.open(zinfo, "w", force_zip64=True) as dst:
        while True:
            buf = src.read(FILE_CHUNK)
            if not buf:
                break
            h.update(buf)
            dst.write(buf)
    if h.hexdigest() != expected_sha256:
        raise IOError(
            f"{source_path} changed while the session was being saved (its bytes no longer match the "
            "hash recorded in the manifest); the previous session file was left untouched — save again")


def _stream_member_into(zout, zinfo, prior_zip, name):
    """Copy-forward one member from the prior zip, in chunks (the read validates its CRC at the end)."""
    with prior_zip.open(name) as src, zout.open(zinfo, "w", force_zip64=True) as dst:
        shutil.copyfileobj(src, dst, FILE_CHUNK)


def _check_entries(entries):
    """Refuse an entry list the verify step could not catch: a duplicate name (the verify compares name
    SETS, so a second member of the same name would pass it and shadow the first on read), or an
    entry that has both or neither of ``produce`` / ``source_path``."""
    seen = set()
    for e in entries:
        name = e["name"]
        if name in seen:
            raise ValueError(f"session entry {name!r} is listed twice")
        seen.add(name)
        if (e.get("produce") is None) == (e.get("source_path") is None):
            raise ValueError(f"session entry {name!r} needs exactly one of produce / source_path")


def write_zip_incremental(out_path, manifest, entries, prior_path=None,
                          expected_revision=None) -> dict:
    """Write ``out_path`` from ``entries`` (a list of dicts), atomically.

    Each entry: ``{name, source_hash, stored, copyforward}`` plus EXACTLY ONE of

    * ``produce`` — a callable returning the entry bytes (called only when we must serialize), or
    * ``source_path`` — a file on disk, streamed into the zip in ``FILE_CHUNK`` pieces. Its
      ``source_hash`` MUST be the file's SHA-256 hex digest (``file_sha256``): the copy re-hashes what
      it writes and refuses on a mismatch. This is how the bright field and each fluorescence color
      are embedded, so a multi-GB original is never held in memory.

    ``source_hash`` is a stable hash of the LOGICAL source (labels array, file bytes…) used for the
    copy-forward decision, ``stored`` picks ZIP_STORED vs ZIP_DEFLATED, and ``copyforward`` marks the
    entry eligible for copy-forward (copied member-to-member in chunks too). Entry names must be unique.

    ``manifest`` (a dict) is written to ``manifest.json`` with ``entry_hashes`` added
    (the copy-forward entries' source hashes). Returns ``{'copied': [...],
    'written': [...]}``."""
    _check_entries(entries)
    prior_hashes = read_manifest_hashes(prior_path)
    prior_names = set()
    prior_zip = None
    if prior_path and os.path.exists(prior_path):
        try:
            prior_zip = zipfile.ZipFile(prior_path)
            prior_names = set(prior_zip.namelist())
        except Exception:
            prior_zip = None
            prior_names = set()

    manifest = dict(manifest)
    manifest["entry_hashes"] = {e["name"]: e["source_hash"]
                               for e in entries if e.get("copyforward")}
    result = {"copied": [], "written": []}
    tmp = str(out_path) + ".tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zout:
            zout.writestr("manifest.json", json.dumps(manifest, indent=2))
            for e in entries:
                name = e["name"]
                ctype = (zipfile.ZIP_STORED if e.get("stored")
                         else zipfile.ZIP_DEFLATED)
                can_copy = (e.get("copyforward") and prior_zip is not None
                            and name in prior_names
                            and prior_hashes.get(name) == e["source_hash"])
                if can_copy:
                    _stream_member_into(zout, _zinfo(name, ctype), prior_zip, name)
                    result["copied"].append(name)
                elif e.get("source_path") is not None:
                    _stream_file_into(zout, _zinfo(name, ctype), e["source_path"], e["source_hash"])
                    result["written"].append(name)
                else:
                    zout.writestr(_zinfo(name, ctype), e["produce"]())
                    result["written"].append(name)
        # VERIFY-BEFORE-COMMIT: reopen the .tmp and prove it is a complete, valid
        # zip (every entry present + passes its CRC) BEFORE we os.replace over the
        # existing session. A silent write bug is thus caught here — the previous
        # session is never overwritten by a bad one.
        with zipfile.ZipFile(tmp) as zver:
            _bad = zver.testzip()
            if _bad is not None:
                raise IOError(f"written entry failed its CRC check: {_bad!r}")
            _got = set(zver.namelist())
            _exp = {"manifest.json"} | {e["name"] for e in entries}
            if _got != _exp:
                raise IOError("session entry set mismatch — "
                              f"missing={_exp - _got}, unexpected={_got - _exp}")
            json.loads(zver.read("manifest.json").decode("utf-8"))   # parses
    except BaseException:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise
    finally:
        if prior_zip is not None:
            prior_zip.close()
    # Concurrent-write guard (crit-5): the .tmp is verified, but before we clobber the target, re-read
    # its on-disk revision. If another process advanced it since this session was loaded, REFUSE (and
    # bin the .tmp) rather than silently overwrite their work. Done here — the last moment before the
    # replace — to minimise the race window.
    if expected_revision is not None:
        _ondisk = read_manifest_revision(out_path)
        if int(_ondisk) > int(expected_revision):
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            refuse_if_revision_advanced(expected_revision, _ondisk)   # raises ConcurrentWriteError
    # Atomic: prior session intact until here. A reader that decodes while it holds the file lets go only for a few ms
    # between batches, so this tries every 10 ms. The 5 s is a budget: a long enough hold still refuses, and raises.
    replace_retrying(tmp, out_path, wait=0.01)
    return result
