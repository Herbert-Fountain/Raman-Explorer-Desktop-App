"""zoom_project.py — a Zoom Figure on disk: the project file, an old project's upgrade, the recovery copies. Qt-free.

**A project is ``{app, version, state}`` JSON** with no pixels and no undo history, written temp then replace, so the
old file stays whole until the new one lands (spec section 7.11). Its ``app`` is not the tool's, so the HTML gives its
clean refusal. :func:`load_project` opens one of these, an old project of the tool's, or an exported TIFF, PNG or SVG
through its record, and anything else, or anything newer than this build, is :class:`zoom_model.Refused`: a sentence to
show as it stands, and never half a figure.

**A file from before a field was added is not damaged.** What version 2 must hold is frozen here as field sets, and
anything added since comes from the blanks with its default, at each level, as the tool's ``normalizeState`` does, so a
file opens as what it is two years on (spec 7.10). A new field that no default can stand in for needs a new version.

**An old project is a one-way upgrade.** Each row becomes a well of one channel with its own boxes, read as the tool's
``normalizeState`` reads it, so it draws as it did. Its pixel size stays a typed value labelled as the old project's,
and it is never a measured one (spec 7.9). Saving goes to Save As: :func:`needs_save_as` says so, and
:func:`save_project` refuses to write over a version 1 file whatever anyone asks, since the HTML is Herb's fallback.

**A file a project names may have gone.** :func:`check_files` asks the disk and writes what it finds on the channel,
which stays. :func:`zoom_model.figure_status` says so and the one refusal predicate stops an export of it. This is one
``stat`` per channel, so it can run on a click: a file of the same size and time is taken to be the same file, and the
hash the design also asks for on open waits for the tab-entry checks off the GUI thread (Delivery 3).

**Recovery copies are for a crash and a misclick,** so nothing deletes one on a clean close. A copy goes after each
change, so "the last 10" is counted per run: counted across runs it would be 10 drags of the new figure, and the only
copy of the one lost in a crash would go with them. :func:`write_recovery` holds its own run to its last 10 as it
writes, since the Recover Figure line can go unanswered all day and an arrow press is a change. Nothing else removes a
copy but :func:`prune_recovery`, which the caller runs once that line has been answered, since a copy past its age would
otherwise go unoffered, and :func:`prune_answered`, for a copy with nothing more to offer.

**A run that ended with nothing unsaved is not offered back** (spec 7.11, changed 2026-11-04). Read literally the line would
come up on most launches, for work already saved, and a line that always comes up is a line nobody reads on the day it
matters. :func:`settle_recovery` joins such a run's copies to what has been answered, and no copy goes with it. A crash never
gets there, and :func:`ended_settled` says no for Close Without Saving, so those come back as they always did.
"""
from __future__ import annotations

import contextlib
import json
import ntpath
import os
import re
import tempfile
import time
from pathlib import Path

from raman.core.safe_replace import replace_retrying
from raman.core.zoom_recovery_env import RECOVERY_ENV
from raman.session import zoom_caption as zcap
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm

# A save is a click. Nothing of ours holds a project open, so what this waits out is a scan of a small new file.
_CLICK_BUDGET_S = 0.5
_CLICK_WAIT_S = 0.01

_TEMP_PREFIX, _TEMP_SUFFIX = ".zoomfigure_", ".tmp"
_TEMP_NAME = re.compile(r"\.zoomfigure_.*\.tmp")
_RECOVERY_NAME = re.compile(r"zoom_recovery_\d{8}_\d{9}_(\d+)\.zoomfigure\.json")
_RECOVERY_KEEP = 10       # Spec 7.11's last 10, of each run: see the module's docstring.
_ANSWERS_NAME = "zoom_recovery_answers.json"    # _RECOVERY_NAME and _TEMP_NAME both leave this alone.
_FOLDS_NAME = "zoom_figure_folds.json"           # So do they this. It holds how a hand left the folds, and nothing of a figure.
_RUN_STARTED_NS = time.time_ns()     # A process id comes back on Windows, so a copy from before this is another run's.

_TOOL_APP = "ZoomFigure"
_TOOL_VERSION = 1
_TOOL_DPI = 300           # The tool's default, where new_figure has spec 7.10's 600: an old project stays as it was.
_TOOL_FRAME_PADDING = "#ffff00"
_UPGRADED = "upgraded_from"

#: How an old project's pixel size was set, in a well's ``scale`` beside the state ``Typed``.
HOW_OLD_PROJECT = "Old Project"

# What every version 2 file holds, or it is damaged. Frozen, and not read off the blanks, because a field added later is
# one a file saved before it rightly lacks: it goes in no set here, and :func:`_with_later_fields` gives it its default.
# A channel has no blank, since making one takes a file, so a field added to one has to write its own default there.
_FIGURE_FIELDS = frozenset({"app", "version", "nPanels", "panel1Mode", "zoomAspect", "interp", "contrastSource",
                            "shared", "shared_from", "unshared", "autoPct", "style", "export", "wells", "nextId",
                            "layout", "table", "blend", "zoom_level", "show_next_box"})
_STYLE_FIELDS = frozenset({"frameColors", "frameT", "boxT", "gap", "margin", "bg", "rowAlign", "label", "scale"})
_LABEL_FIELDS = frozenset({"size", "inset", "corner", "color", "bold", "outline"})
_BAR_FIELDS = frozenset({"mode", "lengthUm", "panels", "color", "thick", "textSize", "margin", "gap", "outline"})
_EXPORT_FIELDS = frozenset({"panelH", "dpi"})
_TABLE_FIELDS = frozenset({"order", "show", "in_merged"})
_SHOW_FIELDS = frozenset({zm.LAYOUT_ZOOM, zm.LAYOUT_CHANNELS})
_WELL_FIELDS = frozenset({"id", "label", "source", "reference", "channels", "chain", "orientation", "scale",
                          "row_labels"})
_ORIENTATION_FIELDS = frozenset({"flip_h", "flip_v", "rot"})
_SOURCE_FIELDS = frozenset({"kind"})
_CHANNEL_FIELDS = frozenset({"id", "name", "role", "color", "file", "dtype", "shape", "min_is_white", "offset", "how",
                             "aligner", "same_field", "contrast_key", "contrast", "zero_share", "saturated_share"})
_FILE_FIELDS = frozenset({"path", "size", "mtime_ns", "sha256", "plane"})
_CONTRAST_FIELDS = frozenset({"min", "max", "gamma", "invert", "linked", "auto", "full"})
_SCALE_FIELDS = frozenset({"state", "um_per_px"})
_BOX_FIELDS = frozenset({"x", "y", "w", "h"})
_ROLES = frozenset({zc.ROLE_GRAY, zc.ROLE_STAIN, zc.ROLE_OVERLAY})
_HOWS = frozenset({zm.HOW_REFERENCE, *zm._HOW_WORST_FIRST})


def _project(S) -> dict:
    return {"app": zm.APP, "version": zm.VERSION, "state": S}


def _write_file(doc, path):
    """``doc`` as JSON at ``path``, all of it or none. The text comes first, so a figure that cannot be written touches
    nothing, and a refused replace takes its temp file with it. ASCII, so any path a file system allows comes back."""
    text = json.dumps(doc, indent=1)
    path = os.path.abspath(os.fspath(path))
    handle, temp = tempfile.mkstemp(prefix=_TEMP_PREFIX, suffix=_TEMP_SUFFIX, dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "w", encoding="ascii") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        replace_retrying(temp, path, budget_s=_CLICK_BUDGET_S, wait=_CLICK_WAIT_S)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temp)
        raise


def _name(path) -> str:
    return ntpath.basename(os.fspath(path))


def _is_version_1_file(path) -> bool:
    try:
        with open(path, encoding="utf-8-sig") as f:
            doc = json.load(f)
    except (OSError, ValueError, RecursionError):
        return False
    return isinstance(doc, dict) and _is_tool_document(doc)


def save_project(S, path) -> None:
    """``S`` as a project at ``path``. A refusal or an OSError leaves the old file as it was, and the caller words the
    OSError. The caller takes :func:`without_upgrade_mark` of ``S`` as its state once a Save As has landed."""
    if not _name(path).lower().endswith(".json"):
        raise zm.Refused(f"{_name(path)} Is Not A Project File, So It Was Not Replaced. A Project Ends In .json.")
    if _is_version_1_file(path):
        raise zm.Refused(f"{_name(path)} Is A Version 1 Project That ZoomFigure.html Still Opens, So It Was Not "
                         "Replaced. Save Under A New Name.")
    _write_file(_project(without_upgrade_mark(S)), path)


# --- opening ---------------------------------------------------------------------------------------------

def _is_tool_document(doc) -> bool:
    """As the tool's loader asks: ``state`` or ``rows``, with an ``app``, if there is one, of its own."""
    return doc.get("app") in (None, _TOOL_APP) and (doc.get("state") is not None or doc.get("rows") is not None)


def _refuse_if_newer(version, newest, name):
    if isinstance(version, (int, float)) and version > newest:
        raise zm.Refused(f"{name} Was Saved By A Newer Version Than This Build Can Open, So It Was Not Opened. "
                         "Update Raman Explorer To Open It.")


def _state_of(doc, name) -> tuple:
    """``(S, notes)`` from what a project file holds."""
    if isinstance(doc, dict) and doc.get("app") == zm.APP:
        _refuse_if_newer(doc.get("version"), zm.VERSION, name)
        S = doc["state"]
        if doc.get("version") != zm.VERSION or (S["app"], S["version"]) != (zm.APP, zm.VERSION):
            raise ValueError(f"version {doc.get('version')!r} of state {S['version']!r}")
        return S, []
    if isinstance(doc, dict) and _is_tool_document(doc):
        _refuse_if_newer(doc.get("version"), _TOOL_VERSION, name)
        return upgrade_v1(doc)
    raise zm.Refused(f"{name} Is Not A Zoom Figure Project, So It Was Not Opened.")


def _require(part, fields):
    missing = set(fields) - set(part)
    if missing:
        raise KeyError(f"no {sorted(missing)}")


def _is_a(value, model) -> bool:
    """Whether ``value`` is of the blank's kind: a number for a number, as JSON has them, an int or a float and never a bool."""
    if isinstance(model, bool):
        return isinstance(value, bool)
    if isinstance(model, (int, float)):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, type(model))


def _check_kinds(part, blank, where=""):
    """Raises unless each field of ``part`` that the blank gives a value is of the blank's kind, at each level. A blank of
    ``None`` says nothing of its field, and a field the blank has that ``part`` lacks is a later field, filled afterwards."""
    for key, model in blank.items():
        if model is None or key not in part:
            continue
        if not _is_a(part[key], model):
            raise TypeError(f"{where}{key} is {type(part[key]).__name__}, not {type(model).__name__}")
        if isinstance(model, dict):
            _check_kinds(part[key], model, f"{where}{key}.")


def _a_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_document(S):
    """Raises unless ``S`` holds every field of version 2, of the kind the blanks give it, and only the words the model knows
    for how a channel is drawn and whether it may be exported. Damage inside a name or a type still parses, and would
    otherwise be a KeyError or a TypeError at whichever click first read that field, a refused channel read as a fine one, or
    a footer stating a scale of -1 um/px."""
    _require(S, _FIGURE_FIELDS)
    for part, fields in ((S["style"], _STYLE_FIELDS), (S["style"]["label"], _LABEL_FIELDS),
                         (S["style"]["scale"], _BAR_FIELDS), (S["export"], _EXPORT_FIELDS),
                         (S["table"], _TABLE_FIELDS), (S["table"]["show"], _SHOW_FIELDS)):
        _require(part, fields)
    blank = zm.new_figure()
    blank["style"]["scale"]["panels"] = None       # "last", or a list of the panels with a bar: zoom_geometry reads either
    _check_kinds(S, blank)
    if not isinstance(S["nextId"], int) or len(S["autoPct"]) != 2 or not all(map(_a_number, S["autoPct"])):
        raise ValueError(f"nextId {S['nextId']!r}, autoPct {S['autoPct']!r}")
    for contrast in S["shared"].values():
        _require(contrast, _CONTRAST_FIELDS)
    if S["layout"] not in (zm.LAYOUT_ZOOM, zm.LAYOUT_CHANNELS) or S["blend"] not in zcap.BLEND_LABELS:
        raise ValueError(f"layout {S['layout']!r}, blend {S['blend']!r}")
    blank_well = zm._new_well({"nextId": 1}, "")
    for well in S["wells"]:
        _require(well, _WELL_FIELDS)
        _require(well["orientation"], _ORIENTATION_FIELDS)
        _require(well["source"], _SOURCE_FIELDS)
        _require(well["scale"], _SCALE_FIELDS)
        _check_kinds(well, blank_well, "well.")
        if well["orientation"]["rot"] % 90:
            raise ValueError(f"turned {well['orientation']['rot']!r}")
        scale = well["scale"]
        if scale["state"] != zm.SCALE_NONE and not (_a_number(scale["um_per_px"]) and scale["um_per_px"] > 0):
            raise ValueError(f"scale {scale!r}")
        zm._reference(well)
        for box in well["chain"]:
            _require(box, _BOX_FIELDS)
            if not all(_a_number(box[k]) for k in _BOX_FIELDS) or box["w"] < 1 or box["h"] < 1:
                raise ValueError(f"box {box!r}")
        for c in well["channels"]:
            _require(c, _CHANNEL_FIELDS)
            _require(c["file"], _FILE_FIELDS)
            _require(c["contrast"], _CONTRAST_FIELDS)
            if c["role"] not in _ROLES or c["how"] not in _HOWS:
                raise ValueError(f"role {c['role']!r}, how {c['how']!r}")


def _over_blank(part, blank) -> dict:
    """``part`` with whatever ``blank`` has that it lacks, at each level."""
    filled = {**blank, **part}
    for key, value in blank.items():
        if isinstance(value, dict) and key in part:
            filled[key] = _over_blank(part[key], value)
    return filled


def _with_later_fields(S) -> dict:
    """``S`` with each field added since it was saved, at its default. A well's ``scale`` is not filled: its fields go
    with its state, and a typed one has no reason."""
    blank_well = zm._new_well({"nextId": 1}, "")
    del blank_well["scale"]
    return {**_over_blank(S, zm.new_figure()), "wells": [_over_blank(well, blank_well) for well in S["wells"]]}


def _id_still_holds(record, stored, S) -> bool:
    """Whether ``stored``, the state in a record, is the one its id was taken from, since ``read_record`` asks only that
    the JSON parses. The id is a hash of that state as it was saved and the panels, and the panels can be worked out
    again from ``S``, the same state ready to use: all of them for a figure's export, and the rows the record lists for
    one panel's. Channels has no panels here until Delivery 2, so it has no answer yet."""
    if S["layout"] != zm.LAYOUT_ZOOM:
        return True
    whole = zm.panels(S)
    if zcap._record_id(stored, whole) == record["id"]:
        return True
    exported = {(row.get("well"), row.get("view"), row.get("level")) for row in record.get("panels", [])}
    part = [p for p in whole if (p["well"], p["view"], p["level"]) in exported]
    return zcap._record_id(stored, part) == record["id"]


def _read_document(path, name) -> tuple:
    """``(document, record)``: what a project file holds, or what an export's record holds and the record. The tool's
    loader tolerates a byte order mark, so this does too."""
    if Path(path).suffix.lower() not in zcap._READERS:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f), None
    record = zcap.read_record(path)
    if record is None:
        raise zm.Refused(f"{name} Holds No Figure Record, So It Cannot Be Opened As A Project.")
    return record.get("project"), record


def load_project(path) -> tuple:
    """``(S, notes)`` from a project file of either version, or an exported file. ``S`` is ready to use and marked with
    what :func:`check_files` found. ``notes`` are for saying once as it opens, and what stays true is
    :func:`zoom_model.figure_status`'s. Anything that cannot be opened is :class:`zoom_model.Refused`: a file that is
    not there, one that is not a project, a newer version, or damage."""
    name = _name(path)
    try:
        doc, record = _read_document(path, name)
        stored, notes = _state_of(doc, name)
        _check_document(stored)
        S = _with_later_fields(stored)
        zm.figure_status(S)      # Reads the document's values too, so a figure that opens is one the tab can show.
        if record is not None and not _id_still_holds(record, stored, S):
            notes = [*notes, f"{name}: The Record Does Not Match Its Own Id, So The File May Be Damaged. "
                             "Check The Boxes And Contrast Against The Picture."]
        return check_files(S), notes
    except zm.Refused:
        raise
    except FileNotFoundError as error:
        raise zm.Refused(f"{name} Is Not There.") from error
    except OSError as error:
        raise zm.Refused(f"{name} Could Not Be Read: {error.strerror or error}.") from error
    except Exception as error:    # Kept broad: damage can fail in many ways, and all mean this file cannot be opened.
        raise zm.Refused(f"{name} Cannot Be Read As A Project, So It Was Not Opened. It May Be Damaged.") from error


def _file_problem(file) -> str | None:
    """Why a channel's file cannot be drawn, or ``None``. A path with no folder is an old project's bare name, which the
    folder the app runs in must not answer for. Same-size saves are common here, so the time counts too."""
    path = file["path"]
    if not (ntpath.isabs(path) or os.path.isabs(path)):
        return zm.FILE_MISSING
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        drive = ntpath.splitdrive(path)[0]
        absent = len(drive) == 2 and not os.path.exists(drive + "\\")
        return zm.DRIVE_NOT_CONNECTED.format(drive) if absent else zm.FILE_MISSING
    return None if (st.st_size, st.st_mtime_ns) == (file["size"], file["mtime_ns"]) else zm.FILE_CHANGED


def check_files(S) -> dict:
    """``S`` with each channel's ``file_problem`` as the disk says now, for Open and for Look Again. A file that came
    back loses it, so a figure with all its files is the document it was when it was exported."""
    S = zm._copy(S)
    for well in S["wells"]:
        for c in well["channels"]:
            c.pop("file_problem", None)
            problem = _file_problem(c["file"])
            if problem:
                c["file_problem"] = problem
    return S


# --- relink ----------------------------------------------------------------------------------------------

def _linked_by_it(S, picked, placed) -> list:
    """``(well, channel)`` for what ``placed`` links. A version 1 channel stores no hash and no folder, so it goes by
    name, every channel of that name at once, as the tool does (contract section 21). Otherwise, everything that read
    the file of the channel it was asked for, since a file added twice for a second region is one file."""
    old_project = picked["file"]["sha256"] is None
    return [(well, c) for well in S["wells"] for c in well["channels"]
            if (c["file"]["sha256"] is None and _name(c["file"]["path"]) == _name(placed.path) if old_project
                else c["file"]["path"] == picked["file"]["path"])]


def _refit_frame(S, well, H, W):
    """As the tool's ``linkRows``: whole and square follow the new size, custom is only clamped, and children refit."""
    chain = zg._copy_chain(well["chain"])
    chain[0] = zg.panel1_crop(W, H, S["panel1Mode"], chain[0])
    well["chain"] = zg.refit_descendants(chain, 0, S["zoomAspect"])


def _take_the_file(S, c, placed):
    """Everything about a channel that comes from its file, from this file, every time: the tool leaves ``dtype`` stale
    after a same-size relink (contract, latent bugs). A picture of another number of planes opens on its own contrast,
    since three values mean nothing to one plane, and no gray file holds a Finished Overlay."""
    role = zm._ROLE_OF_KIND[placed.kind]
    if (role == zc.ROLE_OVERLAY) != (c["role"] == zc.ROLE_OVERLAY):
        c.update(role=role, color=zm._COLOR_OF_PLANE[placed.plane] if role == zc.ROLE_STAIN else None,
                 contrast=zm._opening_contrast(S, placed, role))
    c["file"].update(path=placed.path, size=placed.size, mtime_ns=placed.mtime_ns, sha256=placed.sha256, plane=placed.plane)
    zero, saturated = None, None
    if c["role"] != zc.ROLE_OVERLAY:
        zero, saturated = zc.zero_and_saturated(placed.hists[(placed.plane or 0) if len(placed.hists) > 1 else 0],
                                                placed.value_range)
    c.update(dtype=placed.dtype, shape=[int(v) for v in placed.shape], min_is_white=bool(placed.min_is_white),
             zero_share=zero, saturated_share=saturated,
             contrast_key=zc.share_key(c["role"], c["name"], c["color"], placed.dtype, placed.min_is_white))
    c.pop("file_problem", None)


def _check_again(well, c) -> bool:
    """A channel whose number no longer belongs to its files, as Not Checked or No Offset as ``zoom_model`` would place
    it. Says whether the aligner can run on it. A hand-set offset is a choice, and it stays."""
    if c["how"] in (zm.HOW_REFERENCE, zm.HOW_BY_HAND):
        return False
    reference = zm._reference(well)
    measurable = reference["role"] == zc.ROLE_GRAY
    same_size = not measurable and reference["shape"] == c["shape"]
    c.update(offset=[0, 0], aligner=None, how=zm.HOW_SAME_SIZE if same_size else zm.HOW_NOT_CHECKED)
    return measurable


def relink(S, placed, channel_id) -> tuple:
    """``(S, notes, channels to measure)``, with ``placed``, a ``zoom_model.PlacedFile`` whose hash was taken on a job,
    linked to ``channel_id`` and what shares its file (design decision 20, spec 7.11).

    **The hash rule:** a stored ``sha256`` that matches keeps the stored alignment. A different one gives one line and
    its number goes back to be measured, unless hand-set, and a new reference does that to all its well's stains. A
    version 1 channel has nothing to match, so it links by name and size. A shape that differs refits a frame, and says
    so. The caller makes this one history step, and if the figure was not unsaved takes the result as its clean copy, as
    the tool's ``relink`` does with its ``wasDirty``."""
    S = zm._copy(S)
    _, picked = zm._find_channel(S, channel_id)
    if placed.kind == "empty":
        return S, [f"{_name(placed.path)} Is All Zero, So It Was Not Linked."], []
    linked = _linked_by_it(S, picked, placed)
    if not linked:
        return S, [f"{_name(placed.path)} Is Not Part Of This Project, So It Was Ignored."], []
    notes, to_measure = [], []
    for well, c in linked:
        old = c["file"]
        size_differs = old["sha256"] is None and old["size"] != placed.size
        if size_differs:
            notes.append(f"{_name(placed.path)} Is {placed.size} Bytes, And The Project Was Saved With {old['size']} "
                         "Bytes. Check That It Is The Same Image.")
        different = old["sha256"] is not None and old["sha256"] != placed.sha256
        shape_differs = c["shape"] != [int(v) for v in placed.shape]
        _take_the_file(S, c, placed)
        if shape_differs and c["id"] == well["reference"]:
            _refit_frame(S, well, *c["shape"])
            notes.append(f"{_name(placed.path)} Has Different Dimensions Than When The Project Was Saved, So Its Boxes "
                         "Were Fitted Again.")
        if different:
            notes.append(f"{zm._well_name(S, well)} {c['name']} Is A Different File Now, So Its Alignment Was Checked "
                         "Again, Unless It Was Set By Hand.")
            again = well["channels"] if c["id"] == well["reference"] else [c]
            to_measure += [other["id"] for other in again if _check_again(well, other)]
    return zm._settled(S), list(dict.fromkeys(notes)), to_measure


def channels_it_fills(S, placed) -> list:
    """Spec 7.3: the ids of the channels whose file has gone and which a file just added matches exactly, by name, size
    and hash. It fills them instead of adding a well."""
    return [c["id"] for well in S["wells"] for c in well["channels"]
            if c.get("file_problem") and c["file"]["sha256"] == placed.sha256 and c["file"]["size"] == placed.size
            and _name(c["file"]["path"]) == _name(placed.path)]


# --- version 1 -------------------------------------------------------------------------------------------

def _tool_style(old) -> dict:
    """The tool's defaults under what the file says, at each level. Outline did not exist, so it is chosen off, and an
    old project stays as it was (spec 7.6)."""
    base = zm.new_figure()["style"]
    colors = old.get("frameColors")
    colors = list(colors) if isinstance(colors, list) else base["frameColors"]
    return {**base, **old,
            "frameColors": colors + [_TOOL_FRAME_PADDING] * (len(base["frameColors"]) - len(colors)),
            "label": {**base["label"], **(old.get("label") or {}), "outline": False},
            "scale": {**base["scale"], **(old.get("scale") or {}), "outline": False}}


def _tool_chain(S, row) -> list:
    """``normalizeState``: a row with no boxes is seeded, a short chain extended and a long one trimmed. Its contents
    are not checked against the image, as the tool does not either."""
    n, aspect = S["nPanels"], S["zoomAspect"]
    chain = row.get("chain") or zg.seed_chain(row["width"], row["height"], n, aspect, S["panel1Mode"])
    while len(chain) < n:
        chain.append(zg.seed_child(chain[-1], aspect))
    return chain[:n]


def _tool_contrast(contrast) -> dict:
    """Older files have no ``full``, which the tool reads as false (contract section 15)."""
    return {**contrast, "full": bool(contrast.get("full"))}


def _tool_key(key) -> str:
    """A shared key of the tool's, ``channels:dtype`` then ``:white``, as ``zoom_contrast.share_key`` spells it."""
    _, dtype, *white = key.split(":")
    role = zc.ROLE_OVERLAY if key.startswith("3:") else zc.ROLE_GRAY
    return zc.share_key(role, "", None, dtype, bool(white))


def _channel_of_row(S, row) -> dict:
    """A row's file as a channel. It has a name and a size and no path, since the browser could not see one, so it
    reads as missing until someone relinks it. One sample is a gray picture, whatever it held, and three a Finished
    Overlay."""
    rgb = row["channels"] == 3
    role = zc.ROLE_OVERLAY if rgb else zc.ROLE_GRAY
    white = bool(row.get("minIsWhite"))
    placed = zm.PlacedFile(path=row["fileName"], size=row["fileSize"], mtime_ns=None, sha256=None,
                           kind="overlay" if rgb else "gray", plane=None if rgb else 0,
                           shape=(row["height"], row["width"]), dtype=row["dtype"], hists=[], value_range=(0, 0),
                           min_is_white=white)
    return {"id": zm._next_id(S, "c"), "name": zm._default_name(placed, role, None), "role": role, "color": None,
            "file": {"path": placed.path, "size": placed.size, "mtime_ns": None, "sha256": None, "plane": placed.plane},
            "dtype": placed.dtype, "shape": list(placed.shape), "min_is_white": white,
            "offset": [0, 0], "how": zm.HOW_REFERENCE, "aligner": None, "same_field": False,
            "contrast_key": zc.share_key(role, "", None, placed.dtype, white),
            "contrast": _tool_contrast(row["contrast"]), "zero_share": None, "saturated_share": None}


def _pixel_notes(S) -> list:
    wells_of = {}
    for well in S["wells"]:
        if well["scale"]["state"] == zm.SCALE_TYPED:
            wells_of.setdefault(well["scale"]["um_per_px"], []).append(zm._well_name(S, well))
    return [f"{', '.join(names)}: Pixel Size {um:g} um/px Came From The Old Project, So It Stays Typed"
            for um, names in wells_of.items()]


def upgrade_v1(doc) -> tuple:
    """``(S, notes)`` from a project of the tool's (contract sections 3 and 21). :func:`needs_save_as` is true of it."""
    doc = zm._copy(doc)
    old = doc["state"] if doc.get("state") is not None else doc
    S = zm.new_figure()
    for key in ("panel1Mode", "zoomAspect", "interp", "contrastSource", "autoPct"):
        S[key] = old.get(key, S[key])
    S["nPanels"] = zg.clamp(zg.js_round(old.get("nPanels", 4)) or 4, 2, 6)
    S["style"] = _tool_style(old.get("style") or {})
    S["export"] = {**S["export"], "dpi": _TOOL_DPI, **(old.get("export") or {})}
    S["shared"] = {_tool_key(key): _tool_contrast(contrast) for key, contrast in (old.get("shared") or {}).items()}
    S[_UPGRADED] = _TOOL_VERSION
    linked = old.get("pixelLinked", True)
    for row in old.get("rows") or []:
        well = zm._new_well(S, row.get("label") or "")
        zm._make_reference(S, well, _channel_of_row(S, row))
        well["chain"] = _tool_chain(S, row)
        zm._set_scale(well, old.get("pixelSize") if linked else row.get("pixelSize"), HOW_OLD_PROJECT)
        S["wells"].append(well)
    if not old.get("sameContrast", True):
        S["unshared"] = list(dict.fromkeys(well["channels"][0]["contrast_key"] for well in S["wells"]))
    notes = ["A Version 1 Project Stores Boxes, Contrast And Style, Not The Images, So Its Files Need Relinking"]
    return zm._settled(S), notes + _pixel_notes(S)


def needs_save_as(S) -> bool:
    """Whether Save must ask for a new name, because this came from a version 1 project and has no file of its own yet.
    Something opened from an export has none either, but that is its caller's to know: no path came with it."""
    return _UPGRADED in S


def without_upgrade_mark(S) -> dict:
    """``S`` as a saved project holds it, and as the caller keeps it once a Save As has landed."""
    S = zm._copy(S)
    S.pop(_UPGRADED, None)
    return S


# --- recovery --------------------------------------------------------------------------------------------

def _recovery_folder() -> str:
    return os.environ.get(RECOVERY_ENV) or str(Path.home() / ".raman_cell_explorer" / "zoom_recovery")


def write_recovery(S) -> str:
    """A copy of ``S`` as it stands, as a project that :func:`load_project` opens, and its path. An upgrade's mark stays
    on, since it still has no file of its own. Named with the time and the process, and a second copy in the same
    millisecond replaces the first, as it is the newer of one figure. Raises OSError, which the caller catches and
    words: a copy that cannot be written must not get in the way of the work it protects."""
    now = time.time()
    stamp = f"{time.strftime('%Y%m%d_%H%M%S', time.localtime(now))}{int(now * 1000) % 1000:03d}"
    folder = _recovery_folder()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"zoom_recovery_{stamp}_{os.getpid()}.zoomfigure.json")
    _write_file(_project(S), path)
    _trim_this_run()
    return path


def _files_named(pattern) -> list:
    """``(mtime_ns, path)`` for what matches in the recovery folder, newest first. No folder means no copies yet."""
    found = []
    with contextlib.suppress(OSError), os.scandir(_recovery_folder()) as entries:
        for entry in entries:
            if pattern.fullmatch(entry.name):
                found.append((entry.stat().st_mtime_ns, entry.path))
    return sorted(found, reverse=True)


def _run_of(path) -> str:
    return _RECOVERY_NAME.fullmatch(os.path.basename(path))[1]


def _this_runs_copies() -> list:
    return [path for mtime_ns, path in _files_named(_RECOVERY_NAME)
            if mtime_ns >= _RUN_STARTED_NS and _run_of(path) == str(os.getpid())]


def _trim_this_run():
    """Removes this run's copies past its newest :data:`_RECOVERY_KEEP`, by count alone, and no other run's: one of
    those may be all that is left of a crash, and it stays until its line has been answered."""
    for path in _this_runs_copies()[_RECOVERY_KEEP:]:
        with contextlib.suppress(OSError):
            os.remove(path)


def recovery_candidates() -> list:
    """The recovery copies, newest first."""
    return [path for _, path in _files_named(_RECOVERY_NAME)]


def _answered_names() -> set:
    """What the Recover Figure line has been answered for. A record that cannot be read has answered nothing, so a copy
    is offered once too often and never lost."""
    try:
        with open(os.path.join(_recovery_folder(), _ANSWERS_NAME), encoding="ascii") as f:
            return set(json.load(f)["answered"])
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def recovery_offer() -> str | None:
    """The copy the Recover Figure line offers: the newest not yet answered of a run that is not this one, or ``None``. A
    process id comes back on Windows, so a copy from before this run began is another run's whatever its number."""
    answered = _answered_names()
    for mtime_ns, path in _files_named(_RECOVERY_NAME):
        theirs = mtime_ns < _RUN_STARTED_NS or _run_of(path) != str(os.getpid())
        if theirs and os.path.basename(path) not in answered:
            return path
    return None


def answer_recovery() -> None:
    """The line was answered, by Recover Figure or Dismiss. The answer covers every copy there now, so one answer ends
    the line however many runs came before, and a later crash gets a line of its own. Kept by file name in a small record
    of its own, since a process id comes back, and never in a figure. Only now is the folder pruned, since a copy past its
    age would otherwise go unoffered. Raises OSError, which the caller words."""
    folder = _recovery_folder()
    os.makedirs(folder, exist_ok=True)
    try:
        _write_file({"answered": sorted(os.path.basename(path) for path in recovery_candidates())},
                    os.path.join(folder, _ANSWERS_NAME))
    finally:
        prune_recovery()


def ended_settled(S, clean, *, replaced_unsaved=False) -> bool:
    """Whether a run ending with ``S`` on screen has nothing to offer back. Not when the figure is still unsaved, which is
    Close Without Saving. Not when it is empty either: New or the last Remove asks nothing at the close, since an empty figure
    is never worth asking about, so a misclick's only way back is the copy. Nor when ``replaced_unsaved``, an Open that put
    another figure in the place of unsaved work, which nothing asks about again. A figure saved and then emptied is offered once
    too often for that, and never lost."""
    return bool(S["wells"]) and not zm.is_unsaved(S, clean) and not replaced_unsaved


def settle_recovery() -> None:
    """This run ended with :func:`ended_settled`, so the line has nothing to ask about it: its copies join what has been
    answered, by name, and all of them stay on disk (spec 7.11). A crash never reaches this. Another run's copy keeps its
    offer. Raises OSError, which the caller words."""
    mine = _this_runs_copies()
    if mine:
        _write_file({"answered": sorted(_answered_names() | {os.path.basename(path) for path in mine})},
                    os.path.join(_recovery_folder(), _ANSWERS_NAME))


def prune_answered(days=14) -> None:
    """Copies past their age that the line has nothing more to say about go, and their names with them, at the next run's first
    look, and never at a close. A run that settles is not offered, so an answer, which is what prunes, may not come for weeks
    and a folder would only grow. One not yet answered waits for its line, as in :func:`prune_recovery`. Raises OSError, which
    the caller logs."""
    answered, oldest, gone = _answered_names(), time.time_ns() - days * 86400 * 10 ** 9, set()
    for mtime_ns, path in _files_named(_RECOVERY_NAME):
        if mtime_ns < oldest and os.path.basename(path) in answered:
            with contextlib.suppress(OSError):
                os.remove(path)
                gone.add(os.path.basename(path))
    if gone:
        _write_file({"answered": sorted(answered - gone)}, os.path.join(_recovery_folder(), _ANSWERS_NAME))


def remembered_folds() -> dict:
    """``{fold's title: is it open}``, as a hand last left them (spec 7.2), or nothing if that is not there or not readable:
    a fold is not worth a sentence."""
    try:
        with open(os.path.join(_recovery_folder(), _FOLDS_NAME), encoding="ascii") as f:
            folds = json.load(f)
    except (OSError, ValueError):
        return {}
    return {str(title): bool(is_open) for title, is_open in folds.items()} if isinstance(folds, dict) else {}


def remember_folds(folds) -> None:
    """Beside the recovery copies, where an environment override keeps tests and worktree runs out of Herb's folder. Raises
    OSError, which the caller logs."""
    folder = _recovery_folder()
    os.makedirs(folder, exist_ok=True)
    _write_file(folds, os.path.join(folder, _FOLDS_NAME))


def prune_recovery(keep=_RECOVERY_KEEP, days=14):
    """Removes each run's copies past its newest ``keep``, and any copy older than ``days``. A temp file a crash left
    goes by age alone, since a young one may be another run's, part way through a write. Nothing else in the folder is
    ours, whatever the variable points it at."""
    oldest = time.time_ns() - days * 86400 * 10 ** 9
    copies_of_run = {}
    for mtime_ns, path in _files_named(_RECOVERY_NAME):
        run = _run_of(path)
        copies_of_run[run] = copies_of_run.get(run, 0) + 1
        if mtime_ns < oldest or copies_of_run[run] > keep:
            with contextlib.suppress(OSError):
                os.remove(path)
    for mtime_ns, path in _files_named(_TEMP_NAME):
        if mtime_ns < oldest:
            with contextlib.suppress(OSError):
                os.remove(path)
