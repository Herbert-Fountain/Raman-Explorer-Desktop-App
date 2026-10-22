"""session_io.py — the Qt-free produce/decode halves of a session save/load (roadmap E6).

`write_session_zip(data)` assembles the artifact list and writes the session `.zip` via
`session_incremental` (unchanged big artifacts copied forward, already-compressed binaries STORED, atomic
verified replace). `read_session(path)` decodes a bundle back into the dict the app applies. Both are
Qt-free and safe on a worker thread (no Qt; diagnostics via the thread-safe
app_logging, never the GUI closure _log) — lifted verbatim from `TargetingWindow` so they
have a testable home and a session round-trip can be pinned. The four decode helpers `read_session` needs
(BF/FL array readers, the exclusions-log path, the Results embedding-cache path) are injected, since they
close over app config in the builder.
"""
from __future__ import annotations

import atexit as _atexit
import os as _os
import shutil as _shutil
import tempfile as _tempfile

import numpy as _np

from raman.core.app_logging import get_logger as _get_logger

_log = _get_logger("session")

# The session-bundle schema this app writes and knows how to read. `read_session` records the loaded
# bundle's version and flags a FORWARD-incompatible load (a session written by a newer app) so the caller
# can warn instead of silently mis-decoding. Older versions are read best-effort (all sub-datasets are
# already optional + guarded). v4 (2026-09-14) stores fluorescence per color ("fluorescence_channels");
# the reader branches on the version there — v3 and older migrate through
# `fl_slots.migrate_v3_fluorescence` — and nowhere else yet. v5 (2026-09-21) lets a well cut from a
# slide REFERENCE its image files in the experiment's kept capture instead of embedding them
# (`shared_capture.REFERENCE_SCHEMA_VERSION`); only a bundle that holds such a reference is stamped 5,
# so every embedding writer (`targeting_common._SESSION_SCHEMA_VERSION`, `slide_bundle._SCHEMA_VERSION`)
# still stamps 4 and an older build keeps opening those.
_KNOWN_SCHEMA_VERSION = 5


# ---------------------------------------------------------------------------------------------
# Session scratch: extracted files whose lifetime is the OPEN SESSION, not the load call.
#
# `read_session` extracts the bright-field image, the fluorescence stack, the point list, the scan
# and the banded-Raman npz out of the session zip into real files on disk, because the image
# decoders and the apply half read them from a path. Those files CANNOT simply be deleted when the
# load returns: `write_session_zip` re-opens `bf_path` / `fl_path` to re-embed the ORIGINAL bytes
# (the in-memory bright field is a float32 grayscale collapse, so it cannot round-trip a colour
# mosaic), so they must survive for as long as the session stays open. That is why they are
# created with `delete=False`.
#
# Nothing ever removed them. A full-resolution mosaic is ~700 MB, and on the acquisition PC 476
# orphaned extracts totalling 337 GB filled the system drive, at which point unrelated work began
# failing with `OSError: [Errno 28] No space left on device`.
#
# The lifetime is therefore managed explicitly:
#   * each load extracts into its OWN directory beneath a dedicated scratch root;
#   * the previous session's directory is dropped by `commit_session_scratch()`, which the apply
#     half calls once the new bundle has replaced app state — never earlier, because a load that
#     fails must leave the still-open session's files intact;
#   * this process's directories are dropped at interpreter exit;
#   * directories owned by processes that are NO LONGER RUNNING are swept at the next load, which
#     is what reclaims files left behind by a crash or a kill.
#
# The dedicated root is what makes the sweep safe: we never delete a `tmp*` file in the shared
# system temp directory that we cannot prove we created.
# ---------------------------------------------------------------------------------------------

_SCRATCH_ROOT_NAME = "raman_explorer_sessions"

_scratch_dir = None          # this process's CURRENT session scratch (its paths are live)
_stale_scratch = []          # dirs of superseded loads; dead once the next load is applied
_atexit_registered = False

# Which session is open. Set by `read_session`; read by `current_session_key()` so per-session on-disk
# artifacts (notably the Results embedding cache) can be named for the session that owns them instead of
# sharing one project-wide file. Bare module state on purpose: exactly one session is open at a time, and
# the alternative — threading the path through four injected callables — buys nothing.
_current_session_path = None


def current_session_key():
    """A short, stable key for the session now loaded, or ``"nosession"`` before any load.

    Stable across runs (it hashes the absolute path, not a counter), so a cache named with it is still
    found when the same session is reopened in a new process — which is the whole point of caching a
    5–30 s UMAP fit. Distinct per session, so one session's cached coordinates can never be handed to
    another's.
    """
    if not _current_session_path:
        return "nosession"
    return session_key_for(_current_session_path)


def session_key_for(path):
    """The key :func:`current_session_key` gives the session at ``path``: the Results embedding cache key a
    well opened from that file is given (2026-10-21), so its cache is found again when it is reopened."""
    import hashlib as _hashlib
    return _hashlib.sha256(_os.path.abspath(path).encode("utf-8")).hexdigest()[:16]


def results_cache_file(processed_dir, state):
    """The Results embedding cache file of the well open in ``state`` (2026-10-21).

    Named by the well's ``results_cache_key``: a well opened from a file has its file's key, and its cache
    lives in ``processed_dir`` so a 5-30 s fit survives until the well is next opened; a well with no file
    has an unsaved key, and its cache lives in this process's session scratch — it is bundled when the well
    is saved, and nothing else could ever find it again. Until 2026-10-21 the key was the session last
    LOADED, so a never-saved well wrote its embeddings into the loaded well's file and bundled that file.
    Before Targeting Setup has built the state, the key of the session last loaded."""
    from pathlib import Path as _Path
    from raman.core.app_state import UNSAVED_CACHE_KEY_PREFIX
    key = (state.get("results_cache_key") if state is not None else None) or current_session_key()
    if str(key).startswith(UNSAVED_CACHE_KEY_PREFIX):
        return _Path(_working_dir()) / f"results_embeddings_cache_{key}.npz"
    return _Path(processed_dir) / f"results_embeddings_cache_{key}.npz"


def _scratch_root():
    return _os.path.join(_tempfile.gettempdir(), _SCRATCH_ROOT_NAME)


def _pid_alive(pid):
    """True if `pid` names a running process.

    Errs toward True on every ambiguity (access denied, an unexpected API failure, a process that
    happened to exit with code 259). A scratch directory is deleted only on a POSITIVE finding
    that its owner is gone, so a wrong guess here can never destroy a live session's files — it
    only defers that directory's cleanup to a later run.
    """
    pid = int(pid)
    if pid == _os.getpid():
        return True
    if _os.name == "nt":
        import ctypes as _ct
        _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        _ERROR_ACCESS_DENIED = 5
        _STILL_ACTIVE = 259
        _k32 = _ct.windll.kernel32
        handle = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            # No such process → ERROR_INVALID_PARAMETER. Access denied instead means the process
            # EXISTS but belongs to another user / is elevated: alive, and not ours to clean up.
            return _ct.GetLastError() == _ERROR_ACCESS_DENIED
        try:
            code = _ct.c_ulong()
            if not _k32.GetExitCodeProcess(handle, _ct.byref(code)):
                return True
            return code.value == _STILL_ACTIVE
        finally:
            _k32.CloseHandle(handle)
    try:
        _os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                              # exists, just not ours to signal
    return True


def _rmtree_quiet(directory):
    """Remove a scratch directory. A failure here wastes disk but does not break the session, so it
    is logged rather than raised — a load must never die because a stale temp was locked."""
    try:
        _shutil.rmtree(directory)
    except OSError as exc:
        _log.warning("session scratch cleanup failed for %s: %s", directory, exc)


def _sweep_dead_scratch():
    """Drop scratch directories whose owning process has exited (crash, kill, hard exit)."""
    root = _scratch_root()
    try:
        names = _os.listdir(root)
    except OSError:
        return                                   # no root yet, or unreadable → nothing to sweep
    for name in names:
        if not name.startswith("pid"):
            continue                             # not ours: leave it alone
        owner = name[3:].split("_", 1)[0]
        if not owner.isdigit() or _pid_alive(owner):
            continue
        _rmtree_quiet(_os.path.join(root, name))


def _begin_session_scratch():
    """Create and return the scratch directory for the load that is starting.

    The previous session's directory is NOT removed here: that session is still the one in app
    state until this load succeeds and the caller applies it (see `commit_session_scratch`).
    """
    global _scratch_dir, _atexit_registered
    _os.makedirs(_scratch_root(), exist_ok=True)
    _sweep_dead_scratch()
    if not _atexit_registered:
        _atexit.register(_drop_all_scratch)
        _atexit_registered = True
    if _scratch_dir is not None:
        _stale_scratch.append(_scratch_dir)
    _scratch_dir = _tempfile.mkdtemp(prefix="pid%d_" % _os.getpid(), dir=_scratch_root())
    return _scratch_dir


def _working_dir():
    """This process's current session scratch directory, made if no session has been opened yet. Unlike
    :func:`_begin_session_scratch` it supersedes nothing: it is where a working file of the well already
    open is made."""
    global _scratch_dir, _atexit_registered
    if _scratch_dir is not None and _os.path.isdir(_scratch_dir):
        return _scratch_dir
    _os.makedirs(_scratch_root(), exist_ok=True)
    if not _atexit_registered:
        _atexit.register(_drop_all_scratch)
        _atexit_registered = True
    _scratch_dir = _tempfile.mkdtemp(prefix="pid%d_" % _os.getpid(), dir=_scratch_root())
    return _scratch_dir


def new_working_file(prefix, suffix):
    """A new, empty working file for the well now open — its exclusions audit trail when it has none yet
    (2026-10-21) — in this process's session scratch. Its path is kept in the well's state, so it goes with
    the well; the directory is reclaimed as every load's is."""
    fd, path = _tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=_working_dir())
    _os.close(fd)
    return path


def commit_session_scratch():
    """Drop the extracts of every session superseded by the one now in app state.

    The apply half calls this AFTER installing the freshly-loaded bundle: only then is the previous
    session's `bf_path` unreachable. Calling it any earlier — at the end of `read_session`, say,
    which runs on a worker thread while the old session is still displayed — would delete files a
    concurrent Save Session still needs. Idempotent.
    """
    while _stale_scratch:
        _rmtree_quiet(_stale_scratch.pop())


def _drop_all_scratch():
    """atexit hook: this process's extracts die with the interpreter."""
    global _scratch_dir
    commit_session_scratch()
    if _scratch_dir is not None:
        _rmtree_quiet(_scratch_dir)
        _scratch_dir = None


# ---------------------------------------------------------------------------------------------
# Fluorescence colors on OPEN (schema v4; v3 and older migrate into the same bundle shape).
#
# A v4 manifest lists one entry per color in "fluorescence_channels"; a v3 manifest holds one
# "fluorescence" block. Which one a bundle is decided by its schema_version — never by which keys
# happen to be present — and the three steps below are shared by both:
#   1. _fl_decode_plan: the distinct color files present in the zip, with how each became one plane;
#   2. _decode_fl_channels: decode them ONE AT A TIME (a whole-slide RGB color can transiently hold
#      several GB while it is read and resampled; decoding colors in parallel multiplies that);
#   3. _assemble_fl_bundle: bundle["fl_channels"] = [{"meta", "res", "error", "path", "in_bundle"}] +
#      "fl_gate_channel" + "fl_display". Every color's metadata is kept whether or not its file decoded,
#      so a missing or unreadable file leaves a metadata-only color that still owns its readouts and
#      gate — and a color whose member was streamed out but did not decode keeps that extract's "path",
#      so a later Save re-embeds the original instead of deleting it from the bundle.
# ---------------------------------------------------------------------------------------------

def _extract_member(z, name, directory, suffix):
    """Stream one zip member into a new file in ``directory`` and return its path. The member is copied
    in chunks, so a multi-GB image is never held in memory whole.

    A copy that fails (the member's CRC check at the end of the stream, a full disk) raises, and its
    PARTIAL file is removed first. That file is not one of the load-bearing extracts the scratch note
    describes — no path to it is ever returned, so nothing can re-read it — and after a disk-full
    failure it is exactly what is filling the disk."""
    tmp = _tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir=directory)
    try:
        with z.open(name) as src:
            _shutil.copyfileobj(src, tmp, 8 * 1024 * 1024)
    except BaseException:
        tmp.close()
        try:
            _os.remove(tmp.name)
        except OSError as exc:
            _log.warning("could not remove the partial extract %s: %s", tmp.name, exc)
        raise
    finally:
        tmp.close()
    return tmp.name


def _v4_fluorescence_entries(manifest):
    """The valid color entries of a v4 manifest, and warnings for the ones that are not.

    An entry whose ``cid`` is not a color, whose ``slot`` contradicts its id, or that repeats an id
    already listed is IGNORED with a warning. It is never re-guessed onto another color: any readouts
    or gate keyed to it stay on the cells untouched, just without a row."""
    from raman.imaging import fl_slots as _fls
    raw = manifest.get("fluorescence_channels")
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["this session's fluorescence_channels block is not a list, so no fluorescence "
                    "image or color settings were restored"]
    entries, seen, warnings = [], set(), []
    for i, e in enumerate(raw):
        cid = str(e.get("cid")) if isinstance(e, dict) else None
        slot = _fls.SLOT_BY_CID.get(cid)
        if slot is None or e.get("slot") != slot.key:
            warnings.append(f"fluorescence entry {i} (color id {cid!r}) is malformed and was ignored")
            continue
        if cid in seen:
            warnings.append(f"fluorescence entry {i} repeats the {slot.label} color and was ignored")
            continue
        seen.add(cid)
        entries.append(dict(e))
    return entries, warnings


def _kept_key(cid):
    """The decode-plan key of a colour read from the experiment's kept capture. Never a member name: a
    kept colour has no member (its ``stored_as`` is None)."""
    return f"<kept capture: colour {cid}>"


def _verified_kept_files(bundle_path, manifest, v4_entries):
    """``{"bf": item | None, "fl": {cid: item}}`` — every file this bundle REFERENCES in its
    experiment's kept capture (schema 5, :mod:`raman.session.shared_capture`), each item
    ``{"ref": the manifest reference, "path": the verified absolute path}``.

    Every reference is resolved and fingerprinted (size, then SHA-256 over every byte) HERE, before the
    caller extracts or decodes anything; the first file that is missing or altered raises
    :class:`~raman.session.shared_capture.SharedCaptureError` and the open is refused whole. A partial
    open is not offered: a colour left metadata-only would be saved without its reference, and the
    well would silently lose its image. A bundle below schema 5 has no references and returns empty."""
    from raman.imaging import fl_slots as _fls
    from raman.session import shared_capture as _shc
    out = {"bf": None, "fl": {}}
    bf_ref = _shc.reference_of(manifest.get("bright_field"), manifest)
    if bf_ref is not None:
        out["bf"] = {"ref": dict(bf_ref), "path": _shc.verify(bundle_path, bf_ref, "bright field")}
    for e in v4_entries or ():
        ref = _shc.reference_of(e, manifest)
        if ref is not None:
            cid = str(e["cid"])
            what = f"{_fls.SLOT_BY_CID[cid].label} fluorescence"
            out["fl"][cid] = {"ref": dict(ref), "path": _shc.verify(bundle_path, ref, what)}
    return out


def _fl_decode_plan(manifest, is_v4, v4_entries, names, kept=None):
    """``[{"stored_as", "rot", "collapse", "slot"}]`` — one per DISTINCT color file that is present in
    the zip, plus one per colour read from the experiment's kept capture (``kept``, from
    :func:`_verified_kept_files`), keyed :func:`_kept_key` and carrying its verified path as
    ``"kept"``. A v3 block is the legacy per-pixel max-merge (``collapse "max"``); its row is decided
    later by the migration and does not affect how its pixels decode."""
    kept = kept or {}
    if is_v4:
        src = v4_entries
    else:
        blk = manifest.get("fluorescence")
        src = ([{"stored_as": blk.get("stored_as"), "rot": blk.get("rot"), "collapse": "max",
                 "slot": "blue"}] if isinstance(blk, dict) else [])
    plan, seen = [], set()
    for e in src:
        if is_v4 and str(e.get("cid")) in kept:
            cid = str(e.get("cid"))
            plan.append({"stored_as": _kept_key(cid), "rot": e.get("rot"), "collapse": e.get("collapse"),
                         "slot": e.get("slot"), "kept": kept[cid]["path"],
                         "canvas_confirmed": e.get("canvas_confirmed") is True})
            continue
        sa = e.get("stored_as")
        if not sa or sa in seen or sa not in names:
            continue
        seen.add(sa)
        plan.append({"stored_as": sa, "rot": e.get("rot"), "collapse": e.get("collapse"),
                     "slot": e.get("slot"), "canvas_confirmed": e.get("canvas_confirmed") is True})
    return plan


def _bundle_bf_window(manifest, bf_file):
    """``(roi, warning)``: the ``(x, y, w, h)`` window a CROP well occupies inside its bundled bright
    field, or ``roi=None`` when the bundled image already is the well.

    A well cut from a slide (``slide_bundle.write_well_bundle``) embeds the WHOLE capture's file and
    records the crop's shape as ``bright_field.shape`` and the crop's origin as ``crop_origin``; its
    cells, labels and landmark pixels are all in the crop's own frame. Decoding the bundled image whole
    showed the whole slide under the well's cells and handed every pixel reader (Remove Debris, a
    re-segmentation, the contrast percentiles) the slide's top-left corner instead of the well: measured
    2026-09-21, 833 objects of well A5 judged on the wrong pixels. So the window is cut at decode, the
    way a never-saved crop well is read (``WellSwapDriver._build_fresh``), and exactly by the rule
    ``view_repair._well_roi`` cuts the comparison record with: a window only when the recorded shape
    DIFFERS from the bundled image's, at the recorded origin, never clipped.

    Nothing is cut without a recorded origin: a bundle whose image is its own well records none, and a
    shape mismatch with no origin does not say where the window is. A window that would run off the
    bundled image is refused rather than clipped (a clipped crop would still be read at the recorded
    origin, shifting every coordinate derived from it) and ``warning`` says so and what to do. The
    bundled image's size is read from its header, so nothing is decoded twice.
    """
    from raman.core.landmarks import crop_origin_or_none
    origin = crop_origin_or_none(manifest.get("crop_origin"))
    shape = (manifest.get("bright_field") or {}).get("shape")
    if origin is None or not shape or len(shape) < 2:
        return None, None
    h, w = int(shape[0]), int(shape[1])
    from raman.imaging.image_probe import image_shape
    full_h, full_w = (int(n) for n in image_shape(bf_file)[:2])   # a colour BF is channels-last
    if (h, w) == (full_h, full_w):
        return None, None
    # FLOORED, never rounded: Save Slide Wells cut this well's bright field, labels and view record at
    # int(origin) (capture_split.assign_regions stores the roi the same way), and a dragged coverslip
    # box has a fractional origin — rounding put the window a row away from the labels saved with it.
    import math as _math
    x, y = _math.floor(origin[0]), _math.floor(origin[1])
    if x < 0 or y < 0 or x + w > full_w or y + h > full_h:
        return None, (f"This well's bundle records a {w}x{h} window at ({x}, {y}) that falls outside its "
                      f"{full_w}x{full_h} bright field, so the whole image is shown and its cells may be "
                      f"drawn in the wrong place. Open the slide and press Save Slide Wells again to "
                      f"rewrite this well.")
    return (x, y, w, h), None


def _colour_is_the_well(path, well_hw, parent_hw):
    """Is this colour file of a crop well already in the WELL's frame rather than the capture's?

    Decided from the file's header alone: exactly the capture's size, or the capture's shape at another
    resolution, is the capture (Save Slide Wells always writes the capture's own files); exactly the
    well's size, or only the well's shape at another resolution, is the well. When both shapes match —
    a crop that happens to share the slide's aspect ratio — it is read as the capture, the file a
    slide-cut well is written with. An unreadable header is left to the reader (the capture path)."""
    from raman.imaging import fl_channels as _flc
    from raman.imaging.image_probe import image_shape
    try:
        shape = image_shape(path)
    except Exception:
        return False
    if _flc.fl_fits_bf(parent_hw, shape):
        return False
    if _flc.fl_fits_bf(well_hw, shape):
        return True
    return (_flc.fl_size_fit(parent_hw, shape) is None
            and _flc.fl_size_fit(well_hw, shape) is not None)


def _decode_fl_channels(plan, paths, bf_hw, read_fl_arrays, read_fl_channel, crop=None):
    """Decode each planned color file SEQUENTIALLY → ``{stored_as: (res, error)}``.

    ``collapse "plane"`` → ``read_fl_channel(path, bf_hw, rot, slot)`` (the color's own RGB plane);
    ``"max"`` → ``read_fl_arrays(path, bf_hw, rot)`` (the legacy max-merge a v3 session was measured on).
    A "plane" color is never handed to the max-merge reader when no channel reader was injected — that
    would silently change its pixel values — it gets an error and stays metadata-only. Any failure
    (a dims mismatch, a MemoryError on a huge file, an unknown rule) is recorded for that color alone.

    ``crop`` is ``{"roi", "parent_hw"}`` for a well cut from a larger capture (its files are the whole
    capture): both are handed to the reader, which fits the colour's illumination over the whole
    parent plane before it cuts the well's window — the never-saved crop well's read, exactly. A colour
    file that already IS the well (:func:`_colour_is_the_well`: one added inside the opened well from a
    well-sized export) is read as it is, without a window."""
    out = {}
    for e in plan:
        name = e["stored_as"]
        kw = (dict(crop) if crop and not _colour_is_the_well(paths.get(name), bf_hw, crop["parent_hw"])
              else {})
        try:
            rot = int(e.get("rot") or 0) % 4
            rule = e.get("collapse")
            if rule == "max":
                res = read_fl_arrays(paths[name], bf_hw, rot, **kw)
            elif rule == "plane":
                if read_fl_channel is None:
                    raise RuntimeError("no per-color fluorescence reader was provided, so this "
                                       "color's own plane cannot be read")
                if e.get("canvas_confirmed"):       # a wider canvas the operator confirmed (2026-10-21)
                    kw["canvas_confirmed"] = True
                res = read_fl_channel(paths[name], bf_hw, rot, e.get("slot"), **kw)
            else:
                raise ValueError(f"unknown fluorescence collapse rule {rule!r}")
            if res is None:
                raise ValueError("the fluorescence reader returned nothing")
            out[name] = (res, None)
        except Exception as exc:
            _log.warning("fluorescence member %s not decoded: %s", name, exc)
            out[name] = (None, f"{type(exc).__name__}: {exc}")
    return out


def _assemble_fl_bundle(bundle, manifest, is_v4, v4_entries, decoded, names, extracted=None,
                        kept=None):
    """Fill ``bundle["fl_channels"]`` / ``["fl_gate_channel"]`` / ``["fl_display"]`` (and, for a v3
    session, re-key ``bundle["cells"]`` / ``["gates"]``) from the manifest and the decoded files.

    Each item is ``{"meta", "res", "error", "path", "in_bundle"}``. ``in_bundle`` is True when THIS
    color's member is in the zip; ``path`` is that member's scratch extract (``extracted[stored_as]``),
    or None when it was not streamed out. Both are set whether or not the file decoded: a color whose
    embedded original is on disk but did not decode must keep it, or the next Save — which rewrites
    the same zip — would delete the bundle's only copy.

    A colour read from the experiment's kept capture (``kept[cid]``, schema 5) has no member:
    ``in_bundle`` is False, ``path`` is the kept file and the item carries ``"shared"`` (the reference
    and that path) — the same reason as above: the next Save must write the reference back.

    The v3 re-keying runs HERE, exactly once, gated on schema_version: the restore side never migrates
    again, because ``migrate_fl_identity`` applied to a v4 key set drops or MERGES non-contiguous ids."""
    from raman.imaging import fl_slots as _fls
    if is_v4:
        entries = v4_entries
        _gc = manifest.get("fl_gate_channel")
        gate_channel = str(_gc) if _gc is not None else None
        disp = manifest.get("display") if isinstance(manifest.get("display"), dict) else {}
        _per = disp.get("fl_channels") if isinstance(disp.get("fl_channels"), dict) else {}
        fl_display = {"fl_channels": {str(k): dict(v) for k, v in _per.items() if isinstance(v, dict)},
                      "fl_opacity": disp.get("fl_opacity", 70)}
    else:
        mig = _fls.migrate_v3_fluorescence(manifest.get("fluorescence"), manifest.get("display"),
                                           bundle.get("cells"), bundle.get("gates"))
        entries = mig["channels"]
        bundle["cells"] = mig["cells"]
        bundle["gates"] = mig["gates"] or None
        gate_channel = mig["gate_channel"]
        fl_display = mig["display"]
        bundle["warnings"].extend(mig["warnings"])
    extracted = extracted or {}
    kept = kept or {}
    items, used = [], set()
    for e in entries:
        label = _fls.SLOT_BY_CID[str(e["cid"])].label
        sa = e.get("stored_as")
        res, path, in_bundle = None, None, False
        shared = kept.get(str(e["cid"])) if is_v4 else None
        if shared is not None:
            sa, path = _kept_key(str(e["cid"])), shared["path"]
            res, err = decoded.get(sa, (None, "its image was not decoded"))
        elif not sa:
            err = "no image file was saved for this color"
        elif sa in used:
            err = f"its image file {sa!r} is already used by another color"
        elif sa not in names:
            err = f"its image file {sa!r} is missing from the session bundle"
        else:
            used.add(sa)
            in_bundle, path = True, extracted.get(sa)
            res, err = decoded.get(sa, (None, "its image was not decoded"))
        if sa and res is None:
            bundle["skipped"].append(f"{label} fluorescence image")
        item = {"meta": dict(e), "res": res, "error": err, "path": path, "in_bundle": in_bundle}
        if shared is not None:
            item["shared"] = shared
        items.append(item)
    bundle["fl_channels"] = items
    bundle["fl_gate_channel"] = gate_channel
    bundle["fl_display"] = fl_display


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


def jsonable_sessions(sessions):
    """Coerce an acquisition-session list to JSON-safe dicts: an ``AcquisitionSession`` dataclass becomes
    a dict, an existing dict passes through. Guards the save against a stray dataclass object anywhere
    upstream (a legacy-well round-1 backfill was one) — an un-coerced object makes ``json.dumps`` raise
    and the whole session save fail, i.e. data loss."""
    import dataclasses as _dc
    return [(_dc.asdict(s) if _dc.is_dataclass(s) and not isinstance(s, type) else s)
            for s in (sessions or [])]


def assemble_committed_round(*, loaded_band_results, draft_band_paths, reader, draft_session,
                             calibration_record, prior_sessions, prior_calibration_records,
                             prior_round_backgrounds, loaded_revision, round_background=None):
    """Assemble the persistence updates for committing a NEW acquisition round as the UNION of the
    prior rounds + the freshly-acquired draft (P0-2 — the MUST-FIX).

    ``band_results`` is ``merge_band_results(draft_paths, seed=loaded).with_round(rid)`` — the UNION,
    never the draft-only result: ``session_incremental``'s verify only checks CRC + entry-set +
    manifest-parse, so a draft-only ``band_results`` would commit cleanly while silently dropping the
    irreplaceable prior round. The draft ``AcquisitionSession`` is stamped with the cells this round
    actually added (those the union assigns to ``rid``); the draft's ``CalibrationRecord`` (with its
    ``inherited_from``) and per-round background are appended; ``revision`` is bumped and
    ``expected_revision`` is the loaded revision (the concurrent-write guard, crit-5).

    Returns a dict of keys to merge into the ``write_session_zip`` ``data`` (+ ``manifest["revision"]``):
    ``band_results, acquisition_sessions, calibration_records, round_backgrounds, revision,
    expected_revision``. Pure (no Qt/IO beyond reading the draft band files via ``reader``)."""
    import dataclasses as _dc
    from raman.session.pointlist_results import merge_band_results as _mbr
    from raman.core.acquisition_session import sessions_to_jsonable as _s2j
    from raman.analysis.calibration_record import records_to_jsonable as _r2j
    from raman.imaging.background import mean_blank_spectrum as _blank_mean

    rid = draft_session.session_id
    union = _mbr(list(draft_band_paths or []), reader=reader,
                 seed=loaded_band_results).with_round(rid)
    # Cells this round ADDED = those the union assigns to rid (the seed's cells keep their own round
    # via with_round's setdefault). This is what the draft session records as measured.
    new_cells = sorted(int(c) for c, r in (union.cell_round or {}).items() if r == rid)
    draft_stamped = _dc.replace(draft_session, measured_cell_ids=new_cells)

    # Normalise the PRIOR sessions to jsonable too, not just the new draft: a prior AcquisitionSession
    # object (e.g. a legacy-well round-1 backfill) would otherwise pass through un-converted and fail the
    # JSON save. jsonable_sessions passes dicts through and coerces dataclass objects.
    sessions_out = jsonable_sessions(prior_sessions) + _s2j([draft_stamped])
    records_out = list(prior_calibration_records or [])
    if calibration_record is not None:
        records_out = records_out + _r2j([calibration_record])
    backgrounds_out = dict(prior_round_backgrounds or {})
    # This round's background comes from the blanks THIS round measured (§4.4). Derived here, from the
    # union that was just built, rather than supplied by the caller: the draft's blanks are already the
    # definitive answer, so deriving removes both the chance of forgetting to pass one (which left
    # round_backgrounds permanently empty) and the chance of passing one that disagrees with the blanks
    # on record. An explicit round_background still wins — a blank acquired outside the point list
    # cannot be derived from it. A round with no blanks of its own records NOTHING rather than
    # inheriting a neighbour's: see mean_blank_spectrum on why borrowing one is worse than having none.
    _bg = round_background
    if _bg is None:
        _bg = _blank_mean(union.point_spectra, union.blank_round, rid)
    if _bg is not None:
        backgrounds_out[rid] = _bg

    return {
        "band_results": union,
        "acquisition_sessions": sessions_out,
        "calibration_records": records_out,
        "round_backgrounds": backgrounds_out,
        "revision": int(loaded_revision) + 1,
        "expected_revision": int(loaded_revision),
    }


def validate_acquisition_sessions(sessions):
    """Refuse a duplicate ``session_id`` in an acquisition-session list. Accepts objects or dicts.

    ``session_id`` is the round KEYSPACE: it supplies the per-cell ``round_id`` obs values and the
    ``round_backgrounds`` keys. A duplicate silently makes the storage-time ordering depend on the order
    the sessions happen to be listed in — measured to INVERT a Jonckheere-Terpstra trend (z = +5.70 to
    -1.90) — so it is refused at the session boundary, where it is still a file problem rather than a
    wrong number in an analysis.

    Defence in depth, not duplication: ``new_draft_session`` already cannot MINT a duplicate (it skips
    ids in use) and ``storage_days`` refuses one at the point of USE. This closes the gap between them —
    a hand-edited, merged, or corrupt file previously loaded silently and only bit later."""
    from raman.session.raman_dataset import DataModelError   # local: module-level would cycle
    seen = set()
    for s in sessions or []:
        sid = s.get("session_id") if isinstance(s, dict) else getattr(s, "session_id", None)
        if sid in seen:
            raise DataModelError(
                f"session_id {sid!r} appears more than once in this session's acquisition rounds — "
                f"session_id is the round keyspace (it keys the per-cell round_id and the per-round "
                f"backgrounds), so a duplicate would make the storage-time ordering depend on list "
                f"order. The file is inconsistent; it has not been loaded.")
        seen.add(sid)
    return sessions


def _array_sha256(arr) -> str:
    """SHA-256 of an array's C-order bytes followed by ``repr(shape)`` and ``repr(dtype)``.

    Byte-identical to the historical ``sha256(a.tobytes() + repr(a.shape).encode() +
    repr(a.dtype).encode())`` — hashes stored in existing sessions are compared against it — but the
    array's own buffer is fed to the hash in place. The old spelling built two full copies first
    (``tobytes`` and the ``+``): 8 bytes per pixel for an int32 label mask, a 2,075 MB transient on a
    9569 x 27100 slide at every save and every reopen (measured 2026-09-15)."""
    import hashlib as _hashlib
    a = _np.ascontiguousarray(arr)
    h = _hashlib.sha256()
    h.update(a.reshape(-1).view(_np.uint8))
    h.update(repr(a.shape).encode())
    h.update(repr(a.dtype).encode())
    return h.hexdigest()


def labels_sha256(labels) -> str:
    """Canonical content hash of a segmentation-label array — the ONE recipe used at both the
    ``labels.npz`` member ``source_hash`` (copy-forward) and the top-level ``manifest["labels_sha256"]``
    frozen-labels invariant (Task 1.7). Covers the raw bytes plus shape+dtype so a reshape/retype
    changes the hash. Kept identical to the historical inline recipe (see :func:`_array_sha256`)."""
    return _array_sha256(labels)


def fl_stored_name(slot_key, source_path) -> str:
    """The bundle member a color's original file is embedded as: ``fluorescence_<slot><ext>``, keeping
    the operator's extension (lower-cased; ``.tif`` when there is none). One member per color, so the
    three names can never collide."""
    ext = _os.path.splitext(str(source_path))[1].lower() or ".tif"
    return f"fluorescence_{slot_key}{ext}"


def fl_channel_manifest_entry(channel_state, *, stored_as, shape, readout_flatfield, sha256=None,
                              shared=None) -> dict:
    """One color's schema-v4 manifest entry, from its persisted ``FLChannelState``.

    ``filename`` is the color's ORIGINAL file name (``orig_name``); ``stored_as`` is None for a
    metadata-only color whose file is gone; ``shape`` is the ``[H, W]`` of the plane the readouts were
    measured on (for a color without a decoded plane, the shape its bundle recorded, or None);
    ``readout_flatfield`` is THIS color's provenance record (or
    None); ``sha256`` is stamped by ``write_session_zip`` when the member is embedded. ``shared`` is the
    reference to the experiment's kept copy of this colour's file (schema 5): the entry then records it
    and that file's own ``sha256``, and ``stored_as`` is None."""
    d = channel_state.to_dict()
    entry = {"cid": d["cid"], "slot": d["slot"], "filename": d["orig_name"], "stored_as": stored_as,
             "sha256": (str(shared["sha256"]) if shared else sha256), "rot": d["rot"],
             "offset": d["offset"], "name": d["name"],
             "mode": d["mode"], "collapse": d["collapse"],
             "shape": ([int(n) for n in shape] if shape is not None else None),
             "readout_flatfield": (dict(readout_flatfield) if readout_flatfield else None)}
    if shared:
        entry["shared"] = dict(shared)
    if d.get("canvas_confirmed"):
        entry["canvas_confirmed"] = True
    return entry


def fl_save_block(fl, *, file_exists=None, target_zip=None) -> dict:
    """The fluorescence half of a session save (schema v4), from the runtime ``_state["fl"]`` dict.

    Returns ``{"channels": [manifest entry per color], "members": [{"cid", "path", "stored_as"}],
    "gates": {cid: gate}, "gate_channel": cid | None, "warnings": [str]}``.

    Every color the session holds gets an entry — loaded OR metadata-only — so a color's name, mode,
    alignment and readout provenance survive even when its file is gone; its readouts and gate were
    never tied to the file. A color is embedded whenever its record names a file that still exists,
    WITH OR WITHOUT a decoded plane: a color reopened from a bundle whose embedded original did not
    decode keeps that original's scratch extract as its ``path`` (see ``_restore_fl_channel``), and
    this save rewrites the same zip, so leaving it out would delete the bundle's only copy. Its entry
    then records the shape the bundle recorded (the record's ``saved_shape``). A color whose file has
    vanished, or whose embedded original could not be read out of the bundle it was opened from
    (``embedded_unreadable``), is saved metadata-only and named in ``warnings`` — never dropped
    silently. Pure apart from the existence check (``file_exists``, default ``os.path.exists``), so it
    is unit-testable without a window.

    A colour opened from a well that REFERENCES its experiment's kept capture carries that reference
    (``rec["shared"]``, :mod:`raman.session.shared_capture`). When the bundle being written,
    ``target_zip``, reaches the very file the colour holds through that reference — a save back into
    the same experiment — the reference is written again and nothing is embedded; anywhere else (a
    Save As out of the experiment) the file is embedded as before, so the saved bundle stands alone."""
    from raman.core import app_state as _as
    from raman.imaging import fl_slots as _fls
    from raman.session import shared_capture as _shc
    exists = file_exists or _os.path.exists
    fl = fl if isinstance(fl, dict) else {}
    present = _fls.present_cids(fl)
    typed = _as.FLState.from_dict({"channels": {c: _fls.channel(fl, c) for c in present},
                                   "gates": fl.get("gates"), "gate_channel": fl.get("gate_channel")})
    provenance = fl.get("readout_flatfield") or {}
    channels, members, warnings = [], [], []
    for cid in present:
        rec = _fls.channel(fl, cid)
        st = typed.channels[cid]
        plane = rec.get("plane")
        src = rec.get("path")
        label = _fls.SLOT_BY_CID[cid].label
        stored = None
        kept = rec.get("shared") or {}
        ref = kept.get("ref") if _shc.reference_holds(target_zip, kept.get("ref"), src) else None
        if ref is not None:
            pass                                # the experiment keeps this file: reference it again
        elif src and exists(src):
            stored = fl_stored_name(st.slot, src)
            members.append({"cid": cid, "path": str(src), "stored_as": stored})
        elif plane is not None or src:
            warnings.append(
                f"{label} fluorescence: its file is no longer at {src}, so the session was saved without "
                "that image. Its per-cell readouts and gate were kept. Adding the file again with Add Tiff File embeds it on the "
                "next save, but discards those readouts and that gate: compute per-cell readouts and set the "
                "gate again afterwards.")
        elif rec.get("embedded_unreadable"):
            warnings.append(
                f"{label} fluorescence: the image embedded in the session this was opened from could not "
                f"be read out of it ({rec['embedded_unreadable']}), so the session was saved without that "
                "image. Its per-cell readouts and gate were kept. Adding the file again with Add Tiff File embeds it on the "
                "next save, but discards those readouts and that gate: compute per-cell readouts and set the "
                "gate again afterwards.")
        channels.append(fl_channel_manifest_entry(
            st, stored_as=stored,
            shape=(list(plane.shape[:2]) if plane is not None else rec.get("saved_shape")),
            readout_flatfield=provenance.get(cid), shared=ref))
    persisted = typed.to_dict()
    return {"channels": channels, "members": members, "gates": persisted["gates"],
            "gate_channel": persisted["gate_channel"], "warnings": warnings}


def write_session_zip(data):
    """Heavy, Qt-free half of a session save. Assembles the artifact list and
    writes the zip via session_incremental: unchanged big artifacts are
    copied forward from the prior zip (skipping re-serialization), big
    already-compressed binaries are STORED (no wasteful re-DEFLATE), and the
    .tmp is verified before the atomic replace so a bad save can never
    overwrite the previous session. Safe on a worker thread (no Qt; app_logging, not the GUI _log)."""
    import json as _json, os as _os, io as _io, hashlib as _hashlib
    from raman.session import session_incremental as _si
    manifest = data["manifest"]
    if data.get("fl_path") or data.get("fl_stored"):
        raise ValueError(
            "write_session_zip: 'fl_path' / 'fl_stored' were retired by session schema v4 — pass "
            "'fl_members' ([{cid, path, stored_as}]) with matching manifest 'fluorescence_channels' "
            "entries. Refusing rather than silently leaving the fluorescence image out of the bundle.")
    # A bright field REFERENCED in the experiment's kept capture (schema 5, shared_capture) is not a
    # member: nothing is hashed or copied for it, and exactly one of the two must be given, so a bundle
    # can never both claim a reference and carry bytes the reader would then ignore.
    _bf_ref = manifest["bright_field"].get("shared")
    if (data.get("bf_path") is None) == (_bf_ref is None) or (
            _bf_ref is not None and manifest["bright_field"].get("stored_as")):
        raise ValueError(
            "write_session_zip: give EITHER bf_path (the bright field is embedded) OR a bright_field "
            "'shared' reference with stored_as None (it is kept in the experiment's captures folder)")
    # Hash every embedded original by STREAMING it: the manifest is written FIRST, so each hash is needed
    # before any member is, but a ~1 GB whole-slide bright field or color file is never held in memory.
    # The copy into the zip streams too and re-checks the hash (session_incremental file entries).
    if _bf_ref is None:
        _bf_h = _si.file_sha256(data["bf_path"])
        manifest["bright_field"]["sha256"] = _bf_h
    _fl_entries = {e.get("stored_as"): e for e in (manifest.get("fluorescence_channels") or [])
                   if isinstance(e, dict) and e.get("stored_as")}
    _fl_files = []
    for _m in data.get("fl_members") or []:
        _fe = _fl_entries.get(_m.get("stored_as"))
        if _fe is None or str(_fe.get("cid")) != str(_m.get("cid")):
            raise ValueError(
                f"fluorescence member {_m.get('stored_as')!r} (color {_m.get('cid')!r}) has no matching "
                "manifest entry — refusing to embed an image the session could not attribute to a color")
        _fl_h = _si.file_sha256(_m["path"])
        _fe["sha256"] = _fl_h
        _fl_files.append((_m["stored_as"], _m["path"], _fl_h))
    _missing = sorted(set(_fl_entries) - {_n for _n, _p, _h in _fl_files})
    if _missing:
        raise ValueError(
            f"the manifest names fluorescence member(s) {_missing} but no file was given for them — "
            "the saved session would point at images it does not contain")

    entries = []

    def _add(name, produce, source_hash="", stored=False, copyforward=False):
        entries.append({"name": name, "produce": produce,
                        "source_hash": source_hash, "stored": stored,
                        "copyforward": copyforward})

    def _add_file(name, source_path, sha256):
        # Streamed from disk in chunks; `sha256` MUST be the file's own hash (the copy re-verifies it).
        entries.append({"name": name, "source_path": source_path, "source_hash": sha256,
                        "stored": True, "copyforward": False})

    def _file_bytes(path):
        with open(path, "rb") as _f2:
            return _f2.read()

    # Big already-compressed binaries → STORED (skip wasteful re-DEFLATE), streamed, one per color.
    if _bf_ref is None:
        _add_file(data["bf_stored"], data["bf_path"], _bf_h)
    for _fl_name, _fl_src, _fl_h in _fl_files:
        _add_file(_fl_name, _fl_src, _fl_h)
    # labels: the big copy-forward win — hash the array cheaply, run the
    # expensive np.savez_compressed only when the labels actually changed.
    if data.get("labels") is not None:
        _lab = _np.ascontiguousarray(data["labels"])
        _lab_h = labels_sha256(_lab)             # ONE canonical recipe (member hash == invariant hash)
        # Top-level invariant field: the frozen-labels check (Task 1.7) compares THIS against a
        # recompute on load. Distinct from the member `source_hash`, which only drives copy-forward.
        manifest["labels_sha256"] = _lab_h

        def _produce_labels(_l=_lab):
            _lb = _io.BytesIO(); _np.savez_compressed(_lb, labels=_l)
            return _lb.getvalue()
        _add("labels.npz", _produce_labels, _lab_h, stored=True,
             copyforward=True)
    # nucleus mask (bool): same copy-forward win as labels — hash cheap,
    # savez_compressed only when it actually changed.
    if data.get("nucleus_mask") is not None:
        _nm = _np.ascontiguousarray(data["nucleus_mask"])
        _nm_h = _array_sha256(_nm)

        def _produce_nucleus(_m=_nm):
            _mb = _io.BytesIO()
            _np.savez_compressed(_mb, nucleus_mask=_m)
            return _mb.getvalue()
        _add("nucleus_mask.npz", _produce_nucleus, _nm_h, stored=True,
             copyforward=True)
    # Hand-drawn nucleus mask (bool, sub-project C part 2): same scheme.
    if data.get("nucleus_manual_mask") is not None:
        _mm = _np.ascontiguousarray(data["nucleus_manual_mask"])
        _mm_h = _array_sha256(_mm)

        def _produce_nuc_manual(_m=_mm):
            _mb = _io.BytesIO()
            _np.savez_compressed(_mb, nucleus_manual_mask=_m)
            return _mb.getvalue()
        _add("nucleus_manual_mask.npz", _produce_nuc_manual, _mm_h,
             stored=True, copyforward=True)
    # Text/CSV → always fresh (cheap; DEFLATE compresses text well). Guard on EXISTENCE, not just a
    # truthy path: a focal-tiled / multi-gate export sets point_list_path to a base name it never writes
    # (only per-tile / per-group files), so an unconditional _file_bytes(open) there raised FileNotFoundError
    # and aborted the whole Save. A missing file is now simply omitted (regenerable), like the results caches.
    if data.get("point_list_path") and _os.path.exists(data["point_list_path"]):
        _add("point_list.csv",
             (lambda _p=data["point_list_path"]: _file_bytes(_p)))
    if data.get("scan_path") and _os.path.exists(data["scan_path"]):
        _add("scan.csv", (lambda _p=data["scan_path"]: _file_bytes(_p)))
    # The well's audit trail, as it was when the save was gathered (read on the main thread then): a file
    # read here instead could gain rows written after the gather, or be gone (2026-10-21).
    if data.get("exclusions_log_bytes") is not None:
        _add("exclusions_log.csv", (lambda _b=data["exclusions_log_bytes"]: _b))
    # Other wells' rows a repair moved out of this well's log, written back verbatim: the zip is rebuilt
    # from what is gathered, so a member it did not carry would be dropped by the next save (2026-10-21).
    if data.get("exclusions_log_foreign_bytes") is not None:
        from raman.core.exclusion_log import FOREIGN_MEMBER as _FOREIGN
        _add(_FOREIGN, (lambda _b=data["exclusions_log_foreign_bytes"]: _b))
    # Stitched-montage provenance (legacy tile path): raw tiles + manifest.
    st = data.get("stitch_plan")
    if st and st.get("plan"):
        _plan = st["plan"]; _tile_manifest = []; _seen = set()
        for _ch, _d in _plan["tiles"].items():
            for _idx, _tp in _d.items():
                _nm = _os.path.basename(_tp)
                if _nm in _seen or not _os.path.exists(_tp):
                    continue
                _seen.add(_nm)
                with open(_tp, "rb") as _tf2:
                    _tb = _tf2.read()
                _th = _hashlib.sha256(_tb).hexdigest()
                _add("tiles/" + _nm, (lambda _b=_tb: _b), _th,
                     stored=True, copyforward=True)
                _tile_manifest.append({
                    "name": _nm, "channel": _ch, "idx": int(_idx),
                    "sha256": _th, "bytes": len(_tb)})
        _stitch_bytes = _json.dumps({
            "source_folder": st.get("out_dir"),
            "channels": _plan["channels"], "um_per_px": _plan["um_per_px"],
            "overview_factor": st.get("overview_factor"),
            "bf_channel": st.get("bf_channel"),
            "tw": _plan["tw"], "th": _plan["th"],
            "W": _plan["W"], "H": _plan["H"],
            "positions": {str(_i): [int(_p[0]), int(_p[1])]
                          for _i, _p in _plan["pos"].items()},
            "n_tiles": len(_tile_manifest), "tiles": _tile_manifest,
        }, indent=2).encode("utf-8")
        _add("stitch.json", (lambda _b=_stitch_bytes: _b))
    if data.get("mosaic_cells_csv"):
        _mcb = data["mosaic_cells_csv"]
        if isinstance(_mcb, str):
            _mcb = _mcb.encode("utf-8")
        _add("mosaic_cells.csv", (lambda _b=_mcb: _b))
    # Refuse to WRITE a duplicate round id too — catching it only on load would mean the corrupt file
    # already exists and the operator's rounds are already ambiguous.
    validate_acquisition_sessions(data.get("acquisition_sessions"))
    # Final safety net at the JSON boundary: coerce any stray AcquisitionSession dataclass to a dict so
    # an object anywhere upstream can never fail the save (data loss).
    if data.get("acquisition_sessions"):
        data["acquisition_sessions"] = jsonable_sessions(data["acquisition_sessions"])
    for _jname, _jkey in (("fl_gates.json", "gates"),
                          ("region_polys.json", "region_polys"),
                          ("include_polys.json", "include_polys"),
                          ("blank_px.json", "blank_px"),
                          ("blank_ids.json", "blank_ids"),
                          ("blank_seq.json", "blank_seq"),
                          ("layer_display.json", "layer_display"),
                          ("nucleus_cell_status.json", "nucleus_cell_status"),
                          ("scale_bar.json", "scale_bar"),
                          ("tsne_animation.json", "tsne_animation"),
                          # The Cell Spectra Figure tab's settings — the METHOD an exported figure was
                          # drawn with (baseline, smoothing, stacking, crop, marks), so redrawing it
                          # next month from the same session gives the same processing.
                          ("cell_spectra_figure.json", "cell_spectra_figure"),
                          # Cross-session re-acquisition: the per-round session list + append-only
                          # calibration records travel as plain JSON alongside the other sub-datasets.
                          ("acquisition_sessions.json", "acquisition_sessions"),
                          ("calibration_records.json", "calibration_records")):
        if data.get(_jkey):
            _jb = _json.dumps(data[_jkey], indent=2).encode("utf-8")
            _add(_jname, (lambda _b=_jb: _b))
    if data.get("tsne_gifs") is not None:                    # a ZipGifStore
        _gmeta_bytes, _gmembers = _gif_manifest_bytes(data["tsne_gifs"])
        _add("tsne_gifs.json", (lambda _b=_gmeta_bytes: _b))
        for _mname, _mproduce, _mhash in _gmembers:
            _add(_mname, _mproduce, _mhash, stored=True, copyforward=True)
    # Results caches are best-effort (recomputable): pre-read here so a glitch
    # SKIPS them rather than failing the whole session save.
    if data.get("results_emb_path"):
        try:
            _reb = _file_bytes(data["results_emb_path"])
            _add("results_embeddings.npz", (lambda _b=_reb: _b),
                 _hashlib.sha256(_reb).hexdigest(), stored=True)
        except Exception as _re:
            _log.warning("results embedding cache skipped: %s", _re)
    if data.get("results_snapshot"):
        try:
            from raman.analysis import results_snapshot as _rs
            _snap = data["results_snapshot"]
            _keep = ("ids", "band_a", "band_b", "area", "pca", "pca_var", "cluster_kmeans3")
            # `rename_embedding_keys` is the IDENTITY map: the bundled array names are plain, and
            # this call is the shared seam that keeps them in step with results.csv and the GUI
            # golden fingerprint. For one day it appended the substrate verdict here
            # (`cluster_kmeans3__SUBSTRATE_CONFOUNDED`); the operator asked for that annotation
            # removed from the exported record as well as from the plots, so a `substrate_confound.json`
            # is no longer written beside this either. See `results_snapshot.rename_embedding_keys`.
            _ren = _rs.rename_embedding_keys(_snap, _keep)
            _num = {_ren[k]: _np.asarray(v) for k, v in _snap.items() if k in _keep}
            _rbuf = _io.BytesIO(); _np.savez_compressed(_rbuf, **_num)
            _rbytes = _rbuf.getvalue()
            _add("results.npz", (lambda _b=_rbytes: _b), stored=True)
            if data.get("results_csv"):
                _rc = data["results_csv"]
                if isinstance(_rc, str):
                    _rc = _rc.encode("utf-8")
                _add("results.csv", (lambda _b=_rc: _b))
        except Exception as _re:
            _log.warning("results snapshot skipped: %s", _re)

    # Banded Raman analysis source: bundle the merged per-cell + per-point
    # npz INTO the session so it is SELF-CONTAINED (this is the acquired
    # data, not a recomputable cache — it must live in the bundle). Hash the
    # arrays cheaply and serialize only in produce() so an unchanged result
    # copies forward from the prior zip instead of re-serializing. Mirrors
    # labels.npz. The external band_results_npz path stays in the manifest
    # as a secondary fallback for old sessions.
    _br = data.get("band_results")
    if _br is not None:
        try:
            # COMPLETE content hash covering every array write_merged_npz serializes — the per-cell
            # means, axis, ids, gate-group labels, per-point sub-spectra, per-point planned XY
            # (sample_points), AND round provenance (round_id/cell_round/blank_round). Omitting any
            # would let a re-merge that changed only that field copy the STALE bundle forward. Now the
            # SINGLE-SOURCE helper shared with the Explore staleness signature (build_recipe), so the
            # persistence hash and the cache key can never drift. Byte-compatible with the prior inline
            # block (pinned by test_pointlist_content_hash).
            from raman.session.pointlist_results import band_results_content_hash as _brhash_fn
            _br_h = _brhash_fn(_br)

            def _produce_band_results(_r=_br):
                from raman.session import pointlist_results as _plr_w
                _bb = _io.BytesIO(); _plr_w.write_merged_npz(_r, _bb)
                return _bb.getvalue()
            _add("band_results.npz", _produce_band_results, _br_h,
                 stored=True, copyforward=True)
        except Exception as _bre:
            _log.warning("band-results bundle skipped: %s", _bre)

    # Per-round measured backgrounds: {round_id: (n_wn,) spectrum}. Stored as an ids array + one array
    # per round (keyed by index) so ANY round_id string round-trips and rounds may differ in length.
    _rbg = data.get("round_backgrounds")
    if _rbg:
        _rb_ids = [str(k) for k in _rbg.keys()]
        _rb_kw = {"_ids": _np.asarray(_rb_ids)}
        for _i, _k in enumerate(_rbg):
            _rb_kw[f"bg_{_i}"] = _np.asarray(_rbg[_k], dtype=float)
        _rbb = _io.BytesIO(); _np.savez_compressed(_rbb, **_rb_kw)
        _add("round_backgrounds.npz", (lambda _b=_rbb.getvalue(): _b), stored=True)

    # `expected_revision` (a re-acquisition commit passes the revision the session was LOADED at) arms
    # the concurrent-write guard (crit-5): the write refuses if the on-disk revision advanced meanwhile.
    _si.write_zip_incremental(data["zip_path"], manifest, entries,
                              prior_path=data["zip_path"],
                              expected_revision=data.get("expected_revision"))


def read_session(path, *, read_bf_arrays, read_fl_arrays, exclusions_log_path=None, results_embcache_path=None,
                 read_fl_channel=None, progress_cb=None):
    """Qt-free half of a session open: read the zip, decode the BF/FL images, and parse every
    sub-dataset into a plain bundle (see `_read_session_impl` for the body).

    This wrapper owns `_current_session_path`. The impl needs it set to `path` while it runs, because
    the injected `results_embcache_path()` names the restored embedding-cache file with
    `current_session_key()`. But a load that FAILS must not leave the key pointing at the session it
    could not open while the previously-loaded session is still the one live in the app — a later
    Results embedding read/write would then address the wrong session's cache file. So the key is
    advanced for the duration of the read and rolled back if the read raises; it stays advanced only
    when a bundle is returned.

    ``exclusions_log_path`` and ``results_embcache_path`` are accepted and unused since 2026-10-21: the read
    writes neither file. The bundle carries the well's own log (``exclusions_log_path``, extracted into this
    load's scratch) and its embedding cache (``results_emb_bytes`` and ``results_cache_key``), and the apply
    installs them in the well's state — so a read, refused or not, never writes a file another well owns.
    """
    global _current_session_path
    _prev_session_path = _current_session_path
    _current_session_path = path
    try:
        return _read_session_impl(
            path, read_bf_arrays=read_bf_arrays, read_fl_arrays=read_fl_arrays,
            exclusions_log_path=exclusions_log_path, results_embcache_path=results_embcache_path,
            read_fl_channel=read_fl_channel, progress_cb=progress_cb)
    except BaseException:
        _current_session_path = _prev_session_path
        raise


def _read_session_impl(path, *, read_bf_arrays, read_fl_arrays, exclusions_log_path, results_embcache_path,
                       read_fl_channel=None, progress_cb=None):
    # Injected builder helpers (were closures over the app config in TargetingWindow); rebind to the
    # names the verbatim body below uses. `read_fl_arrays` is the per-file max-merge reader (v3 colors,
    # collapse "max"); `read_fl_channel` the per-color plane reader (collapse "plane").
    _read_bf_arrays = read_bf_arrays
    _read_fl_arrays = read_fl_arrays
    _read_fl_channel = read_fl_channel

    def _pcb(frac):
        # Optional read-progress callback (delivered to the UI thread by qt_worker.task.report).
        # Side-effect only + fully guarded, so it can never affect the decoded bundle.
        if progress_cb is not None:
            try:
                progress_cb(float(frac))
            except Exception:
                _log.debug("session read progress callback raised", exc_info=True)
    """Qt-free half of a session open: read the zip, DECODE the BF/FL
    images (via the same _read_*_arrays used by interactive loads), and
    parse every sub-dataset into a plain bundle. Heavy I/O + decode;
    safe on a worker thread (no Qt, no _state mutation). `_current_session_path` is managed by the
    `read_session` wrapper, which advances it before this runs and rolls it back if this raises."""
    import json as _json, os as _os, io as _io
    import zipfile as _zip, tempfile as _tf

    bundle = {"path": path, "warnings": [], "skipped": []}
    with _zip.ZipFile(path, "r") as z:
        names = set(z.namelist())
        bundle["names"] = names
        manifest = _json.loads(z.read("manifest.json"))
        bundle["manifest"] = manifest
        _pcb(0.05)

        # Schema version: record it, and flag a FORWARD-incompatible load (session written by a newer
        # app) so the caller can warn. Older / missing versions are read best-effort below.
        _sv = manifest.get("schema_version")
        bundle["schema_version"] = _sv
        if isinstance(_sv, int) and _sv > _KNOWN_SCHEMA_VERSION:
            _w = (f"session schema v{_sv} is newer than this app (v{_KNOWN_SCHEMA_VERSION}); "
                  "some data may not load — update the app to read it fully")
            bundle["warnings"].append(_w)
            _log.warning("%s", _w)

        # BF (required) + fluorescence colors (optional): stream them out of the zip, then DECODE on
        # worker threads — the BF on one, the colors on another ONE AT A TIME (a color's decode can
        # transiently hold a full-resolution RGB file plus its resample, so decoding colors in parallel
        # would multiply the peak). numpy/tifffile release the GIL during decode, so the BF and the
        # current color overlap; the small sub-datasets below also parse while the decodes run. bf_hw
        # is taken from the manifest so the colors needn't wait on the BF decode.
        import threading as _threading
        # Which fluorescence layout this bundle has is decided by its schema version, never by which
        # keys are present (see the note above _extract_member).
        _fl_is_v4 = isinstance(_sv, int) and _sv >= 4
        _fl_v4_entries = []
        if _fl_is_v4:
            _fl_v4_entries, _fl_warn = _v4_fluorescence_entries(manifest)
            bundle["warnings"].extend(_fl_warn)
        # Files a well cut from a slide REFERENCES in its experiment's kept capture (schema 5): each is
        # found and fingerprinted BEFORE anything is extracted or decoded, and a missing or altered one
        # refuses the whole open (SharedCaptureError names the file and where it was looked for), so
        # nothing is loaded and no window is ever cut out of a different image.
        _kept = _verified_kept_files(path, manifest, _fl_v4_entries)
        # Everything extracted below outlives this call (the apply half and a later Save re-read
        # these paths), so it goes into a directory whose lifetime we manage rather than loose
        # `delete=False` temps nobody ever collects. See the scratch note at the top of the module.
        _scr = _begin_session_scratch()
        if _kept["bf"] is not None:
            _bf_tmp = _kept["bf"]["path"]          # read in place: the kept copy IS the capture's file
        else:
            bf_stored = manifest["bright_field"]["stored_as"]
            _suffix = _os.path.splitext(bf_stored)[1] or ".png"
            _bf_tmp = _extract_member(z, bf_stored, _scr, _suffix)
        _fl_plan = _fl_decode_plan(manifest, _fl_is_v4, _fl_v4_entries, names, kept=_kept["fl"])
        # Each color is streamed out in its OWN error isolation, exactly as it is decoded: a bit-rotted
        # member (the zip's CRC check raises BadZipFile at the end of the stream) or an OSError while
        # copying a multi-GB color out (a full scratch disk) costs THAT color — it opens metadata-only
        # with the error — never the bright field, the cells, the gates or the other colors.
        _fl_paths, _fl_unextracted = {}, {}
        for _pe in _fl_plan:
            _sa = _pe["stored_as"]
            if _pe.get("kept"):                    # a kept copy is read where it is, never extracted
                _fl_paths[_sa] = _pe["kept"]
                continue
            try:
                _fl_paths[_sa] = _extract_member(z, _sa, _scr, _os.path.splitext(_sa)[1] or ".tif")
            except Exception as _xe:
                _log.warning("fluorescence member %s not extracted: %s", _sa, _xe)
                _fl_unextracted[_sa] = (None, f"{type(_xe).__name__}: {_xe}")
        _fl_plan = [_pe for _pe in _fl_plan if _pe["stored_as"] in _fl_paths]

        _bf_shape = manifest["bright_field"].get("shape")
        _bf_hw_hint = ((int(_bf_shape[0]), int(_bf_shape[1]))
                       if _bf_shape and len(_bf_shape) >= 2 else None)

        # Intentional exception to the unified qt_worker.run_task scheme: this is a parallel fan-out with
        # a synchronous join() barrier inside a blocking load (BF + the colors decode in parallel, then
        # both are awaited before the bundle is assembled) — a different shape than a single-fn Task, and
        # it must stay synchronous to the caller. Kept as raw threads on purpose.
        _dec = {}
        # A crop well's bundle carries the whole capture: decode only the well's window of it, so the
        # bright field shown and read is in the same frame as the well's cells (_bundle_bf_window).
        try:
            _bf_roi, _bf_warn = _bundle_bf_window(manifest, _bf_tmp)
        except Exception as _we:                   # an unreadable header: the decode below reports it
            _log.warning("could not read the bundled bright field's size: %s", _we)
            _bf_roi, _bf_warn = None, None
        if _bf_warn:
            bundle["warnings"].append(_bf_warn)
        # ...and each colour's window with it, read the way a never-saved crop well reads its colours
        # (WellSwapDriver._read_fl_colours): the WHOLE colour file, resampled to the parent bright
        # field's size, its illumination model fitted over that whole parent plane, and only then this
        # well's window cut out. Without the parent a colour was checked against the crop's size and
        # refused — or, for a crop whose aspect ratio happened to match the slide's, the whole slide's
        # fluorescence would have been resampled onto the well's cells.
        _fl_crop = None
        if _bf_roi is not None:
            from raman.imaging.image_probe import image_shape as _image_shape
            _fl_crop = {"roi": _bf_roi,
                        "parent_hw": tuple(int(n) for n in _image_shape(_bf_tmp)[:2])}

        def _decode_bf():
            try:
                _dec["bf"] = (_read_bf_arrays(_bf_tmp, roi=_bf_roi) if _bf_roi is not None
                              else _read_bf_arrays(_bf_tmp))
            except Exception as _e:
                _dec["bf_err"] = _e
        _t_bf = _threading.Thread(target=_decode_bf, name="sess-bf-decode")
        _t_bf.start()

        _t_fl = None
        if _fl_plan and _bf_hw_hint is not None:
            def _decode_fl():
                _dec["fl"] = _decode_fl_channels(_fl_plan, _fl_paths, _bf_hw_hint,
                                                 _read_fl_arrays, _read_fl_channel, crop=_fl_crop)
            _t_fl = _threading.Thread(target=_decode_fl, name="sess-fl-decode")
            _t_fl.start()

        # Labels (optional).
        bundle["labels"] = None
        if "labels.npz" in names:
            try:
                with _io.BytesIO(z.read("labels.npz")) as _buf:
                    bundle["labels"] = _np.load(_buf)["labels"]
            except Exception as _e:
                bundle["skipped"].append("labels (segmentation)")
                _log.warning("labels read skipped: %s", _e)
        _pcb(0.35)

        # Nucleus mask (optional).
        bundle["nucleus_mask"] = None
        if "nucleus_mask.npz" in names:
            try:
                with _io.BytesIO(z.read("nucleus_mask.npz")) as _nbuf:
                    bundle["nucleus_mask"] = _np.load(_nbuf)["nucleus_mask"]
            except Exception as _ne:
                bundle["skipped"].append("nucleus mask")
                _log.warning("nucleus_mask read skipped: %s", _ne)
        bundle["nucleus_manual_mask"] = None
        if "nucleus_manual_mask.npz" in names:
            try:
                with _io.BytesIO(z.read("nucleus_manual_mask.npz")) as _mbuf:
                    bundle["nucleus_manual_mask"] = _np.load(
                        _mbuf)["nucleus_manual_mask"]
            except Exception as _me:
                bundle["skipped"].append("hand-drawn nucleus mask")
                _log.warning("nucleus_manual_mask read skipped: %s", _me)

        # Point list + scan: extract to temp files (read on disk later).
        bundle["point_list_path"] = None
        if "point_list.csv" in names:
            _tmpc = _tf.NamedTemporaryFile(delete=False, suffix=".csv", dir=_scr)
            _tmpc.write(z.read("point_list.csv")); _tmpc.close()
            bundle["point_list_path"] = _tmpc.name
        bundle["scan_path"] = None
        if "scan.csv" in names:
            _tmps = _tf.NamedTemporaryFile(delete=False, suffix=".csv", dir=_scr)
            _tmps.write(z.read("scan.csv")); _tmps.close()
            bundle["scan_path"] = _tmps.name
        # The well's exclusions audit trail → extracted into THIS load's scratch, for the apply to install in
        # the well's state (2026-10-21). It used to be written over one working file shared by the whole
        # process — before the load was even applied — and every well opened without a load (never saved,
        # empty, a new experiment, a Discard) kept the previous well's rows and bundled them.
        bundle["exclusions_log_path"] = None
        from raman.core.exclusion_log import FOREIGN_MEMBER as _FOREIGN
        bundle["exclusions_log_foreign_bytes"] = None
        if _FOREIGN in names:
            try:
                bundle["exclusions_log_foreign_bytes"] = z.read(_FOREIGN)
            except Exception as _efe:                # a damaged member costs itself, not the well's open
                bundle["skipped"].append("exclusions log of other wells (moved aside by a repair)")
                _log.warning("moved-aside exclusions log read skipped: %s", _efe)
        if "exclusions_log.csv" in names:
            try:
                bundle["exclusions_log_path"] = _extract_member(z, "exclusions_log.csv", _scr, ".csv")
            except Exception as _ele:
                bundle["skipped"].append("exclusions audit log")
                _log.warning("exclusions log extract skipped: %s", _ele)

        # The well's Results embedding cache → carried for the apply, which MERGES it into the cache file of
        # the well it installs (keyed by this file, results_cache_file). Not written here: the state still
        # holds the previous well, and its file is not this one's. A merge, never an overwrite — the live
        # file holds every UMAP/t-SNE computed since the last save, the 5-30 s fits the cache exists to skip.
        bundle["results_cache_key"] = session_key_for(path)
        bundle["results_emb_bytes"] = None
        if "results_embeddings.npz" in names:
            try:
                bundle["results_emb_bytes"] = z.read("results_embeddings.npz")
            except Exception as _re:
                bundle["skipped"].append("results embedding cache")
                _log.warning("results cache read skipped: %s", _re)

        # Banded Raman data → extract the BUNDLED npz to a temp file so the
        # apply half rehydrates from it (self-contained), regardless of
        # whether the original external npz still exists on disk.
        bundle["band_results_npz_path"] = None
        if "band_results.npz" in names:
            try:
                _tmpbr = _tf.NamedTemporaryFile(delete=False, suffix=".npz", dir=_scr)
                _tmpbr.write(z.read("band_results.npz")); _tmpbr.close()
                bundle["band_results_npz_path"] = _tmpbr.name
            except Exception as _bre:
                bundle["skipped"].append("band results (Raman spectra)")
                _log.warning("band-results extract skipped: %s", _bre)
        _pcb(0.65)

        # Stitched montage (legacy/optional): extract tiles + build plan.
        bundle["stitch"] = None; bundle["stitch_ntiles"] = 0
        if "stitch.json" in names:
            try:
                from raman.imaging import stitch_montage as _sm2
                _sj = _json.loads(z.read("stitch.json"))
                _tdir = _os.path.join(
                    _os.path.dirname(path),
                    _os.path.splitext(_os.path.basename(path))[0] + "_tiles")
                _os.makedirs(_tdir, exist_ok=True)
                _tnames = [n for n in names if n.startswith("tiles/")]
                for _n in _tnames:
                    _dst = _os.path.join(_tdir, _os.path.basename(_n))
                    if not _os.path.exists(_dst):
                        with open(_dst, "wb") as _of:
                            _of.write(z.read(_n))
                _plan2 = _sm2.build_plan(_tdir)
                if _sj.get("positions"):
                    try:
                        _sm2.apply_positions(_plan2, {
                            int(_k): tuple(_v)
                            for _k, _v in _sj["positions"].items()})
                    except Exception as _pe:
                        bundle["skipped"].append("refined positions")
                        _log.warning("refined positions skip: %s", _pe)
                bundle["stitch"] = {
                    "out_dir": _tdir,
                    "overview_factor": (_sj.get("overview_factor")
                                        or _sm2.overview_factor(_plan2)),
                    "um_per_px_full": _sj.get("um_per_px"),
                    "bf_fullres": None, "dapi_fullres": None,
                    "channels": _plan2["channels"],
                    "plan": _plan2,
                    "bf_channel": _sj.get("bf_channel") or _plan2["ref"],
                }
                bundle["stitch_ntiles"] = len(_tnames)
            except Exception as _se:
                bundle["skipped"].append("stitch")
                _log.warning("stitch restore skipped: %s", _se)

        # Full-mosaic segmentation cells (optional).
        bundle["cells"] = None
        if "mosaic_cells.csv" in names:
            try:
                import csv as _csv_mc2
                import json as _json_mc2
                from raman.imaging.nucleus_link import decode as _nucleus_decode
                _mcr = _csv_mc2.DictReader(_io.StringIO(z.read("mosaic_cells.csv").decode()))
                _rows = list(_mcr)
                # Whether this table stores the cell<->nucleus link at all. A table written before
                # 2026-10-02 does not, and the load derives it once from the nucleus mask instead.
                bundle["cells_nucleus_column"] = "nucleus" in (_mcr.fieldnames or ())

                def _row_to_cell(i, r):
                    cell = {
                        "id": int(r["id"]) if r.get("id") else i + 1,
                        "x": float(r["x_px"]), "y": float(r["y_px"]),
                        "area_px": int(float(r["area_px"]))
                        if r.get("area_px") else 0,
                    }
                    _ostr = r.get("outline")
                    if _ostr:
                        try:
                            cell["outline"] = _json_mc2.loads(_ostr)
                        except Exception as _oe:
                            _log.debug("cell %s outline parse skipped: %s", i, _oe)
                    if str(r.get("excluded", "")).strip().lower() in (
                            "true", "1", "yes"):
                        cell["excluded"] = True
                    _rr = (r.get("excl_reason") or "").strip()
                    if _rr:
                        cell["excl_reason"] = _rr
                    _flstr = r.get("fl")
                    if _flstr:
                        try:
                            cell["fl"] = _json_mc2.loads(_flstr)
                        except Exception as _fe:
                            _log.debug("cell %s fl parse skipped: %s", i, _fe)
                    # fl_raw: the always-preserved uncorrected readout. Absent (None) for
                    # pre-fl_raw sessions — DictReader returns None for a missing column, so
                    # older sessions load unchanged.
                    _flrstr = r.get("fl_raw")
                    if _flrstr:
                        try:
                            cell["fl_raw"] = _json_mc2.loads(_flrstr)
                        except Exception as _fre:
                            _log.debug("cell %s fl_raw parse skipped: %s", i, _fre)
                    _prov = (r.get("provenance") or "").strip().lower()
                    cell["provenance"] = (_prov if _prov in
                                          ("auto", "manual") else "auto")
                    # Why the segmenter flagged the cell (nucleus-seeded, 2026-10-02). A flag never excludes;
                    # absent for older sessions (DictReader gives None for a missing column).
                    _flag = (r.get("flag") or "").strip()
                    if _flag:
                        cell["flag"] = _flag
                    # The cell's own nucleus (nucleus_link, 2026-10-02). Absent for a cell with no
                    # nucleus and for every older table; an unreadable record costs that cell its link.
                    _nrec = _nucleus_decode(r.get("nucleus"))
                    if _nrec is not None:
                        cell["nucleus"] = _nrec
                    # The EVIDENCE behind a debris exclusion: the cell's own metrics and the policy
                    # record that judged them. Restored so `debris_exclusion.redecide` can RE-DERIVE
                    # the verdict after a reopen instead of answering "cannot be re-derived" — which
                    # keeps the exclusion (safe) but makes a later scale change unable to revisit it,
                    # and repeats an orange warning on every gate recompute. Absent (None, for a
                    # session saved before these columns) and empty read alike: the cell simply loads
                    # without a record and still fails closed. One unparsable record costs that cell
                    # its evidence, never the whole table.
                    for _dk in ("debris_metrics", "debris_policy"):
                        _ds = r.get(_dk)
                        if _ds:
                            try:
                                cell[_dk] = _json_mc2.loads(_ds)
                            except Exception as _de:
                                _log.debug("cell %s %s parse skipped: %s", i, _dk, _de)
                    return cell
                bundle["cells"] = [_row_to_cell(i, r)
                                   for i, r in enumerate(_rows)]
            except Exception as _ce:
                bundle["skipped"].append("cells")
                _log.warning("cells parse skipped: %s", _ce)
            # A table written before the cell<->nucleus link was stored: the link is derived ONCE per read
            # from this session's own nucleus mask (read above), here on the reading thread (~0.6 ms a cell).
            # That is off the UI thread for an interactive open (a worker reads); the well swap reads
            # synchronously (_load_session_path), so there it is the calling thread — with the rest of the
            # bundle, images included. The derived records are not marked dirty (a load never is), so an
            # old table is re-derived on each reopen until it is saved. A failure costs the link, never
            # the cells.
            if (bundle["cells"] and not bundle.get("cells_nucleus_column")
                    and bundle.get("nucleus_mask") is not None):
                try:
                    from raman.imaging.nucleus_link import link_nuclei as _link_nuclei
                    _link_nuclei(bundle["cells"], bundle["nucleus_mask"])
                    bundle["cells_nucleus_derived"] = True
                except Exception as _le:
                    _log.warning("cell-nucleus link not derived: %s", _le)

        # Gates / region polys / blank spots (small JSON).
        bundle["gates"] = None
        if "fl_gates.json" in names:
            try:
                bundle["gates"] = _json.loads(z.read("fl_gates.json").decode())
            except Exception as _ge:
                bundle["skipped"].append("fl gates")
                _log.warning("fl gates parse skipped: %s", _ge)
        bundle["region_polys"] = None
        if "region_polys.json" in names:
            try:
                bundle["region_polys"] = _json.loads(
                    z.read("region_polys.json").decode())
            except Exception as _rpe:
                bundle["skipped"].append("region polys")
                _log.warning("region polys parse skipped: %s", _rpe)
        bundle["include_polys"] = None
        if "include_polys.json" in names:
            try:
                bundle["include_polys"] = _json.loads(
                    z.read("include_polys.json").decode())
            except Exception as _ipe:
                bundle["skipped"].append("include polys")
                _log.warning("include polys parse skipped: %s", _ipe)
        bundle["blank_px"] = None
        if "blank_px.json" in names:
            try:
                bundle["blank_px"] = [
                    (float(p[0]), float(p[1])) for p in
                    _json.loads(z.read("blank_px.json").decode())]
            except Exception as _bpe:
                bundle["skipped"].append("blank px")
                _log.warning("blank_px parse skipped: %s", _bpe)
        bundle["blank_ids"] = None; bundle["blank_seq"] = None
        if "blank_ids.json" in names:
            try:
                bundle["blank_ids"] = [int(v) for v in
                                       _json.loads(z.read("blank_ids.json").decode())]
            except Exception as _bie:
                bundle["skipped"].append("blank ids")
                _log.warning("blank_ids parse skipped: %s", _bie)
        if "blank_seq.json" in names:
            try:
                bundle["blank_seq"] = int(_json.loads(z.read("blank_seq.json").decode()))
            except Exception as _bse:
                bundle["skipped"].append("blank seq")
                _log.warning("blank_seq parse skipped: %s", _bse)
        bundle["layer_display"] = None
        if "layer_display.json" in names:
            try:
                from raman.core import layer_display as _lds_r
                bundle["layer_display"] = _lds_r.from_json(
                    z.read("layer_display.json").decode())
            except Exception as _lde:
                bundle["skipped"].append("layer display")
                _log.warning("layer_display parse skipped: %s", _lde)
        bundle["nucleus_cell_status"] = None
        if "nucleus_cell_status.json" in names:
            try:
                _ncs = _json.loads(
                    z.read("nucleus_cell_status.json").decode())
                bundle["nucleus_cell_status"] = {int(k): str(v)
                                                 for k, v in _ncs.items()}
            except Exception as _ncse:
                bundle["skipped"].append("nucleus cell status")
                _log.warning("nucleus_cell_status parse skipped: %s", _ncse)
        bundle["scale_bar"] = None
        if "scale_bar.json" in names:
            try:
                from raman.core import scale_bar as _sb_r
                bundle["scale_bar"] = _sb_r.from_json(
                    z.read("scale_bar.json").decode())
            except Exception as _sbe:
                bundle["skipped"].append("scale bar")
                _log.warning("scale_bar parse skipped: %s", _sbe)
        bundle["tsne_animation"] = None
        if "tsne_animation.json" in names:
            try:
                from raman.core import tsne_animation as _tanim
                bundle["tsne_animation"] = _tanim.from_json(z.read("tsne_animation.json").decode())
            except Exception as _te:
                bundle["skipped"].append("tsne_animation")
                _log.warning("tsne_animation parse skipped: %s", _te)
        bundle["cell_spectra_figure"] = None
        if "cell_spectra_figure.json" in names:
            try:
                bundle["cell_spectra_figure"] = _json.loads(
                    z.read("cell_spectra_figure.json").decode())
            except Exception as _cse:
                bundle["skipped"].append("cell_spectra_figure")
                _log.warning("cell_spectra_figure parse skipped: %s", _cse)
        bundle["tsne_gifs_meta"] = []
        if "tsne_gifs.json" in names:
            try:
                bundle["tsne_gifs_meta"] = _json.loads(z.read("tsne_gifs.json").decode())
            except Exception as _ge:
                bundle["skipped"].append("tsne_gifs")
                _log.warning("tsne_gifs manifest parse skipped: %s", _ge)

        # Cross-session re-acquisition: per-round session list, per-round backgrounds, and the
        # append-only calibration records. All optional — absent → empty defaults (legacy loads).
        bundle["acquisition_sessions"] = []
        if "acquisition_sessions.json" in names:
            try:
                bundle["acquisition_sessions"] = _json.loads(
                    z.read("acquisition_sessions.json").decode())
            except Exception as _ase:
                bundle["skipped"].append("acquisition sessions")
                _log.warning("acquisition_sessions parse skipped: %s", _ase)
            # A duplicate round id is a FILE inconsistency, not a parse problem: let it raise out of
            # the load rather than be swallowed as a "skipped" section above. Loading with a duplicate
            # would silently make storage-time ordering depend on list order.
            validate_acquisition_sessions(bundle["acquisition_sessions"])
        bundle["calibration_records"] = []
        if "calibration_records.json" in names:
            try:
                bundle["calibration_records"] = _json.loads(
                    z.read("calibration_records.json").decode())
            except Exception as _cre:
                bundle["skipped"].append("calibration records")
                _log.warning("calibration_records parse skipped: %s", _cre)
        bundle["round_backgrounds"] = {}
        if "round_backgrounds.npz" in names:
            try:
                with _io.BytesIO(z.read("round_backgrounds.npz")) as _rbbuf:
                    _rbd = _np.load(_rbbuf)
                    _rb_ids = [str(x) for x in _rbd["_ids"]]
                    bundle["round_backgrounds"] = {
                        _rid: _np.asarray(_rbd[f"bg_{_i}"], dtype=float)
                        for _i, _rid in enumerate(_rb_ids)}
            except Exception as _rbe:
                bundle["skipped"].append("round backgrounds")
                _log.warning("round_backgrounds read skipped: %s", _rbe)

        # Frozen-labels invariant (Task 1.7): a COMMITTED well (a real acquisition-session list) must
        # present labels whose hash matches the one stamped at save. A mismatch means the masks/IDs
        # were re-segmented after cells were measured — every round_id↔cell binding is now unreliable
        # and prior spectra would be orphaned — so REFUSE the load. Legacy wells (no session list) keep
        # today's permissive behaviour, so old sessions still open.
        _committed = bool(bundle["acquisition_sessions"])
        _stored_lh = manifest.get("labels_sha256")
        if _committed and _stored_lh and bundle["labels"] is not None:
            _cur_lh = labels_sha256(bundle["labels"])
            if _cur_lh != _stored_lh:
                from raman.session.raman_dataset import DataModelError
                raise DataModelError(
                    "segmentation labels changed since this committed well was saved "
                    f"(stored {_stored_lh[:12]}…, current {_cur_lh[:12]}…): the cell "
                    "masks/IDs are frozen after acquisition — re-segmentation would orphan measured "
                    "spectra")

        # ---- Join the parallel image decodes + finalize the bundle ----
        _pcb(0.85)
        _t_bf.join()
        if "bf_err" in _dec:
            raise _dec["bf_err"]          # BF is required → propagate
        bundle["bf"] = _dec["bf"]
        if _kept["bf"] is not None and isinstance(bundle["bf"], dict):
            bundle["bf"]["shared"] = _kept["bf"]      # what a later Save writes back as the reference

        if _t_fl is not None:
            _t_fl.join()
        elif _fl_plan:
            # No manifest shape to seed bf_hw → decode the colors now that the BF is done.
            try:
                _hw = (int(bundle["bf"]["img"].shape[0]),
                       int(bundle["bf"]["img"].shape[1]))
                _dec["fl"] = _decode_fl_channels(_fl_plan, _fl_paths, _hw,
                                                 _read_fl_arrays, _read_fl_channel)
            except Exception as _e:
                _dec["fl"] = {_pe["stored_as"]: (None, f"{type(_e).__name__}: {_e}")
                              for _pe in _fl_plan}
        _assemble_fl_bundle(bundle, manifest, _fl_is_v4, _fl_v4_entries,
                            {**(_dec.get("fl") or {}), **_fl_unextracted}, names, extracted=_fl_paths,
                            kept=_kept["fl"])
    _pcb(1.0)
    return bundle
