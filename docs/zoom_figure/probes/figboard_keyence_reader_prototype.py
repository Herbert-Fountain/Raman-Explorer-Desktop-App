"""Prototype only, in scratch. A Keyence MakerNote scale reader, ~30 lines, read-only: parse the KmsFile IFD,
follow tag 0x0800 to the acquisition XML, read Calibration (nm/px, stored as the Int64 bit pattern of a double),
and cross-check against XyStageRegion.Width / SavingImageSize.Width."""
import re, struct, sys, importlib.metadata as md
import tifffile
def keyence_scale(path):
    with tifffile.TiffFile(path) as t:
        pg = t.pages[0]
        if "ExifTag" not in pg.tags: return None
        exif = pg.tags["ExifTag"].value
        mk = exif.get("MakerNote") if isinstance(exif, dict) else None
        if not mk or not bytes(mk[:7]) == b"KmsFile": return None
        mk = bytes(mk)
        n = struct.unpack("<H", mk[8:10])[0]
        entries = {}
        for i in range(n):
            e = mk[10 + 12 * i: 22 + 12 * i]
            if len(e) < 12: break
            tag, typ, cnt, val = struct.unpack("<HHII", e)
            entries[tag] = (typ, cnt, val)
        if 0x0800 not in entries: return {"entries": entries, "xml": None}
        typ, cnt, off = entries[0x0800]
        fh = t.filehandle
        fh.seek(off)
        xml = fh.read(cnt).decode("utf-8", "ignore")
    def ints(block):
        m = re.search(rf"<{block}\b.*?</{block}>", xml, re.S)
        if not m: return None
        w = re.search(r"<Width[^>]*>(-?\d+)</Width>", m.group(0)); h = re.search(r"<Height[^>]*>(-?\d+)</Height>", m.group(0))
        return int(w.group(1)), int(h.group(1))
    cal = re.search(r"<Calibration[^>]*>(-?\d+)</Calibration>", xml)
    nm = struct.unpack("<d", struct.pack("<q", int(cal.group(1))))[0] if cal else None
    saved, orig, stage = ints("SavingImageSize"), ints("OriginalImageSize"), ints("XyStageRegion")
    lens = re.search(r"<LensName[^>]*>([^<]*)</LensName>", xml)
    return {"tag_0800": entries[0x0800], "xml_chars": len(xml), "um_per_px": nm / 1000.0 if nm else None,
            "saved_px": saved, "original_px": orig, "stage_nm": stage,
            "stage_over_saved_um_per_px": (stage[0] / saved[0] / 1000.0) if stage and saved else None,
            "stage_over_saved_y": (stage[1] / saved[1] / 1000.0) if stage and saved else None,
            "lens": lens.group(1) if lens else None}
for p in sys.argv[1:]:
    print(p.split("\\")[-1], keyence_scale(p))
print([ (d.metadata["Name"], d.version) for d in md.distributions() if "opencv" in d.metadata["Name"].lower()])
