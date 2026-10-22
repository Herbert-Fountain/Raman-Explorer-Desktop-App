"""experiment_store.py — the experiment FOLDER on disk. Pure: no Qt, no session_io, no arrays.

An experiment is a self-contained, movable folder (multi-well design §4)::

    Dox dose-response #3.rexp/
    ├── experiment.json      the index — small, fast to read, the DISPLAY authority
    ├── wells/A1.zip         a normal session bundle, today's exact format
    ├── views/A1.npz         the cross-well comparison record
    └── captures/<id>/       a slide's image files, kept ONCE for every well cut from it

This module is the piece whose absence pinned the app to a single well: with the plate map serialised
*inside* one session's ``.zip``, an experiment could not reference sibling wells, so only the loaded
session could ever be a well. The index is that missing container.

**Why a folder of bundles and not one archive.** Each well bundle is written and read by the existing
single-session path unchanged, so save/load/swap reuse it verbatim; saving one well never rewrites the
other 23 (they run ~1.6 GB each); and a well stays independently openable and shareable — with one
exception since 2026-09-21: a well cut from a slide by Save Slide Wells REFERENCES the slide's image in
``captures/`` instead of carrying a copy (:mod:`raman.session.shared_capture`; the culture array's 15
wells held 11.6 GB of embedded bright field alone, and now hold 1.5 MB beside one 1.8 GB copy of its
bright field and Blue), so it opens only inside its experiment folder, and says so when it cannot find
its image. A File > Save As out of the experiment embeds the
image again, so that copy stands alone.

**Movability.** Everything internal (``bundle``, ``view``, and a capture's kept ``copy``) is stored
RELATIVE with forward slashes and resolved against the folder on load, so the folder can be renamed,
copied or moved between machines. Image ``source`` paths are the deliberate exception — they point
outside the folder, so they stay absolute (a well whose tiff has moved is reported, never silently
blank).

**The cached fact.** Painting a 24-well plate must not open 24 zips, so the expensive question — does
this well's bundle actually hold spectra? — is cached in the index next to a ``stamp`` of the bundle's
``(mtime, size)``. If the bundle changed underneath, the cache is dropped to *undetermined* rather
than trusted: the index is the display authority, and a stale cache would paint a lying plate.

Note that the index stores ``has_spectra`` (a FACT) rather than a derived ``status`` string. Storing
the derived value beside the facts it is derived from invites the two to disagree; ``well_status()``
computes it on demand from the handle instead.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re

from raman.core.app_logging import get_logger as _get_logger
from raman.session.experiment import (
    Experiment,
    WellHandle,
    new_experiment,
    normalize_gate,
    plate_well_ids,
    well_status,
)
from raman.session.plate_layout import layout_from_dict, layout_to_dict
from raman.session.timeline import timeline_from_dict, timeline_to_dict

_logger = _get_logger("experiment_store")

#: The index filename inside an experiment folder.
INDEX_NAME = "experiment.json"
#: Suffix of the half-built copy a Save As assembles beside its destination before publishing it. A folder
#: with this suffix is never an experiment, even when it already holds an index (the root files are
#: copied first), so the Open picker hides it and :mod:`raman.app.open_target` refuses it.
PARTIAL_SUFFIX = ".part"
#: Sub-folders the store owns.
WELLS_DIR = "wells"
VIEWS_DIR = "views"
#: Where each SLIDE's whole session is kept: ``slides/<capture id>.zip`` (see :func:`slide_path_for`).
SLIDES_DIR = "slides"
#: The index schema. A NEWER schema is refused rather than guessed at — a partially-understood index
#: could mis-attribute a bundle to the wrong well, which silently mixes two samples' cells.
#: Per-colour captures (2026-09-14) did NOT bump it: a capture's optional ``fl_channels`` map is
#: additive, the legacy single ``fl`` path is still written, and an earlier build that ignores the map
#: opens that one real file of the same capture. Pinned by
#: test_a_captures_colour_map_round_trips_and_an_older_reader_still_finds_one_file. The per-colour
#: ``fl_collapse`` rule map beside it is additive in the same way: a record without it reads every
#: colour file by its plane rule, which is what the build that wrote such a record did. Pinned by
#: test_capture_keeps_each_colours_collapse_rule.test_the_rules_round_trip_through_the_experiment_index.
#: The ``slides`` map (2026-09-22: each slide's whole session, saved by the floppy) did NOT bump it
#: either, deliberately: a bump makes every older build REFUSE the whole experiment, wells and all, to
#: protect a key it would merely not show. An older build that rewrites the index drops the key, and
#: :func:`sync_slides` rebuilds each entry from ``slides/*.zip`` on disk on the next open, so nothing
#: is lost that the folder does not still hold.
#: The ``plate`` key (2026-10-22: each experiment's own well grid, ``{"rows", "cols"}``) did NOT bump it
#: either, and for the same reason. It is written only for a grid that is not 4 x 6, so every index that
#: exists today is rewritten exactly as before. An older build opens a 6 x 3 experiment whose wells all lie
#: inside A1..D6 as a 24-well plate, and its next index write drops the key (no well is lost; the grid is
#: set again with Layout … Change). An experiment that names E1 or A10 is refused whole by an older build,
#: which is what it already did with any id outside A1..D6. Pinned by test_experiment_store_layout.
SCHEMA_VERSION = 1


# ---- canonical locations -------------------------------------------------------------------------

def index_path(folder: str) -> str:
    return os.path.join(str(folder), INDEX_NAME)


def bundle_path_for(exp: "Experiment", well_id: str) -> str:
    """Where well ``well_id``'s session bundle belongs inside its experiment folder."""
    return os.path.join(_require_folder(exp), WELLS_DIR, f"{well_id}.zip")


def slide_path_for(exp: "Experiment", capture_id: str) -> str:
    """Where the whole session of the slide whose bright field is capture ``capture_id`` is kept.

    Named from the IMAGE CONTENT (the capture id is the bright field's SHA-256), never from
    ``session_path`` — that survives a new bright field being loaded, so a name taken from it could
    file one slide's session under another's."""
    cap = str(capture_id)
    if not re.match(r"^cap_[0-9a-f]{16}$", cap):
        raise ValueError(f"not a capture id: {capture_id!r}")
    return os.path.join(_require_folder(exp), SLIDES_DIR, f"{cap}.zip")


def in_slides_folder(path) -> bool:
    """Is ``path`` inside an experiment's ``slides`` folder (the folder beside an ``experiment.json``)?

    A slide file there is written only by the floppy, which names it from the image, keeps the images
    referenced rather than embedded, and refuses to replace work that is not on screen. An ordinary
    Save / Save As aimed there would bypass all three, so the session save asks where else to put it."""
    if not path:
        return False
    where = os.path.dirname(os.path.abspath(str(path)))
    return (os.path.normcase(os.path.basename(where)) == os.path.normcase(SLIDES_DIR)
            and os.path.isfile(index_path(os.path.dirname(where))))


def view_path_for(exp: "Experiment", well_id: str) -> str:
    """Where well ``well_id``'s cross-well comparison record belongs."""
    return os.path.join(_require_folder(exp), VIEWS_DIR, f"{well_id}.npz")


def _require_folder(exp: "Experiment") -> str:
    if not exp.folder:
        raise ValueError("this experiment has no folder — create or load it through experiment_store")
    return str(exp.folder)


# ---- create ---------------------------------------------------------------------------------------

def create_experiment(folder: str, name: str = "", experiment_id: str | None = None,
                      layout=None) -> "Experiment":
    """Lay out a NEW experiment folder and write its initial index, on ``layout`` (4 x 6 when not given;
    File ▸ New Experiment passes ``plate_layout.NEW_EXPERIMENT_LAYOUT``).

    Refuses to overwrite an existing experiment: the index is the only record of which bundle belongs
    to which well, so clobbering it would orphan every well in the folder.
    """
    folder = str(folder)
    if os.path.exists(index_path(folder)):
        raise FileExistsError(f"{folder!r} already contains an experiment ({INDEX_NAME})")
    os.makedirs(os.path.join(folder, WELLS_DIR), exist_ok=True)
    os.makedirs(os.path.join(folder, VIEWS_DIR), exist_ok=True)
    # Coerced: the panel puts this straight into a QLabel, which raises on a non-string. A caller
    # handing in a prompt's (text, ok) tuple must not be able to crash the window it opens.
    exp = new_experiment(name=str(name or ""), experiment_id=experiment_id, layout=layout)
    exp.folder = folder
    write_index(exp)
    return exp


def fork_experiment(folder: str, name: str = "") -> "Experiment":
    """Make the experiment at ``folder`` — a just-finished COPY of another (File ▸ Save As) — a new
    record of its own: a fresh ``experiment_id``, ``derived_from`` = the source's id, and the name the
    operator typed (the folder they just named IS the name). Written to disk and returned.

    A new id alone would be the opposite mistake to a shared one: two copies of one plate counted as
    independent replicates. The link is what lets a pooled analysis treat them as one. A copy made in
    Windows Explorer never comes through here; it is the same experiment, moved or handed over.
    """
    exp = sync_wells(load_experiment(folder))
    exp.derived_from = exp.experiment_id or None
    exp.experiment_id = new_experiment().experiment_id
    exp.name = str(name or exp.name)
    write_index(exp)
    return exp


# ---- write ----------------------------------------------------------------------------------------

def _relativize(folder: str, path: str | None) -> str | None:
    """An internal path as a folder-relative, forward-slashed string; ``None`` passes through. A path
    that escapes the folder is kept ABSOLUTE rather than turned into a ``../..`` chain, which would
    break the moment the folder moved — the thing relative paths exist to survive."""
    if not path:
        return None
    try:
        rel = os.path.relpath(str(path), folder)
    except ValueError:                      # different drive on Windows — no relative form exists
        return str(path)
    if rel.startswith(os.pardir):
        return str(path)
    return rel.replace(os.sep, "/")


def _well_entry(folder: str, h: "WellHandle") -> dict:
    entry = {
        "metadata": dict(h.metadata or {}),
        "source": dict(h.source or {}),
        "bundle": _relativize(folder, h.bundle_path),
        "view": _relativize(folder, h.view_path),
        "has_spectra": h.has_spectra,
        # The stamp the fact was PROBED against, never the file's stamp now. Stamping the file as it
        # is now beside a fact read from an older version of it paired "no spectra" with the bundle
        # that has them, and a reopened experiment trusted that pair — a measured well read as
        # unmeasured, and nothing then protected it from a re-cut. A fact with no probed stamp is
        # written without one, so the next open probes the file again.
        "stamp": h.bundle_stamp if h.has_spectra is not None else _stamp(h.bundle_path),
        # The measured area (raman.session.well_area), with the stamp of the bundle it was read from.
        "well_area": dict(h.well_area) if h.well_area else None,
    }
    return {k: v for k, v in entry.items() if v not in (None, {}, )}


def index_dict(exp: "Experiment") -> dict:
    """The JSON-friendly index for ``exp``. Split out from :func:`write_index` so the exact serialised
    shape is testable without touching the filesystem."""
    folder = _require_folder(exp)
    out = {
        "schema": SCHEMA_VERSION,
        "experiment_id": exp.experiment_id,
        "name": exp.name,
        "plate_meta": dict(exp.plate_meta or {}),
        # The time course: numbered days, their real dates, and the events on them. Written even when
        # empty, so an experiment that genuinely has none says so rather than leaving a reader to
        # wonder whether the key was lost. Dates go out ISO — see raman.session.timeline.
        "timeline": timeline_to_dict(exp.timeline),
        "captures": {c: dict(v or {}) for c, v in (exp.captures or {}).items()},
        "wells": {wid: _well_entry(folder, h) for wid, h in exp.wells.items()},
    }
    # Each slide's whole session (``slides/<capture id>.zip``), written only once there is one, so an
    # experiment with no slide keeps exactly the index it always had. The file is folder-relative.
    slides = {c: dict(v or {}, file=_relativize(folder, (v or {}).get("file")))
              for c, v in (getattr(exp, "slides", None) or {}).items()}
    if slides:
        out["slides"] = slides
    # The plate-wide fluorescence gate, written only once one has been APPLIED. An index is rewritten
    # on every switch into Experiment mode, so a gate written unconditionally would put the shipped
    # default into the file of every experiment whose Gate and Counts tab was never opened — and a
    # reader could not tell that from a threshold the operator chose. Absence is honest and is the
    # state every experiment starts in; presence means somebody set it (Experiment.gate_is_set).
    if exp.gate_is_set():
        out["gate"] = exp.gate_settings()
    # Only a Save As fork has one, so every other experiment keeps exactly the index it always had.
    if exp.derived_from:
        out["derived_from"] = str(exp.derived_from)
    # The well grid, written only when it is not 4 x 6 — what an index without one means (SCHEMA_VERSION).
    plate = layout_to_dict(exp.layout)
    if plate is not None:
        out["plate"] = plate
    return out


def write_index(exp: "Experiment") -> str:
    """Write ``exp``'s index into its folder and return the path.

    Written to a temporary file and then replaced atomically: the index is the only record of which
    bundle belongs to which well, so a half-written one would orphan the whole experiment. On Windows
    ``os.replace`` is atomic for an existing destination, which is the case that matters (a rewrite).
    """
    folder = _require_folder(exp)
    os.makedirs(os.path.join(folder, WELLS_DIR), exist_ok=True)
    os.makedirs(os.path.join(folder, VIEWS_DIR), exist_ok=True)
    dest = index_path(folder)
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(index_dict(exp), fh, indent=2, sort_keys=False)
    os.replace(tmp, dest)
    return dest


# ---- the cached-fact stamp -------------------------------------------------------------------------

def _stamp(path: str | None) -> dict | None:
    """``{'mtime', 'size'}`` for a bundle, or ``None`` when there is no readable file. Cheap (one
    ``stat``) — this is what keeps plate painting from opening 24 zips."""
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    return {"mtime": int(st.st_mtime), "size": int(st.st_size)}


#: Manifest keys whose presence means the bundle holds Raman. ``measured_ids`` is the direct record of
#: which cells were measured; ``bands_collected`` covers a partially-merged acquisition; ``band_results``
#: is the analysis payload itself. The app's own session writer keeps the first two inside
#: ``manifest["display"]``, so both levels are read.
_SPECTRA_KEYS = ("measured_ids", "bands_collected", "band_results")
#: Zip members whose presence means the bundle holds Raman: the collected spectra themselves, and the
#: committed acquisition rounds.
_SPECTRA_MEMBERS = ("band_results.npz", "acquisition_sessions.json")


def bundle_has_spectra(bundle_path: str):
    """Does this session bundle actually hold Raman? ``True`` / ``False`` / ``None`` (undetermined).

    Reads only ``manifest.json`` — a small member — so probing a well does not decompress its mosaic.

    ``None`` is returned for a missing or unreadable bundle and is NOT the same claim as ``False``:
    ``False`` asserts "this well holds no Raman", which the store cannot know from a file it could not
    open. Keeping them distinct is what stops an unreadable bundle from being reported to the operator
    as an unmeasured well.
    """
    import json as _json
    import zipfile
    try:
        with zipfile.ZipFile(bundle_path) as z:
            manifest = _json.loads(z.read("manifest.json"))
            names = set(z.namelist())
    except Exception:
        _logger.debug("could not probe %r for spectra", bundle_path, exc_info=True)
        return None
    if not isinstance(manifest, dict):
        return None
    # Until 2026-09-22 only the TOP level was read, and the app writes measured_ids and bands_collected
    # under "display" and the spectra as a member — so no bundle this build saved could ever read as
    # measured, and a slide re-cut overwrote measured wells without a word.
    display = manifest.get("display") if isinstance(manifest.get("display"), dict) else {}
    return bool(any(manifest.get(k) for k in _SPECTRA_KEYS)
                or any(display.get(k) for k in _SPECTRA_KEYS)
                or any(m in names for m in _SPECTRA_MEMBERS))


#: The state key whose presence means Raman came back FOR THE IMAGE ON SCREEN. A sibling of
#: :data:`_SPECTRA_KEYS` — the same question asked of the live session instead of a saved bundle — and
#: deliberately the same name, so the two predicates stay recognisable as a pair.
_STATE_RAMAN_KEY = "measured_ids"


def slide_has_raman(state) -> bool:
    """Has Raman been collected ON THE IMAGE ON SCREEN (the whole slide, not a well's bundle)?

    Herb, 2026-09-22, after a floppy press filed a not-yet-calibrated culture array as 15 separate
    wells: "we dont split into wells until after the Raman data has been collected … so that I can do
    calibration on a single image rather than individual wells." The stage calibration is one landmark
    fit over the whole slide; a cut well is its own session with its own calibration, so cutting before
    acquisition turns one registration into fifteen. This is the one predicate that decides it, read by
    the floppy (:mod:`raman.app.floppy_save`) and by the Save Slide Wells question
    (``targeting_slide_regions._on_save_slide_wells``).

    **The safety direction is the opposite of** :func:`bundle_has_spectra`'s. There, "cannot tell" must
    read as "holds Raman" so a protected bundle is never overwritten. Here "has Raman" is what PERMITS
    the cut, so the conservative answer is ``False``: a false positive cuts a slide the operator did not
    want cut, while a false negative only means they press Save Slide Wells themselves — the designed
    escape hatch. So this asks for POSITIVE evidence, and for evidence about THIS IMAGE.

    Which is why it counts ``measured_ids`` — the record of which cells were measured — and nothing
    else. A session holds four records of a collection, and the first version of this predicate counted
    all four. But only ``measured_ids`` is cleared when a new bright field is loaded
    (``targeting_display._apply_bf_loaded``): ``bands_collected``, ``band_results`` and
    ``acquisition_sessions`` survive it deliberately, because an appended acquisition round keeps them
    across the re-mounted sample's NEW bright field and they are the audit trail of the round before.
    Counting them therefore reproduced Herb's own bug one image later: after any well or slide that held
    Raman, the next culture array loaded in the same app run read as "measured", and one floppy press
    filed it as separate wells with empty landmark rows, asking nothing. Clearing them on a bright-field
    load instead would destroy a multi-round session's record, so the predicate is narrowed rather than
    the state widened. Pinned by ``raman.app.test_wells_are_cut_after_raman`` section 2b.

    Nothing honest is lost by reading one record: every path that brings spectra back writes
    ``measured_ids`` — the per-band import unions it for every point it reads (and only then adds
    ``bands_collected``), the area-scan coverage load sets it, an appended round clears
    ``bands_collected`` but keeps it, and a reopened session restores it from
    ``manifest["display"]["measured_ids"]``. Tested for TRUTH, so the ``None`` and the empty set that
    every unmeasured slide holds both read ``False``.

    NOT counted for a second reason, because they mean "targets went out" rather than "spectra came
    back": ``bands_exported``, ``point_list_path``, ``band_plan``, ``blank_px``.
    """
    return bool((state or {}).get(_STATE_RAMAN_KEY))


def recheck_spectra(exp: "Experiment", well_ids) -> dict:
    """Re-probe each named well's bundle ON DISK, ignoring every cached fact, and return
    ``{well_id: reason}`` for the wells that must not be overwritten.

    For the one write that destroys what a bundle holds — re-cutting a slide's wells — a cache is not
    good enough: the index's fact can predate a save, and the in-memory handle is never told when a
    session save lands in its bundle. A bundle that holds Raman is protected; so is one that exists
    but cannot be read, because "could not tell" must never be treated as "nothing to lose".
    """
    folder = _require_folder(exp)
    kept = {}
    for well_id in well_ids:
        h = exp.wells.get(well_id)
        canonical = os.path.join(folder, WELLS_DIR, f"{well_id}.zip")
        path = (h.bundle_path if h is not None and h.bundle_path
                else canonical if os.path.isfile(canonical) else None)
        if not path:
            continue
        h = exp.ensure_well(well_id)
        h.bundle_path = path
        h.bundle_stamp = _stamp(path)
        h.has_spectra = globals()["bundle_has_spectra"](path) if h.bundle_stamp else None
        h.status = well_status(h)
        if h.has_spectra:
            kept[well_id] = ("it holds Raman measurements, and cutting it again from the slide "
                             "would replace them")
        elif h.has_spectra is None:
            kept[well_id] = ("its saved file could not be read, so it cannot be told what cutting "
                             "it again would replace")
    return kept


def cut_capture_of(manifest):
    """The capture a well bundle is an UNTOUCHED cut of — exactly what Save Slide Wells wrote — or
    ``None`` when the bundle holds anything else (a session save, a well's own image).

    A cut stamps ``slide_cut: {"capture": id}`` (:func:`raman.session.slide_bundle.
    build_well_bundle_manifest`); a session save builds its own manifest and never carries it. A cut
    written before that stamp (2026-09-22) is still recognised by the two things only a cut writes: an
    empty ``created`` and no ``display.measured_ids`` (every session save writes both), with the
    capture read from its shared bright-field reference.
    """
    if not isinstance(manifest, dict):
        return None
    mark = manifest.get("slide_cut")
    if isinstance(mark, dict) and mark.get("capture"):
        return str(mark["capture"])
    display = manifest.get("display") if isinstance(manifest.get("display"), dict) else {}
    shared = (manifest.get("bright_field") or {}).get("shared") if isinstance(
        manifest.get("bright_field"), dict) else None
    if (mark is None and manifest.get("created") == "" and "measured_ids" not in display
            and "measured_ids" not in manifest and isinstance(shared, dict) and shared.get("capture")):
        return str(shared["capture"])
    return None


def _read_manifest(bundle_path):
    import json as _json
    import zipfile
    try:
        with zipfile.ZipFile(bundle_path) as z:
            return _json.loads(z.read("manifest.json"))
    except Exception:
        _logger.debug("could not read the manifest of %r", bundle_path, exc_info=True)
        return None


def recheck_before_cut(exp: "Experiment", well_ids, capture_id: str) -> dict:
    """``{well_id: reason}`` for every named well that cutting ``capture_id`` into must NOT touch.

    A re-cut replaces a well's bundle, view record and source with the slide's crop, so it is allowed
    only where that loses nothing: a well with nothing saved yet, or one whose bundle is still exactly
    the cut of THIS capture. Everything else is left as it was, and the reason says why:

    * it holds Raman, or its bundle cannot be read (:func:`recheck_spectra`, re-probed on disk);
    * it was cut from a DIFFERENT slide (its source, or its bundle's cut stamp, names another capture)
      — Find Wells names a second slide's circles A1, A2 … by grid position, the names the first
      slide's wells already have;
    * it was opened and saved on its own since the cut (exclusions, gates, an exported point list —
      work the slide does not have);
    * it holds its own whole image, not a part of any slide.
    """
    kept = recheck_spectra(exp, well_ids)
    for well_id in well_ids:
        if well_id in kept:
            continue
        h = exp.wells.get(well_id)
        src = (getattr(h, "source", None) or {}) if h is not None else {}
        src_cap = src.get("capture") if src.get("kind") == "crop" else None
        if src_cap and str(src_cap) != str(capture_id):
            kept[well_id] = ("it was cut from a different slide, and cutting this slide into it "
                             "would replace that slide's cells")
            continue
        path = getattr(h, "bundle_path", None) if h is not None else None
        if not path or not os.path.isfile(path):
            continue
        cut = cut_capture_of(_read_manifest(path))
        if cut == str(capture_id):
            continue
        if cut is not None:
            kept[well_id] = ("it was cut from a different slide, and cutting this slide into it "
                             "would replace that slide's cells")
        elif src_cap:
            kept[well_id] = ("it was opened and saved on its own since it was cut from the slide, "
                             "and cutting it again would replace what was saved there")
        else:
            kept[well_id] = ("it holds its own image, not a part of this slide, and cutting the "
                             "slide into it would replace that image and its cells")
    return kept


def sync_wells(exp: "Experiment") -> "Experiment":
    """Adopt any well bundle that has appeared in the folder, and refresh the cached spectra fact.

    Saving a well writes ``wells/<id>.zip`` through the ordinary session save; this is where the index
    notices, rather than hooking into the save path. A bundle is re-probed only when it is new or its
    ``(mtime, size)`` changed — probing opens the file, and a 24-well plate must not re-open every
    bundle on every index write.
    """
    folder = _require_folder(exp)
    # The experiment's OWN grid. A wells/<id>.zip outside it can only have been copied in by hand (a grid
    # change is refused while one exists), and adopting it would put a well on the plate it cannot draw.
    for well_id in plate_well_ids(exp):
        canonical = os.path.join(folder, WELLS_DIR, f"{well_id}.zip")
        if not os.path.isfile(canonical):
            continue
        h = exp.ensure_well(well_id)
        if not h.bundle_path:
            h.bundle_path = canonical
        now = _stamp(h.bundle_path)
        if h.has_spectra is None or now != h.bundle_stamp:
            # Module-level lookup (not a captured local) so the probe stays patchable in tests.
            h.has_spectra = globals()["bundle_has_spectra"](h.bundle_path)
            h.bundle_stamp = now
        if h.well_area is None or h.well_area.get("stamp") != now:
            # The measured area, read once per saved version of the bundle (raman.session.well_area).
            from raman.session.well_area import probe_well_area
            h.well_area = probe_well_area(h.bundle_path, well_id)
        h.status = well_status(h)
    # The PIXEL SIZE each capture was measured at, refreshed from the wells cut from it. This is the path
    # that matters for it: A5's landmark fit was placed after the slide was cut, INSIDE the well, so
    # nothing Save Slide Wells wrote could carry it — the fit reaches its capture when the operator comes
    # back to the plate. Stamp-guarded per well exactly like has_spectra above, and a cached FACT with one
    # ultimate source (a well bundle's own paired landmarks), never a new authority
    # (raman.session.capture_scale).
    from raman.session import capture_scale as _cap_scale
    _cap_scale.sync_capture_fits(exp)
    return sync_slides(exp)


def sync_slides(exp: "Experiment") -> "Experiment":
    """Adopt every slide session on disk (``slides/cap_<16 hex>.zip``) the index does not list yet.

    The disk is the record of which slides exist: an older build that rewrites the index drops its
    ``slides`` key (it does not know it), and this puts each entry back from the file.

    An entry whose file is NOT here is kept (Herb, 2026-10-19: never drop an entry because its file is
    missing). It used to be dropped, and the next index write made that permanent — the slide's
    ``bf_source``, colour sources and wells list were the only record of where it was acquired, and a file
    copied back later returned as ``{file, saved}`` alone. Opening such a slide is refused by name
    (``slide_files.open_slide``), and :func:`missing_files` says it is missing."""
    folder = _require_folder(exp)
    slides = dict(getattr(exp, "slides", None) or {})
    where = os.path.join(folder, SLIDES_DIR)
    names = sorted(os.listdir(where)) if os.path.isdir(where) else []
    for name in names:
        cap, ext = os.path.splitext(name)
        if ext.lower() != ".zip" or not re.match(r"^cap_[0-9a-f]{16}$", cap) or cap in slides:
            continue
        path = os.path.join(where, name)
        saved = _dt.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds")
        slides[cap] = {"file": path, "saved": saved}
    exp.slides = {c: v for c, v in slides.items() if (v or {}).get("file")}
    return exp


def _cached_has_spectra(entry: dict, bundle_abs: str | None):
    """The cached ``has_spectra`` **only if** the bundle still matches the stamp it was recorded
    against; ``None`` (undetermined) when the bundle is present but CHANGED, so the caller recomputes
    rather than displaying a stale answer.

    A bundle that is NOT here (a partial copy, an unplugged drive) keeps the fact recorded for it
    (2026-10-19): the plate keeps its colour — an imaged well stays imaged, an acquired one stays protected
    as acquired — and the fact survives the index rewrite every open makes. It is not re-asserted as fresh:
    the stamp it was recorded against goes back out unchanged, so a bundle that returns changed is
    re-probed."""
    cached = entry.get("has_spectra")
    if cached is None or not bundle_abs:
        return None
    now = _stamp(bundle_abs)
    if now is None:                                   # not on this PC: keep what was recorded
        return cached
    return cached if now == entry.get("stamp") else None


def _cached_well_area(entry: dict, bundle_abs: str | None):
    """The recorded measured area while the bundle still matches the stamp it was read against; None (so
    :func:`sync_wells` reads it again) when the bundle changed. A bundle not on this PC keeps the record,
    as :func:`_cached_has_spectra` does."""
    fact = entry.get("well_area")
    if not isinstance(fact, dict) or not bundle_abs:
        return None
    now = _stamp(bundle_abs)
    if now is None:
        return dict(fact)
    return dict(fact) if fact.get("stamp") == now else None


def missing_files(exp: "Experiment") -> list[str]:
    """What this experiment names that is not on this PC, one short item each, in a fixed order: every well
    whose bundle is missing, every slide whose session file is missing, every capture whose kept image
    (``captures/<id>/…``) is missing. Stat only — nothing is opened. Folder-relative paths in the text.

    Said once when the experiment is opened (Herb, 2026-10-19), so a broken copy cannot look whole."""
    folder = getattr(exp, "folder", None)
    out = []
    for wid, h in exp.wells.items():
        path = getattr(h, "bundle_path", None)
        if path and not os.path.isfile(str(path)):
            shown = _relativize(folder, path) if folder else path
            out.append(f"well {wid} ({shown})")
    for cap, rec in (getattr(exp, "slides", None) or {}).items():
        path = (rec or {}).get("file")
        if path and not os.path.isfile(str(path)):
            out.append(f"slide {(rec or {}).get('bf_name') or cap}")
    for cap, rec in (exp.captures or {}).items():
        copy = (rec or {}).get("copy") or {}
        refs = [copy.get("bf")] + list((copy.get("fl_channels") or {}).values())
        paths = [r.get("path") for r in refs if isinstance(r, dict) and r.get("path")]
        if folder and any(not os.path.isfile(os.path.join(folder, *str(p).split("/"))) for p in paths):
            out.append(f"kept image of capture {cap}")
    return out


# ---- load -------------------------------------------------------------------------------------------

def load_experiment(folder: str) -> "Experiment":
    """Read an experiment folder into a live :class:`Experiment`.

    Internal references are resolved back to absolute paths against ``folder`` (so a moved folder just
    works); the cached spectra fact is stamp-validated per well.
    """
    folder = str(folder)
    path = index_path(folder)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"no {INDEX_NAME} in {folder!r} — not an experiment folder")
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)

    schema = int(raw.get("schema") or 0)
    if schema > SCHEMA_VERSION:
        raise ValueError(
            f"{path!r} has schema {schema}, newer than this build understands ({SCHEMA_VERSION}) — "
            f"refusing to guess at it")

    # An index with no id used to load as "" and be written back as "", so every such experiment shared
    # the empty id. It gets a fresh one here, kept by the next index write (2026-10-19).
    exp = Experiment(experiment_id=str(raw.get("experiment_id") or "") or new_experiment().experiment_id,
                     name=str(raw.get("name") or ""),
                     derived_from=str(raw["derived_from"]) if raw.get("derived_from") else None)
    exp.folder = folder
    # The grid FIRST: every well id below is checked against it. A grid that cannot be read is refused
    # rather than drawn as 4 x 6, which would put the wells in places they were never named for.
    try:
        exp.layout = layout_from_dict(raw.get("plate"))
    except ValueError as exc:
        raise ValueError(f"{path!r}: {exc}") from None
    exp.plate_meta = dict(raw.get("plate_meta") or {})
    # Assigned on BOTH branches, and it falls back per field: an index with no "gate" at all (written
    # before the gate was persisted, or by an operator who never opened the tab) opens with no gate,
    # which reads as the default and is not written back out; an index that HAS one gets it back
    # exactly, a threshold of 0.0 included. Guarding the whole assignment with `if raw.get("gate"):`
    # would be the carryover bug in a new place — see normalize_gate.
    _stored_gate = raw.get("gate")
    exp.gate = None if _stored_gate is None else normalize_gate(_stored_gate)
    # The time course, restored unconditionally. An index written before this key existed has no
    # "timeline" and opens with an empty one — that is the backward-compatibility floor, and it must
    # not be a special case that a truthiness guard could skip.
    exp.timeline = timeline_from_dict(raw.get("timeline"))
    # Named well-groups were removed 2026-07-27; an index written before that still carries the key.
    # A group with VALUES is reported, because those values used to cascade to its member wells and
    # now do not — a silent drop would change resolved metadata with nothing to point at.
    _stale = {n: g for n, g in (raw.get("groups") or {}).items() if (g or {}).get("metadata")}
    if _stale:
        _logger.warning(
            "%s carries %d named well-group(s) with values (%s). Groups were removed; those values "
            "no longer apply to their member wells — re-enter them on the wells, or as a plate "
            "default.", folder, len(_stale), ", ".join(sorted(_stale)))
    exp.captures = {c: dict(v or {}) for c, v in (raw.get("captures") or {}).items()}
    exp.slides = {str(c): dict(v or {}, file=_absolutize(folder, (v or {}).get("file")))
                  for c, v in (raw.get("slides") or {}).items() if isinstance(v, dict)}

    for wid, entry in (raw.get("wells") or {}).items():
        if not exp.layout.contains(wid):
            raise ValueError(f"{path!r} names {wid!r}, which is not a well on its plate "
                             f"({exp.layout.describe()}: A1 to {exp.layout.last_well()})")
        entry = entry or {}
        bundle_abs = _absolutize(folder, entry.get("bundle"))
        h = WellHandle(
            well_id=wid,
            bundle_path=bundle_abs,
            metadata=dict(entry.get("metadata") or {}),
            source=dict(entry.get("source") or {}),
            has_spectra=_cached_has_spectra(entry, bundle_abs),
            view_path=_absolutize(folder, entry.get("view")),
            bundle_stamp=entry.get("stamp"),
            well_area=_cached_well_area(entry, bundle_abs),
        )
        exp.wells[wid] = h
    return exp


def _absolutize(folder: str, rel: str | None) -> str | None:
    if not rel:
        return None
    rel = str(rel)
    return rel if os.path.isabs(rel) else os.path.normpath(os.path.join(folder, rel))
