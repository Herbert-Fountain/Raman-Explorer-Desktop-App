"""zoom_model.py — the Zoom Figure document: what a figure holds, what may change it, what state it is in. Qt-free.

``S`` is plain JSON with no pixels in it, as the tool's is (``docs/zoom_figure/zoomfigure_contract.md`` section 3), at
version 2: rows become ``wells`` holding ``channels``, and a figure is wells by views by zoom levels (spec section
7.6). A deep JSON copy of ``S`` is the undo snapshot and the project body, so every operation here returns a new
document and leaves the one it was given alone, and a control only ever calls an operation and commits what comes back.

**An offset lives in ``S`` with its channel,** like its color, with how it was set and the aligner's answer beside it.
There is no results store to fall out of step with undo, and nothing is placed until its pass and its alignment have
both ended, so no channel is ever part way through aligning. A job that delivers later goes through
:func:`apply_alignment`, which drops a result whose files no longer match.

**Boxes follow the well.** All rows of a well read one ``chain``, found by the well's id, so the sharing survives the
JSON round trip that aliasing would not.

**:func:`figure_status` is the only place any note, refusal or state is computed,** so the footer, the done message and
the export handler cannot disagree. :func:`export_refusal` is the one predicate behind ``not_ready``. A number that
takes pixels to know, such as how much stain Merged hides, is handed in rather than worked out here. Nothing here reads
a disk either: ``zoom_project.check_files`` writes ``file_problem`` on a channel whose file has gone or changed, and it
is absent while the file is fine, so a figure with all its files has the record id it always had.

Pixel size: a well's ``scale`` starts at None and only something with a named source fills it. Nothing here defaults
one, so no figure can draw a bar with no basis, and a typed value stays on its well and in this document. """
from __future__ import annotations

import json
import ntpath
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from raman.core.channel_merge import BLENDS
from raman.imaging.fl_channels import canvas_needs_confirmation, fl_size_fit, size_refusal_text
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg

APP = "RamanExplorerZoomFigure"    # Not the tool's "ZoomFigure", so the HTML gives its clean refusal.
VERSION = 2
HISTORY_DEPTH = 300

LAYOUT_ZOOM = "zoom"
LAYOUT_CHANNELS = "channels"
MERGED = "Merged"

# How a channel's offset was set: the state table of spec section 7.4.
HOW_REFERENCE = "Reference"
HOW_ALIGNED = "Aligned"
HOW_FROM_EXPERIMENT = "From Experiment"
HOW_BY_HAND = "Set By Hand"
HOW_BEST_MATCH = "Best Match"
HOW_NO_OFFSET = "No Offset: Not Aligned"
HOW_SAME_SIZE = "No Offset: Same File Size"
HOW_COULD_NOT_ALIGN = "Could Not Align"
HOW_NOT_CHECKED = "Not Checked"

_HOW_REFUSES = frozenset({HOW_COULD_NOT_ALIGN, HOW_NOT_CHECKED})
_HOW_AMBER = frozenset({HOW_NO_OFFSET, HOW_SAME_SIZE, HOW_BEST_MATCH})
_HOW_WORST_FIRST = (HOW_COULD_NOT_ALIGN, HOW_NOT_CHECKED, HOW_NO_OFFSET, HOW_SAME_SIZE, HOW_BEST_MATCH, HOW_BY_HAND,
                    HOW_FROM_EXPERIMENT, HOW_ALIGNED)

# Where a scale came from: spec section 7.9.
SCALE_MEASURED = "Measured"
SCALE_FROM_FILE = "From File"
SCALE_TYPED = "Typed"
SCALE_NONE = "None"
_SCALE_AMBER = frozenset({SCALE_TYPED, SCALE_NONE})
# What a pixel can be, in um: a picometer to a meter. Past these a typed value is a slip, and a bar's arithmetic breaks.
_PIXEL_SIZE_RANGE = (1e-6, 1e6)

# Why a channel's file cannot be drawn, as a channel's ``file_problem``. The words are the ones the footer says.
FILE_MISSING = "File Missing"
FILE_CHANGED = "File Changed"
DRIVE_NOT_CONNECTED = "Drive {} Not Connected"

NOTHING_TO_EXPORT = "Nothing To Export Yet"

_MIN_SHARED_PREFIX = 4     # Spec 7.3: a shared name prefix groups files only from this many characters.
_EXPORT_MAX_PX = 2 ** 28   # The tool's "about 268 megapixels". It stays for now: memory is the real limit (spec 7.10).
_SPARSE_ZERO = 0.9         # Above this share of exact zero a stain shows its numbers (spec 7.8).
_ZERO_DIFFERS = 0.5        # 50 points of exact zero apart across wells of one stain is named (spec 7.8).
_REDUCTION_DIFFERS = 1.1   # Rows sharing contrast may differ this much in reduction factor (spec 7.8).
_HIDDEN_SHARE = 0.05       # Above this share of stain reading gray, Merged says so (spec 7.7, a starting value).
_BAR_ROUNDS = 0.02         # A typed length whose bar rounds further off than this says so (spec 7.9).

_ROLE_OF_KIND = {"gray": zc.ROLE_GRAY, "stain": zc.ROLE_STAIN, "overlay": zc.ROLE_OVERLAY}
_COLOR_OF_PLANE = ("Red", "Green", "Blue")
#: Earlier beats later, so ``B1_Actin_PC_Hoechst`` is Hoechst and ``B2_P21_PC_Hoechst`` is too: the marker in those
#: names is on the file, not in it. A color word beats a marker for the same reason: ``LaminB1_Blue`` and
#: ``LaminB1_Green`` are two stains of one set, and what each color holds is not recorded in those files
#: (docs/zoom_figure/overlays_on_disk.md). Spec section 11 leaves the list to the builder.
_STAIN_WORDS = ("Hoechst", "DAPI", "Blue", "Green", "Red", "Magenta", "Cyan", "Yellow", "White",
                "LaminB1", "Phalloidin", "Actin", "P21", "Ki67", "Tubulin", "Vimentin", "Calcein")

_ALIGNER_FIELDS = ("ok", "inliers", "tiles", "precision_px", "at_limit", "reason")
_WORD_START = re.compile(r"(?:(?<=\s)|^)([^\sA-Za-z0-9]*(?:\d+-)?)([a-z])")

_NAME_SPLIT = re.compile(r"[\s_\-.,()\[\]]+")
_NAME_EXTENSION = re.compile(r"\.[A-Za-z0-9]+$")
_WELL_TOKEN = re.compile(r"[A-Oa-o]0?[0-9]{1,2}")


class Refused(Exception):
    """An operation that would break a rule. Its message is a sentence for Herb, shown as it stands."""


def _copy(S) -> dict:
    return json.loads(json.dumps(S))


def _text(S) -> str:
    return json.dumps(S, sort_keys=True, separators=(",", ":"))


def _next_id(S, prefix) -> str:
    n = S["nextId"]
    S["nextId"] = n + 1
    return f"{prefix}{n}"


# --- the document ----------------------------------------------------------------------------------------

def new_figure() -> dict:
    """An empty figure, with the tool's defaults (contract section 3) apart from 600 dpi (spec 7.10). ``outline`` is
    ``None`` until someone sets it: see :func:`outline_on`. There is no figure-wide pixel size: a scale is a well's."""
    return {
        "app": APP, "version": VERSION,
        "nPanels": 4, "panel1Mode": "whole", "zoomAspect": 1, "interp": "bilinear",
        "contrastSource": "first", "shared": {}, "shared_from": {}, "unshared": [], "autoPct": [0.1, 99.9],
        "style": {
            "frameColors": ["#000000", "#ff0000", "#ffff00", "#ffff00", "#ffff00", "#ffff00"],
            "frameT": 0.8, "boxT": 0.7, "gap": 0.7, "margin": 1, "bg": "#ffffff", "rowAlign": "right",
            "label": {"size": 7, "inset": 5, "corner": "tl", "color": "#ffffff", "bold": True, "outline": None},
            "scale": {"mode": "auto", "lengthUm": None, "panels": "last", "color": "#ffffff", "thick": 1.4,
                      "textSize": 9, "margin": 5, "gap": 3, "outline": None},
        },
        "export": {"panelH": 1200, "dpi": 600},
        "wells": [], "nextId": 1,
        "layout": LAYOUT_ZOOM,
        "table": {"order": [], "show": {LAYOUT_ZOOM: {}, LAYOUT_CHANNELS: {}}, "in_merged": {}},
        "blend": "screen", "zoom_level": 0, "show_next_box": True,
    }


class History:
    """Undo and redo as JSON text, so a step cannot be edited after it is taken. Depth and rules are the tool's: a
    commit that changes nothing is no step, and a new one drops what could have been redone (contract section 22)."""

    def __init__(self, S):
        self._now = _text(S)
        self._back = []
        self._forward = []

    def commit(self, S) -> bool:
        """Takes ``S`` as the current state, and says whether that made a step."""
        text = _text(S)
        if text == self._now:
            return False
        self._back.append(self._now)
        del self._back[:-HISTORY_DEPTH]
        self._forward.clear()
        self._now = text
        return True

    def undo(self):
        """The state before, or ``None`` with nothing to undo."""
        if not self._back:
            return None
        self._forward.append(self._now)
        self._now = self._back.pop()
        return json.loads(self._now)

    def redo(self):
        """The state undone last, or ``None`` with nothing to redo."""
        if not self._forward:
            return None
        self._back.append(self._now)
        self._now = self._forward.pop()
        return json.loads(self._now)

    def retake(self, S):
        """Takes ``S`` as the current state, with no step and no loss of redo: what the disk says now, on what ``undo``
        gave back or on a Look Again, is not an edit (spec 7.11)."""
        self._now = _text(S)

    def steps(self) -> tuple:
        """``(how many undos, how many redos)``."""
        return len(self._back), len(self._forward)


def is_unsaved(S, clean) -> bool:
    """Wells exist and differ from the last clean copy, which is ``None`` before any save. As in the tool, an empty
    figure is never worth asking about (contract section 22)."""
    return bool(S["wells"]) and _text(S) != _text(clean)


def _find_channel(S, channel_id) -> tuple:
    for well in S["wells"]:
        for c in well["channels"]:
            if c["id"] == channel_id:
                return well, c
    raise KeyError(channel_id)


def _find_well(S, well_id) -> dict:
    for well in S["wells"]:
        if well["id"] == well_id:
            return well
    raise KeyError(well_id)


def _reference(well) -> dict:
    return next(c for c in well["channels"] if c["id"] == well["reference"])


def _well_name(S, well) -> str:
    """How a sentence names a well. A blank label beats a wrong one, but a sentence still has to say which, and so it must
    of two wells with one label, as the tool's rowName does: a DIC and its stain added in two presses are both B1 until
    Combine, and the offer has to say which B1."""
    label, number = well["label"], S["wells"].index(well) + 1
    if not label:
        return f"Well {number}"
    return f"{label} (Well {number})" if sum(w["label"] == label for w in S["wells"]) > 1 else label


# --- which files make which wells ------------------------------------------------------------------------

def _stem(path) -> str:
    return _NAME_EXTENSION.sub("", ntpath.basename(str(path)))


def _tokens(stem) -> list:
    return [t for t in _NAME_SPLIT.split(stem) if t]


def detect_well_label(file_name) -> str:
    """The tool's ``detectWellLabel`` (contract section 17): a token of a row from A to O and a number from 1 to 24,
    with uppercase tried first. Never P, since P5, P10 and P21 are passages and markers here, and a blank beats a wrong
    one. ``ntpath`` reads either slash, so a stored Windows path means the same on any machine."""
    wells = [t for t in _tokens(_stem(file_name)) if _WELL_TOKEN.fullmatch(t) and 1 <= int(t[1:]) <= 24]
    if not wells:
        return ""
    t = min(wells, key=str.islower)
    return t[0].upper() + str(int(t[1:]))


def _shared_prefix(a, b) -> int:
    """The length of the name both start with, up to and including its last ``_``, ``-`` or space."""
    common = os.path.commonprefix([a, b])
    return max(common.rfind(sep) for sep in "_- ") + 1


def _belong_together(path_a, path_b) -> bool:
    """Spec 7.3: one folder, and one well token, or with no token a shared name prefix of at least 4 characters."""
    if ntpath.normcase(ntpath.dirname(path_a)) != ntpath.normcase(ntpath.dirname(path_b)):
        return False
    token_a, token_b = detect_well_label(path_a), detect_well_label(path_b)
    if token_a or token_b:
        return token_a == token_b
    return _shared_prefix(_stem(path_a), _stem(path_b)) >= _MIN_SHARED_PREFIX


def group_files(paths) -> list:
    """The files chosen together, as groups, each in selection order. Grouping looks only at these files, so a file
    added again starts a new well, and before-Raman and after-Raman sets chosen in two presses stay apart."""
    groups = []
    for path in paths:
        for group in groups:
            if _belong_together(group[0], path):
                group.append(path)
                break
        else:
            groups.append([path])
    return groups


@dataclass(frozen=True)
class PlacedFile:
    """One file of a group once its pass has ended: all that placing it needs. ``hists`` and ``value_range`` open its
    contrast and are not kept, since ``S`` holds no pixels. ``kind`` is what the pass said, and is written once."""
    path: str
    size: int
    mtime_ns: int
    sha256: str
    kind: str
    plane: int | None
    shape: tuple
    dtype: str
    hists: list
    value_range: tuple
    min_is_white: bool = False
    name: str = ""

    @classmethod
    def from_scan(cls, scan, *, sha256=None, name=""):
        """From ``zoom_sources.Scan``. A pass does not hash and a late result is matched by hash, so one is required:
        with none, every alignment in a group would look like the same pair's."""
        sha = sha256 or scan.identity.sha256
        if not sha:
            raise ValueError(f"{scan.identity.path} has no hash, and a placed file needs one")
        ident = scan.identity
        return cls(path=ident.path, size=ident.size, mtime_ns=ident.mtime_ns, sha256=sha, kind=scan.kind,
                   plane=scan.plane, shape=tuple(scan.shape[:2]), dtype=scan.dtype, hists=scan.hists,
                   value_range=scan.value_range, min_is_white=scan.min_is_white, name=name)


@dataclass(frozen=True)
class PlacedGroup:
    """The files of one group in selection order, and what the aligner said: ``{(stain_sha, dic_sha): result}``. A
    result is a mapping or an object with the fields of ``zoom_align.AlignResult``. A stain with none is Not Checked."""
    files: tuple
    alignments: dict = field(default_factory=dict)


def _name_overlap(a, b) -> tuple:
    a, b = _stem(a), _stem(b)
    return len(os.path.commonprefix([a, b])), len(os.path.commonprefix([a[::-1], b[::-1]]))


def _past_the_limit(reference_shape, shape) -> bool:
    """Spec 7.3, by the app's own rules: no rule takes this size on a Bright Field Or DIC's frame, and a yes would not
    either. Stains with no DIC have no such limit, since nothing measures them: the state table's Not Checked says
    so."""
    return fl_size_fit(reference_shape, shape) is None and not canvas_needs_confirmation(reference_shape, shape)


def _stains_on_grays(files) -> list:
    """``(stain, gray file)`` for each stain of a group that has a gray file: the one with the longest common name
    prefix, then suffix, so ``B2_P21_PC_Hoechst`` joins ``B2_P21_PC_DIC`` and not ``B2_lyophilized``."""
    grays = [f for f in files if f.kind == "gray"]
    if not grays:
        return []
    return [(f, max(grays, key=lambda g: _name_overlap(f.path, g.path))) for f in files if f.kind == "stain"]


def plan_wells(files) -> list:
    """The wells one group's files make, each a list with its reference first (spec 7.3). Each gray file starts its own
    well and a Finished Overlay stands alone. A stain joins its gray file, and stains with no gray file make one
    stain-only well. An all-zero file and a stain past the canvas limit are left out: see :func:`placement_notes`.
    Whoever runs the aligner reads the pairs from here too."""
    wells = [[f] for f in files if f.kind in ("gray", "overlay")]
    pairs = _stains_on_grays(files)
    if not pairs:
        stains = [f for f in files if f.kind == "stain"]
        return wells + [stains] if stains else wells
    for f, gray in pairs:
        if not _past_the_limit(gray.shape, f.shape):
            next(w for w in wells if w[0] is gray).append(f)
    return wells


def placement_notes(group) -> list:
    """What a group's placing has to say: the files it left out, because they hold nothing or because no canvas rule
    takes their size."""
    notes = [f"{ntpath.basename(f.path)} Is All Zero, So It Was Not Added." for f in group.files if f.kind == "empty"]
    return notes + [size_refusal_text(ntpath.basename(f.path), gray.shape, f.shape)
                    for f, gray in _stains_on_grays(group.files) if _past_the_limit(gray.shape, f.shape)]


def _default_name(f, role, color) -> str:
    """Spec 7.3. What was typed or saved wins, stripped, since ``Hoechst `` is a real saved name. A gray file then takes
    a word for what it is and never one like Actin, and a stain takes a known stain word, else its color's name."""
    typed = str(f.name or "").strip()
    if typed:
        return typed
    if role == zc.ROLE_OVERLAY:
        return "Overlay"
    tokens = [zc.fold_name(t) for t in _tokens(_stem(f.path))]
    if role == zc.ROLE_GRAY:
        if "dic" in tokens:
            return "DIC"
        if "brightfield" in zc.fold_name(_stem(f.path)):
            return "Bright Field"
        return "BF" if "bf" in tokens else "DIC"
    return next((word for word in _STAIN_WORDS if zc.fold_name(word) in tokens), color)


def _opening_contrast(S, f, role) -> dict:
    """The contrast a channel opens on, with its numbers as plain floats: a float file's range is numpy's."""
    h = f.hists if role == zc.ROLE_OVERLAY else f.hists[f.plane or 0]
    lo_pct, hi_pct = S["autoPct"]
    contrast = zc.start_contrast(h, f.value_range, role, min_is_white=f.min_is_white, lo_pct=lo_pct, hi_pct=hi_pct)
    return {**contrast, "min": [float(v) for v in contrast["min"]], "max": [float(v) for v in contrast["max"]]}


def _new_channel(S, f) -> dict:
    role = _ROLE_OF_KIND[f.kind]
    color = _COLOR_OF_PLANE[f.plane] if role == zc.ROLE_STAIN else None
    name = _default_name(f, role, color)
    zero, saturated = None, None
    if role != zc.ROLE_OVERLAY:
        zero, saturated = zc.zero_and_saturated(f.hists[f.plane or 0], f.value_range)
    return {"id": _next_id(S, "c"), "name": name, "role": role, "color": color,
            "file": {"path": f.path, "size": f.size, "mtime_ns": f.mtime_ns, "sha256": f.sha256, "plane": f.plane},
            "dtype": f.dtype, "shape": [int(v) for v in f.shape], "min_is_white": bool(f.min_is_white),
            "offset": [0, 0], "how": HOW_REFERENCE, "aligner": None, "same_field": False,
            "contrast_key": zc.share_key(role, name, color, f.dtype, f.min_is_white),
            "contrast": _opening_contrast(S, f, role), "zero_share": zero, "saturated_share": saturated}


def _new_well(S, label) -> dict:
    return {"id": _next_id(S, "w"), "label": label, "source": {"kind": "files"}, "reference": None, "channels": [],
            "chain": [], "orientation": {"flip_h": False, "flip_v": False, "rot": 0},
            "scale": {"state": SCALE_NONE, "um_per_px": None, "reason": "No Scale In The File"}, "row_labels": {}}


def _make_reference(S, well, c):
    """``c`` starts a well's frame, which then never changes (spec 7.3), and the boxes are seeded on it."""
    H, W = c["shape"]
    well["reference"] = c["id"]
    well["chain"] = zg.seed_chain(W, H, S["nPanels"], S["zoomAspect"], S["panel1Mode"])
    c.update(offset=[0, 0], how=HOW_REFERENCE, aligner=None, same_field=False)
    well["channels"].append(c)


def _join_unmeasured(well, c):
    """``c`` joins a well's frame with no number yet. A move clears a hand-set offset this way too, and a yes to the old
    frame's size. Stains with no DIC usually are registered when the sizes match (LaminB1 within 1 px, measured), and
    otherwise nothing can check them."""
    reference = _reference(well)
    same_size = reference["role"] != zc.ROLE_GRAY and reference["shape"] == c["shape"]
    c.update(offset=[0, 0], aligner=None, same_field=False, how=HOW_SAME_SIZE if same_size else HOW_NOT_CHECKED)
    well["channels"].append(c)


def _settled(S) -> dict:
    """What every operation that changes which channels exist ends on."""
    _sync_table(S)
    _sync_shared(S)
    return S


def place_group(S, group) -> dict:
    """One group's wells added to the figure, as one history step, once every pass and alignment in it has ended."""
    S = _copy(S)
    for files in plan_wells(group.files):
        well = _new_well(S, detect_well_label(files[0].path))
        _make_reference(S, well, _new_channel(S, files[0]))
        for f in files[1:]:
            c = _new_channel(S, f)
            _join_unmeasured(well, c)
            result = group.alignments.get((f.sha256, files[0].sha256))
            if result is not None:
                _take_alignment(c, _aligner_record(result, f.sha256, files[0].sha256))
        S["wells"].append(well)
    return _settled(S)


# --- moving, removing, combining -------------------------------------------------------------------------

def _refuse_taking_a_reference(S, well, c, verb):
    if c["id"] == well["reference"] and len(well["channels"]) > 1:
        raise Refused(f"{c['name']} Is The Reference Of {_well_name(S, well)}. {verb} The Other Channels First.")


def _is_overlay_well(well) -> bool:
    return any(c["role"] == zc.ROLE_OVERLAY for c in well["channels"])


def _is_stain_only(well) -> bool:
    return all(c["role"] == zc.ROLE_STAIN for c in well["channels"])


def _fits_the_frame(well, c) -> bool:
    reference = _reference(well)
    return reference["role"] != zc.ROLE_GRAY or not _past_the_limit(reference["shape"], c["shape"])


def _refuse_a_size(well, c):
    """Spec 7.3: a file no canvas rule takes is refused with the sizes stated, however it comes to the frame."""
    if not _fits_the_frame(well, c):
        reference = _reference(well)
        raise Refused(size_refusal_text(c["name"], reference["shape"], c["shape"]))


def _refuse_joining(S, target, c, *, instead=""):
    """What a well will not take (spec 7.3), however a channel comes to it."""
    if c["role"] == zc.ROLE_OVERLAY or _is_overlay_well(target):
        raise Refused("A Finished Overlay Stands Alone, So Nothing Moves Into Or Out Of Its Well.")
    if c["role"] == zc.ROLE_GRAY and _reference(target)["role"] != zc.ROLE_GRAY:
        raise Refused(f"{_well_name(S, target)} Is Framed On Its First Stain, So A {c['name']} Cannot Join It.{instead}")
    _refuse_a_size(target, c)


def place_on_well(S, group, well_id) -> tuple:
    """What a drop on a well's line brings (spec 7.3), joining that well by the rules of :func:`move_channel`. ``(S, the channels
    to measure, sentences)``, with one sentence per file refused, which is not added. All refused, ``S`` is the one given, so it is
    no step. An all-zero file is left out, as :func:`placement_notes` says."""
    placed, joined, refused = _copy(S), [], []
    target = _find_well(placed, well_id)
    for f in group.files:
        if f.kind == "empty":
            continue
        c = _new_channel(placed, f)
        try:
            _refuse_joining(placed, target, c)
        except Refused as refusal:
            refused.append(str(refusal))
            continue
        _join_unmeasured(target, c)
        joined.append(c["id"])
    return (_settled(placed) if joined else S), joined, refused


def move_channel(S, channel_id, well_id) -> dict:
    """``channel_id`` moved to another well, or to a new one with ``well_id=None`` (spec 7.3). A move clears a hand-set
    offset, and the caller runs the aligner and delivers both as one step through :func:`apply_alignment`. A DIC cannot
    move into a stain-only well, since a reference never changes frame: the stains move the other way."""
    S = _copy(S)
    source, c = _find_channel(S, channel_id)
    if well_id == source["id"]:
        return S
    target = None if well_id is None else _find_well(S, well_id)
    if c["role"] == zc.ROLE_OVERLAY or (target is not None and _is_overlay_well(target)):
        raise Refused("A Finished Overlay Stands Alone, So Nothing Moves Into Or Out Of Its Well.")
    _refuse_taking_a_reference(S, source, c, "Move")
    if target is not None:
        _refuse_joining(S, target, c, instead=f" Move The Stains Into {_well_name(S, source)} Instead.")
    source["channels"].remove(c)
    if target is None:
        target = _new_well(S, detect_well_label(c["file"]["path"]))
        _make_reference(S, target, c)
        S["wells"].append(target)
    else:
        _join_unmeasured(target, c)
    if not source["channels"]:
        S["wells"].remove(source)
    return _settled(S)


def remove_channel(S, channel_id) -> dict:
    """``channel_id`` gone. A reference refuses while others remain, and an emptied well goes."""
    S = _copy(S)
    well, c = _find_channel(S, channel_id)
    _refuse_taking_a_reference(S, well, c, "Remove")
    well["channels"].remove(c)
    if not well["channels"]:
        S["wells"].remove(well)
    return _settled(S)


def remove_well(S, well_id) -> dict:
    S = _copy(S)
    S["wells"].remove(_find_well(S, well_id))
    return _settled(S)


def combine(S, stain_well, dic_well) -> dict:
    """The stains of a stain-only well moved onto a Bright Field Or DIC's frame, one step, leaving them Not Checked
    until the aligner's results are applied. Refuses anything else: only stains move, and only onto a gray reference."""
    S = _copy(S)
    stains, dic = _find_well(S, stain_well), _find_well(S, dic_well)
    if not _is_stain_only(stains) or _reference(dic)["role"] != zc.ROLE_GRAY:
        raise Refused(f"{_well_name(S, stains)} Cannot Combine With {_well_name(S, dic)}: "
                      "Only A Stain-Only Well Joins A Well With A Bright Field Or DIC.")
    for c in stains["channels"]:
        _refuse_a_size(dic, c)
        _join_unmeasured(dic, c)
    S["wells"].remove(stains)
    return _settled(S)


@dataclass(frozen=True)
class Offer:
    """One line at a well: :attr:`text`, with Combine."""
    stain_well: str
    dic_well: str
    text: str


def combine_offer(S) -> list:
    """Targeting Setup has one Add button per channel, so files may arrive one press at a time. A stain-only well and a
    DIC-only well that share a folder and a token or name prefix get one line. It only offers, so before-Raman and
    after-Raman sets stay apart."""
    dics = [w for w in S["wells"] if len(w["channels"]) == 1 and w["channels"][0]["role"] == zc.ROLE_GRAY]
    offers = []
    for well in S["wells"]:
        if not _is_stain_only(well):
            continue
        path = well["channels"][0]["file"]["path"]
        near = [d for d in dics if _belong_together(path, d["channels"][0]["file"]["path"])
                and all(_fits_the_frame(d, c) for c in well["channels"])]
        if near:
            dic = max(near, key=lambda d: _name_overlap(path, d["channels"][0]["file"]["path"]))
            names = ", ".join(c["name"] for c in well["channels"])
            verb = "Belongs" if len(well["channels"]) == 1 else "Belong"
            text = f"{names} {verb} With {_well_name(S, dic)} {dic['channels'][0]['name']}?"
            offers.append(Offer(well["id"], dic["id"], text))
    return offers


# --- alignment -------------------------------------------------------------------------------------------

def _plain(v):
    """A numpy scalar as the Python one, so ``S`` stays JSON."""
    return v.item() if hasattr(v, "item") else v


def _aligner_record(result, stain_sha, dic_sha) -> dict:
    """The aligner's answer as ``S`` keeps it, beside the offset, with the hashes of the files it was measured on."""
    read = result.get if isinstance(result, Mapping) else lambda name: getattr(result, name, None)
    record = {name: _plain(read(name)) for name in _ALIGNER_FIELDS}
    offset = read("offset")
    record.update(ok=bool(record["ok"]), offset=None if offset is None else [int(v) for v in offset],
                  stain_sha=stain_sha, dic_sha=dic_sha)
    return record


def needs_aligner(channel) -> bool:
    """Whether a channel's offset is still to be measured. A saved offset of exactly 0, 0 may mean nothing (31 of 42
    saved stain entries hold it, measured), so it is checked like a file opened directly. Any other saved offset is
    trusted."""
    return channel["how"] == HOW_NOT_CHECKED or (channel["how"] == HOW_FROM_EXPERIMENT
                                                 and list(channel["offset"]) == [0, 0])


def _take_alignment(c, record):
    """An ``ok`` answer always stands, since someone asked for it. A refusal only lands on a channel with nothing
    better: a refused Align Again changes nothing and only reports. Its best guess is kept beside the offset, not
    used."""
    if record["ok"]:
        c.update(offset=record["offset"], how=HOW_ALIGNED, aligner=record)
    elif needs_aligner(c):
        c.update(how=HOW_COULD_NOT_ALIGN, aligner=record)


def _open_to_a_result(c) -> bool:
    """Whether a result that nobody asked for on this channel may land on it: one still waiting, or a measured number
    that a new measure of the same two files replaces. Set By Hand, Best Match, No Offset and a saved offset that is
    trusted are choices, and a job started before the choice was made, or on another well holding this pair, leaves
    them alone."""
    return needs_aligner(c) or c["how"] in (HOW_COULD_NOT_ALIGN, HOW_ALIGNED)


def apply_alignment(S, stain_sha, dic_sha, result, *, channel_id=None):
    """A result that delivers late, as one history step, or ``None`` if no channel of ``stain_sha`` still sits on a
    reference of ``dic_sha``: Move To, Remove, New and undo can all happen while a job runs.

    A file added again for a second region (spec section 5) makes one pair in two wells. ``channel_id`` is the channel
    the job was asked for, such as the one Align Again was pressed on: it is the only one touched, and its ``ok`` stands
    whatever was there. With none, the result lands on every channel of the pair open to it."""
    S = _copy(S)
    found = False
    for well in S["wells"]:
        if _reference(well)["file"]["sha256"] != dic_sha:
            continue
        for c in well["channels"]:
            if c["id"] == well["reference"] or c["file"]["sha256"] != stain_sha or channel_id not in (None, c["id"]):
                continue
            found = True
            if channel_id is not None or _open_to_a_result(c):
                _take_alignment(c, _aligner_record(result, stain_sha, dic_sha))
    return S if found else None


def _measurable_channel(S, channel_id) -> tuple:
    S = _copy(S)
    well, c = _find_channel(S, channel_id)
    if c["id"] == well["reference"]:
        raise Refused(f"{c['name']} Is The Reference, So It Has No Offset To Set.")
    return S, c


def _can_try(c) -> bool:
    """Spec 7.4: an offset exists and it is not at the search limit, where the true shift may be larger."""
    aligner = c["aligner"] or {}
    return aligner.get("offset") is not None and not aligner.get("at_limit")


def try_best_match(S, channel_id) -> dict:
    """Herb pressed Try on a refused result. Fine for export, in amber."""
    S, c = _measurable_channel(S, channel_id)
    if not _can_try(c):
        raise Refused(f"{c['name']} Has No Best Match To Try.")
    c.update(offset=list(c["aligner"]["offset"]), how=HOW_BEST_MATCH)
    return S


def use_no_offset(S, channel_id) -> dict:
    """Herb pressed Use No Offset. Fine for export, in amber, and first in the legend."""
    S, c = _measurable_channel(S, channel_id)
    c.update(offset=[0, 0], how=HOW_NO_OFFSET)
    return S


def set_by_hand(S, channel_id, offset) -> dict:
    """Typed or dragged. The aligner's answer stays beside it for the legend."""
    S, c = _measurable_channel(S, channel_id)
    dx, dy = offset
    c.update(offset=[int(dx), int(dy)], how=HOW_BY_HAND)
    return S


def _may_treat_as_same_field(well, c) -> bool:
    """Spec 7.3: a refused channel on a Bright Field Or DIC with nothing measured, whose size only a yes lets the
    aligner measure: up to 10% per axis, as P4 D1's Hoechst is 3.3% off its DIC."""
    reference = _reference(well)
    return (c["how"] in _HOW_REFUSES and not c["same_field"] and (c["aligner"] or {}).get("offset") is None
            and reference["role"] == zc.ROLE_GRAY and canvas_needs_confirmation(reference["shape"], c["shape"]))


def treat_as_same_field(S, channel_id) -> dict:
    """Herb's yes to a stain on a different canvas, recorded on the channel. It goes back to Not Checked, so the caller
    measures it again with ``confirmed=True`` and :func:`apply_alignment` lands that result, refused or not."""
    S, c = _measurable_channel(S, channel_id)
    if not _may_treat_as_same_field(_find_channel(S, channel_id)[0], c):
        raise Refused(f"{c['name']} Has No Size Difference To Confirm.")
    c.update(same_field=True, offset=[0, 0], aligner=None, how=HOW_NOT_CHECKED)
    return S


# --- the table and the views -----------------------------------------------------------------------------

def _kind_of(c):
    """A channel's row in the table: one row for Bright Field Or DIC, a stain under its contrast key, so spellings of
    one stain share it, and none for a Finished Overlay, whose view is Merged."""
    if c["role"] == zc.ROLE_GRAY:
        return zc.ROLE_GRAY
    return c["contrast_key"] if c["role"] == zc.ROLE_STAIN else None


def _kinds_present(S) -> list:
    kinds = []
    for well in S["wells"]:
        for c in well["channels"]:
            kind = _kind_of(c)
            if kind is not None and kind not in kinds:
                kinds.append(kind)
    kinds.sort(key=lambda k: k != zc.ROLE_GRAY)
    if any(len(w["channels"]) > 1 or _is_overlay_well(w) for w in S["wells"]):
        kinds.append(MERGED)
    return kinds


def _sync_table(S):
    """The table's rows made to match the wells (spec 7.6), keeping every tick and the order of what is still there.
    Show defaults to Merged only for Zoom Levels and everything for Channels. A figure with no Merged row ticks what it
    has, so a lone DIC, or a Hoechst added beside it, is not left unshown, and when Merged arrives it takes over, so
    A2's gray is not drawn twice."""
    table = S["table"]
    kinds = _kinds_present(S)
    order = [k for k in table["order"] if k in kinds]
    merged_arrives = MERGED in kinds and MERGED not in order
    for kind in kinds:
        if kind not in order:
            at = 0 if kind == zc.ROLE_GRAY else order.index(MERGED) if MERGED in order else len(order)
            order.insert(at, kind)
    show = {layout: {k: ticks[k] for k in order if k in ticks} for layout, ticks in table["show"].items()}
    for kind in order:
        show[LAYOUT_ZOOM].setdefault(kind, kind == MERGED or MERGED not in order)
        show[LAYOUT_CHANNELS].setdefault(kind, True)
    if merged_arrives:
        show[LAYOUT_ZOOM] = {k: k == MERGED for k in order}
    for ticks in show.values():
        if not any(ticks.values()):
            ticks.update(dict.fromkeys(ticks, True))
    in_merged = {k: table["in_merged"].get(k, True) for k in order if k != MERGED}
    table.update(order=order, show=show, in_merged=in_merged)


def table_kinds(S) -> list:
    """The table's rows in figure order. A stain's row is its contrast key, which starts with its folded name."""
    return list(S["table"]["order"])


def view_name(S, view) -> str:
    """A view as a person reads it: the first channel of that kind's name, as Herb or the file spelled it."""
    for well in S["wells"]:
        for c in well["channels"]:
            if _kind_of(c) == view:
                return c["name"]
    return view


def _check_kinds(S, kinds):
    unknown = set(kinds) - set(S["table"]["order"])
    if unknown:
        raise ValueError(f"Not in this figure's table: {sorted(unknown)}")


def set_table(S, *, layout=None, show=None, in_merged=None, order=None, blend=None, zoom_level=None,
              show_next_box=None) -> dict:
    """The figure-wide choices of spec 7.6 and 7.7. ``show`` and ``in_merged`` are ``{kind: bool}`` and change only the
    kinds they name. ``show`` is for the layout in force after this call, and the last ticked Show cannot be unticked.
    A value that does not exist is a bug in the caller and raises ValueError: a sentence is for what Herb can do."""
    S = _copy(S)
    table = S["table"]
    if layout is not None:
        if layout not in (LAYOUT_ZOOM, LAYOUT_CHANNELS):
            raise ValueError(f"Unknown layout {layout!r}")
        S["layout"] = layout
    if show is not None:
        _check_kinds(S, show)
        ticks = {**table["show"][S["layout"]], **show}
        if not any(ticks.values()):
            raise Refused("The Last View Shown Cannot Be Unticked. Tick Another One First.")
        table["show"][S["layout"]] = ticks
    if in_merged is not None:
        _check_kinds(S, in_merged)
        table["in_merged"].update(in_merged)
    if order is not None:
        if sorted(order) != sorted(table["order"]):
            raise ValueError(f"An order must name every row of the table once, not {order}")
        table["order"] = list(order)
    if blend is not None:
        if blend not in BLENDS:
            raise ValueError(f"Unknown blend {blend!r}: expected one of {BLENDS}")
        S["blend"] = blend
    if zoom_level is not None:
        S["zoom_level"] = zg.clamp(zoom_level, 0, S["nPanels"] - 1)
    if show_next_box is not None:
        S["show_next_box"] = bool(show_next_box)
    return S


def views_for(S, well) -> list:
    """What ``well`` shows, in table order: every ticked view, for one row per well per view. A view it has no channel
    for stays in it as a blank cell, so the figure stays a grid and the note can name the well. :func:`view_channels`
    says which it is.

    The one exception is Zoom Levels with no Merged row. Every well there is one channel, so a DIC and a Hoechst that
    share no name would otherwise make four rows, two of them blank, and each well shows only its own kind while that is
    ticked. Unticked, it is a blank cell like any other."""
    ticks = S["table"]["show"][S["layout"]]
    views = [k for k in S["table"]["order"] if ticks.get(k)]
    if S["layout"] == LAYOUT_ZOOM and MERGED not in S["table"]["order"]:
        return [k for k in views if view_channels(S, well, k)] or views
    return views


def view_channels(S, well, view) -> list:
    """The channels a panel of ``view`` draws, in blending order, and an empty list for a blank cell.

    Merged is the well's first Bright Field Or DIC channel, then each stain, as ticked In Merged. A Finished Overlay's
    view is Merged whatever is ticked, and its other cells are blank. Any other view is the first channel of that kind.
    """
    channels = well["channels"]
    if _is_overlay_well(well):
        return list(channels) if view == MERGED else []
    if view == MERGED:
        ticked = S["table"]["in_merged"]
        gray = [c for c in channels if c["role"] == zc.ROLE_GRAY][:1]
        stains = [c for c in channels if c["role"] == zc.ROLE_STAIN]
        return [c for c in gray + stains if ticked.get(_kind_of(c), True)]
    return [c for c in channels if _kind_of(c) == view][:1]


def well_view_name(S, well, view) -> str:
    """A view as this well's row names it: its own channel of that kind, as Herb or the file spelled it, so a well whose gray
    file is called BF is not labelled DIC after the figure's first. A blank cell has none of its own, and Merged is Merged,
    so those read as :func:`view_name` does."""
    channels = view_channels(S, well, view)
    return channels[0]["name"] if channels and view != MERGED else view_name(S, view)


def _row_label(S, well, view, several_views) -> str:
    """Spec 7.6. One well: the view name when it has several rows, otherwise the well id. Several wells: well id plus
    view name when a well has several rows, otherwise the well id. An edited label never changes by itself."""
    edited = well["row_labels"].get(view)
    if edited is not None:
        return edited
    if not several_views:
        return well["label"]
    name = well_view_name(S, well, view)
    return name if len(S["wells"]) == 1 else f"{well['label']} {name}".strip()


def set_row_label(S, well_id, view, text) -> dict:
    S = _copy(S)
    _find_well(S, well_id)["row_labels"][view] = text
    return S


def figure_state(S) -> dict:
    """``S`` as ``zoom_geometry`` reads it: a row for each view of each well, all of a well's rows on its one chain. A
    scale is per well, so nothing is linked, and an outline is resolved here, since ``zoom_geometry`` has no channels to ask.
    The chain stays the well's own: read this, never edit through it."""
    rows = []
    for well in S["wells"]:
        views = views_for(S, well)
        for view in views:
            rows.append({"id": well["id"], "view": view, "label": _row_label(S, well, view, len(views) > 1),
                         "chain": well["chain"], "blank": not view_channels(S, well, view),
                         "pixelSize": well["scale"]["um_per_px"]})
    return {"nPanels": S["nPanels"], "zoomAspect": S["zoomAspect"], "style": S["style"], "layout": S["layout"],
            "pixelLinked": False, "pixelSize": None, "rows": rows,
            "outline": {part: outline_on(S, part) for part in ("label", "scale")}}


def figure_layout(S, panel_h=None) -> zg.Layout:
    """The figure's sizes and per-panel records at ``panel_h``, or at its export height. Give
    ``zoom_geometry.figure_ops`` this and ``S`` for the drawing list. Zoom Levels only until Delivery 2 brings
    ``compute_channels_layout``."""
    if S["layout"] != LAYOUT_ZOOM:
        raise NotImplementedError("The Channels layout arrives with Delivery 2")
    return zg.compute_layout(figure_state(S), S["export"]["panelH"] if panel_h is None else panel_h)


def panels(S, panel_h=None) -> list:
    """The per-panel records ``figure_ops`` takes, row by row. :func:`view_channels` says what each one draws."""
    return figure_layout(S, panel_h).panels


def outline_on(S, part="label") -> bool:
    """Outline on the ``label`` or the ``scale`` bar: on for a figure with a stain, because a white label on bright DIC
    is 1.33:1, unless someone chose. An upgraded old project chooses off, so it stays as it was (spec 7.6)."""
    chosen = S["style"][part]["outline"]
    if chosen is not None:
        return bool(chosen)
    return any(c["role"] == zc.ROLE_STAIN for w in S["wells"] for c in w["channels"])


# --- scale -----------------------------------------------------------------------------------------------

def set_typed_scale(S, well_id, value, how=SCALE_TYPED) -> dict:
    """A value typed for one well, or blank with anything not above 0 or past what a pixel can be, which the reason says
    (spec 8.5). It stays on this well and in this document, and it must never reach ``um_per_px``, ``fit_um_per_px``,
    ``image_um_per_px``, ``pixel_size_um`` or ``captures``. ``how`` is the button that set it, which the record says
    (spec 7.9)."""
    S = _copy(S)
    _set_scale(_find_well(S, well_id), value, how)
    return S


def _set_scale(well, value, how):
    if value is None or not value > 0:
        well["scale"] = {"state": SCALE_NONE, "um_per_px": None, "reason": "Pixel Size Left Blank"}
    elif not _PIXEL_SIZE_RANGE[0] <= value <= _PIXEL_SIZE_RANGE[1]:
        well["scale"] = {"state": SCALE_NONE, "um_per_px": None,
                         "reason": f"{value:g} um/px Cannot Be A Pixel Size, So It Was Left Blank"}
    else:
        well["scale"] = {"state": SCALE_TYPED, "um_per_px": float(value), "how": how}


def use_for_all_wells(S, well_id) -> dict:
    """Applies one well's typed value to the rest, once. A well added later does not inherit it."""
    S = _copy(S)
    value = _find_well(S, well_id)["scale"]["um_per_px"]
    if value is None:
        raise Refused("Type A Pixel Size First: This Well Has None To Share.")
    for well in S["wells"]:
        if well["id"] != well_id:
            _set_scale(well, value, "Use For All Wells")
    return S


# --- contrast --------------------------------------------------------------------------------------------

def resolved_contrast(S, channel) -> dict:
    """The contrast a channel draws with. A channel keeps its own while shared is in use, so unticking Use Same Contrast
    shows it again and re-ticking restores the shared value exactly (contract section 15)."""
    key = channel["contrast_key"]
    return S["shared"][key] if key in S["shared"] and key not in S["unshared"] else channel["contrast"]


def contrast_groups(S) -> list:
    """Channel ids that draw from one contrast, in wells order: one group per shared key, one per channel of an
    unshared."""
    groups = {}
    for well in S["wells"]:
        for c in well["channels"]:
            key = c["contrast_key"]
            groups.setdefault(c["id"] if key in S["unshared"] else key, []).append(c["id"])
    return list(groups.values())


def _sync_shared(S):
    """``S["shared"]`` made to match the channels, with "first" meaning first in wells order. When a key's first channel
    changes, an entry still marked auto follows the new one's opening values, keeping gamma and invert, which do not end
    Auto, and a hand-set entry stays. While it does not change the entry is left alone, whatever Auto last made of it.
    ``S`` keeps no histogram, so Auto, Full Range and pooling are worked out where the histograms are, and written
    here."""
    first = {}
    for well in S["wells"]:
        for c in well["channels"]:
            first.setdefault(c["contrast_key"], c)
    shared = {k: v for k, v in S["shared"].items() if k in first}
    for key, c in first.items():
        own = c["contrast"]
        if key not in shared:
            shared[key] = json.loads(json.dumps(own))
        elif (S["shared_from"].get(key, c["id"]) != c["id"] and shared[key]["auto"] and own["auto"]
              and S["contrastSource"] == "first"):
            shared[key].update(min=list(own["min"]), max=list(own["max"]), full=own["full"])
    S["shared"] = shared
    S["shared_from"] = {key: c["id"] for key, c in first.items()}


# --- what the figure says about itself -------------------------------------------------------------------

def _cells(S, well, targets=None) -> list:
    """``(view, channels)`` for each of a well's cells that draws something and is being exported."""
    cells = []
    for view in views_for(S, well):
        channels = view_channels(S, well, view)
        if channels and (targets is None or (well["id"], view) in targets):
            cells.append((view, channels))
    return cells


def _well_refuses(cells) -> bool:
    """The one predicate of spec 7.4: anything being exported that draws a channel at Could Not Align or Not Checked in
    a Merged panel, or next to any other channel of its well. A lone stain has nothing to be misaligned against."""
    drawn = {c["id"] for _, channels in cells for c in channels}
    return any(c["how"] in _HOW_REFUSES and (view == MERGED or len(drawn) > 1)
               for view, channels in cells for c in channels)


def _not_ready(S, targets=None) -> list:
    """``(well, reason)`` for all that stops this export. A file that cannot be read stops it wherever it is drawn, a
    lone channel too, since there are no pixels to draw."""
    found = []
    for well in S["wells"]:
        cells = _cells(S, well, targets)
        if _well_refuses(cells):
            found.append((well, "Alignment"))
        problems = (c.get("file_problem") for _, channels in cells for c in channels)
        found += [(well, problem) for problem in dict.fromkeys(problems) if problem]
    return found


def export_refusal(S, targets=None) -> str | None:
    """Why this cannot be exported, or ``None``. ``targets`` is ``[(well_id, view)]`` for less than the whole figure,
    such as one panel's button. A disabled button is not a refusal in this app, so a press comes here and the footer
    says it."""
    targets = None if targets is None else set(targets)
    not_ready = _not_ready(S, targets)
    if not_ready:
        return "Not Ready: " + ", ".join(f"{_well_name(S, well)} {reason}" for well, reason in not_ready)
    if not any(_cells(S, well, targets) for well in S["wells"]):
        return NOTHING_TO_EXPORT
    if targets is None and S["layout"] == LAYOUT_ZOOM:
        w, h = figure_layout(S).figure
        if w * h > _EXPORT_MAX_PX:
            return (f"The Figure Would Be {w} x {h} Px, Past The Limit Of About 268 Megapixels. "
                    "Lower The Panel Height.")
    return None


def _count(n) -> str:
    return f"{n} Well" if n == 1 else f"{n} Wells"


def _number(v) -> str:
    return f"{float(v):.10g}"


def _range_text(contrast) -> str:
    lows, highs = contrast["min"], contrast["max"]
    if len(set(lows)) == 1 and len(set(highs)) == 1:
        return f"{_number(lows[0])} To {_number(highs[0])}"
    return f"{', '.join(map(_number, lows))} To {', '.join(map(_number, highs))}"


def _gamma_text(contrast) -> str:
    return f" Gamma {contrast['gamma']:g}" if contrast["gamma"] != 1 else ""


def _offset_text(c) -> str:
    return f"{c['offset'][0]}, {c['offset'][1]} px"


def _regions_text(c) -> str:
    aligner = c["aligner"] or {}
    return f" ({aligner['inliers']} Of {aligner['tiles']} Regions)" if aligner.get("tiles") else ""


def _state_text(c) -> str:
    """The state table of spec section 7.4, in its words."""
    how = c["how"]
    if how in (HOW_ALIGNED, HOW_BEST_MATCH):
        return f"{how}: {_offset_text(c)}{_regions_text(c)}"
    if how in (HOW_FROM_EXPERIMENT, HOW_BY_HAND):
        return f"{how}: {_offset_text(c)}"
    return how


def _file_actions(c) -> list:
    """What a file that cannot be read offers. A drive that is not connected may only need plugging back in, and every
    file on it comes back at once, so Look Again comes first (spec 7.11)."""
    problem = c.get("file_problem")
    if not problem:
        return []
    return ["Relink"] if problem in (FILE_MISSING, FILE_CHANGED) else ["Look Again", "Relink"]


def _actions(well, c) -> list:
    """What a refused channel offers, in the order of spec 7.4. Try only when there is something to try, and Treat As
    Same Field in its place when a yes is what would give something to try (spec 7.3). A file that cannot be read offers
    its own ahead of them all, since nothing else can be checked without it."""
    file_actions = _file_actions(c)
    if c["how"] not in _HOW_REFUSES:
        return file_actions
    actions = ["Check By Eye", "Use No Offset"]
    if _can_try(c):
        dx, dy = c["aligner"]["offset"]
        actions.insert(0, f"Try {dx}, {dy}")
    if _may_treat_as_same_field(well, c):
        actions.insert(0, "Treat As Same Field")
    return file_actions + actions


def _signal_text(c) -> str:
    """Spec 7.8. Numbers only, with no cause and no advice: why October's Hoechst exports are mostly zero is not
    known."""
    if c["role"] != zc.ROLE_STAIN or (c["zero_share"] or 0) <= _SPARSE_ZERO:
        return ""
    return f"{c['zero_share'] * 100:.1f}% Exact Zero, {c['saturated_share'] * 100:.0f}% Of Signal At Maximum"


def reason_words(reason) -> str:
    """The aligner's reason, a lower-case clause of its own (``fl_autoalign``), as words on this page: each word's first
    letter, past an opening bracket or a number joined on it, so ``(need`` and ``64-pixel`` rise and ``1485x1981`` stays."""
    return _WORD_START.sub(lambda m: m[1] + m[2].upper(), reason or "")


def _channel_state(well, c) -> dict:
    return {"text": _state_text(c), "refuses": c["how"] in _HOW_REFUSES, "amber": c["how"] in _HOW_AMBER,
            "actions": _actions(well, c), "reason": reason_words((c["aligner"] or {}).get("reason")), "signal": _signal_text(c),
            "file": c.get("file_problem") or ""}


def _well_state(well) -> dict:
    """The worst of a well's channels, for its one line. A well in trouble opens by itself. A file that cannot be read
    comes ahead of any alignment, which cannot be checked without it."""
    problem = next((c["file_problem"] for c in well["channels"] if c.get("file_problem")), None)
    if problem:
        return {"text": problem, "trouble": True}
    hows = {c["how"] for c in well["channels"]}
    worst = next((how for how in _HOW_WORST_FIRST if how in hows), "")
    return {"text": worst, "trouble": worst in _HOW_REFUSES}


def _drawn(S) -> list:
    """``(well, channel)`` for everything the figure draws, each channel once."""
    drawn = []
    for well in S["wells"]:
        ids = set()
        for _view, channels in _cells(S, well):
            for c in channels:
                if c["id"] not in ids:
                    ids.add(c["id"])
                    drawn.append((well, c))
    return drawn


def _alignment_lines(S) -> list:
    """``(text, amber)``, worst first. A state that is fine is counted once it spans wells, since it needs no action,
    but Best Match and No Offset are each named wherever they are. A refused channel is ``not_ready``'s to say."""
    by_how = {}
    for well, c in _drawn(S):
        if c["how"] != HOW_REFERENCE and c["how"] not in _HOW_REFUSES:
            by_how.setdefault(c["how"], []).append((well, c))
    lines = []
    for how in _HOW_WORST_FIRST:
        members = by_how.get(how, [])
        wells = {well["id"] for well, _ in members}
        if len(wells) > 1 and how not in _HOW_AMBER:
            lines.append((f"{how}: {_count(len(wells))}", False))
            continue
        for well, c in members:
            word, _, detail = _state_text(c).partition(": ")
            several = sum(other["id"] != well["reference"] for other in well["channels"]) > 1
            who = f"{_well_name(S, well)} {c['name']}" if several else _well_name(S, well)
            lines.append((f"{word}: {who} {detail}".rstrip(), how in _HOW_AMBER))
    return lines


def _whole_image_text(well) -> str:
    """What a scale implies, so a wrong number can be caught by anyone who knows the well's size (spec 7.9)."""
    H, W = _reference(well)["shape"]
    um = well["scale"]["um_per_px"]
    return f"Whole Image {W * um / 1000:.1f} x {H * um / 1000:.1f} mm"


def _scale_lines(S) -> list:
    """``(text, amber)``, grouped by source and value, with amber first. Amber only for Typed and None (spec 7.2)."""
    groups = {}
    for well in S["wells"]:
        scale = well["scale"]
        groups.setdefault((scale["state"], scale["um_per_px"]), []).append(well)
    lines = []
    for (state, um), wells in groups.items():
        if state == SCALE_NONE:
            text = f"None On {_count(len(wells))}"
        elif len(wells) == 1:
            text = f"{_well_name(S, wells[0])} {state} {um:g} um/px, {_whole_image_text(wells[0])}"
        else:
            text = f"{_count(len(wells))} {state} {um:g} um/px, {_well_name(S, wells[0])} {_whole_image_text(wells[0])}"
        lines.append((f"Scale: {text}", state in _SCALE_AMBER))
    return sorted(lines, key=lambda line: not line[1])


def _drawn_by_key(S) -> dict:
    """``{contrast key: [(well, channel)]}`` for what is drawn: the stains, or with no stain whatever there is. A DIC's
    range is not a claim anyone needs checked beside a stain's."""
    by_key = {}
    for well, c in _drawn(S):
        by_key.setdefault(c["contrast_key"], []).append((well, c))
    stains = {k: v for k, v in by_key.items() if v[0][1]["role"] == zc.ROLE_STAIN}
    return stains or by_key


def _contrast_lines(S) -> list:
    """``(text, amber)``, with amber first. One predicate on resolved values: do panels of one stain match on min, max
    and gamma? Gamma other than 1 on a stain and a range that differs across one are amber (spec 7.2, 7.8)."""
    lines = []
    for members in _drawn_by_key(S).values():
        name = members[0][1]["name"]
        is_stain = members[0][1]["role"] == zc.ROLE_STAIN
        resolved = [(well, resolved_contrast(S, c)) for well, c in members]
        if len({(tuple(ct["min"]), tuple(ct["max"]), ct["gamma"]) for _, ct in resolved}) > 1:
            parts = [f"{_well_name(S, well)} {_range_text(ct)}{_gamma_text(ct)}" for well, ct in resolved]
            lines.append((f"Contrast: {name} Differs: {', '.join(parts)}", is_stain))
            continue
        same = _range_text(resolved[0][1]) if len(resolved) == 1 else "Same In All Wells"
        gamma = resolved[0][1]["gamma"]
        lines.append((f"Contrast: {name} {same}, Gamma {gamma:g}", is_stain and gamma != 1))
    return sorted(lines, key=lambda line: not line[1])


def _zero_share_notes(S) -> list:
    """Spec 7.8: one stain whose files differ by 50 points of exact zero are not the same kind of export."""
    notes = []
    for members in _drawn_by_key(S).values():
        if members[0][1]["role"] != zc.ROLE_STAIN:
            continue
        low = min(members, key=lambda m: m[1]["zero_share"])
        high = max(members, key=lambda m: m[1]["zero_share"])
        if high[1]["zero_share"] - low[1]["zero_share"] >= _ZERO_DIFFERS:
            notes.append(f"These Wells' {low[1]['name']} Files Differ: "
                         f"{_well_name(S, low[0])} {low[1]['zero_share'] * 100:.0f}% Zero, "
                         f"{_well_name(S, high[0])} {high[1]['zero_share'] * 100:.0f}% Zero")
    return notes


def _hidden_rows(S, hidden) -> list:
    """``(well, channel, share)`` past the line. ``hidden`` is ``{(well_id, stain kind): share}``, the largest of the well's
    Merged panels. It only matters where that stain's own panel is not in the figure for that well, since then nothing else
    shows the stain."""
    rows = []
    for well, c in _drawn(S):
        kind = _kind_of(c)
        share = (hidden or {}).get((well["id"], kind), 0)
        if share > _HIDDEN_SHARE and kind not in views_for(S, well):
            rows.append((well, c, share))
    return rows


def _hidden_words(names, stain, share) -> str:
    """Up To and A Panel, since the number is the largest panel's: the same stain over the whole frame can read far less."""
    return f"{names}: Up To {share * 100:.0f}% Of {stain} Reads As White In A Merged Panel"


def _hidden_lines(S, hidden) -> list:
    """Spec 7.7, as ``(well_id, text)``."""
    return [(well["id"], _hidden_words(_well_name(S, well), c["name"], share)) for well, c, share in _hidden_rows(S, hidden)]


def _hidden_summary(S, hidden, *, footer_says_it) -> list:
    """What the page says, one line per stain: the line is common on lightly hidden wells, so nine of them must not push the
    table out of view, and with one well the footer already says it, unless an amber contrast line holds that place (spec 7.2,
    one note per cause)."""
    rows = _hidden_rows(S, hidden)
    if not rows or (len(rows) < 2 and footer_says_it):
        return []
    by_stain = {}
    for well, c, share in rows:
        by_stain.setdefault(c["contrast_key"], []).append((_well_name(S, well), c["name"], share))
    return [_hidden_words(", ".join(name for name, _, _ in members), members[0][1], max(share for _, _, share in members))
            for members in by_stain.values()]


def _min_is_white_note(S) -> list:
    """Spec 7.8: a file whose TIFF says MinIsWhite opens inverted, which is a correction, so it is said."""
    names = [f"{_well_name(S, well)} {c['name']}" for well, c in _drawn(S) if c["min_is_white"]]
    return [f"These Files Say Min Is White, So They Open Inverted: {', '.join(names)}"] if names else []


def _file_notes(S) -> list:
    """Spec 7.11, inline: one line per cause, drawn or not, each with its file's name, since that is all an old project
    has to look for it by."""
    by_problem = {}
    for well in S["wells"]:
        for c in well["channels"]:
            if c.get("file_problem"):
                name = ntpath.basename(c["file"]["path"])
                by_problem.setdefault(c["file_problem"], []).append(f"{_well_name(S, well)} {c['name']} ({name})")
    return [f"{problem}: {', '.join(names)}" for problem, names in by_problem.items()]


def _blank_note(S) -> list:
    wells = [_well_name(S, w) for w in S["wells"] if not all(view_channels(S, w, v) for v in views_for(S, w))]
    return [f"These Wells Have Blank Panels: {', '.join(wells)}"] if wells else []


def _panel_name(S, p) -> str:
    return p["label"] or _well_name(S, _find_well(S, p["well"]))


def _bar_note(S, layout) -> list:
    """A bar asked for, with a scale to draw it from, that the drawing list left out because it does not fit. Read from
    the drawing list, so this says what really happened and the fit rule stays in one place."""
    drawn = {(op["row"], op["panel"]) for op in zg.figure_ops(S, layout) if op.get("role") == "scalebar"}
    missing = [p for p in layout.panels if p["show_bar"] and p["um_per_px"] is not None and not p["blank"]
               and (p["row"], p["column"]) not in drawn]
    if not missing:
        return []
    names = ", ".join(f"{_panel_name(S, p)} Panel {p['column'] + 1}" for p in missing)
    return [f"A Bar This Long Does Not Fit {names}, So It Is Not Drawn There. Enter A Shorter Length."]


def _rounding_note(S, layout) -> list:
    """Spec 7.9: one message for a typed length that a whole number of pixels misses by more than 2%. The record has what was
    drawn. An automatic length is a round number by choice, so it has nothing to say."""
    if S["style"]["scale"]["mode"] != "manual":
        return []
    for op in zg.figure_ops(S, layout):
        if op.get("role") == "scalebar" and abs(op["w"] - op["barPx"]) > _BAR_ROUNDS * op["barPx"]:
            return [f"A {zg.format_length(op['lengthUm'])} Bar Comes To {op['barPx']:.1f} Px At This Height, So It Is Drawn "
                    f"{op['w']} Px, More Than 2% Off."]
    return []


def _reduction_note(S, layout) -> list:
    """Spec 7.8. A sparse stain dims as it is reduced, so rows of one view at one zoom level that differ in reduction by
    more than 10% are not showing the same brightness at the same contrast. A factor below 1 is an enlargement, which
    dims nothing, so it counts as 1. One note, for the first level it finds."""
    by_cell = {}
    for p in layout.panels:
        if not p["blank"]:
            by_cell.setdefault((p["view"], p["level"]), []).append((p["box"]["w"] / p["img"]["w"], p))
    for (_view, level), factors in by_cell.items():
        low, high = min(factors, key=lambda f: f[0]), max(factors, key=lambda f: f[0])
        if max(1.0, high[0]) > _REDUCTION_DIFFERS * max(1.0, low[0]):
            return [f"Panel {level + 1} Is Reduced Unevenly: {_panel_name(S, low[1])} {low[0]:.2f} x, "
                    f"{_panel_name(S, high[1])} {high[0]:.2f} x"]
    return []


def _section_headers(S, scale_lines) -> dict:
    """Every fold says its state, so a folded section still gives the answer (spec 7.2)."""
    contrast = ""
    first = next(iter(_drawn_by_key(S).values()), None)
    if first:
        c = first[0][1]
        contrast = f"{c['name']} {_range_text(resolved_contrast(S, c))}"
        shared_by = sum(o["contrast_key"] == c["contrast_key"] for w in S["wells"] for o in w["channels"])
        if shared_by > 1 and c["contrast_key"] not in S["unshared"]:
            contrast += f", Shared By {shared_by}"
    return {"Boxes": f"{S['nPanels']} Panels, Aspect {S['zoomAspect']:g}",
            "Contrast": contrast,
            "Scale Bar": scale_lines[0][0].removeprefix("Scale: ") if scale_lines else "",
            "Style": f"Outline {'On' if outline_on(S) else 'Off'}",
            "Export Options": f"{S['export']['dpi']} DPI, Panel Height {S['export']['panelH']} Px"}


@dataclass(frozen=True)
class Status:
    """What the figure says about itself, all from :func:`figure_status`.

    - ``ready``, ``refusal``: whether an export of the whole figure goes ahead, and the sentence if not.
    - ``not_ready``: ``[(well_id, name, reason)]`` for the footer's ``Not Ready: F1 Alignment`` and its Show F1, which
      opens that id, since a label can repeat.
    - ``scale_lines``, ``contrast_lines``, ``alignment_lines``: what the export will carry, worst first.
    - ``check_lines``: the Export Check, at most three lines: the first of each, with the refusal in alignment's place,
      and a stain hidden in Merged in the place of a contrast line that has nothing amber to say (spec 7.2, 7.7, 7.8).
    - ``amber``: those of all these lines to draw in amber.
    - ``notes``: one amber note per cause, on the page rather than in the footer.
    - ``hidden_wells``: ``[well_id]`` of the wells whose stain Merged hides, for Use Stain On Top beside that line.
    - ``hidden_lines``: those lines in ``notes``, one per well as the legend wants them, and ``hidden_summary``, what the page
      shows in their place: nothing if the footer says the one there is.
    - ``channel_states``: ``{channel_id: {text, refuses, amber, actions, reason, signal, file}}``. ``refuses`` is about
      alignment, and ``file`` says why the file cannot be read, or is blank.
    - ``well_states``: ``{well_id: {text, trouble}}``, for each well's one line.
    - ``section_headers``: ``{fold title: state}``, and ``amber_sections``, the titles of those the Export Check has an amber
      line about, whose header says it folded (spec 7.2).
    """
    ready: bool
    refusal: str | None
    not_ready: list
    scale_lines: list
    contrast_lines: list
    alignment_lines: list
    check_lines: list
    amber: list
    notes: list
    hidden_wells: list
    hidden_lines: list
    hidden_summary: list
    channel_states: dict
    well_states: dict
    section_headers: dict
    amber_sections: tuple = ()


def figure_status(S, *, hidden=None) -> Status:
    """Every note, refusal and state of a figure. Nothing in ``S`` says how much stain Merged hides, so ``hidden`` hands
    that in: ``{(well_id, stain kind): share}``, from ``zoom_render.hidden_shares``."""
    refusal = export_refusal(S)
    scale, contrast, alignment = _scale_lines(S), _contrast_lines(S), _alignment_lines(S)
    hidden_lines = _hidden_lines(S, hidden)
    hidden_first = hidden_lines[0][1] if hidden_lines else None
    amber = [text for text, is_amber in alignment + scale + contrast if is_amber]
    # Amber comes first, so an amber contrast line is the first: a gamma, or a range that differs across one stain, has to be named.
    contrast_says = contrast[0][0] if contrast else None
    third = contrast_says if not hidden_first or (contrast and contrast[0][1]) else hidden_first
    firsts = [refusal or (alignment[0][0] if alignment else None), scale[0][0] if scale else None, third]
    notes = (_file_notes(S) + _blank_note(S) + _zero_share_notes(S) + [text for _, text in hidden_lines]
             + _min_is_white_note(S))
    if S["layout"] == LAYOUT_ZOOM and S["wells"]:
        layout = figure_layout(S)
        notes += _bar_note(S, layout) + _rounding_note(S, layout) + _reduction_note(S, layout)
    return Status(ready=refusal is None, refusal=refusal,
                  not_ready=[(well["id"], _well_name(S, well), reason) for well, reason in _not_ready(S)],
                  scale_lines=[text for text, _ in scale], contrast_lines=[text for text, _ in contrast],
                  alignment_lines=[text for text, _ in alignment], check_lines=[line for line in firsts if line],
                  amber=(amber + ([refusal] if refusal and refusal != NOTHING_TO_EXPORT else [])
                         + ([hidden_first] if hidden_first else [])),
                  notes=notes, hidden_wells=list(dict.fromkeys(well_id for well_id, _ in hidden_lines)),
                  hidden_lines=[text for _, text in hidden_lines],
                  hidden_summary=_hidden_summary(S, hidden, footer_says_it=third == hidden_first),
                  channel_states={c["id"]: _channel_state(w, c) for w in S["wells"] for c in w["channels"]},
                  well_states={w["id"]: _well_state(w) for w in S["wells"]},
                  section_headers=_section_headers(S, scale),
                  amber_sections=tuple(title for title, lines in (("Contrast", contrast), ("Scale Bar", scale))
                                       if any(is_amber for _, is_amber in lines)))
