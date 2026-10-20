"""well_source.py — resolve a well's image SOURCE into a read plan. Pure: no Qt, no I/O, no arrays
except the one slicing helper. See the multi-well design §5.

A well's bright-field/fluorescence images come from one of two places:

* ``{"kind": "file", "bf": <path>, "fl": <path>|None}`` — its own tiffs, one well per image.
* ``{"kind": "crop", "capture": <id>, "roi": [x, y, w, h]}`` — a rectangular region of a shared
  multi-well capture: **one image, one exposure, one gain, N wells**, which is what makes those
  wells' fluorescence comparable by construction.

Both resolve to the same :class:`ResolvedSource`, so the fresh-well materialize, the view record and
the flat-field lookup each have exactly one shape to consume.

**Why this returns a plan and not pixels.** The real readers carry performance contracts that a
second reader here would silently undo: ``targeting_display._read_bf_arrays`` accumulates in float32
to avoid a multi-GB transient on an ~800 Mpx mosaic, and ``fl_channels.as_channel_stack`` returns a
*view, not a copy*, because the fluorescence tiffs are ~1 GB. So this module says WHAT to read and
WHERE the window is; the existing loaders do the reading.

**Why ``origin`` exists.** For a crop it is the well's offset inside its parent capture. That offset
is what lets a cell's parent-frame coordinate be recovered (``well coord + origin``), which is what
the capture-scoped flat-field correction needs — see the design §9.2. Splitting a capture into
independent tiff files would throw this away, which is precisely why crops are stored as
``(capture, roi)`` rather than exported files.
"""
from __future__ import annotations

from dataclasses import dataclass

#: The source kinds this module understands. A source carrying anything else is refused rather than
#: guessed at — a mis-guessed kind would attribute the wrong pixels to a well.
SOURCE_KINDS = ("file", "crop")


@dataclass(frozen=True)
class ResolvedSource:
    """Where a well's images live and which part of them is the well.

    ``roi`` is ``None`` when the whole image is the well (a ``file`` source), otherwise the
    ``(x, y, w, h)`` window in PARENT pixels. ``origin`` is that window's top-left — ``(0, 0)`` for a
    file source, so downstream code can always add it without asking which kind it has.
    ``capture_id`` is non-``None`` only for a crop, and two wells sharing it are the recorded basis
    for comparing their fluorescence.

    ``fl_channels`` is the per-colour file plan, ``((cid, path), ...)`` in slot order (Blue ``"0"``,
    Green ``"1"``, Red ``"2"``), empty when the source names no colour files. ``fl_path`` is the legacy
    single fluorescence file, kept so a source written before per-colour files still resolves.

    ``fl_collapse`` is how each of those files becomes one plane, ``((cid, rule), ...)`` for exactly the
    colours in ``fl_channels``; read it through :meth:`collapse_of`. The rule is part of the method, not
    of the display: a colour carried over from a schema-3 session was measured on the per-pixel max of
    its planes, and re-read by its row's plane rule it would hold other pixels.
    """
    bf_path: str
    fl_path: str | None = None
    roi: tuple[int, int, int, int] | None = None
    origin: tuple[int, int] = (0, 0)
    capture_id: str | None = None
    um_per_px: float | None = None
    fl_channels: tuple = ()
    fl_collapse: tuple = ()

    def collapse_of(self, cid) -> str:
        """The rule colour ``cid``'s file is read by: ``"max"`` only when the source recorded it, else
        ``"plane"`` — what every per-colour file is, and what a source recorded before rules were
        stored means."""
        return dict(self.fl_collapse).get(str(cid), "plane")


def _roi_tuple(raw) -> tuple[int, int, int, int]:
    """Validate and normalise an ``[x, y, w, h]`` region. A zero/negative extent is refused: it would
    yield an empty crop that still claims an origin, and every coordinate derived from it would be
    meaningless rather than merely wrong."""
    if raw is None:
        raise ValueError("a crop source needs a roi [x, y, w, h]")
    try:
        x, y, w, h = (int(v) for v in raw)
    except (TypeError, ValueError):
        raise ValueError(f"roi must be four numbers [x, y, w, h], got {raw!r}") from None
    if w <= 0 or h <= 0:
        raise ValueError(f"roi width and height must be positive, got w={w}, h={h}")
    return (x, y, w, h)


def normalize_fl_channels(raw, where: str) -> tuple:
    """Validate a per-colour ``{cid: path}`` map into ``((cid, path), ...)`` in slot order.

    Refused, never guessed: a non-map, an id that is not a colour slot, the same colour given twice
    (``0`` and ``"0"``), or an empty path. Each of those, if guessed at, would read one stain's file
    into another colour's row. A colour whose path is ``None`` is simply absent. ``where`` names the
    record in the error ("this well's source", "capture 'cap_1'").
    """
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise ValueError(f"{where} fl_channels must be a {{channel id: path}} map, "
                         f"got {type(raw).__name__}")
    from raman.imaging.fl_slots import SLOT_BY_CID, SLOTS
    norm = {}
    for key, path in raw.items():
        cid = str(key)
        if cid in norm:
            raise ValueError(f"{where} fl_channels gives channel {cid!r} twice")
        norm[cid] = path
    unknown = sorted(cid for cid in norm if cid not in SLOT_BY_CID)
    if unknown:
        raise ValueError(f"{where} fl_channels names unknown channel id(s) {unknown} "
                         f"(Blue is '0', Green '1', Red '2')")
    out = []
    for slot in SLOTS:
        path = norm.get(slot.cid)
        if path is None:
            continue
        if not str(path).strip():
            raise ValueError(f"{where} fl_channels gives the {slot.label} channel an empty path")
        out.append((slot.cid, str(path)))
    return tuple(out)


def normalize_fl_collapse(raw, colours, where: str) -> tuple:
    """Validate a per-colour ``{cid: rule}`` map against ``colours`` (what :func:`normalize_fl_channels`
    returned) into ``((cid, rule), ...)``: one entry per colour file, in the same slot order.

    ``"plane"`` reads the colour's own RGB plane; ``"max"`` the per-pixel maximum over the file's
    planes, which is what a schema-3 session's readouts were measured on. A colour file the map does not
    name is ``"plane"``, so a caller only has to name the exception, and a record written before the
    rule was stored reads exactly as it did. Refused, never guessed: a non-map, an id that is not a
    colour slot or has no file here, the same colour given twice, or a rule that is neither. Read by
    the wrong rule, a colour gets other pixels (or its file is refused) with nothing to say so.
    """
    from raman.core.app_state import _FL_COLLAPSE_RULES
    from raman.imaging.fl_slots import SLOT_BY_CID
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"{where} fl_collapse must be a {{channel id: rule}} map, "
                         f"got {type(raw).__name__}")
    norm = {}
    for key, rule in raw.items():
        cid = str(key)
        if cid in norm:
            raise ValueError(f"{where} fl_collapse gives channel {cid!r} twice")
        norm[cid] = rule
    unknown = sorted(cid for cid in norm if cid not in SLOT_BY_CID)
    if unknown:
        raise ValueError(f"{where} fl_collapse names unknown channel id(s) {unknown} "
                         f"(Blue is '0', Green '1', Red '2')")
    files = dict(colours)
    for cid, rule in norm.items():
        if cid not in files:
            raise ValueError(f"{where} fl_collapse gives the {SLOT_BY_CID[cid].label} channel a rule, "
                             f"but names no file for it")
        if rule not in _FL_COLLAPSE_RULES:
            raise ValueError(f"{where} fl_collapse gives the {SLOT_BY_CID[cid].label} channel the "
                             f"unknown rule {rule!r} (expected one of {_FL_COLLAPSE_RULES})")
    return tuple((cid, norm.get(cid, "plane")) for cid, _path in colours)


def resolve_source(source: dict, captures: dict | None = None) -> "ResolvedSource":
    """Resolve a well's ``source`` dict (plus the experiment's ``captures``) into a read plan.

    Raises ``ValueError`` for anything it cannot resolve exactly — an unknown kind, a crop naming a
    capture that is not present, a file source with no bright field. Every one of those, if guessed
    at instead, would attach the wrong pixels to a well.
    """
    if not source:
        raise ValueError("well has no image source")
    kind = source.get("kind")
    if kind not in SOURCE_KINDS:
        raise ValueError(f"unknown image-source kind {kind!r} (expected one of {SOURCE_KINDS})")

    if kind == "file":
        bf = source.get("bf")
        if not bf:
            # Fluorescence alone cannot define a well: segmentation, cell coordinates and the whole
            # targeting geometry are derived from the bright field.
            raise ValueError("a file source needs a bright field image")
        colours = normalize_fl_channels(source.get("fl_channels"), "this well's source")
        return ResolvedSource(bf_path=str(bf),
                              fl_path=str(source["fl"]) if source.get("fl") else None,
                              um_per_px=source.get("um_per_px"),
                              fl_channels=colours,
                              fl_collapse=normalize_fl_collapse(source.get("fl_collapse"), colours,
                                                                "this well's source"))

    cap_id = source.get("capture")
    cap = (captures or {}).get(cap_id)
    if cap is None:
        raise ValueError(f"crop source names an unknown capture {cap_id!r}")
    bf = cap.get("bf")
    if not bf:
        raise ValueError(f"capture {cap_id!r} has no bright field image")
    roi = _roi_tuple(source.get("roi"))
    colours = normalize_fl_channels(cap.get("fl_channels"), f"capture {cap_id!r}")
    return ResolvedSource(bf_path=str(bf),
                          fl_path=str(cap["fl"]) if cap.get("fl") else None,
                          roi=roi,
                          origin=(roi[0], roi[1]),
                          capture_id=str(cap_id),
                          um_per_px=cap.get("um_per_px"),
                          fl_channels=colours,
                          fl_collapse=normalize_fl_collapse(cap.get("fl_collapse"), colours,
                                                            f"capture {cap_id!r}"))


def apply_roi(arr, roi):
    """Slice ``arr`` (row-major, spatial axes first) to the ``(x, y, w, h)`` window; ``None`` returns
    the array itself, untouched.

    A window running off the image is REFUSED rather than clipped. numpy would silently truncate,
    yielding a crop smaller than declared while the recorded origin and width still claim the full
    window — so every parent-frame coordinate derived from it would be wrong, and the error would
    surface far downstream as a misplaced cell rather than here as a bad region.
    """
    if roi is None:
        return arr
    x, y, w, h = _roi_tuple(roi)
    height, width = int(arr.shape[0]), int(arr.shape[1])
    if x < 0 or y < 0 or x + w > width or y + h > height:
        raise ValueError(
            f"roi (x={x}, y={y}, w={w}, h={h}) falls outside the {width}x{height} image")
    return arr[y:y + h, x:x + w]


def kept_copy_paths(capture: dict, folder: str) -> dict:
    """Where a capture's KEPT copy (``captures/<id>/…`` inside the experiment, written by Save Slide Wells)
    is, with the size recorded for each file: ``{"bf": {"path", "size"} | None, "fl_channels": {cid: {"path",
    "size"}}}``. Pure path arithmetic — whether the files are there is the caller's question.

    A never-saved crop well is built from the capture's ORIGINAL paths, which point at the drive the slide
    was imaged to; on a copied experiment the kept copy is what is there (2026-10-19)."""
    import os

    def _one(ref):
        if not isinstance(ref, dict) or not ref.get("path"):
            return None
        return {"path": os.path.join(str(folder), *str(ref["path"]).split("/")), "size": ref.get("size")}

    copy = (capture or {}).get("copy") or {}
    chans = {str(cid): _one(ref) for cid, ref in (copy.get("fl_channels") or {}).items()}
    return {"bf": _one(copy.get("bf")), "fl_channels": {c: v for c, v in chans.items() if v}}
