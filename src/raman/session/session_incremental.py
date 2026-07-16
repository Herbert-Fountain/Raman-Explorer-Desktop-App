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

import json
import os
import zipfile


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


def write_zip_incremental(out_path, manifest, entries, prior_path=None,
                          expected_revision=None) -> dict:
    """Write ``out_path`` from ``entries`` (a list of dicts), atomically.

    Each entry: ``{name, produce, source_hash, stored, copyforward}`` where
    ``produce()`` returns the entry bytes (called only when we must serialize),
    ``source_hash`` is a stable hash of the LOGICAL source (labels array, file bytes…)
    used for the copy-forward decision, ``stored`` picks ZIP_STORED vs ZIP_DEFLATED,
    and ``copyforward`` marks the entry eligible for copy-forward.

    ``manifest`` (a dict) is written to ``manifest.json`` with ``entry_hashes`` added
    (the copy-forward entries' source hashes). Returns ``{'copied': [...],
    'written': [...]}``."""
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
                    zout.writestr(_zinfo(name, ctype), prior_zip.read(name))
                    result["copied"].append(name)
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
    os.replace(tmp, out_path)             # atomic: prior session intact until here
    return result
