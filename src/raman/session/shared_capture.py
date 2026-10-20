"""shared_capture.py — a slide's image files kept ONCE per experiment, and the references each well
bundle cut from that slide holds to them. Qt-free; plain file I/O only.

**Why.** Save Slide Wells used to write each coverslip well as a session bundle that re-embedded the
WHOLE capture — the bright field and every fluorescence colour's file — so the loader could cut the
well's window back out. Measured 2026-09-21 on the 15-well culture array: 11,562,329,603 bytes of
``wells/`` with the bright field alone, and 1,809,116,101 bytes for ONE well with its Blue as well;
the 2,517,708,199-byte 18-well slide would repeat itself 18 times (~45 GB). The experiment index
already recorded that those wells share one capture; now the files are kept once, in the experiment
folder (the same culture array with its Blue: 1,808,828,462 bytes kept once, 1,452,054 bytes of
``wells/`` for all 15)::

    <name>.rexp/captures/<capture id>/bright_field-<sha16>.tif
    <name>.rexp/captures/<capture id>/fluorescence_blue-<sha16>.tif

and each well's manifest (session schema :data:`REFERENCE_SCHEMA_VERSION`) records, per file, a
REFERENCE ``{"path", "sha256", "size", "capture"}`` in place of the embedded member.

**The copy.** Always made from the ORIGINAL file at Save Slide Wells time (the originals live on a
drive that is unplugged; a slide opened from a saved session holds only a scratch extract that dies
with the process). It is written to ``<name>.partial`` beside its destination while being hashed, the
hash is compared with the one taken before the copy (the source did not change underneath it), the
written file is read back and hashed again (the disk holds those bytes), and only then is it moved into
place (:func:`os.replace`). A file already there with the recorded size and hash is reused, never
rewritten. Nothing here ever deletes a kept file: a bundle, the index or a later press may still point
at it. The file name carries the first 16 hex digits of its SHA-256 and keeps the original extension,
because the decoders are chosen by extension.

**The capture id is the bright field's content** (:func:`capture_id_for`): pressing Save Slide Wells
again over the same slide lands in the same folder and finds its files already there, so no second
copy is written and no orphaned capture record is left behind (each press used to mint a new id).

**The reference resolves against the experiment folder**, which for a well bundle is the folder above
the ``wells/`` folder holding it (``<experiment>/wells/<id>.zip``). The path is stored relative, with
forward slashes, so a renamed, moved or copied experiment folder keeps working. A bundle copied out of
its experiment cannot find its image and is refused.

**The fingerprint** checked on every read is the file's SIZE (one ``stat``; a truncated or swapped file
is refused without reading it) and then its SHA-256 over EVERY byte — the same hash each legacy
manifest already records as ``bright_field.sha256`` for its embedded member. Measured 2026-09-21 on
this machine (warm cache, local SSD): 1.16-1.26 s for the 2,517,708,199-byte 18-well slide (~2.2 GB/s),
0.40 s for the culture array's 770,727,271-byte bright field — which is about what an embedded bundle
paid on every open just to stream that same member out of its zip (0.46-0.52 s, measured the same
way). A sampled fingerprint (the first and last MiB plus 64 evenly spaced 64 KiB blocks) cost 3 ms but
would not see an in-place edit that falls between its samples, and a window cut from such a file would
be pixels the well was never measured on; the full hash was chosen. A file that fails either check is
REFUSED (:class:`SharedCaptureError`), never read.
"""
from __future__ import annotations

import hashlib
import os
import re

from raman.session.session_incremental import FILE_CHUNK, file_sha256

#: The experiment sub-folder the kept captures live in (beside ``wells/`` and ``views/``).
CAPTURES_DIR = "captures"

#: The session schema a bundle that REFERENCES a kept capture is stamped with. An embedded bundle is
#: still written as schema 4, so an older build keeps opening every bundle that does not need this;
#: the reader branches on the version (``session_io``, ``view_repair``), never on which keys exist.
REFERENCE_SCHEMA_VERSION = 5

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class SharedCaptureError(ValueError):
    """A kept capture file could not be used; the message is written for the operator: which file was
    expected, where it was looked for, and what to do."""


class MissingInputError(SharedCaptureError):
    """A file a well needs is not on this PC — its bundle, or the image a never-saved well is built from
    (a partly copied experiment, an unplugged drive; 2026-10-19). Raised BEFORE anything on screen is
    touched, and a SharedCaptureError so the open-well route reports it by name, as it already does for a
    kept capture file."""


def capture_id_for(bf_sha256: str) -> str:
    """The capture id for a slide whose bright field has this SHA-256: ``cap_`` + its first 16 hex
    digits. Deterministic, so a second Save Slide Wells over the same slide reuses its folder."""
    sha = str(bf_sha256 or "").lower()
    if not _SHA_RE.match(sha):
        raise ValueError(f"not a SHA-256 hex digest: {bf_sha256!r}")
    return "cap_" + sha[:16]


def _stored_name(role: str, sha256: str, source_path: str) -> str:
    ext = os.path.splitext(str(source_path))[1].lower() or ".tif"
    return f"{role}-{sha256[:16]}{ext}"


def _copy_verified(source_path: str, dest: str, sha256: str) -> None:
    """Copy ``source_path`` to ``dest`` via ``dest.partial``: hashed while copied, read back and hashed
    again, then moved into place. Raises :class:`SharedCaptureError` (removing the partial file) when
    either hash is not ``sha256``."""
    tmp = dest + ".partial"
    h = hashlib.sha256()
    try:
        with open(source_path, "rb") as src, open(tmp, "wb") as out:
            while True:
                buf = src.read(FILE_CHUNK)
                if not buf:
                    break
                h.update(buf)
                out.write(buf)
            out.flush()
            os.fsync(out.fileno())
        if h.hexdigest() != sha256:
            raise SharedCaptureError(
                f"{source_path} changed while it was being copied into the experiment folder (its "
                f"SHA-256 is not the one taken just before), so it was not kept. Wait until nothing "
                f"is writing to that file and press Save Slide Wells again.")
        if file_sha256(tmp) != sha256:
            raise SharedCaptureError(
                f"The copy of {source_path} written to {dest} did not read back as the same bytes, so "
                f"it was not kept. Check that drive for errors and free space, and press Save Slide "
                f"Wells again.")
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def store(folder: str, capture_id: str, role: str, source_path: str, sha256: str) -> dict:
    """Keep ``source_path``'s exact bytes ONCE in ``<folder>/captures/<capture_id>/`` and return the
    reference a bundle records: ``{"path": "captures/<id>/<role>-<sha16><ext>", "sha256", "size"}``.

    ``sha256`` is the source's hash, taken by the caller (it names the capture). A file already kept
    under that name with that size and hash is reused and not rewritten; one that no longer matches
    (damaged) is replaced from the original, atomically."""
    sha = str(sha256).lower()
    name = _stored_name(role, sha, source_path)
    rel = f"{CAPTURES_DIR}/{capture_id}/{name}"
    dest = os.path.join(str(folder), CAPTURES_DIR, str(capture_id), name)
    size = os.path.getsize(source_path)
    ref = {"path": rel, "sha256": sha, "size": int(size)}
    if os.path.isfile(dest) and os.path.getsize(dest) == size and file_sha256(dest) == sha:
        return ref
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    _copy_verified(str(source_path), dest, sha)
    return ref


def keep_capture(folder: str, bf_path: str, fl_files: dict | None = None, *,
                 bf_sha256: str | None = None) -> dict:
    """Keep a slide's bright field and each colour's file ONCE in the experiment ``folder`` and return
    what a well bundle references: ``{"capture": id, "bf": ref, "fl": {cid: ref}}``.

    Each source is hashed first (the bright field's hash names the capture, :func:`capture_id_for`),
    then kept by :func:`store`, which copies it only when the experiment does not already hold those
    exact bytes. ``fl_files`` is ``{cid: path}``; each colour's file is named for its slot
    (``fluorescence_blue-<sha16>.tif``). An unreadable source raises ``OSError``, a source that changes
    while it is copied :class:`SharedCaptureError`; either way nothing that references a copy has been
    written yet, and whatever was already kept is left as it was.

    ``bf_sha256`` is the bright field's hash when the caller already took it (Save Slide Wells hashes
    it first, to name the capture and decide which wells may be cut before anything is copied), so the
    multi-GB file is not read once more for it. The copy is still verified against it."""
    from raman.imaging import fl_slots as _fls
    bf_sha = str(bf_sha256).lower() if bf_sha256 else file_sha256(bf_path)
    cap = capture_id_for(bf_sha)
    kept = {"capture": cap, "bf": store(folder, cap, "bright_field", bf_path, bf_sha), "fl": {}}
    for cid, path in (fl_files or {}).items():
        role = "fluorescence_" + _fls.SLOT_BY_CID[str(cid)].key
        kept["fl"][str(cid)] = store(folder, cap, role, path, file_sha256(path))
    return kept


def capture_record_copy(kept: dict) -> dict:
    """The experiment index's record of where a capture's files are kept: ``{"bf": ref,
    "fl_channels": {cid: ref}}``, stored under the capture record's ``"copy"`` key. Additive (the
    capture's original ``bf`` / ``fl_channels`` paths stay beside it as provenance), relative to the
    experiment folder, so the index schema does not move and a moved folder keeps it valid."""
    return {"bf": dict(kept["bf"]), "fl_channels": {c: dict(r) for c, r in kept["fl"].items()}}


def experiment_root(bundle_path: str) -> str:
    """The experiment folder a well bundle's references resolve against: the folder above the one
    holding the bundle (``<experiment>/wells/<id>.zip``)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(str(bundle_path))))


def _checked_ref(ref, what: str) -> dict:
    ok = (isinstance(ref, dict) and isinstance(ref.get("path"), str) and ref["path"]
          and isinstance(ref.get("sha256"), str) and _SHA_RE.match(ref["sha256"].lower())
          and isinstance(ref.get("size"), int) and ref["size"] >= 0)
    if not ok:
        raise SharedCaptureError(
            f"This well's record of where its {what} is kept cannot be read ({ref!r}), so nothing was "
            f"opened. Open the slide and press Save Slide Wells again to rewrite this well.")
    return ref


def resolve(bundle_path: str, ref, what: str = "image") -> str:
    """The absolute path ``ref`` names for the bundle at ``bundle_path``. Refused when the recorded
    path is not a place inside the experiment's captures folder (absolute, ``..``, or elsewhere)."""
    ref = _checked_ref(ref, what)
    root = experiment_root(bundle_path)
    rel = ref["path"].replace("\\", "/")
    parts = rel.split("/")
    if (os.path.isabs(rel) or re.match(r"^[A-Za-z]:", rel) or ".." in parts
            or parts[0] != CAPTURES_DIR):
        raise SharedCaptureError(
            f"This well's {what} is recorded at {ref['path']!r}, which is not a place inside its "
            f"experiment's {CAPTURES_DIR} folder, so nothing was opened. Open the slide and press Save "
            f"Slide Wells again to rewrite this well.")
    return os.path.normpath(os.path.join(root, *parts))


def verify(bundle_path: str, ref, what: str) -> str:
    """The absolute path of the kept file ``ref`` names, once its size and SHA-256 are the recorded
    ones; otherwise :class:`SharedCaptureError` with the file expected, where it was looked for, and
    what to do. ``what`` names the image for the operator ("bright field", "Blue fluorescence")."""
    path = resolve(bundle_path, ref, what)
    root = experiment_root(bundle_path)
    bundle = os.path.basename(str(bundle_path))
    # A SLIDE's whole session (``<experiment>/slides/<capture id>.zip``, saved by the floppy) references
    # the same kept files as its wells; its refusal says what it is and where it belongs.
    slide = os.path.basename(os.path.dirname(os.path.abspath(str(bundle_path)))).lower() == "slides"
    if not os.path.isfile(path):
        where = (f"A slide saved in its experiment opens only from its experiment folder: keep {bundle} "
                 f"in that experiment's slides folder, and move or copy the whole experiment folder "
                 f"(with its {CAPTURES_DIR} folder), never the slide's file on its own." if slide else
                 f"A well cut from a slide opens only from its experiment folder: keep {bundle} in "
                 f"that experiment's wells folder, and move or copy the whole experiment folder (with "
                 f"its {CAPTURES_DIR} folder), never one well's file on its own.")
        raise SharedCaptureError(
            f"This {'slide' if slide else 'well'}'s {what} is kept once for the whole experiment, and "
            f"it is not there: it expected {ref['path']} inside the experiment folder {root}, and "
            f"looked for it at {path}. Nothing was opened. {where}")
    size = os.path.getsize(path)
    if size != ref["size"]:
        why = f"it holds {size:,} bytes where {ref['size']:,} were recorded"
    elif file_sha256(path) != ref["sha256"].lower():
        why = "its SHA-256 fingerprint over every byte is not the recorded one"
    else:
        return path
    if slide:
        raise SharedCaptureError(
            f"This slide's {what} at {path} is not the image this slide was saved with: {why}, so the "
            f"file was replaced or edited. Nothing was opened, because the slide's cells would sit over "
            f"pixels they were never segmented on. Put the original file back (nothing in the "
            f"experiment's {CAPTURES_DIR} folder may be edited).")
    raise SharedCaptureError(
        f"This well's {what} at {path} is not the image this well was cut from: {why}, so the file "
        f"was replaced or edited. Nothing was opened, because a window cut out of another image would "
        f"put this well's cells over pixels they were never measured on. Put the original file back "
        f"(nothing in the experiment's {CAPTURES_DIR} folder may be edited), or open the slide and "
        f"press Save Slide Wells again.")


def reference_of(block, manifest):
    """The ``shared`` reference of one manifest block (``bright_field`` or a colour entry), or
    ``None``. Only a bundle stamped :data:`REFERENCE_SCHEMA_VERSION` or later holds references: the
    readers branch on the schema version, never on which keys happen to be present."""
    sv = (manifest or {}).get("schema_version") if isinstance(manifest, dict) else None
    if not isinstance(sv, int) or sv < REFERENCE_SCHEMA_VERSION or not isinstance(block, dict):
        return None
    ref = block.get("shared")
    return ref if ref is not None else None


def reference_holds(target_zip: str, ref, path) -> bool:
    """Would a bundle written to ``target_zip`` reach the file at ``path`` through ``ref``? True when
    ``ref`` resolves, from ``target_zip``'s experiment folder, to that very file and the file still
    has the recorded size. A save uses it to decide between writing the reference again and embedding
    the bytes (a Save As outside the experiment must embed: a reference there would dangle)."""
    if not target_zip or not ref or not path:
        return False
    try:
        where = resolve(target_zip, ref)
    except SharedCaptureError:
        return False
    try:
        same = os.path.normcase(os.path.abspath(where)) == os.path.normcase(os.path.abspath(str(path)))
        return same and os.path.isfile(where) and os.path.getsize(where) == ref["size"]
    except OSError:
        return False
