"""audit.py — what an exported file really is, read from the file and not from what wrote it.

The design promises a kind of file (section 7.10): RGB, 8 bits, no alpha, LZW, an sRGB tag, the dpi, a record, an SVG in
physical units with editable classes. :func:`check_file` says what is there, and says it just as plainly of a file that is
not as promised, for whoever is checking to compare. The figure limit is 2 ** 28 px and Pillow refuses to open a PNG past
about 179 Mpx as a decompression bomb, so a PNG is read chunk by chunk here, and no pixel of any format is decoded. No Qt.

:func:`export_job` is one export for ``mem.peak_in_child``, on a worker thread as in the app, from a saved figure.
"""
from __future__ import annotations

import base64
import io
import os
import re
import struct
import sys
import threading
import time
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image, ImageCms

from raman.session import zoom_caption as zcap

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_MODES = {0: "L", 2: "RGB", 3: "P", 4: "LA", 6: "RGBA"}
_PNG_PER_METER = 1
_INCH_PER_METER = 0.0254
_TIFF_ICC = 34675
_TIFF_DESCRIPTION = 270
_TIFF_INCH, _TIFF_CM = 2, 3
_CM_PER_INCH = 2.54
_READ_BYTES = 1 << 20
_MM = re.compile(r"([0-9.]+)mm")
_SVG_PANEL = re.compile(r"row(\d+)_panel(\d+)")
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_BASE64_PNG = "data:image/png;base64,"


def _icc_name(profile) -> str | None:
    """``sRGB`` for a profile that says it is one, and otherwise what it does say."""
    if not profile:
        return None
    name = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(bytes(profile)))).strip()
    return "sRGB" if "sRGB" in name else name


def _dpi_of_tiff(page) -> float | None:
    if "XResolution" not in page.tags:
        return None
    top, bottom = page.tags["XResolution"].value
    unit = page.tags["ResolutionUnit"].value if "ResolutionUnit" in page.tags else None
    per_unit = top / bottom
    return per_unit if unit == _TIFF_INCH else per_unit * _CM_PER_INCH if unit == _TIFF_CM else None


def _tiff_facts(path) -> dict:
    with tifffile.TiffFile(os.fspath(path)) as tf:
        page = tf.pages[0]
        descriptions = [tag.value for tag in page.tags if tag.code == _TIFF_DESCRIPTION and isinstance(tag.value, str)]
        profile = page.tags[_TIFF_ICC].value if _TIFF_ICC in page.tags else None
        return {"width": page.imagewidth, "height": page.imagelength, "samples": page.samplesperpixel,
                "bits": page.bitspersample, "compression": page.compression.name, "predictor": int(page.predictor),
                "photometric": page.photometric.name, "extra_samples": len(page.extrasamples), "pages": len(tf.pages),
                "dpi": _dpi_of_tiff(page), "icc": _icc_name(profile), "description": "\n".join(descriptions),
                "description_ascii": bool(descriptions) and all(text.isascii() for text in descriptions)}


def _png_facts(path) -> dict:
    """Its header and the chunks that say what it is, each read by itself. What holds the pixels is skipped."""
    facts = {"dpi": None, "icc": None, "text_ahead_of_pixels": False}
    seen_pixels = False
    with open(path, "rb") as f:
        if f.read(8) != _PNG_SIGNATURE:
            raise ValueError(f"{path} is not a PNG")
        while len(head := f.read(8)) == 8:
            length, kind = struct.unpack(">I4s", head)
            if kind not in (b"IHDR", b"pHYs", b"sRGB", b"iCCP", b"iTXt"):
                seen_pixels = seen_pixels or kind == b"IDAT"
                f.seek(length + 4, os.SEEK_CUR)
                continue
            data = f.read(length)
            f.seek(4, os.SEEK_CUR)
            if kind == b"IHDR":
                width, height, bits, color = struct.unpack(">IIBB", data[:10])
                facts.update(width=width, height=height, bits=bits, mode=_PNG_MODES.get(color, f"type {color}"))
            elif kind == b"pHYs":
                x, _y, unit = struct.unpack(">IIB", data)
                if unit == _PNG_PER_METER:
                    facts["dpi"] = round(x * _INCH_PER_METER, 1)
            elif kind == b"sRGB":
                facts["icc"] = "sRGB"
            elif kind == b"iCCP":
                facts["icc"] = _icc_name(zlib.decompress(data.split(b"\0", 1)[1][1:]))
            elif not seen_pixels:
                facts["text_ahead_of_pixels"] = True
    return facts


def _all_ascii(path) -> bool:
    with open(path, "rb") as f:
        while chunk := f.read(_READ_BYTES):
            if not chunk.isascii():
                return False
    return True


def _local(tag) -> str:
    return tag.rpartition("}")[2]


def _svg_facts(path) -> dict:
    """What a layout program would find in it. Every ``class``, each font, and the first element inside the ``<svg>``."""
    facts = {"ascii": _all_ascii(path), "classes": Counter(), "images": 0, "first_element": None, "fonts": set()}
    with open(path, "rb") as f:
        parser = ET.iterparse(f, events=("start", "end"))
        _, root = next(parser)
        size = dict(root.attrib)        # Read now: an element's end clears it, so that a panel's base64 does not stay.
        for event, element in parser:
            if event == "start":
                if facts["first_element"] is None:
                    facts["first_element"] = _local(element.tag)
                continue
            if element.get("class"):
                facts["classes"][element.get("class")] += 1
            if element.get("font-family"):
                facts["fonts"].add(element.get("font-family"))
            facts["images"] += _local(element.tag) == "image"
            element.clear()
    width, height = size.get("width", ""), size.get("height", "")
    return {**facts, "classes": dict(facts["classes"]), "fonts": sorted(facts["fonts"]), "width": width, "height": height,
            "width_mm": _mm_of(width), "height_mm": _mm_of(height),
            "viewbox": [int(float(n)) for n in size.get("viewBox", "").split()]}


def _mm_of(length) -> float | None:
    found = _MM.fullmatch(length)
    return float(found[1]) if found else None


_FACTS = {".tif": _tiff_facts, ".tiff": _tiff_facts, ".png": _png_facts, ".svg": _svg_facts}


def check_file(path) -> dict:
    """What the exported file at ``path`` is, and the id of the record it carries, ``None`` if it carries none. Reads no
    pixels, so a file of any size answers in a moment and is left held by nothing. A suffix with no reader is a KeyError,
    and a file that is not there an OSError: neither is a file that passed."""
    path = Path(path)
    record = zcap.read_record(path)
    return {**_FACTS[path.suffix.lower()](path), "bytes": path.stat().st_size,
            "record_id": record["id"] if record else None}


def svg_panels(path) -> dict:
    """``{(row, column): uint8 RGB}``, decoded from the panels an SVG holds, for comparing with what they came from."""
    panels = {}
    with open(path, "rb") as f:
        for _, element in ET.iterparse(f):
            where = _SVG_PANEL.fullmatch(element.get("id") or "")
            if _local(element.tag) == "image" and where:
                data = base64.b64decode(element.get(_XLINK_HREF).removeprefix(_BASE64_PNG))
                with Image.open(io.BytesIO(data)) as picture:
                    panels[int(where[1]) - 1, int(where[2]) - 1] = np.array(picture)
            element.clear()
    return panels


def export_job(project, path, fmt, dpi=None) -> dict:
    """One export of the saved figure ``project`` in this process, on a worker thread as in the app, for
    ``mem.peak_in_child``. Says whether its read was cold, whether napari came in, and what the file turned out to be."""
    from qtpy.QtWidgets import QApplication

    from raman.app.zoom_eval import mem
    from raman.app.zoom_export import export_figure
    from raman.session.zoom_project import load_project

    app = QApplication.instance() or QApplication([])
    S, notes = load_project(project)
    source = S["wells"][0]["channels"][0]["file"]["path"]
    outcome = {}

    def work():
        before = mem.read_counters(source)
        started = time.perf_counter()
        try:
            result = export_figure(S, path, fmt, dpi=dpi)
            outcome.update(export_s=time.perf_counter() - started, read=mem.classify_read(before, mem.read_counters(source)),
                           size=result.size, dpi=result.dpi, record_id=result.record_id, legend=result.legend,
                           hidden={f"{well} {kind}": share for (well, kind), share in result.hidden.items()})
        except BaseException as error:      # Kept broad: the job has to report it from the thread it died on.
            outcome["error"] = repr(error)

    thread = threading.Thread(target=work, name="zoom-figure-export")
    thread.start()
    thread.join()
    if "error" in outcome:
        raise RuntimeError(outcome["error"])
    return {**outcome, "notes": notes, "platform": app.platformName(), "napari_imported": "napari" in sys.modules,
            "audit": {k: v for k, v in check_file(path).items() if k != "description"}}
