"""Fixed Blue / Green / Red fluorescence channel slots: identity, record accessors, exact per-color
clearing, readout status, and RGB plane selection.

Pure: numpy + tifffile only, no Qt and no app-state imports, so every rule here is unit-tested in
``test_fl_slots.py``. The runtime fluorescence dict these functions operate on is the AppState ``"fl"``
entry, shaped::

    {"channels": {cid: record}, "gates": {cid: gate}, "gate_channel": cid | None,
     "readout_flatfield": {cid: {"applied", "method", "scope", "rot", "offset"}}}

A channel id (cid) is FIXED per color in every well and session: Blue "0", Green "1", Red "2". It is a
decimal string so it survives the JSON round-trip of per-cell readouts and gates, the ``partition(":")``
parsing of ``"{cid}:{group}"`` gate labels, and ``int(cid)`` consumers. Removing a color never renumbers
another; loading a new file into a row REUSES that row's cid, which is why :func:`clear_channel` must drop
the cid's derived data exactly and completely. Design:
docs/superpowers/specs/2026-09-14-per-color-fluorescence-channels-design.md (sections 4 and 5).
"""
from __future__ import annotations

import os
from typing import NamedTuple

import numpy as np


class Slot(NamedTuple):
    cid: str        # "0" | "1" | "2" - the stable identity key
    key: str        # "blue" | "green" | "red" - metadata (display color, stored member name)
    label: str      # "Blue" | "Green" | "Red" - operator-facing row label
    rgb_index: int  # plane index in a photometric-RGB file: red 0, green 1, blue 2


SLOTS = (Slot("0", "blue", "Blue", 2), Slot("1", "green", "Green", 1), Slot("2", "red", "Red", 0))
SLOT_BY_CID: dict[str, Slot] = {s.cid: s for s in SLOTS}
SLOT_BY_KEY: dict[str, Slot] = {s.key: s for s in SLOTS}
_SLOT_BY_RGB_INDEX: dict[int, Slot] = {s.rgb_index: s for s in SLOTS}


def _slot(cid) -> Slot:
    slot = SLOT_BY_CID.get(cid) if isinstance(cid, str) else None
    if slot is None:
        raise ValueError(f"unknown fluorescence channel id {cid!r}; expected one of "
                         f"{sorted(SLOT_BY_CID)}")
    return slot


def new_channel(cid: str) -> dict:
    """A fresh channel record for ``cid`` (a new dict and a new offset list on every call)."""
    slot = _slot(cid)
    return {"cid": slot.cid, "slot": slot.key, "plane": None, "path": None, "orig_name": None,
            "name": "", "mode": "intensity", "rot": 0, "offset": [0, 0], "collapse": "plane",
            "base_levels": None, "capture_field": None, "file_missing": False}


def _records(fl) -> dict:
    """The cid -> record dict for READING. Never creates it: a reader must not add keys to state."""
    recs = (fl or {}).get("channels")
    if recs is None:
        return {}
    if not isinstance(recs, dict):
        raise TypeError(f"fl['channels'] is a {type(recs).__name__}, not the cid-keyed record dict; "
                        "the legacy list of widget rows must be replaced before these accessors run")
    return recs


def channels(fl: dict) -> dict:
    """The cid -> record dict, created on first use. Returns the SAME dict object stored in ``fl``."""
    recs = fl.setdefault("channels", {})
    if not isinstance(recs, dict):
        raise TypeError(f"fl['channels'] is a {type(recs).__name__}, not the cid-keyed record dict; "
                        "the legacy list of widget rows must be replaced before these accessors run")
    return recs


def channel(fl: dict, cid: str) -> dict | None:
    """The stored record for ``cid``, or None. Does not create one."""
    _slot(cid)
    return _records(fl).get(cid)


def ensure_channel(fl: dict, cid: str) -> dict:
    """The stored record for ``cid``, creating a :func:`new_channel` record if there is none."""
    _slot(cid)
    recs = channels(fl)
    rec = recs.get(cid)
    if rec is None:
        rec = new_channel(cid)
        recs[cid] = rec
    return rec


def loaded_cids(fl: dict) -> list[str]:
    """Cids whose record holds a plane, in SLOTS order (Blue, Green, Red) whatever the load order."""
    recs = _records(fl)
    return [s.cid for s in SLOTS if (recs.get(s.cid) or {}).get("plane") is not None]


def present_cids(fl: dict) -> list[str]:
    """Cids with any record (loaded or metadata-only / file missing), in SLOTS order."""
    recs = _records(fl)
    return [s.cid for s in SLOTS if recs.get(s.cid) is not None]


def plane(fl: dict, cid: str):
    """The 2-D plane stored for ``cid`` (native dtype), or None."""
    rec = channel(fl, cid)
    return None if rec is None else rec.get("plane")


def display_name(fl: dict, cid: str) -> str:
    """The operator's stain name for ``cid`` if non-blank (stripped), else the slot label."""
    slot = _slot(cid)
    rec = _records(fl).get(cid) or {}
    return str(rec.get("name") or "").strip() or slot.label


def cid_to_name(fl: dict) -> dict[str, str]:
    """``{cid: display_name}`` for every present channel, in SLOTS order."""
    return {c: display_name(fl, c) for c in present_cids(fl)}


def _as_rot(value):
    try:
        return int(value) % 4
    except (TypeError, ValueError):
        return None


def initial_rot(fl: dict) -> int:
    """Rotation for a newly added color: the quarter-turn count shared by ALL loaded channels, else 0
    (also 0 when nothing is loaded). Metadata-only (file missing) channels do not vote."""
    recs = _records(fl)
    rots = {_as_rot(recs.get(c, {}).get("rot", 0)) for c in loaded_cids(fl)}
    if len(rots) == 1:
        only = rots.pop()
        return 0 if only is None else only
    return 0


def legacy_slot_cid(fl_color: str | None) -> str:
    """The row a single-channel (schema v3) session's fluorescence lands in, from its saved display
    color: blue "0", green "1", red "2"; any other color (magenta, cyan, gray) or none -> Blue "0"."""
    key = fl_color.strip().lower() if isinstance(fl_color, str) else ""
    slot = SLOT_BY_KEY.get(key)
    return slot.cid if slot is not None else SLOTS[0].cid


# Fields released IN PLACE when a record is cleared, so a stale alias to the old record can neither
# render the removed plane nor keep a gigabyte-sized array alive.
_HEAVY_FIELDS = ("plane", "capture_field", "base_levels")


def clear_channel(fl: dict, cells: list | None, cid: str) -> None:
    """Drop EVERYTHING derived from color ``cid``, together, and nothing belonging to another color.

    Removes each cell's ``fl[cid]`` and ``fl_raw[cid]`` (and the cell's ``fl`` / ``fl_raw`` key when that
    empties it), ``readout_flatfield[cid]``, ``gates[cid]`` and the channel record; resets
    ``gate_channel`` to None only if it named ``cid``. The removed record's plane, capture field and
    display levels are released in place; its rotation and offset stay readable. Callers read anything
    they must keep (name, mode, rot) BEFORE calling. Raw and active readouts and their provenance go
    together (RESEARCH_NOTEBOOK 2026-07-15), so a reused cid can never inherit another stain's data.
    Does not mark the session dirty: nested mutation is invisible to the AppState hook, so callers call
    ``_mark_dirty()``.
    """
    _slot(cid)
    for c in (cells or []):
        for key in ("fl", "fl_raw"):
            per_cid = c.get(key)
            if isinstance(per_cid, dict) and cid in per_cid:
                del per_cid[cid]
                if not per_cid:
                    del c[key]
    for key in ("readout_flatfield", "gates"):
        by_cid = fl.get(key)
        if isinstance(by_cid, dict):
            by_cid.pop(cid, None)
    rec = _records(fl).pop(cid, None)
    if isinstance(rec, dict):
        for heavy in _HEAVY_FIELDS:
            rec[heavy] = None
    if fl.get("gate_channel") == cid:
        fl["gate_channel"] = None


def gates_for_targeting(fl: dict) -> dict:
    """``{gate_channel: its gate}`` when the operator chose a color for targeting and that color has a
    gate; else ``{}``. A new dict every call (the gate config itself is not copied). Other colors'
    gates are remembered but never select or exclude cells."""
    fl = fl or {}
    gc = fl.get("gate_channel")
    if not isinstance(gc, str) or gc not in SLOT_BY_CID:
        return {}
    gate = (fl.get("gates") or {}).get(gc)
    return {gc: gate} if gate else {}


def measures_intensity(fl: dict, cid: str) -> bool:
    """True when Compute Per-Cell Readouts measures color ``cid``: its readout mode is Intensity, which is also
    what an unset mode or a missing record means. An Object-mode color is skipped by Compute, so any readouts
    it holds are never brought up to date. The ONE rule the compute, the status line and the export preview's
    gate warning share."""
    _slot(cid)
    return ((_records(fl).get(cid) or {}).get("mode") or "intensity") == "intensity"


def _as_offset(value):
    if isinstance(value, (list, tuple, np.ndarray)) and len(value) == 2:
        try:
            return (int(value[0]), int(value[1]))
        except (TypeError, ValueError):
            return None
    return None


def readouts_out_of_date(fl: dict, cid: str) -> bool:
    """True when ``cid``'s readout provenance records the rotation and offset used at compute time AND
    either differs from the channel's current value. Legacy provenance without both keys, no
    provenance, or no record -> False. Present-but-unreadable provenance -> True (it cannot prove the
    readouts match the current alignment).

    Also True — whatever else the provenance holds — when the color's file is now placed
    pixel-for-pixel on a slightly different canvas (runtime ``size_fit == "canvas"``) but the readouts
    were not measured that way: before 2026-10-01 such a file was STRETCHED to the bright field's size,
    a geometry that misplaced cells by up to tens of pixels toward the frame edges."""
    _slot(cid)
    prov = ((fl or {}).get("readout_flatfield") or {}).get(cid)
    rec = _records(fl).get(cid)
    if (isinstance(prov, dict) and rec is not None and rec.get("size_fit") == "canvas"
            and prov.get("size_fit") != "canvas"):
        return True
    if not isinstance(prov, dict) or rec is None or "rot" not in prov or "offset" not in prov:
        return False
    then_rot, then_off = _as_rot(prov.get("rot")), _as_offset(prov.get("offset"))
    if then_rot is None or then_off is None:
        return True
    return (then_rot != _as_rot(rec.get("rot", 0))
            or then_off != _as_offset(rec.get("offset", [0, 0])))


# ---- what a targeting gate selected its cells FROM ----------------------------------------------------
# A focal-band plan keeps the cells its gate selected at Compute Bands, and the band export writes those
# cells later. The plan therefore records the gate AND the readouts it read; the export preview compares
# both with the live state, and the band manifest's ``readouts_out_of_date`` describes the readouts the
# band's cells were chosen with — not whatever was recomputed afterwards (review finding, 2026-09-15).

def _gate_selection_key(gate):
    """``gate`` reduced to what decides which cells it selects and how they are labelled, or None when it
    cannot be read as a gate. Mirrors how ``fl_channels.resolve_gates`` and ``cap_gate_targets`` READ a
    gate: thresholds as sorted floats; per group, in order, its name, truthy exclude / target, and the cap
    ``int(limit or 0)`` where anything <= 0 means no cap. Explore writes "no cap" as ``limit: 0`` and the
    Gate dialog omits the key — the same gate, so it must not look like a gate change."""
    try:
        thresholds = tuple(sorted(float(t) for t in gate["thresholds"]))
        groups = []
        for g in gate["groups"]:
            try:
                cap = int(g.get("limit") or 0)
            except (TypeError, ValueError):
                cap = 0
            groups.append((g.get("name"), bool(g.get("exclude")), bool(g.get("target")), max(cap, 0)))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return thresholds, tuple(groups)


def same_targeting_gates(a, b) -> bool:
    """True when two ``{cid: gate}`` dicts (:func:`gates_for_targeting`'s shape) select and label the same
    cells: the same colors, each gate equal under the resolve/cap reading. A gate that cannot be read that
    way is compared by plain equality, so an unreadable change is never hidden."""
    a, b = a or {}, b or {}
    if set(a) != set(b):
        return False
    for cid in a:
        ka, kb = _gate_selection_key(a[cid]), _gate_selection_key(b[cid])
        if ka is None or kb is None:
            if a[cid] != b[cid]:
                return False
        elif ka != kb:
            return False
    return True


def _exact_value(v) -> str:
    try:
        return float(v).hex()          # exact, and one spelling for numpy and Python floats ('nan' for NaN)
    except (TypeError, ValueError):
        return repr(v)


def readout_signature(cells, cid) -> str:
    """Digest of every cell's ``fl[cid]`` readout — the numbers a gate on ``cid`` selects cells from. Exact
    values keyed by cell id, independent of list order; cells with no value for ``cid`` (None) are skipped,
    as ``resolve_gates`` skips them. Any changed value, or a cell gaining or losing a readout, changes the
    digest; another color's values never do."""
    import hashlib
    pairs = sorted((str(c.get("id")), _exact_value(v)) for c in (cells or [])
                   if isinstance(c.get("fl"), dict) and (v := c["fl"].get(cid)) is not None)
    h = hashlib.blake2b(digest_size=16)
    for cell_id, value in pairs:
        h.update(f"{cell_id}={value}\n".encode())
    return h.hexdigest()


def readout_basis(fl, cells, cid) -> dict:
    """What ``cid``'s readouts are right now: ``{"rot", "offset"}`` = the alignment its provenance says they
    were computed at (None when unrecorded) and ``"signature"`` = :func:`readout_signature`. A band plan
    stores this per gated color; :func:`readouts_changed_since` compares it with the live readouts. The
    alignment is kept beside the values because a recompute at another alignment is new readouts even
    when the numbers happen to coincide."""
    prov = ((fl or {}).get("readout_flatfield") or {}).get(cid)
    prov = prov if isinstance(prov, dict) else {}
    offset = _as_offset(prov.get("offset"))
    return {"rot": _as_rot(prov.get("rot")), "offset": (list(offset) if offset is not None else None),
            "signature": readout_signature(cells, cid)}


def readouts_changed_since(basis, fl, cells, cid) -> bool:
    """True when ``cid``'s readouts are no longer the ones ``basis`` (a :func:`readout_basis` record) was
    taken from — recomputed at another alignment, or with any different value. Only ``cid``'s own
    readouts count. No basis (nothing was recorded) -> False: there is nothing to compare against."""
    if not isinstance(basis, dict):
        return False
    live = readout_basis(fl, cells, cid)
    if basis.get("signature") != live["signature"]:
        return True
    # An alignment the readouts never recorded (None: restored from a session whose provenance predates
    # rot/offset) is unknown, not a different alignment: a recompute with nothing changed records rot 0 /
    # offset [0, 0] beside identical values, and that is not new readouts.
    return any(basis.get(k) is not None and basis.get(k) != live[k] for k in ("rot", "offset"))


def cells_missing_readout(cells, cid) -> list:
    """The KEPT (not excluded) outlined cells with no readout for ``cid`` while other cells have one: cells added
    after the last Compute Per-Cell Readouts — a well segmented again on its own, a hand-drawn outline. Compute
    gives every outlined cell a value (NaN counts as one), so a None on an outlined cell was never computed; a
    cell with no outline is left out, because Compute cannot give it one. ``[]`` when no cell has a readout for
    ``cid`` at all: that color is "not computed", said by its own rule. An excluded cell is not counted: no gate
    targets it and its Raman is left out of analysis."""
    def _has(c):
        per = c.get("fl")
        return isinstance(per, dict) and per.get(cid) is not None
    cells = cells or []
    if not any(_has(c) for c in cells):
        return []
    return [c for c in cells if not c.get("excluded") and c.get("outline") and not _has(c)]


def stale_readout_cids(fl: dict, cells: list | None) -> list[str]:
    """Loaded cids whose readouts cannot be shown as current, in SLOTS order: the last compute failed
    (``readout_error``), they are out of date (:func:`readouts_out_of_date`), kept cells added since the
    compute have none (:func:`cells_missing_readout`), or the color is in Object mode yet holds readouts
    from an earlier compute (Compute never brings those up to date). The one rule behind the readout
    line's orange colour and its visibility."""
    cells = cells or []
    return [cid for cid in loaded_cids(fl)
            if (channel(fl, cid) or {}).get("readout_error")
            or readouts_out_of_date(fl, cid)
            or cells_missing_readout(cells, cid)
            or (not measures_intensity(fl, cid)
                and any((c.get("fl") or {}).get(cid) is not None for c in cells))]


def readout_line_needed(fl: dict, cells: list | None) -> bool:
    """Whether the readout status line has something the operator must act on, so it is shown: a loaded
    color is stale (:func:`stale_readout_cids`), a loaded Intensity-mode color has never been computed
    (no cell holds a readout for it), or a color's file is missing. False when nothing is loaded and when
    every loaded color is current — the line then carries no instruction and is hidden. Display only: it
    changes no readout."""
    if stale_readout_cids(fl, cells):
        return True
    recs = _records(fl)
    if any((recs.get(s.cid) or {}).get("plane") is None and (recs.get(s.cid) or {}).get("file_missing")
           for s in SLOTS):
        return True
    with_readouts = {k for c in (cells or []) if isinstance(c.get("fl"), dict)
                     for k, v in c["fl"].items() if v is not None}
    return any(measures_intensity(fl, cid) and cid not in with_readouts for cid in loaded_cids(fl))


def alignment_in_use(fl: dict) -> list[str]:
    """Plain-language list of the per-color alignment settings that are away from their defaults, for
    every color with a record (loaded or file missing: a missing file keeps its rotation and offset for
    when it is added again). A non-zero rotation or alignment offset changes where that color's
    readouts are sampled, so a control holding one must never be hidden. ``[]`` when all are at
    identity."""
    out = []
    for s in SLOTS:
        rec = _records(fl).get(s.cid)
        if rec is None:
            continue
        rot = _as_rot(rec.get("rot", 0)) or 0
        off = _as_offset(rec.get("offset", [0, 0])) or (0, 0)
        if rot:
            out.append(f"{s.label} is rotated {90 * rot}°")
        if off != (0, 0):
            out.append(f"{s.label} has an alignment offset of ({off[0]}, {off[1]}) pixels")
    return out


def flatfield_corrected_cids(fl: dict) -> list[str]:
    """Cids, in SLOTS order, whose readout provenance says they were computed WITH flat-field correction
    (``readout_flatfield[cid]["applied"]`` is True) and whose channel record still exists. With the
    flat-field checkbox off, those readouts are corrected while the window says raw: the next Compute
    would silently replace them with uncorrected values, so the flat-field control counts as in use."""
    prov = (fl or {}).get("readout_flatfield") or {}
    recs = _records(fl)
    return [s.cid for s in SLOTS
            if s.cid in recs and isinstance(prov.get(s.cid), dict) and prov[s.cid].get("applied") is True]


def readout_status_text(fl: dict, cells: list | None) -> str:
    """Per-color readout status line, e.g. ``"Readouts: Blue ✓ · Green out of date · Red not loaded"``.

    Per slot, in SLOTS order and by slot label, first match wins: ``not loaded`` (no record, or a record
    with neither a plane nor a missing file), ``file missing`` (metadata-only record), ``failed`` (the
    record carries ``readout_error``: the last compute for this color raised — its earlier readouts are
    kept, but the indicator never shows ✓ for it), ``not recomputed (Object mode)`` / ``not computed
    (Object mode)`` (the color's mode is Object — :func:`measures_intensity` — so Compute skips it: readouts
    it holds are from an earlier compute and never shown as ✓, and "out of date" would ask for a recompute
    it never gets), ``not computed`` (no cell has a non-None readout for it; NaN counts as computed;
    provenance alone does not count), ``out of date`` (:func:`readouts_out_of_date`), ``missing for N
    cells`` (:func:`cells_missing_readout`: kept cells added since the last compute), else ``✓``.
    ``"Readout Not Computed"`` when no channel record exists at all. ``readout_error`` is runtime-only
    (never persisted).
    """
    recs = _records(fl)
    if not any(recs.get(s.cid) is not None for s in SLOTS):
        return "Readout Not Computed"
    with_readouts: set = set()
    for c in (cells or []):
        per_cid = c.get("fl")
        if isinstance(per_cid, dict):
            with_readouts.update(k for k, v in per_cid.items() if v is not None)
    parts = []
    for s in SLOTS:
        rec = recs.get(s.cid)
        if rec is None:
            status = "not loaded"
        elif rec.get("plane") is None:
            status = "file missing" if rec.get("file_missing") else "not loaded"
        elif rec.get("readout_error"):
            status = "failed"
        elif not measures_intensity(fl, s.cid):
            status = ("not recomputed" if s.cid in with_readouts else "not computed") + " (Object mode)"
        elif s.cid not in with_readouts:
            status = "not computed"
        elif readouts_out_of_date(fl, s.cid):
            status = "out of date"
        elif missing := len(cells_missing_readout(cells, s.cid)):
            status = f"missing for {missing} cell{'' if missing == 1 else 's'}"
        else:
            status = "✓"
        parts.append(f"{s.label} {status}")
    return "Readouts: " + " · ".join(parts)


# Acceptance/warning threshold for an RGB file loaded into a color row (it never changes a value):
# refuse when the row's plane carries < 1 % of the strongest plane's summed signal; warn "possible
# multi-stain composite" when another plane carries >= 1 % of the row plane's. Rationale (measured
# 2026-09-14): the largest cross-plane leakage in real per-color exports is 0.09 % (LaminB1_Red.tif:
# green 49,699 and blue 22,945 against red 54,051,843), and the Keyence green scan-line is ~5 orders of
# magnitude below the stain plane; 1 % sits >10x above measured leakage and far below any real stain.
CROSS_PLANE_SIGNAL_FRACTION = 0.01

_LOAD_ONE = "load one channel per row"


def read_fl_file(path) -> tuple[np.ndarray, bool]:
    """Read a fluorescence tiff from a path (str or PathLike) or a binary file object (e.g. the
    ``io.BytesIO`` of a session-zip member): ``(array exactly as tifffile.imread returns it, page 0 is
    photometric RGB)``. One open serves both answers."""
    import tifffile
    src = path if hasattr(path, "read") else os.fspath(path)
    with tifffile.TiffFile(src) as tif:
        photometric_rgb = tif.pages.first.photometric == tifffile.PHOTOMETRIC.RGB
        arr = np.asarray(tif.asarray())
    return arr, bool(photometric_rgb)


class PlaneSelection(NamedTuple):
    plane: np.ndarray       # 2-D, native dtype, may be a view into the input
    plane_sums: tuple       # (red, green, blue) summed signal; () when no plane choice was made
    warning: str | None     # operator-facing composite warning, or None


def _plane_sum(p):
    """Summed signal of one plane: a Python int for integer data (wide accumulator, no overflow), a
    Python float for floating-point data (NaN ignored) so a faint float stain is not truncated to 0."""
    kind = p.dtype.kind
    if kind in "ub":
        return int(p.sum(dtype=np.uint64))
    if kind == "i":
        return int(p.sum(dtype=np.int64))
    return float(np.nansum(p, dtype=np.float64))


def _share(part, whole) -> str:
    return f"{100.0 * part / whole:.2f}%" if whole else "0.00%"


def select_slot_plane(arr, photometric_rgb: bool, slot_key: str) -> PlaneSelection:
    """Reduce a fluorescence file's array to the ONE plane a color row uses. No value is changed.

    * 2-D -> used as-is.
    * One plane on a third axis ((1, H, W) or (H, W, 1)) -> that plane.
    * Photometric RGB with 3 or 4 samples, channels-last or channels-first -> the row's color plane
      (red 0, green 1, blue 2; a 4th alpha plane is ignored everywhere). Refused (ValueError) when the
      row's plane carries < CROSS_PLANE_SIGNAL_FRACTION of the strongest plane's summed signal; the
      message names the plane holding the signal and the row to use. When another plane carries
      >= CROSS_PLANE_SIGNAL_FRACTION of the row plane's signal, the plane is returned with a composite
      warning.
    * Anything else (2 planes, 3/4 planes that are not RGB, >= 5 planes, an ambiguous or >3-D layout)
      -> ValueError telling the operator to load one channel per row.

    Select BEFORE any resample: resampling the selected plane is bit-identical to resampling every plane
    and then taking this one (per-plane cubic resize), at a third of the transient memory.
    """
    slot = SLOT_BY_KEY.get(slot_key) if isinstance(slot_key, str) else None
    if slot is None:
        raise ValueError(f"unknown fluorescence color row {slot_key!r}; expected one of "
                         f"{sorted(SLOT_BY_KEY)}")
    a = np.asarray(arr)
    if a.ndim == 2:
        return PlaneSelection(a, (), None)
    layout_error = (f"Unsupported fluorescence image layout (array shape {tuple(a.shape)}) — "
                    f"{_LOAD_ONE}, as a single-plane or RGB tiff.")
    if a.ndim != 3:
        raise ValueError(layout_error)
    small = [ax for ax in range(3) if int(a.shape[ax]) <= 4]
    if len(small) != 1 or small[0] == 1:
        raise ValueError(layout_error)
    axis = small[0]
    n = int(a.shape[axis])

    def _take(i):
        return a[i] if axis == 0 else a[..., i]

    if n == 1:
        return PlaneSelection(_take(0), (), None)
    if n == 2 or not photometric_rgb:
        not_rgb = "" if n == 2 else " and is not an RGB color image"
        raise ValueError(
            f"This fluorescence file has {n} image planes (array shape {tuple(a.shape)}){not_rgb}, so "
            f"its planes cannot be matched to the Blue, Green and Red rows — {_LOAD_ONE}.")
    sums = tuple(_plane_sum(_take(i)) for i in range(3))
    strongest = max(range(3), key=lambda i: sums[i])
    row_sum = sums[slot.rgb_index]
    if row_sum < CROSS_PLANE_SIGNAL_FRACTION * sums[strongest]:
        home = _SLOT_BY_RGB_INDEX[strongest]
        shares = ", ".join(f"{_SLOT_BY_RGB_INDEX[i].key} {_share(sums[i], sums[strongest])}"
                           for i in range(3))
        raise ValueError(
            f"The signal in this file is in the {home.key} plane, but this is the {slot.label} row — "
            f"load it into the {home.label} row. (Summed signal per plane, as a share of the "
            f"strongest: {shares}.)")
    others = [i for i in range(3) if i != slot.rgb_index and sums[i] > 0
              and sums[i] >= CROSS_PLANE_SIGNAL_FRACTION * row_sum]
    warning = None
    if others:
        listed = " and ".join(f"the {_SLOT_BY_RGB_INDEX[i].key} plane ({_share(sums[i], row_sum)} of "
                              f"the {slot.key} plane's signal)" for i in others)
        warning = (f"This {slot.label} file also has signal in {listed}. It may be a multi-stain "
                   f"composite; only the {slot.key} plane is used.")
    return PlaneSelection(_take(slot.rgb_index), sums, warning)


def channel_label(fl, cid) -> str:
    """The ONE operator-facing name of a color: ``"Green (LaminB1)"`` when a stain name is typed, else
    ``"Green"``. Used wherever the operator must tell colors apart (the "Gate used for targeting" and
    "Fluorescence channel" dropdowns, the export preview's Gate line, gate/readout logs, Explore's export
    summary). Machine-facing names (manifest gate channel, export target names) use display_name.

    Display-tolerant, unlike the cid-validating accessors: a cid outside SLOTS is returned as ``str(cid)``
    so a stray key is visible rather than silently renamed or raised on. A reader: accepts ``fl=None``
    and never creates keys."""
    slot = SLOT_BY_CID.get(str(cid))
    if slot is None:
        return str(cid)
    rec = _records(fl).get(slot.cid) or {}
    name = str(rec.get("name") or "").strip()
    return f"{slot.label} ({name})" if name and name != slot.label else slot.label


def shift_plane_to_bf(plane, offset):
    """Return ``plane`` shifted into the bright-field frame by the operator's alignment ``offset``.

    ``offset`` is ``(dx, dy)`` in full-resolution pixels with the 2026-08-06 convention the overlay and
    ``fl_channels.compute_cell_readouts`` use: the fluorescence is DISPLAYED shifted by (dx, dy), so the
    fluorescence under bright-field pixel (x, y) is plane pixel (x - dx, y - dy). The output therefore
    satisfies ``out[y, x] == plane[y - dy, x - dx]``; pixels with no source are 0. Offsets are rounded to
    whole pixels (the alignment spinboxes are integer). Same shape and dtype as ``plane``.

    A (0, 0) offset returns ``plane`` itself, not a copy — callers must not write into the result."""
    a = np.asarray(plane)
    dx = int(round(float(offset[0])))
    dy = int(round(float(offset[1])))
    if dx == 0 and dy == 0:
        return a
    h, w = int(a.shape[0]), int(a.shape[1])
    out = np.zeros_like(a)
    if abs(dx) >= w or abs(dy) >= h:
        return out
    out[max(dy, 0):h + min(dy, 0), max(dx, 0):w + min(dx, 0)] = \
        a[max(-dy, 0):h + min(-dy, 0), max(-dx, 0):w + min(-dx, 0)]
    return out


# --------------------------------------------------------------------------------------------------
# Schema-v3 migration (Section 3, spec 2026-09-14 §6.2)
# --------------------------------------------------------------------------------------------------

def _pair_or_default(value, default):
    """``value`` as a 2-item list when it is a list/tuple of at least two items, else ``default``."""
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return [value[0], value[1]]
    return list(default)


# The name the pre-per-colour build gave an unnamed channel: ``ch{plane index}``, and a v3 session's one
# collapsed plane is index 0.
LEGACY_UNNAMED_CHANNEL = "ch0"


def legacy_channel_name(channel_names) -> str:
    """The stain name a schema-3 session's ONE channel carries into its color row: its recorded name, or
    ``"ch0"`` when it had none (no names recorded, or a blank one).

    Not the row's color label. The old build named an unnamed channel ``ch0`` everywhere, including the
    WITec point names its gate groups are persisted by (``ch0_positive_c42_p0``); falling back to the row
    label would export the same well's cells as ``Green_positive_…`` after the upgrade, splitting bands
    collected before and after it into two gate groups for one gated population. A named channel keeps
    its name as recorded."""
    first = str((list(channel_names or []) or [""])[0])
    return first if first.strip() else LEGACY_UNNAMED_CHANNEL


def migrate_v3_fluorescence(fl_block, display, cells, gates) -> dict:
    """Carry a schema-v3 session's ONE fluorescence image into the fixed color rows. Pure.

    A v3 session holds a single fluorescence image (``manifest["fluorescence"]`` = ``fl_block``), whose
    per-cell readouts (``c["fl"]`` / ``c["fl_raw"]``), gates and flat-field provenance are keyed ``"0"``
    — or, before 2026-07-08, by the channel NAME. This places that one channel in the row of the color
    it was displayed in (``display["fl_color"]`` blue / green / red; any other color → Blue, with a
    warning) and re-keys everything onto that row's fixed id:

    1. ``fl_channels.migrate_fl_identity`` maps each key with the v3 ``channel_names``. An EMPTY list
       beside a fluorescence block (every slide-cut bundle wrote ``[]``) is ONE unnamed channel — the
       old restore dropped all of its readouts instead. A session with no fluorescence block whose
       cells or gates still carry fluorescence keys (a v3 save after Remove, or with the file gone) is
       ALSO one channel, restored metadata-only (``stored_as`` None), so those values stay attached to
       a row instead of vanishing.
    2. Only id ``"0"`` exists after v3's single-plane collapse. A key that maps elsewhere (a
       pre-collapse multi-plane session) or not at all is DROPPED and named in ``warnings`` — never
       moved onto another color's row. Two keys that land on the same id (the last one wins, as in
       migrate_fl_identity) are reported too. This is decided BEFORE migrate_fl_identity runs, because
       with at most one recorded name its single-channel fallback maps EVERY key to ``"0"``: only
       ``"0"``, ``"ch0"`` and a recorded name at index 0 can name the one plane — plus the documented
       rename recovery, a name key beside exactly ONE recorded name (a gate keyed "Live/Dead" after
       the channel was renamed "Live&Dead"). A plane id ``"1"``/``"2"``, a ``chN`` with N > 0, or a
       name with no recorded name to be a renamed form of is dropped, named as the session saved it.
    3. ``gate_channel`` is that row's id exactly when a gate survived; ``collapse`` is ``"max"`` (the
       per-pixel max-merge the stored readouts were measured on, so they reproduce); rotation, offset,
       original filename, name, ``bc.fl`` and ``fl_visible`` are carried. An unnamed channel is named
       ``"ch0"`` (:func:`legacy_channel_name`), the name its gate groups were exported under.
    4. When the row has per-cell readouts, its provenance records the saved rotation and offset (the
       alignment those readouts correspond to), so a later rotate or nudge marks them out of date
       (:func:`readouts_out_of_date`). Only ``rot`` / ``offset`` are added — an alignment-only record
       when the session predates provenance; the flat-field fields are never invented or changed.

    Returns ``{"channels": [v4 manifest entry] (0 or 1), "cells": list | None (new dicts; the inputs are
    never mutated), "gates": {cid: gate}, "gate_channel": cid | None,
    "display": {"fl_channels": {cid: {"visible", "bc"}}, "fl_opacity": int}, "warnings": [str]}``.
    """
    from raman.imaging import fl_channels as _flc
    display = display if isinstance(display, dict) else {}
    block = fl_block if isinstance(fl_block, dict) else None
    gates_in = gates if isinstance(gates, dict) else {}
    rf_in = (block or {}).get("readout_flatfield")
    rf_in = rf_in if isinstance(rf_in, dict) else {}
    names = [str(n) for n in ((block or {}).get("channel_names") or [])]
    try:
        opacity = int(display.get("fl_opacity", 70))
    except (TypeError, ValueError):
        opacity = 70
    out = {"channels": [], "cells": cells, "gates": {}, "gate_channel": None,
           "display": {"fl_channels": {}, "fl_opacity": opacity}, "warnings": []}

    keys = set(gates_in) | set(rf_in)
    for c in cells or []:
        for k in ("fl", "fl_raw"):
            if isinstance(c.get(k), dict):
                keys |= set(c[k])
    if block is None and not keys:
        return out                                   # this session never had fluorescence

    color = display.get("fl_color")
    cid = legacy_slot_cid(color)
    slot = SLOT_BY_CID[cid]
    if color is not None and color not in SLOT_BY_KEY:
        out["warnings"].append(
            f"This session's fluorescence image was shown in {color!r}, which is not one of the Blue, "
            f"Green or Red rows, so it was placed in the {slot.label} row.")
    mig_names = names or [""]
    dropped, collided = set(), set()

    def _names_plane_zero(key):
        """Whether ``key`` can name the image's ONE plane (rule 2). A recorded name resolves by its
        index; a decimal id or ``chN`` by its number; any other name only by the rename recovery."""
        ks = str(key)
        if ks in names:
            return names.index(ks) == 0
        number = ks[2:] if ks.startswith("ch") else ks
        if number.isdigit():
            return int(number) == 0
        return len(names) == 1

    def _rekey(d, what):
        if not isinstance(d, dict) or not d:
            return {}
        # Screen first: fed a one-entry name list, migrate_fl_identity would map another plane's key
        # onto "0" (its single-channel fallback), and that value would replace plane 0's on the row.
        dropped.update(str(k) for k in d if not _names_plane_zero(k))
        d = {k: v for k, v in d.items() if _names_plane_zero(k)}
        got, lost = _flc.migrate_fl_identity(d, mig_names, report=True)
        if len(got) + len(lost) < len(d):
            collided.add(what)
        dropped.update(str(k) for k in lost)
        dropped.update(k for k in got if k != "0")
        return {cid: got["0"]} if "0" in got else {}

    if cells is not None:
        new_cells = []
        for c in cells:
            nc = dict(c)
            for k in ("fl", "fl_raw"):
                if k in nc:
                    v = _rekey(nc[k], "per-cell readouts")
                    if v:
                        nc[k] = v
                    else:
                        nc.pop(k)
            new_cells.append(nc)
        out["cells"] = new_cells
    out["gates"] = _rekey(gates_in, "gates")
    rf = _rekey(rf_in, "flat-field provenance")
    out["gate_channel"] = cid if out["gates"] else None

    b = block or {}
    try:
        rot = int(b.get("rot") or 0) % 4
    except (TypeError, ValueError):
        rot = 0
    try:
        offset = [int(b["offset"][0]), int(b["offset"][1])]
    except (KeyError, TypeError, ValueError, IndexError):
        offset = [0, 0]
    shape = b.get("shape")
    _bc_block = display.get("bc") if isinstance(display.get("bc"), dict) else {}
    # Rule 4: the alignment the stored readouts correspond to. A v3 compute never recorded it, and
    # readouts_out_of_date cannot call readouts stale without it, so a rotate or nudge after reopening
    # left them "✓" and the export manifest said they were current. The saved rotation and offset are
    # the alignment the session's readouts were saved with; readouts already stale AT that save (a v3
    # nudge without a recompute) cannot be told from a v3 file, but no later change goes unflagged.
    # setdefault never overrides a recorded value, and nothing else is added: the flat-field fields
    # ("applied", "method", "scope") stay exactly as saved, or absent when the session predates
    # provenance — which every flat-field reader treats exactly as no record.
    prov = dict(rf[cid]) if isinstance(rf.get(cid), dict) else None
    if any(cid in c[k] for c in (out["cells"] or []) for k in ("fl", "fl_raw") if isinstance(c.get(k), dict)):
        prov = dict(prov or {})
        prov.setdefault("rot", rot)
        prov.setdefault("offset", list(offset))
    out["channels"] = [{
        "cid": cid, "slot": slot.key, "filename": b.get("filename"), "stored_as": b.get("stored_as"),
        "sha256": b.get("sha256"), "rot": rot, "offset": offset, "name": legacy_channel_name(names),
        "mode": "intensity", "collapse": "max",
        "shape": ([int(n) for n in shape[-2:]]
                  if isinstance(shape, (list, tuple)) and len(shape) >= 2 else None),
        "readout_flatfield": prov,
    }]
    out["display"]["fl_channels"] = {cid: {
        "visible": bool(display.get("fl_visible", True)),
        "bc": _pair_or_default(_bc_block.get("fl"), [0, 0])}}
    if dropped:
        out["warnings"].append(
            f"{len(dropped)} fluorescence key(s) from this older session could not be placed in the "
            f"{slot.label} row and were dropped (its image had one channel): {sorted(dropped)}")
    if collided:
        out["warnings"].append(
            "Two different fluorescence keys mapped to the same channel in this older session's "
            f"{', '.join(sorted(collided))}; only one value was kept for each.")
    return out
