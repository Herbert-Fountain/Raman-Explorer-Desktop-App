"""zoom_caption.py — what a Zoom Figure export says about itself: a Legend to paste, a record to answer from. Qt-free.

A reviewer asking two years later how panel C was made must get an answer from the file itself (spec section 7.10).

**The Legend** is for a person: 3 to 5 sentences, disclosures first and only when true, ending ``To Complete: Exposure,
Filter Set`` and a short Record id, so a pasted legend points back at its file. :func:`zoom_model.figure_status` is the
only place a note, refusal or state is computed, so a disclosure it already words is read from it, on the part of the
figure being exported, and is said here as it says it in the footer.

**The record** is for re-making: the project, one row per channel per panel, every source hash, the commit, the library
versions and the time. Its id comes from the project and the panels and not from the clock, because the Legend has to
name it without a record in hand, and so a figure exported again from its own export is the same record.

**Both travel inside the file,** the Legend then the JSON on the last line: TIFF ImageDescription, PNG iTXt, SVG
metadata. :func:`read_record` gets it back, for Open and for an audit. The JSON is always ``ensure_ascii``, so it can
end a line of any of them, and in the TIFF the Legend is folded to 7-bit ASCII too, since tifffile raises on anything
else.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import unicodedata
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from raman.core import provenance
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session.zoom_render import file_window

TO_COMPLETE = "To Complete: Exposure, Filter Set"

#: How a blend is named to a person (spec 7.7), by the name ``channel_merge`` knows it by.
BLEND_LABELS = {"screen": "Screen (Keyence)", "brightest": "Brightest Wins", "on_top": "Stain On Top"}
#: Spec 7.7, with ``g`` the gray or black, ``v`` a channel's value after contrast and gamma, ``c`` its color, 0 to 1.
_BLEND_FORMULAS = {
    "screen": "out = 1 - (1 - out)(1 - v c), from out = g, for each stain",
    "brightest": "out = max(out, v c) per color plane, from out = g, for each stain",
    "on_top": "out = out (1 - v) + c v, from out = g, for each stain in channel order, at full opacity",
}

# Spec 7.8: no cause and no advice. Why October's Hoechst exports are mostly zero is not known.
_FLOOR = "Values Are As Exported, This Tool Applied No Threshold, And Brightness Cannot Be Compared Between Wells"

_ID_LENGTH = 8
_TIFF_DESCRIPTION = 270
_PNG_KEY = b"Description"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _filled(panels) -> list:
    return [p for p in panels if not p["blank"]]


def _record_id(S, panels) -> str:
    """Short, and the same for the same figure: see the module's docstring."""
    text = json.dumps({"state": S, "panels": panels}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:_ID_LENGTH]


# --- the Legend ------------------------------------------------------------------------------------------

def _exported_part(S, panels) -> dict:
    """``S`` cut down to what ``panels`` draw, so that :func:`zoom_model.figure_status` speaks only of this export. One
    panel's own button must not disclose another well's offset. A well with no label keeps the name the whole figure
    gives it."""
    filled = _filled(panels)
    wells, views = {p["well"] for p in filled}, {p["view"] for p in filled}
    part = json.loads(json.dumps(S))
    part["wells"] = [{**w, "label": zm._well_name(part, w)} for w in part["wells"] if w["id"] in wells]
    part["table"]["show"][S["layout"]] = {kind: kind in views for kind in part["table"]["order"]}
    return part


def _drawn(part, panels) -> list:
    """``(well, channel)`` for everything ``panels`` draw, each channel once."""
    wells = {w["id"]: w for w in part["wells"]}
    drawn = {}
    for p in _filled(panels):
        for c in zm.view_channels(part, wells[p["well"]], p["view"]):
            drawn.setdefault(c["id"], (wells[p["well"]], c))
    return list(drawn.values())


def _who(well, c) -> str:
    return f"{well['label']} {c['name']}"


def _alignment_clause(status, well, c) -> str:
    """The state table's words, from the status, with the aligner's number kept beside a hand-set one (spec 7.4)."""
    clause = f"{status.channel_states[c['id']]['text']} On {_who(well, c)}"
    measured = (c["aligner"] or {}).get("offset")
    if c["how"] == zm.HOW_BY_HAND and measured is not None:
        clause += f", The Aligner Said {measured[0]}, {measured[1]}"
    return clause


def _alignment_clauses(status, drawn, hows) -> list:
    return [_alignment_clause(status, well, c) for how in hows for well, c in drawn if c["how"] == how]


def _floor_clauses(status, drawn) -> list:
    """Spec 7.8, with the numbers the tab shows. They come from the status, so this is true exactly when the tab says
    it."""
    numbers = [f"{_who(well, c)} {status.channel_states[c['id']]['signal']}" for well, c in drawn
               if status.channel_states[c["id"]]["signal"]]
    return [f"{_FLOOR}: {'; '.join(numbers)}"] if numbers else []


def _contrast_clauses(part, status, drawn) -> list:
    """Gamma on a stain and a range that differs across one are the status's amber lines. It has no line for gamma on a
    DIC beside a stain, and that is a curve applied to a picture too, so it is said here, with the wells it is on unless
    every drawn well of that name is on the same one."""
    lines = [line for line in status.contrast_lines if line in status.amber]
    others = {}
    for well, c in drawn:
        if c["role"] != zc.ROLE_STAIN:
            gammas = others.setdefault(c["name"], {})
            gammas.setdefault(zm.resolved_contrast(part, c)["gamma"], []).append(well["label"])
    for name, gammas in others.items():
        for gamma, labels in gammas.items():
            who = name if len(gammas) == 1 else f"{', '.join(labels)} {name}"
            if gamma != 1:
                lines.append(f"{who} Gamma {gamma:g}")
    return lines


def _bars(S, panels) -> list:
    """The scale bars ``panels`` really have, read from the drawing list, so a bar that does not fit is not claimed. The
    length is written ``um`` as the rest of the record is: see :func:`tiff_description`."""
    filled = _filled(panels)
    if not filled:
        return []
    layout = zg.Layout(figure=(0, 0), panel_h=filled[0]["img"]["h"], gap=0, margin=0, frame=0, box=1, panels=filled)
    at = {(p["row"], p["column"]): p for p in filled}
    bars = []
    for op in zg.figure_ops(S, layout):
        if op.get("role") == "scalebar":
            p = at[(op["row"], op["panel"])]
            bars.append({"well": p["well"], "view": p["view"], "level": p["level"],
                         "bar": f"{op['w']} px = {float(op['lengthUm'])} um"})
    return bars


def _scale_lines(part, panels) -> tuple:
    """``(typed, named)``: the status's scale lines for the wells a bar is really drawn on. A typed value is a
    disclosure. Measured and From File are not, but a drawn bar always names its source. A number no bar uses says
    nothing."""
    wells = {bar["well"] for bar in _bars(part, panels)}
    if not wells:
        return [], []
    status = zm.figure_status({**part, "wells": [w for w in part["wells"] if w["id"] in wells]})
    return ([line for line in status.scale_lines if line in status.amber],
            [line for line in status.scale_lines if line not in status.amber])


def _hidden_clauses(status) -> list:
    return [note for note in status.notes if "Reads As White In A Merged Panel" in note]


def _orientation_clauses(part) -> list:
    """Spec 7.5: a mirrored or turned picture says so, and a saved well states its orientation even when plain."""
    groups = {}
    for well in part["wells"]:
        o = well["orientation"]
        words = [word for on, word in ((o["flip_h"], "Mirrored"), (o["flip_v"], "Flipped"),
                                       (o["rot"], f"Turned {o['rot']} Degrees")) if on]
        if words or well["source"]["kind"] != "files":
            groups.setdefault(" And ".join(words) or "Not Mirrored Or Turned", []).append(well["label"])
    return [f"{', '.join(names)} {'Is' if len(names) == 1 else 'Are'} {words}" for words, names in groups.items()]


def _merged_text(part) -> str:
    """What a Merged panel holds and how. One channel was blended with nothing and a Finished Overlay arrived merged, so
    neither claims a blend. A stain spelled two ways across wells is named once."""
    channels = {}
    for well in part["wells"]:
        for c in zm.view_channels(part, well, zm.MERGED):
            channels.setdefault((zc.fold_name(c["name"]), c["color"], c["role"]), c)
    parts = [c["name"] + (f" In {c['color']}" if c["color"] else "") for c in channels.values()
             if c["role"] != zc.ROLE_OVERLAY]
    texts = ["Finished Overlay"] if len(parts) < len(channels) else []
    if parts:
        blend = f" By {BLEND_LABELS[part['blend']]}" if len(parts) > 1 else ""
        texts.insert(0, f"Merged Of {' And '.join(parts)}{blend}")
    return " And ".join(texts)


def _shown(part, panels) -> str:
    filled = _filled(panels)
    if not filled:
        return zm.NOTHING_TO_EXPORT
    names = [well["label"] for well in part["wells"]]
    views = dict.fromkeys(p["view"] for p in filled)
    texts = [_merged_text(part) if view == zm.MERGED else zm.view_name(part, view) for view in views]
    levels = len({p["level"] for p in filled})
    return (f"{', '.join(names)} {'Shows' if len(names) == 1 else 'Show'} {' And '.join(texts)} "
            f"At {levels} Zoom Level{'' if levels == 1 else 's'}")


def legend(S, panels=None, *, hidden=None, annotated=True) -> str:
    """The Legend for ``panels``, or for the whole figure. ``hidden`` is what :func:`zoom_model.figure_status` takes,
    since how much stain Merged hides takes pixels to know. ``annotated`` is false for a file of bare panels, with no bar
    whatever their places in the figure have, so that its scale is a number no bar uses.

    No Offset is stated first (spec section 5, decision 13), and otherwise the export floor is (spec 7.8), so where both
    are true the one that says the picture itself may be wrong goes ahead. However much is true it stays 5 sentences or
    fewer, and nothing is dropped: the first disclosure stands alone and the rest share one sentence."""
    panels = zm.panels(S) if panels is None else panels
    part = _exported_part(S, panels)
    status = zm.figure_status(part, hidden=hidden)
    drawn = _drawn(part, panels)
    typed, named = _scale_lines(part, panels) if annotated else ([], [])
    same_field = [f"Treated As Same Field: {_who(well, c)}" for well, c in drawn if c["same_field"]]
    disclosures = ([status.refusal] if status.not_ready else [])
    disclosures += _alignment_clauses(status, drawn, [zm.HOW_NO_OFFSET])
    disclosures += _floor_clauses(status, drawn) + _contrast_clauses(part, status, drawn)
    disclosures += _alignment_clauses(status, drawn, [zm.HOW_SAME_SIZE, zm.HOW_BEST_MATCH, zm.HOW_BY_HAND]) + same_field
    disclosures += typed + _hidden_clauses(status) + _orientation_clauses(part)
    sentences = disclosures[:1] + (["; ".join(disclosures[1:])] if disclosures[1:] else [])
    sentences += ["; ".join([_shown(part, panels), *named]), TO_COMPLETE, f"Record {_record_id(S, panels)}"]
    return ". ".join(sentences) + "."


# --- the record ------------------------------------------------------------------------------------------

def _resampling(S, across, down, img) -> str:
    """What the reader does on each axis of this panel (``zoom_sources._axis_weights``): an average over the covered
    pixels when reducing, otherwise the figure's interpolation. ``across`` and ``down`` are file pixels as the panel runs,
    so a turn swaps both sides of each comparison."""
    across, down = (("area average" if n >= img[side] else S["interp"]) for n, side in ((across, "w"), (down, "h")))
    return across if across == down else f"{across} across, {down} down"


def _panel_rows(S, panels) -> list:
    """One row per channel per panel. The rectangle is the very window the panel is drawn from (``zoom_render.file_window``),
    in that file's own pixels, and may hang off the file: the reader then pads."""
    wells = {w["id"]: w for w in S["wells"]}
    rows = []
    for p in _filled(panels):
        well = wells[p["well"]]
        for c in zm.view_channels(S, well, p["view"]):
            x, y, w, h = file_window(well, c, p["box"])
            across, down = (h, w) if int(well["orientation"]["rot"]) % 180 else (w, h)
            rows.append({"well": well["id"], "view": p["view"], "level": p["level"], "channel": c["id"],
                         "name": c["name"], "file": c["file"]["path"], "plane": c["file"]["plane"],
                         "rect_in_file": [x, y, w, h], "output_size": [p["img"]["w"], p["img"]["h"]],
                         "resampling": _resampling(S, across, down, p["img"]), "factor": across / p["img"]["w"]})
    return rows


def _source_hashes(S, panels, hashes) -> dict:
    wells = {w["id"]: w for w in S["wells"]}
    found = {c["file"]["path"]: c["file"]["sha256"] for p in _filled(panels)
             for c in zm.view_channels(S, wells[p["well"]], p["view"])}
    return {**found, **(hashes or {})}


def record(S, panels=None, hashes=None, *, annotated=True) -> dict:
    """How ``panels``, or the whole figure, were made, as JSON. ``hashes`` is ``{path: sha256}`` for anything checked
    since the figure took its own, and beats it. ``project`` is the document a project file holds, so that Open can
    treat an export as one (spec 7.10). ``annotated`` is as for :func:`legend`, and the id does not depend on it."""
    panels = zm.panels(S) if panels is None else panels
    return {"app": zm.APP, "id": _record_id(S, panels),
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "commit": provenance.git_commit_stamp(), "versions": provenance.versions(),
            "blend": {"name": S["blend"], "formula": _BLEND_FORMULAS[S["blend"]]},
            "panels": _panel_rows(S, panels), "bars": _bars(S, panels) if annotated else [],
            "hashes": _source_hashes(S, panels, hashes),
            "project": {"app": zm.APP, "version": zm.VERSION, "state": json.loads(json.dumps(S))}}


# --- where they travel -----------------------------------------------------------------------------------

def _record_json(record) -> str:
    return json.dumps(record, ensure_ascii=True, separators=(",", ":"))


def _embedded(legend, record) -> str:
    return f"{legend}\n{_record_json(record)}"


def _ascii_char(ch) -> str:
    if ch.isascii():
        return ch
    if unicodedata.combining(ch):
        return ""
    if ch == "μ":                  # What NFKD makes of the micro sign too, so a length reads um.
        return "u"
    name = unicodedata.name(ch, "")
    if name.startswith("GREEK"):        # GREEK SMALL LETTER BETA, so a beta-Actin stays readable.
        return name.rsplit(" ", 1)[1].lower()
    return ch.encode("ascii", "backslashreplace").decode("ascii")


def _ascii(text) -> str:
    return "".join(map(_ascii_char, unicodedata.normalize("NFKD", text)))


def tiff_description(legend, record) -> str:
    """The Legend then the JSON, for TIFF ImageDescription, in 7-bit ASCII, or tifffile raises. A name's letters beyond
    ASCII are folded for reading, and the JSON keeps them exactly, so nothing is lost."""
    return f"{_ascii(legend)}\n{_record_json(record)}"


def png_info(legend, record):
    """A ``PngInfo`` for Pillow's ``save(pnginfo=...)``, holding both in one iTXt chunk, which is UTF-8 and goes ahead
    of the pixels."""
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_itxt(_PNG_KEY.decode("ascii"), _embedded(legend, record))
    return info


def svg_metadata(legend, record) -> str:
    """A ``<metadata>`` element holding both, to go first inside the ``<svg>``: reopening then stops before the pixels.
    Escaped, because a path like this repo's holds ``&``, and in ASCII, so it means the same in any encoding."""
    element = f"<metadata>{escape(_embedded(legend, record))}</metadata>"
    return element.encode("ascii", "xmlcharrefreplace").decode("ascii")


def _parsed(text) -> dict | None:
    """The record on the last line of ``text``, if that is what it is. The Legend above it may hold anything."""
    try:
        doc = json.loads(text.strip().rpartition("\n")[2])
    except ValueError:
        return None
    return doc if isinstance(doc, dict) and doc.get("app") == zm.APP and "id" in doc else None


def _first_record(texts) -> dict | None:
    return next((doc for doc in map(_parsed, texts) if doc is not None), None)


def _record_in_tiff(path) -> dict | None:
    """Every ImageDescription of the first page: tifffile writes its own beside this one unless told not to."""
    import tifffile
    with tifffile.TiffFile(str(path)) as tf:
        return _first_record(tag.value for tag in tf.pages[0].tags
                             if tag.code == _TIFF_DESCRIPTION and isinstance(tag.value, str))


def _record_in_png(path) -> dict | None:
    """Chunk by chunk, and not through Pillow: ``Image.open`` refuses a file past 179 Mpx as a decompression bomb, and a
    figure may reach 268 Mpx. This also never reads the pixels."""
    texts = []
    with open(path, "rb") as f:
        if f.read(8) != _PNG_SIGNATURE:
            return None
        while len(head := f.read(8)) == 8:
            length, kind = struct.unpack(">I4s", head)
            if kind != b"iTXt":
                f.seek(length + 4, os.SEEK_CUR)
                continue
            keyword, _, rest = f.read(length).partition(b"\0")
            f.seek(4, os.SEEK_CUR)
            if keyword == _PNG_KEY:         # Then a compression flag and method, a language, a translated keyword.
                text = rest[2:].split(b"\0", 2)[2]
                texts.append((zlib.decompress(text) if rest[0] else text).decode("utf-8"))
    return _first_record(texts)


def _record_in_svg(path) -> dict | None:
    """Stops at the first ``<metadata>`` that holds one, ahead of the pixels in an export of ours."""
    with open(path, "rb") as f:
        for _, element in ET.iterparse(f):
            if element.tag.rpartition("}")[2] == "metadata":
                doc = _parsed(element.text or "")
                if doc is not None:
                    return doc
            element.clear()
    return None


_READERS = {".tif": _record_in_tiff, ".tiff": _record_in_tiff, ".png": _record_in_png, ".svg": _record_in_svg}


def read_record(path) -> dict | None:
    """The record an exported file carries, or ``None`` if it carries none: another program's file, a damaged one, or a
    kind that cannot. A file that is not there raises OSError, which is another answer. Nothing is held afterwards, so
    this cannot block a save."""
    reader = _READERS.get(Path(path).suffix.lower())
    if reader is None:
        return None
    try:
        return reader(path)
    except OSError:
        raise
    except Exception:   # Kept broad: a damaged file can fail inside tifffile in many ways, and all mean no record.
        return None
