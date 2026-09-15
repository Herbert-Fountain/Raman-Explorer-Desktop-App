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
    """
    bf_path: str
    fl_path: str | None = None
    roi: tuple[int, int, int, int] | None = None
    origin: tuple[int, int] = (0, 0)
    capture_id: str | None = None
    um_per_px: float | None = None
    fl_channels: tuple = ()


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
        return ResolvedSource(bf_path=str(bf),
                              fl_path=str(source["fl"]) if source.get("fl") else None,
                              um_per_px=source.get("um_per_px"),
                              fl_channels=normalize_fl_channels(source.get("fl_channels"),
                                                                "this well's source"))

    cap_id = source.get("capture")
    cap = (captures or {}).get(cap_id)
    if cap is None:
        raise ValueError(f"crop source names an unknown capture {cap_id!r}")
    bf = cap.get("bf")
    if not bf:
        raise ValueError(f"capture {cap_id!r} has no bright field image")
    roi = _roi_tuple(source.get("roi"))
    return ResolvedSource(bf_path=str(bf),
                          fl_path=str(cap["fl"]) if cap.get("fl") else None,
                          roi=roi,
                          origin=(roi[0], roi[1]),
                          capture_id=str(cap_id),
                          um_per_px=cap.get("um_per_px"),
                          fl_channels=normalize_fl_channels(cap.get("fl_channels"),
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
