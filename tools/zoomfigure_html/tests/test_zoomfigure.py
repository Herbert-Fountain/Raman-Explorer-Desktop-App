"""Automated tests for ZoomFigure.html.

Everything runs in real Chrome (or Edge) against the real file:// URL, with real
file inputs, real mouse events and real downloads, because file:// is how the
tool is actually opened. Reference values are computed independently in Python
(tifffile for raw pixels, numpy/scipy for resampling and contrast).

Run:  python -m pytest tests/test_zoomfigure.py -v
Throwaway output goes to tests/out. The input TIFFs are only ever read.
"""
import base64
import io
import json
import math
import os
import struct
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from fractions import Fraction
from pathlib import Path

import numpy as np
import psutil
import pytest
import scipy.sparse as sp
import tifffile
from PIL import Image
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "ZoomFigure.html"
OUT = HERE / "out"
SYN = OUT / "synthetic"
DATA = HERE.parent.parent
URL = "file:///E:/11_2_26%20Date/Zoom_Figure_Tool/ZoomFigure.html"
A2 = DATA / "P5_10_27_26_A2_lyophilized.tif"
C2 = DATA / "P5_10_27_26_C2_lyophilized.tif"
D2 = DATA / "P10_10_27_26_D2_lyophilized.tif"
B1_RGB = DATA / "P5_10_27_26_B1_Actin_PC_Hoechst.tif"
VIEW = {"width": 1280, "height": 800}
Image.MAX_IMAGE_PIXELS = None

OUT.mkdir(exist_ok=True)
SYN.mkdir(exist_ok=True)


# ---------------------------------------------------------------- fixtures
@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            b = p.chromium.launch(channel="msedge", headless=True)
        yield b
        b.close()


class Tool:
    """One browser tab with the tool open, recording anything that went wrong."""

    def __init__(self, browser, query="", viewport=None):
        self.ctx = browser.new_context(viewport=viewport or VIEW, accept_downloads=True)
        self.page = self.ctx.new_page()
        self.problems = []
        self.page.on("console", lambda m: self.problems.append(m.text) if m.type in ("error", "warning") else None)
        self.page.on("pageerror", lambda e: self.problems.append(str(e)))
        self.page.goto(URL + query)
        self.page.wait_for_function("window.ZoomFigure&&ZoomFigure.engineMode()!==null")

    def open(self, path, selector="#fileOpen", timeout=300000):
        n = self.page.evaluate("ZoomFigure.getState().rows.length")
        self.page.set_input_files(selector, str(path))
        if selector == "#fileAdd":
            self.page.wait_for_function(f"ZoomFigure.getState().rows.length>{n}", timeout=timeout)
        else:
            name = os.path.basename(str(path))
            self.page.wait_for_function(
                "n=>{const r=ZoomFigure.getState().rows;return r.length===1&&r[0].fileName===n}", arg=name, timeout=timeout)
        self.idle()

    def idle(self):
        self.page.evaluate("ZoomFigure.whenIdle()")

    def state(self):
        return self.page.evaluate("ZoomFigure.getState()")

    def set_state(self, st):
        self.page.evaluate("s=>ZoomFigure.setState(s)", st)
        self.idle()

    def edit(self, fn):
        st = self.state()
        fn(st)
        self.set_state(st)
        return st

    def read_native(self, row, x, y, w, h):
        res = self.page.evaluate(
            """async ([r,x,y,w,h])=>{
              const a=await ZoomFigure.readNative(r,x,y,w,h);
              const u=new Uint8Array(a.buffer,a.byteOffset,a.byteLength);
              let s='';const C=0x8000;
              for(let i=0;i<u.length;i+=C) s+=String.fromCharCode.apply(null,u.subarray(i,i+C));
              return {t:a.constructor.name,b:btoa(s)};
            }""", [row, x, y, w, h])
        kinds = {"Uint8Array": "u1", "Uint16Array": "<u2", "Float32Array": "<f4"}
        return np.frombuffer(base64.b64decode(res["b"]), dtype=kinds[res["t"]])

    def blob_expr_bytes(self, expr, arg=None):
        b64 = self.page.evaluate(
            """async ([expr,arg])=>{
              const blob=await eval(expr);
              return await new Promise((res,rej)=>{const f=new FileReader();f.onload=()=>res(f.result.split(',')[1]);f.onerror=rej;f.readAsDataURL(blob);});
            }""", [expr, arg])
        return base64.b64decode(b64)

    def png(self, **opts):
        data = self.blob_expr_bytes(f"ZoomFigure.exportPNGBlob({json.dumps(opts)})")
        return Image.open(io.BytesIO(data)), data

    def panel_png(self, r, i, **opts):
        data = self.blob_expr_bytes(f"ZoomFigure.exportPanelPNGBlob({r},{i},{json.dumps(opts)})")
        return np.array(Image.open(io.BytesIO(data)).convert("RGB"))

    def layout_for(self, panel_h):
        return self.page.evaluate("h=>{const S=ZoomFigure.getState();return ZoomFigure.core.computeLayout(S,h)}", panel_h)

    def rects(self):
        return self.page.evaluate("ZoomFigure.layout()")

    def messages(self):
        return self.page.inner_text("#messages")

    def close(self, check=True):
        problems = list(self.problems)
        self.ctx.close()
        if check:
            assert not problems, f"console problems: {problems}"


@pytest.fixture
def tool(browser):
    t = Tool(browser)
    yield t
    t.close()


_raw_cache = {}


def raw(path):
    p = str(path)
    if p not in _raw_cache:
        _raw_cache[p] = tifffile.imread(p)
    return _raw_cache[p]


# ---------------------------------------------------------------- reference maths, independent of the tool
def box_matrix(n_src, n_out):
    """True area-average weights as a sparse matrix (out x src) using exact fractions per cell edge."""
    rows, cols, vals = [], [], []
    s = n_src / n_out
    for o in range(n_out):
        a = o * s
        b = (o + 1) * s
        for i in range(int(math.floor(a)), min(n_src, int(math.ceil(b)))):
            w = min(b, i + 1) - max(a, i)
            if w > 0:
                rows.append(o)
                cols.append(i)
                vals.append(w / s)
    return sp.csr_matrix((vals, (rows, cols)), shape=(n_out, n_src))


def bilinear_matrix(n_src, n_out):
    rows, cols, vals = [], [], []
    s = n_src / n_out
    for o in range(n_out):
        c = (o + 0.5) * s - 0.5
        i = int(math.floor(c))
        t = c - i
        if i < 0:
            i, t = 0, 0.0
        if i >= n_src - 1:
            i, t = n_src - 1, 0.0
        rows.append(o)
        cols.append(i)
        vals.append(1 - t)
        if t > 0:
            rows.append(o)
            cols.append(i + 1)
            vals.append(t)
    return sp.csr_matrix((vals, (rows, cols)), shape=(n_out, n_src))


def axis_matrix(n_src, n_out):
    return box_matrix(n_src, n_out) if n_src >= n_out else bilinear_matrix(n_src, n_out)


def resample_ref(crop, out_w, out_h):
    h, w = crop.shape[:2]
    mx, my = axis_matrix(w, out_w), axis_matrix(h, out_h)
    if crop.ndim == 2:
        return my @ (mx @ crop.astype(np.float64).T).T
    return np.stack([my @ (mx @ crop[..., c].astype(np.float64).T).T for c in range(crop.shape[2])], axis=-1)


def contrast_ref(values, c):
    v = np.atleast_3d(values).astype(np.float64)
    out = np.zeros(v.shape, dtype=np.float64)
    for k in range(v.shape[2]):
        t = np.clip((v[..., k] - c["min"][k]) / (c["max"][k] - c["min"][k]), 0, 1)
        if c.get("gamma", 1) != 1:
            t = t ** (1 / c["gamma"])
        if c.get("invert"):
            t = 1 - t
        out[..., k] = np.round(t * 255)
    if out.shape[2] == 1:
        out = np.repeat(out, 3, axis=2)
    return out


def effective_contrast(st, row):
    if st["sameContrast"]:
        key = f"{row['channels']}:{row['dtype']}"
        if key in st["shared"]:
            return st["shared"][key]
    return row["contrast"]


def compare_panel(tool, path, row_idx, panel_idx, H, tol=2.0):
    """Exported panel vs. Python area-average of raw data, returns max abs error in 8-bit levels."""
    st = tool.state()
    row = st["rows"][row_idx]
    L = tool.layout_for(H)
    p = L["rows"][row_idx]["panels"][panel_idx]
    c = p["crop"]
    data = raw(path)
    crop = data[c["y"]:c["y"] + c["h"], c["x"]:c["x"] + c["w"]]
    expected = contrast_ref(resample_ref(crop, p["w"], p["h"]), effective_contrast(st, row))
    got = tool.panel_png(row_idx, panel_idx, panelHeight=H).astype(np.float64)
    assert got.shape == expected.shape
    err = float(np.abs(got - expected).max())
    assert err <= tol, f"panel {panel_idx} at H={H}: max error {err}"
    return err


# ---------------------------------------------------------------- 1. raw reads
def random_regions(H, W, tile, rng, n):
    regions = []
    for _ in range(n):
        tx = rng.integers(1, max(2, W // tile))
        ty = rng.integers(1, max(2, H // tile))
        w = int(rng.integers(1, 1400))
        h = int(rng.integers(1, 1400))
        x = int(np.clip(tx * tile - rng.integers(0, w + 1), 0, W - 1))
        y = int(np.clip(ty * tile - rng.integers(0, h + 1), 0, H - 1))
        regions.append((x, y, min(w, W - x), min(h, H - y)))
    # corners and the partial last tiles, whatever the grid is
    regions += [(0, 0, 40, 40), (W - 40, 0, 40, 40), (0, H - 40, 40, 40), (W - 40, H - 40, 40, 40),
                (W - 700, H - 700, 700, 700)]
    return regions


@pytest.mark.parametrize("path,seed", [(A2, 1), (B1_RGB, 2)], ids=["A2_gray", "B1_rgb"])
def test_raw_reads_match_tifffile(tool, path, seed):
    tool.open(path)
    data = raw(path)
    H, W = data.shape[:2]
    rng = np.random.default_rng(seed)
    with tifffile.TiffFile(path) as tf:
        tile = tf.pages[0].tilewidth
    for (x, y, w, h) in random_regions(H, W, tile, rng, 30):
        got = tool.read_native(0, x, y, w, h)
        want = data[y:y + h, x:x + w]
        assert got.dtype.itemsize == want.dtype.itemsize
        np.testing.assert_array_equal(got.reshape(want.shape), want, err_msg=f"region {(x, y, w, h)}")


def _ramp(h, w, dtype, spp=1, seed=0):
    rng = np.random.default_rng(seed)
    shape = (h, w) if spp == 1 else (h, w, spp)
    if dtype == "f4":
        return (rng.random(shape) * 1000 - 200).astype("f4")
    native = np.dtype(dtype).newbyteorder("=")
    return rng.integers(0, np.iinfo(native).max, size=shape, endpoint=True, dtype=native).astype(dtype)


SYNTHETIC = {
    "classic_strips_8bit": dict(shape=(301, 257), dtype="u1", kw=dict(rowsperstrip=17)),
    "classic_strips_16bit": dict(shape=(301, 257), dtype="u2", kw=dict(rowsperstrip=17)),
    "classic_one_strip_16bit": dict(shape=(4000, 3000), dtype="u2", kw=dict(rowsperstrip=4000)),
    "big_endian_strips_16bit": dict(shape=(301, 257), dtype=">u2", kw=dict(rowsperstrip=23, byteorder=">")),
    "big_endian_tiled_16bit": dict(shape=(300, 300), dtype=">u2", kw=dict(tile=(64, 64), byteorder=">")),
    "tiled_classic_16bit": dict(shape=(320, 256), dtype="u2", kw=dict(tile=(64, 64))),
    "tiled_partial_last_tile": dict(shape=(333, 275), dtype="u2", kw=dict(tile=(64, 128))),
    "bigtiff_strips_8bit": dict(shape=(200, 180), dtype="u1", kw=dict(bigtiff=True, rowsperstrip=31)),
    "bigtiff_big_endian_tiled": dict(shape=(200, 180), dtype=">u2", kw=dict(bigtiff=True, tile=(32, 32), byteorder=">")),
    "rgb_8bit_strips": dict(shape=(150, 170), dtype="u1", spp=3, kw=dict(photometric="rgb", rowsperstrip=11)),
    "rgb_16bit_tiled": dict(shape=(150, 170), dtype="u2", spp=3, kw=dict(photometric="rgb", tile=(32, 32))),
    "rgba_16bit_strips": dict(shape=(90, 110), dtype="u2", spp=4, kw=dict(photometric="rgb", extrasamples=["unassalpha"], rowsperstrip=9)),
    "float32_strips": dict(shape=(120, 130), dtype="f4", kw=dict(rowsperstrip=13)),
}


@pytest.mark.parametrize("name", list(SYNTHETIC))
def test_synthetic_tiff_reads(tool, name):
    cfg = SYNTHETIC[name]
    data = _ramp(*cfg["shape"], cfg["dtype"], cfg.get("spp", 1), seed=sum(name.encode()) % 1000)
    path = SYN / f"{name}.tif"
    tifffile.imwrite(path, data, compression=None, metadata=None, **cfg["kw"])
    back = tifffile.imread(path)
    np.testing.assert_array_equal(back, data)
    tool.open(path)
    st = tool.state()
    assert not tool.messages().strip(), tool.messages()
    H, W = cfg["shape"]
    assert (st["rows"][0]["width"], st["rows"][0]["height"]) == (W, H)
    regions = [(0, 0, W, H), (W // 3, H // 3, W // 2, H // 2), (W - 7, H - 5, 7, 5), (0, H - 1, W, 1), (W - 1, 0, 1, H)]
    for (x, y, w, h) in regions:
        got = tool.read_native(0, x, y, w, h)
        want = data[y:y + h, x:x + w]
        if cfg.get("spp") == 4:
            want = want[..., :3]  # the extra channel is ignored by design
        want = want.astype(want.dtype.newbyteorder("<"))
        assert got.size == want.size
        np.testing.assert_array_equal(got.reshape(want.shape), want, err_msg=str((x, y, w, h)))
    # The first page must also render through the overview without error
    assert tool.page.evaluate("document.getElementById('fig').width") > 0


def _write_tiled_with_cropped_edges(path, data, tile):
    """A nonstandard but real-world layout: edge tiles written only at their visible size."""
    h, w = data.shape
    th, tw = tile
    blobs, offs, counts = [], [], []
    pos = 8
    for ty in range(0, h, th):
        for tx in range(0, w, tw):
            b = data[ty:ty + th, tx:tx + tw].astype("<u2").tobytes()
            offs.append(pos)
            counts.append(len(b))
            blobs.append(b)
            pos += len(b)
    n = len(offs)
    off_pos = pos
    cnt_pos = off_pos + 4 * n
    ifd_pos = cnt_pos + 4 * n
    tags = [(256, 4, 1, w), (257, 4, 1, h), (258, 3, 1, 16), (259, 3, 1, 1), (262, 3, 1, 1), (277, 3, 1, 1),
            (322, 4, 1, tw), (323, 4, 1, th), (324, 4, n, off_pos), (325, 4, n, cnt_pos)]
    with open(path, "wb") as f:
        f.write(b"II*\x00" + struct.pack("<I", ifd_pos))
        for b in blobs:
            f.write(b)
        f.write(struct.pack(f"<{n}I", *offs))
        f.write(struct.pack(f"<{n}I", *counts))
        f.write(struct.pack("<H", len(tags)))
        for t, ty, c, v in tags:
            f.write(struct.pack("<HHI", t, ty, c))
            f.write(struct.pack("<I", v) if ty == 4 else struct.pack("<HH", v, 0))
        f.write(struct.pack("<I", 0))


def test_partial_tiles_written_short(tool):
    data = _ramp(170, 150, "u2", seed=7)
    path = SYN / "tiles_short_edges.tif"
    _write_tiled_with_cropped_edges(path, data, (64, 64))
    tool.open(path)
    got = tool.read_native(0, 0, 0, 150, 170).reshape(170, 150)
    np.testing.assert_array_equal(got, data)


def _unsupported_files():
    a = (np.arange(40000) % 256).astype("u1").reshape(200, 200)
    yield "lzw", "LZW", lambda p: Image.fromarray(a).save(p, compression="tiff_lzw")
    yield "deflate", "Deflate", lambda p: Image.fromarray(a).save(p, compression="tiff_adobe_deflate")
    yield "jpeg", "JPEG", lambda p: Image.fromarray(a).save(p, compression="jpeg")
    yield "packbits", "PackBits", lambda p: Image.fromarray(a).save(p, compression="packbits")
    yield "planar_separate", "separate planes", lambda p: tifffile.imwrite(
        p, np.zeros((3, 64, 64), "u2"), photometric="rgb", planarconfig="separate", metadata=None)
    yield "palette", "palette", lambda p: Image.fromarray(a).convert("P").save(p, compression="raw")
    yield "signed16", "signed", lambda p: tifffile.imwrite(p, np.zeros((64, 64), "i2"), metadata=None)
    yield "one_bit", "1-bit", lambda p: Image.fromarray(a > 128).save(p, compression="raw")


@pytest.mark.parametrize("name,needle,writer", list(_unsupported_files()), ids=[x[0] for x in _unsupported_files()])
def test_unsupported_tiff_gives_clear_message(tool, name, needle, writer):
    path = SYN / f"bad_{name}.tif"
    writer(path)
    tool.page.set_input_files("#fileOpen", str(path))
    tool.page.wait_for_selector("#messages .msg.err")
    msg = tool.messages()
    assert needle.lower() in msg.lower(), msg
    assert path.name in msg
    assert "cannot read" in msg or "reads" in msg
    assert tool.state()["rows"] == []  # nothing half-opened, no garbage image
    assert tool.page.evaluate("getComputedStyle(document.getElementById('fig')).display") == "none"


def test_truncated_tiff_gives_clear_message(tool):
    path = SYN / "truncated.tif"
    tifffile.imwrite(path, _ramp(300, 300, "u2"), tile=(64, 64), metadata=None)
    # move the IFD pointer's world: drop the middle of the file but keep the IFD valid by patching offsets is overkill,
    # so point the first tile past the end instead.
    with tifffile.TiffFile(path) as tf:
        tag = tf.pages[0].tags["TileOffsets"]
        pos = tag.valueoffset
    with open(path, "r+b") as f:
        f.seek(pos)
        f.write(struct.pack("<I", os.path.getsize(path) + 1000))
    tool.page.set_input_files("#fileOpen", str(path))
    tool.page.wait_for_selector("#messages .msg.err")
    assert "truncated" in tool.messages()


def test_not_an_image_gives_clear_message(tool):
    path = SYN / "not_image.tif"
    path.write_bytes(b"this is not an image at all" * 100)
    tool.page.set_input_files("#fileOpen", str(path))
    tool.page.wait_for_selector("#messages .msg.err")
    assert "not_image.tif" in tool.messages()
    assert tool.state()["rows"] == []


# ---------------------------------------------------------------- 2. exported pixels
@pytest.mark.parametrize("H", [300, 1200])
def test_panels_match_python_area_average_gray(tool, H):
    tool.open(A2)
    errs = [compare_panel(tool, A2, 0, i, H) for i in range(4)]
    print("max errors at", H, errs)


def test_panels_match_with_gamma_invert_and_custom_boxes(tool):
    tool.open(A2)

    def ed(st):
        r = st["rows"][0]
        r["chain"][1] = {"x": 1001, "y": 2003, "w": 5111, "h": 5111}
        r["chain"][2] = {"x": 2222, "y": 3333, "w": 1999, "h": 1999}
        r["chain"][3] = {"x": 2500, "y": 3500, "w": 777, "h": 777}
        st["shared"]["1:uint16"].update(min=[20000], max=[50000], gamma=1.7, invert=True)

    tool.edit(ed)
    for i in range(4):
        compare_panel(tool, A2, 0, i, 613)


def test_upsampled_panel_matches_bilinear(tool):
    tool.open(A2)

    def ed(st):
        r = st["rows"][0]
        r["chain"][3] = {"x": 5600, "y": 5500, "w": 100, "h": 100}

    tool.edit(ed)
    assert compare_panel(tool, A2, 0, 3, 450) <= 2


def test_panels_match_python_area_average_rgb(tool):
    tool.open(B1_RGB)
    st = tool.state()
    # This file's signal is in channel 2. Use a contrast that shows real structure.
    key = "3:uint16"
    st["shared"][key].update(min=[0, 0, 0], max=[65535, 65535, 30000])
    r = st["rows"][0]
    r["chain"][1] = {"x": 2000, "y": 3000, "w": 4000, "h": 4000}
    r["chain"][2] = {"x": 3000, "y": 4000, "w": 1500, "h": 1500}
    r["chain"][3] = {"x": 3500, "y": 4500, "w": 503, "h": 503}
    tool.set_state(st)
    for i in range(4):
        compare_panel(tool, B1_RGB, 0, i, 500)


def test_figure_png_contains_exact_panels_and_annotation_colours(tool):
    tool.open(A2)
    im, data = tool.png(panelHeight=400, dpi=300)
    assert abs(im.info["dpi"][0] - 300) < 0.1
    arr = np.array(im.convert("RGB")).astype(np.float64)
    st = tool.state()
    L = tool.layout_for(400)
    assert arr.shape[:2] == (L["H"], L["W"])
    frame = L["frame"]
    ctr = effective_contrast(st, st["rows"][0])
    colours = [(0, 0, 0), (255, 0, 0), (255, 255, 0), (255, 255, 0)]
    data_raw = raw(A2)
    for i, p in enumerate(L["rows"][0]["panels"]):
        c = p["crop"]
        ref = contrast_ref(resample_ref(data_raw[c["y"]:c["y"] + c["h"], c["x"]:c["x"] + c["w"]], p["w"], p["h"]), ctr)
        mask = np.ones((p["h"], p["w"]), bool)
        mask[:frame, :] = mask[-frame:, :] = False
        mask[:, :frame] = mask[:, -frame:] = False
        if i == 0:
            mask[:80, :80] = False  # the well label
        if i < 3:
            b = st["rows"][0]["chain"][i + 1]
            sx = p["w"] / c["w"]
            x0, x1 = round((b["x"] - c["x"]) * sx), round((b["x"] + b["w"] - c["x"]) * sx)
            y0, y1 = round((b["y"] - c["y"]) * sx), round((b["y"] + b["h"] - c["y"]) * sx)
            t = L["box"]
            box_colour = np.array(colours[i + 1], float)
            got_box = arr[p["y"] + y0, p["x"] + x0 + 5]
            np.testing.assert_array_equal(got_box, box_colour)  # each box takes the colour of the panel it opens into
            mask[y0:y1, x0:x0 + t] = mask[y0:y1, x1 - t:x1] = False
            mask[y0:y0 + t, x0:x1] = mask[y1 - t:y1, x0:x1] = False
        np.testing.assert_array_equal(arr[p["y"], p["x"] + 5], np.array(colours[i], float))  # frame colour
        got = arr[p["y"]:p["y"] + p["h"], p["x"]:p["x"] + p["w"]]
        assert np.abs(got - ref)[mask].max() <= 2
    # The background and margin stay white, and the top-left label is white text.
    np.testing.assert_array_equal(arr[0, 0], [255, 255, 255])


def test_frames_do_not_change_crop_geometry(tool):
    tool.open(A2)
    st1 = tool.state()
    L1 = tool.layout_for(500)

    def ed(st):
        st["style"]["frameT"] = 4
        st["style"]["boxT"] = 2

    tool.edit(ed)
    L2 = tool.layout_for(500)
    for a, b in zip(L1["rows"][0]["panels"], L2["rows"][0]["panels"]):
        assert (a["x"], a["y"], a["w"], a["h"]) == (b["x"], b["y"], b["w"], b["h"])
        assert a["crop"] == b["crop"]
    assert st1["rows"][0]["chain"] == tool.state()["rows"][0]["chain"]


def test_nothing_of_the_edit_highlight_reaches_export(tool):
    tool.open(A2)
    r = tool.rects()["rows"][0][0]
    im1, d1 = tool.png(panelHeight=250)
    tool.page.mouse.move(r["left"] + r["width"] / 2, r["top"] + r["height"] / 2)
    tool.idle()
    im2, d2 = tool.png(panelHeight=250)
    assert d1 == d2


def test_export_pixels_equal_at_different_entry_points_and_no_preview_upscale(tool):
    """A high resolution export must contain real detail, not an enlarged preview."""
    tool.open(A2)
    p = tool.panel_png(0, 3, panelHeight=418)  # panel 4 is 418 native px, so this is 1:1
    st = tool.state()
    c = st["rows"][0]["chain"][3]
    ref = contrast_ref(raw(A2)[c["y"]:c["y"] + c["h"], c["x"]:c["x"] + c["w"]], effective_contrast(st, st["rows"][0]))
    assert np.abs(p.astype(float) - ref).max() <= 1


# ---------------------------------------------------------------- 3. real mouse editing
def to_native(rect, sx, sy):
    c = rect["crop"]
    return c["x"] + (sx - rect["left"]) * c["w"] / rect["width"], c["y"] + (sy - rect["top"]) * c["h"] / rect["height"]


def px_native(rect):
    return rect["crop"]["w"] / rect["width"]


def drag(tool, x0, y0, x1, y1, steps=8):
    m = tool.page.mouse
    m.move(x0, y0)
    m.down()
    m.move((x0 + x1) / 2, (y0 + y1) / 2, steps=steps // 2)
    m.move(x1, y1, steps=steps // 2)
    m.up()
    tool.idle()


def test_drag_draws_expected_box(tool):
    tool.open(A2)
    r = tool.rects()["rows"][0][0]
    x0, y0 = r["left"] + r["width"] * 0.08, r["top"] + r["height"] * 0.1
    x1, y1 = r["left"] + r["width"] * 0.30, r["top"] + r["height"] * 0.29
    drag(tool, x0, y0, x1, y1)
    b = tool.state()["rows"][0]["chain"][1]
    ax, ay = to_native(r, x0, y0)
    px, py = to_native(r, x1, y1)
    tol = px_native(r) + 1
    side = max(abs(px - ax), abs(py - ay))
    assert abs(b["x"] - ax) <= tol and abs(b["y"] - ay) <= tol
    assert abs(b["w"] - side) <= tol
    assert b["w"] == b["h"]  # aspect locked to the next (square) panel
    assert all(isinstance(b[k], int) for k in "xywh")
    assert tool.page.evaluate("ZoomFigure.selection()") == {"row": 0, "box": 1}


def test_drag_draws_upward_left(tool):
    tool.open(A2)
    r = tool.rects()["rows"][0][0]
    x0, y0 = r["left"] + r["width"] * 0.9, r["top"] + r["height"] * 0.9
    x1, y1 = r["left"] + r["width"] * 0.7, r["top"] + r["height"] * 0.65
    drag(tool, x0, y0, x1, y1)
    b = tool.state()["rows"][0]["chain"][1]
    ax, ay = to_native(r, x0, y0)
    tol = px_native(r) + 1
    assert abs(b["x"] + b["w"] - ax) <= tol and abs(b["y"] + b["h"] - ay) <= tol
    side = max(abs(to_native(r, x1, y1)[0] - ax), abs(to_native(r, x1, y1)[1] - ay))
    assert abs(b["w"] - side) <= tol


def test_move_parent_carries_children(tool):
    tool.open(A2)
    before = tool.state()["rows"][0]["chain"]
    r = tool.rects()["rows"][0][0]
    b = before[1]
    sx = r["left"] + (b["x"] + b["w"] / 2 - r["crop"]["x"]) / px_native(r)
    sy = r["top"] + (b["y"] + b["h"] / 2 - r["crop"]["y"]) / px_native(r)
    drag(tool, sx, sy, sx - 40, sy + 25)
    after = tool.state()["rows"][0]["chain"]
    dx = after[1]["x"] - before[1]["x"]
    dy = after[1]["y"] - before[1]["y"]
    tol = px_native(r) + 1
    assert abs(dx - (-40 * px_native(r))) <= tol and abs(dy - (25 * px_native(r))) <= tol
    for i in (2, 3):
        assert after[i]["x"] - before[i]["x"] == dx
        assert after[i]["y"] - before[i]["y"] == dy
        assert (after[i]["w"], after[i]["h"]) == (before[i]["w"], before[i]["h"])
    assert after[0] == before[0]


def test_moving_box_clamps_to_parent(tool):
    tool.open(A2)
    before = tool.state()["rows"][0]["chain"]
    r = tool.rects()["rows"][0][1]  # panel 2 holds box 2
    b = before[2]
    n = px_native(r)
    sx = r["left"] + (b["x"] + b["w"] / 2 - r["crop"]["x"]) / n
    sy = r["top"] + (b["y"] + b["h"] / 2 - r["crop"]["y"]) / n
    drag(tool, sx, sy, sx + 2000, sy - 2000)
    after = tool.state()["rows"][0]["chain"]
    p = after[1]
    assert after[2]["x"] + after[2]["w"] == p["x"] + p["w"]
    assert after[2]["y"] == p["y"]
    dx = after[2]["x"] - before[2]["x"]
    dy = after[2]["y"] - before[2]["y"]
    assert after[3]["x"] - before[3]["x"] == dx and after[3]["y"] - before[3]["y"] == dy
    assert after[1] == before[1]


def test_drawn_box_clamps_when_pointer_leaves_panel(tool):
    tool.open(A2)
    r = tool.rects()["rows"][0][0]
    x0, y0 = r["left"] + r["width"] * 0.8, r["top"] + r["height"] * 0.1
    drag(tool, x0, y0, r["left"] + r["width"] * 3, r["top"] + r["height"] * 0.3)
    chain = tool.state()["rows"][0]["chain"]
    b, p = chain[1], chain[0]
    assert b["x"] + b["w"] <= p["x"] + p["w"]
    assert b["y"] + b["h"] <= p["y"] + p["h"]
    assert b["x"] + b["w"] >= p["x"] + p["w"] - px_native(r) * 2  # reached the edge


def test_resize_corner_and_shrinking_parent_fits_children(tool):
    tool.open(A2)
    # Make box 2 fill most of box 1, so shrinking box 1 must shrink or clamp box 2 and box 3.
    def ed(st):
        ch = st["rows"][0]["chain"]
        ch[1] = {"x": 3000, "y": 3000, "w": 4000, "h": 4000}
        ch[2] = {"x": 3500, "y": 3500, "w": 3000, "h": 3000}
        ch[3] = {"x": 5500, "y": 5500, "w": 900, "h": 900}

    tool.edit(ed)
    r = tool.rects()["rows"][0][0]
    n = px_native(r)
    sx = r["left"] + (7000 - r["crop"]["x"]) / n
    sy = r["top"] + (7000 - r["crop"]["y"]) / n
    ex = r["left"] + (4600 - r["crop"]["x"]) / n
    ey = r["top"] + (4600 - r["crop"]["y"]) / n
    drag(tool, sx, sy, ex, ey)
    ch = tool.state()["rows"][0]["chain"]
    tol = n + 1
    assert ch[1]["x"] == 3000 and ch[1]["y"] == 3000  # anchor is the opposite corner
    assert abs(ch[1]["w"] - 1600) <= tol and ch[1]["w"] == ch[1]["h"]
    for i in (2, 3):
        a, p = ch[i], ch[i - 1]
        assert a["x"] >= p["x"] and a["y"] >= p["y"]
        assert a["x"] + a["w"] <= p["x"] + p["w"] and a["y"] + a["h"] <= p["y"] + p["h"]
        assert a["w"] == a["h"]
    assert ch[2]["w"] <= ch[1]["w"]


def test_minimum_box_size(tool):
    tool.open(A2)

    def ed(st):
        ch = st["rows"][0]["chain"]
        ch[1] = {"x": 5000, "y": 5000, "w": 300, "h": 300}
        ch[2] = {"x": 5050, "y": 5050, "w": 100, "h": 100}
        ch[3] = {"x": 5060, "y": 5060, "w": 40, "h": 40}

    tool.edit(ed)
    r = tool.rects()["rows"][0][2]  # panel 3: 100 native px across about 226 screen px
    x0, y0 = r["left"] + 10, r["top"] + 10
    drag(tool, x0, y0, x0 + 4, y0 + 4)
    b = tool.state()["rows"][0]["chain"][3]
    assert b["w"] == 16 and b["h"] == 16


def test_keyboard_nudge_numeric_inputs_and_undo(tool):
    tool.open(A2)
    p = tool.page
    r = tool.rects()["rows"][0][0]
    first = tool.state()["rows"][0]["chain"]
    # Select box 1 by clicking it (no movement).
    b = first[1]
    n = px_native(r)
    p.mouse.click(r["left"] + (b["x"] + b["w"] / 2) / n, r["top"] + (b["y"] + b["h"] / 2) / n)
    p.keyboard.press("ArrowRight")
    p.keyboard.press("Shift+ArrowDown")
    tool.idle()
    ch = tool.state()["rows"][0]["chain"]
    assert ch[1]["x"] == b["x"] + 1 and ch[1]["y"] == b["y"] + 10
    assert ch[2]["x"] == first[2]["x"] + 1 and ch[2]["y"] == first[2]["y"] + 10  # children follow
    # numeric typing
    p.fill("#bw", "2000")
    p.press("#bw", "Enter")
    tool.idle()
    ch2 = tool.state()["rows"][0]["chain"]
    assert ch2[1]["w"] == 2000 and ch2[1]["h"] == 2000
    p.fill("#bx", "12345678")
    p.press("#bx", "Enter")
    tool.idle()
    ch3 = tool.state()["rows"][0]["chain"]
    assert ch3[1]["x"] == 11576 - 2000  # clamped
    # undo twice, redo once, using the real shortcut
    p.locator("#fig").focus()
    p.keyboard.press("Control+z")
    assert tool.state()["rows"][0]["chain"] == ch2
    p.keyboard.press("Control+z")
    assert tool.state()["rows"][0]["chain"] == ch
    p.keyboard.press("Control+y")
    assert tool.state()["rows"][0]["chain"] == ch2
    tool.idle()


def test_cursor_feedback(tool):
    tool.open(A2)
    st = tool.state()["rows"][0]["chain"]
    r = tool.rects()["rows"][0][0]
    n = px_native(r)
    b = st[1]
    cur = lambda: tool.page.evaluate("document.getElementById('fig').style.cursor")
    tool.page.mouse.move(r["left"] + 5, r["top"] + 5)
    assert cur() == "crosshair"
    tool.page.mouse.move(r["left"] + (b["x"] + b["w"] / 2) / n, r["top"] + (b["y"] + b["h"] / 2) / n)
    assert cur() == "move"
    tool.page.mouse.move(r["left"] + b["x"] / n, r["top"] + b["y"] / n)
    assert cur() == "nwse-resize"
    tool.page.mouse.move(r["left"] + (b["x"] + b["w"]) / n, r["top"] + b["y"] / n)
    assert cur() == "nesw-resize"
    last = tool.rects()["rows"][0][3]
    tool.page.mouse.move(last["left"] + 20, last["top"] + 20)
    assert cur() == "default"


def test_seed_boxes_and_panel_count(tool):
    tool.open(A2)
    st = tool.state()
    ch = st["rows"][0]["chain"]
    assert st["nPanels"] == 4 and len(ch) == 4
    assert ch[0] == {"x": 0, "y": 0, "w": 11576, "h": 11275}
    for i in range(1, 4):
        assert abs(ch[i]["w"] - min(ch[i - 1]["w"], ch[i - 1]["h"]) / 3) <= 1
        assert abs((ch[i]["x"] + ch[i]["w"] / 2) - (ch[i - 1]["x"] + ch[i - 1]["w"] / 2)) <= 1
        assert abs((ch[i]["y"] + ch[i]["h"] / 2) - (ch[i - 1]["y"] + ch[i - 1]["h"] / 2)) <= 1
    p = tool.page
    for _ in range(2):
        p.click("#btnPanelPlus")
    assert tool.state()["nPanels"] == 6  # capped at 6
    assert p.is_disabled("#btnPanelPlus")
    for _ in range(5):
        if not p.is_disabled("#btnPanelMinus"):
            p.click("#btnPanelMinus")
    st = tool.state()
    assert st["nPanels"] == 2 and len(st["rows"][0]["chain"]) == 2
    tool.idle()
    im, _ = tool.png(panelHeight=200)
    assert im.size[0] > 300


def test_panel1_modes_and_aspect(tool):
    tool.open(A2)
    p = tool.page
    p.select_option("#panel1Mode", "square")
    tool.idle()
    ch = tool.state()["rows"][0]["chain"]
    assert ch[0]["w"] == ch[0]["h"] == 11275
    assert ch[0]["x"] == (11576 - 11275) // 2
    p.select_option("#zoomAspect", "1.5")
    tool.idle()
    st = tool.state()
    for i in range(1, 4):
        b = st["rows"][0]["chain"][i]
        assert abs(b["w"] / b["h"] - 1.5) < 0.02
    L = tool.layout_for(400)
    assert L["rows"][0]["panels"][1]["w"] == 600


def test_copy_box_sizes_to_all_rows(tool):
    tool.open(A2)
    tool.open(C2, "#fileAdd")
    st = tool.state()
    assert len(st["rows"]) == 2

    def ed(s):
        s["rows"][1]["chain"][1] = {"x": 3000, "y": 3000, "w": 2500, "h": 2500}
        s["rows"][1]["chain"][2] = {"x": 3500, "y": 3500, "w": 700, "h": 700}
        s["rows"][1]["chain"][3] = {"x": 3600, "y": 3600, "w": 150, "h": 150}

    tool.edit(ed)
    tool.page.click("#btnCopyBoxes")
    tool.idle()
    a, b = [r["chain"] for r in tool.state()["rows"]]
    for i in (1, 2, 3):
        assert (a[i]["w"], a[i]["h"]) == (b[i]["w"], b[i]["h"]), i
        assert a[i]["x"] >= a[i - 1]["x"] and a[i]["x"] + a[i]["w"] <= a[i - 1]["x"] + a[i - 1]["w"]


# ---------------------------------------------------------------- 4. scale bar
def _dark_tif():
    path = SYN / "dark_6000.tif"
    if not path.exists():
        tifffile.imwrite(path, np.full((6000, 6000), 100, "u2"), tile=(512, 512), metadata=None)
    return path


def measure_bar(arr, panel):
    """Width of the white bar found in the panel's lower right, in px. 0 if there is none."""
    x, y, w, h = panel["x"], panel["y"], panel["w"], panel["h"]
    sub = arr[y:y + h, x:x + w]
    white = (sub == 255).all(axis=2)
    # the frame is yellow and the panel black, so only the bar and its anti-aliased text are pure white
    best = 0
    for row in white:
        idx = np.flatnonzero(row)
        if idx.size:
            run = np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)
            best = max(best, max(len(q) for q in run))
    return best


@pytest.mark.parametrize("crop_w,px_um,H", [
    (418, 0.24, 1200), (1000, 0.5, 900), (333, 1.3, 700), (2500, 0.1, 1100), (64, 0.05, 800), (777, 3.17, 1000),
])
def test_scale_bar_width_matches_formula(tool, crop_w, px_um, H):
    tool.open(_dark_tif())

    def ed(s):
        ch = s["rows"][0]["chain"]
        ch[1] = {"x": 100, "y": 100, "w": 5000, "h": 5000}
        ch[2] = {"x": 200, "y": 200, "w": 4000, "h": 4000}
        ch[3] = {"x": 300, "y": 300, "w": crop_w, "h": crop_w}
        s["shared"]["1:uint16"].update(min=[1000], max=[2000])  # panels black
        s["pixelSize"] = px_um

    tool.edit(ed)
    im, _ = tool.png(panelHeight=H)
    arr = np.array(im.convert("RGB"))
    L = tool.layout_for(H)
    panel = L["rows"][0]["panels"][3]
    c = panel["crop"]
    # independent computation of the auto length: 1/2/5 x 10^n nearest to 25% of the panel width in um
    target = 0.25 * c["w"] * px_um
    exp = math.floor(math.log10(target))
    cands = [m * 10.0 ** k for k in (exp - 1, exp, exp + 1) for m in (1, 2, 5)]
    length = min(cands, key=lambda v: abs(math.log(v / target)))
    formula = length / px_um * (panel["w"] / c["w"])
    measured = measure_bar(arr, panel)
    assert abs(measured - formula) <= 1, f"measured {measured}, formula {formula}"


@pytest.mark.parametrize("length,px_um", [(50, 0.24), (10, 0.05), (123.4, 0.7)])
def test_scale_bar_manual_length(tool, length, px_um):
    tool.open(_dark_tif())

    def ed(s):
        ch = s["rows"][0]["chain"]
        ch[1] = {"x": 100, "y": 100, "w": 5000, "h": 5000}
        ch[2] = {"x": 200, "y": 200, "w": 4000, "h": 4000}
        ch[3] = {"x": 300, "y": 300, "w": 650, "h": 650}
        s["shared"]["1:uint16"].update(min=[1000], max=[2000])
        s["pixelSize"] = px_um
        s["style"]["scale"]["mode"] = "manual"
        s["style"]["scale"]["lengthUm"] = length

    tool.edit(ed)
    H = 1000
    im, _ = tool.png(panelHeight=H)
    arr = np.array(im.convert("RGB"))
    panel = tool.layout_for(H)["rows"][0]["panels"][3]
    formula = length / px_um * (panel["w"] / panel["crop"]["w"])
    assert abs(measure_bar(arr, panel) - formula) <= 1


def test_no_scale_bar_when_pixel_size_blank_and_ui_says_why(tool):
    tool.open(_dark_tif())
    tool.edit(lambda s: s["shared"]["1:uint16"].update(min=[1000], max=[2000]))
    assert tool.state()["pixelSize"] is None  # nothing guessed from the 72 dpi tag or anywhere else
    assert "No scale bar" in tool.page.inner_text("#scaleStatus")
    svg = tool.page.evaluate("ZoomFigure.exportSVGString({panelHeight:300})")
    assert 'class="scalebar"' not in svg
    im, _ = tool.png(panelHeight=900)
    arr = np.array(im.convert("RGB"))
    panel = tool.layout_for(900)["rows"][0]["panels"][3]
    assert measure_bar(arr, panel) == 0
    # Now typing a pixel size draws one, with the real micro sign
    tool.page.fill("#pixelSize", "0.24")
    tool.page.press("#pixelSize", "Enter")
    tool.idle()
    assert tool.state()["pixelSize"] == 0.24
    assert "No scale bar" not in tool.page.inner_text("#scaleStatus")
    svg = tool.page.evaluate("ZoomFigure.exportSVGString({panelHeight:300})")
    assert 'class="scalebar"' in svg
    assert "\u00b5m</text>" in svg


def test_real_image_scale_bar_with_distinct_colour(tool):
    tool.open(A2)

    def ed(s):
        s["pixelSize"] = 0.24
        s["style"]["scale"]["color"] = "#00fe01"  # impossible in a grayscale panel, so it can be measured exactly

    tool.edit(ed)
    im, _ = tool.png(panelHeight=1200)
    arr = np.array(im.convert("RGB"))
    panel = tool.layout_for(1200)["rows"][0]["panels"][3]
    sub = arr[panel["y"]:panel["y"] + panel["h"], panel["x"]:panel["x"] + panel["w"]]
    mask = (sub == [0, 254, 1]).all(axis=2)
    runs = mask.sum(axis=1)
    width = runs.max()
    c = panel["crop"]
    # 418 native px x 0.24 um = 100 um across; 25% is 25 um; nice value 20 um
    length = 20
    formula = length / 0.24 * (panel["w"] / c["w"])
    assert abs(width - formula) <= 1
    # bar sits in the lower right
    ys, xs = np.nonzero(mask)
    assert xs.max() > panel["w"] * 0.8 and ys.max() > panel["h"] * 0.8


def test_scale_bar_panels_selection(tool):
    tool.open(_dark_tif())

    def ed(s):
        s["pixelSize"] = 0.5
        s["shared"]["1:uint16"].update(min=[1000], max=[2000])

    tool.edit(ed)
    svg = tool.page.evaluate("ZoomFigure.exportSVGString({panelHeight:300})")
    assert svg.count('class="scalebar"') == 1
    boxes = tool.page.locator("#scalePanels input")
    boxes.nth(1).check()
    tool.idle()
    svg = tool.page.evaluate("ZoomFigure.exportSVGString({panelHeight:300})")
    assert svg.count('class="scalebar"') == 2


def test_pixel_size_per_row_when_unlinked(tool):
    tool.open(_dark_tif())
    tool.open(C2, "#fileAdd")
    p = tool.page
    p.uncheck("#pixelLinked")
    tool.idle()
    # Adding a row no longer takes the selection away from the row being edited, so pick row 2 by clicking it.
    assert p.evaluate("ZoomFigure.selection().row") == 0
    p.locator("#rowList .rowitem .rinfo").nth(1).click()
    assert p.evaluate("ZoomFigure.selection().row") == 1
    p.fill("#pixelSize", "0.5")
    p.press("#pixelSize", "Enter")
    tool.idle()
    st = tool.state()
    assert st["pixelLinked"] is False and st["rows"][1]["pixelSize"] == 0.5 and st["rows"][0]["pixelSize"] is None
    assert "No scale bar on" in p.inner_text("#scaleStatus")
    svg = p.evaluate("ZoomFigure.exportSVGString({panelHeight:200})")
    assert svg.count('class="scalebar"') == 1


def test_last_pixel_size_is_a_suggestion_only(browser):
    t = Tool(browser)
    t.open(_dark_tif())
    t.page.fill("#pixelSize", "0.37")
    t.page.press("#pixelSize", "Enter")
    t.idle()
    assert t.page.evaluate("localStorage.getItem('zoomfigure.lastPixelSize')") == "0.37"
    t.page.reload()
    t.page.wait_for_function("window.ZoomFigure&&ZoomFigure.engineMode()!==null")
    t.open(_dark_tif())
    assert t.state()["pixelSize"] is None  # not silently applied
    assert "0.37" in t.page.inner_text("#btnPixelSuggest")
    assert "No scale bar" in t.page.inner_text("#scaleStatus")
    t.page.click("#btnPixelSuggest")
    t.idle()
    assert t.state()["pixelSize"] == 0.37
    t.close()


def test_blocked_local_storage_does_not_break_the_tool(browser):
    ctx = browser.new_context(viewport=VIEW)
    ctx.add_init_script(
        "Object.defineProperty(window,'localStorage',{get(){throw new DOMException('blocked','SecurityError')}})")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL)
    page.wait_for_function("window.ZoomFigure&&ZoomFigure.engineMode()!==null")
    page.set_input_files("#fileOpen", str(_dark_tif()))
    page.wait_for_function("ZoomFigure.getState().rows.length===1", timeout=120000)
    page.fill("#pixelSize", "0.3")
    page.press("#pixelSize", "Enter")
    assert page.evaluate("ZoomFigure.getState().pixelSize") == 0.3
    assert not errors and not page.inner_text("#messages").strip()
    ctx.close()


# ---------------------------------------------------------------- 5. well labels
TEN = [
    ("P5_10_27_26_A2_lyophilized.tif", "A2"),
    ("P5_10_27_26_B2_lyophilized.tif", "B2"),
    ("P5_10_27_26_C2_lyophilized.tif", "C2"),
    ("P10_10_27_26_D2_lyophilized.tif", "D2"),
    ("P10_10_27_26_E2_lyophilized.tif", "E2"),
    ("P10_10_27_26_F2_lyophilized.tif", "F2"),
    ("P5_10_27_26_B1_Actin_Positive_Control.tif", "B1"),
    ("P5_10_27_26_B1_Actin_PC_Hoechst.tif", "B1"),
    ("P5_10_27_26_B2_P21_PC_DIC.tif", "B2"),
    ("P5_10_27_26_B2_P21_PC_Hoechst.tif", "B2"),
]


def test_well_labels_ten_files(tool):
    got = tool.page.evaluate("names=>names.map(n=>ZoomFigure.core.detectWellLabel(n))", [n for n, _ in TEN])
    assert got == [w for _, w in TEN]
    # The extras: no invented labels, and passage tokens never win.
    extras = {"P5_10_27_26_lyophilized.tif": "", "Video Image--009.png": "", "well_a3_stain.png": "A3",
              "01 P5_10_27_26_C2_5x_lyophilized.png": "C2", "H12_x.tif": "H12", "sample.tif": "", "P21_only.tif": ""}
    for name, want in extras.items():
        assert tool.page.evaluate("n=>ZoomFigure.core.detectWellLabel(n)", name) == want, name


def test_well_label_on_figure_is_editable(tool):
    tool.open(A2)
    assert tool.state()["rows"][0]["label"] == "A2"
    inp = tool.page.locator("#rowList .rowitem input")
    inp.fill("Well X")
    inp.press("Enter")
    tool.idle()
    assert tool.state()["rows"][0]["label"] == "Well X"
    svg = tool.page.evaluate("ZoomFigure.exportSVGString({panelHeight:200})")
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    labels = [e for e in root.iter(ns + "text") if e.get("class") == "label"]
    assert labels and labels[0].text == "Well X" and labels[0].get("fill") == "#ffffff" and labels[0].get("font-weight") == "bold"


# ---------------------------------------------------------------- 6. project round trip
def _custom_state(tool):
    def ed(s):
        r = s["rows"][0]
        r["chain"][1] = {"x": 2345, "y": 3456, "w": 4111, "h": 4111}
        r["chain"][2] = {"x": 3000, "y": 4000, "w": 1711, "h": 1711}
        r["chain"][3] = {"x": 3300, "y": 4400, "w": 512, "h": 512}
        r["label"] = "A2 test"
        s["shared"]["1:uint16"].update(min=[12345], max=[54321], gamma=1.25, invert=False)
        s["pixelSize"] = 0.2345
        s["style"]["frameColors"][1] = "#00ffff"
        s["style"]["frameT"] = 1.1
        s["style"]["scale"]["mode"] = "manual"
        s["style"]["scale"]["lengthUm"] = 20
        s["export"]["panelH"] = 777
        s["export"]["dpi"] = 450

    return tool.edit(ed)


def test_project_round_trip_is_identical(browser):
    t = Tool(browser)
    t.open(A2)
    t.open(C2, "#fileAdd")
    _custom_state(t)
    original = t.state()
    _, png_before = t.png(panelHeight=300)
    with t.page.expect_download() as dl:
        t.page.click("#btnSave")
    path = OUT / "round_trip_project.json"
    dl.value.save_as(path)
    t.close()

    t2 = Tool(browser)
    t2.page.set_input_files("#fileProject", str(path))
    t2.page.wait_for_selector("#modal.on")
    body = t2.page.inner_text("#modalBody")
    assert A2.name in body and C2.name in body
    assert t2.state() == original  # identity before any image is even selected
    t2.page.set_input_files("#fileRelink", [str(A2), str(C2)])
    t2.page.wait_for_selector("#modal.on", state="hidden", timeout=120000)
    t2.idle()
    assert not t2.messages().strip(), t2.messages()
    assert t2.state() == original  # identity after relinking too
    _, png_after = t2.png(panelHeight=300)
    assert png_before == png_after  # and it reproduces the same figure, byte for byte
    # A second save is the same JSON
    with t2.page.expect_download() as dl2:
        t2.page.click("#btnSave")
    path2 = OUT / "round_trip_project2.json"
    dl2.value.save_as(path2)
    assert json.loads(path.read_text()) == json.loads(path2.read_text())
    t2.close()


def test_set_state_get_state_identity(tool):
    tool.open(A2)
    st = _custom_state(tool)
    got = tool.state()
    assert got == st
    tool.set_state(got)
    assert tool.state() == got


def test_project_warns_on_size_mismatch_and_missing_export(browser):
    t = Tool(browser)
    t.open(A2)
    obj = t.page.evaluate("ZoomFigure.projectObject()")
    t.close()
    obj["state"]["rows"][0]["fileSize"] = 12345
    p = OUT / "mismatch_project.json"
    p.write_text(json.dumps(obj))
    t2 = Tool(browser)
    t2.page.set_input_files("#fileProject", str(p))
    t2.page.wait_for_selector("#modal.on")
    # Exporting before re-selecting the image must explain itself, not produce a broken file.
    res = t2.page.evaluate("ZoomFigure.exportPNGBlob({panelHeight:100}).then(()=>'ok',e=>e.message)")
    assert "no image yet" in res
    t2.page.set_input_files("#fileRelink", str(A2))
    t2.page.wait_for_selector("#modal.on", state="hidden", timeout=120000)
    t2.idle()
    assert "12345" in t2.messages()
    assert t2.page.locator("#messages .msg.warn").count() == 1
    # a non-project file is refused with a message
    bad = OUT / "bad_project.json"
    bad.write_text('{"hello":1}')
    t2.page.set_input_files("#fileProject", str(bad))
    t2.page.wait_for_selector("#messages .msg.err")
    assert "could not be loaded" in t2.messages()
    t2.close()


# ---------------------------------------------------------------- 7. the 761 MB file
def _chrome_procs():
    me = psutil.Process()
    out = []
    for c in me.children(recursive=True):
        try:
            if "chrome" in c.name().lower() or "msedge" in c.name().lower():
                out.append(c)
        except psutil.Error:
            pass
    return out


def _chrome_mem():
    total = 0
    for c in _chrome_procs():
        try:
            m = c.memory_info()
            total += getattr(m, "private", m.rss)
        except psutil.Error:
            pass
    return total


def test_large_rgb_opens_and_renders_with_low_memory(browser):
    size = os.path.getsize(B1_RGB)
    assert size > 700e6
    t = Tool(browser)
    base = _chrome_mem()
    peak = [base]
    stop = threading.Event()

    def sampler():
        while not stop.is_set():
            peak[0] = max(peak[0], _chrome_mem())
            time.sleep(0.05)

    th = threading.Thread(target=sampler, daemon=True)
    # Measure the main thread's responsiveness while the file opens.
    t.page.evaluate("""()=>{window.__gaps=[];let l=performance.now();window.__hb=setInterval(()=>{const n=performance.now();__gaps.push(n-l);l=n;},16);}""")
    th.start()
    t0 = time.time()
    t.page.set_input_files("#fileOpen", str(B1_RGB))
    t.page.wait_for_function("ZoomFigure.getState().rows.length===1", timeout=600000)
    t_open = time.time() - t0
    t.idle()
    t_render = time.time() - t0
    gaps = t.page.evaluate("()=>{clearInterval(__hb);return __gaps}")
    mem_after_open = _chrome_mem()
    heap = t.page.evaluate("performance.memory?performance.memory.usedJSHeapSize:null")
    t.page.screenshot(path=str(OUT / "rgb_opened.png"))
    fig = np.array(Image.open(io.BytesIO(t.page.locator("#fig").screenshot())).convert("RGB"))
    assert fig.std() > 1  # not blank
    st = t.state()
    assert st["rows"][0]["channels"] == 3 and st["rows"][0]["label"] == "B1"
    t1 = time.time()
    im, png = t.png(panelHeight=1200)
    t_export = time.time() - t1
    stop.set()
    th.join()
    arr = np.array(im.convert("RGB"))
    assert arr.shape[0] > 1200 and arr[..., 2].std() > 1
    perf = {
        "file_mb": round(size / 1e6),
        "engine": t.page.evaluate("ZoomFigure.engineMode()"),
        "open_seconds": round(t_open, 2),
        "open_and_refine_seconds": round(t_render, 2),
        "export_png_1200_seconds": round(t_export, 2),
        "chrome_private_mb_before": round(base / 1e6),
        "chrome_private_mb_after_open": round(mem_after_open / 1e6),
        "chrome_private_mb_peak_including_export": round(peak[0] / 1e6),
        "js_heap_mb_page": round(heap / 1e6) if heap else None,
        "longest_main_thread_gap_ms": round(max(gaps)),
    }
    (OUT / "perf_761mb.json").write_text(json.dumps(perf, indent=1))
    print(perf)
    Image.fromarray(arr).resize((arr.shape[1] // 3, arr.shape[0] // 3)).save(OUT / "rgb_export_small.png")
    assert not t.messages().strip(), t.messages()
    # The whole point of the lazy reader: resident growth stays well below the file's size.
    assert (mem_after_open - base) < 0.6 * size, perf
    assert max(gaps) < 500, perf
    t.close()


# ---------------------------------------------------------------- engine behaviour
def test_worker_is_used_on_file_url(tool):
    assert tool.page.evaluate("ZoomFigure.engineMode()") == "worker"
    assert tool.page.evaluate("location.protocol") == "file:"


def test_inline_fallback_gives_identical_results(browser):
    w = Tool(browser)
    w.open(A2)
    i = Tool(browser, "?engine=inline")
    assert i.page.evaluate("ZoomFigure.engineMode()") == "inline"
    i.open(A2)
    assert w.state()["rows"][0]["contrast"] == i.state()["rows"][0]["contrast"]
    assert w.state()["rows"][0]["chain"] == i.state()["rows"][0]["chain"]
    _, a = w.png(panelHeight=250)
    _, b = i.png(panelHeight=250)
    assert a == b
    np.testing.assert_array_equal(w.read_native(0, 500, 500, 700, 700), i.read_native(0, 500, 500, 700, 700))
    w.close()
    i.close()


def test_worker_failure_falls_back(browser):
    ctx = browser.new_context(viewport=VIEW)
    ctx.add_init_script("window.Worker=function(){throw new Error('workers blocked')}")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL)
    page.wait_for_function("window.ZoomFigure&&ZoomFigure.engineMode()!==null")
    assert page.evaluate("ZoomFigure.engineMode()") == "inline"
    page.set_input_files("#fileOpen", str(_dark_tif()))
    page.wait_for_function("ZoomFigure.getState().rows.length===1", timeout=120000)
    assert not errors
    ctx.close()


def test_contrast_change_does_not_read_the_file(tool):
    tool.open(A2)
    a = tool.page.evaluate("ZoomFigure.stats()")
    tool.page.fill("#cMax", "45000")
    tool.page.press("#cMax", "Enter")
    tool.page.fill("#cGamma", "1.4")
    tool.page.press("#cGamma", "Enter")
    tool.page.check("#cInvert")
    tool.idle()
    b = tool.page.evaluate("ZoomFigure.stats()")
    assert a["blockReads"] == b["blockReads"]
    st = tool.state()["shared"]["1:uint16"]
    assert st["max"] == [45000] and st["gamma"] == 1.4 and st["invert"] is True


def test_tile_cache_stays_under_cap_and_only_needed_tiles_are_read(tool):
    tool.open(A2)
    s0 = tool.page.evaluate("ZoomFigure.stats()")
    assert s0["cacheBytes"] <= s0["cacheCap"]
    with tifffile.TiffFile(A2) as tf:
        total_tiles = len(tf.pages[0].dataoffsets)
    # The seeded zooms should touch only the tiles under them.
    assert s0["blockReads"] < total_tiles / 4
    tool.png(panelHeight=800)  # panel 1 streams the whole image
    s1 = tool.page.evaluate("ZoomFigure.stats()")
    assert s1["cacheBytes"] <= s1["cacheCap"]


def test_stale_refinements_never_overwrite_newer_ones(tool):
    tool.open(A2)
    # Many rapid state changes without waiting. The final figure has to equal a fresh render of the final state.
    states = []
    base = tool.state()
    for k in range(12):
        s = json.loads(json.dumps(base))
        ch = s["rows"][0]["chain"]
        ch[1] = {"x": 1000 + 300 * k, "y": 1000 + 200 * k, "w": 3000, "h": 3000}
        ch[2] = {"x": 1200 + 300 * k, "y": 1200 + 200 * k, "w": 1000, "h": 1000}
        ch[3] = {"x": 1300 + 300 * k, "y": 1300 + 200 * k, "w": 300, "h": 300}
        states.append(s)
    tool.page.evaluate("async ss=>{for(const s of ss){ZoomFigure.setState(s);await new Promise(r=>setTimeout(r,15));}}", states)
    tool.idle()
    assert all(q["quality"] == "raw" for q in tool.page.evaluate("ZoomFigure.panelQuality()"))
    shot1 = tool.page.locator("#fig").screenshot()
    tool.set_state(states[-1])
    tool.page.set_viewport_size({"width": 1281, "height": 800})
    tool.idle()
    tool.page.set_viewport_size(VIEW)
    tool.idle()
    shot2 = tool.page.locator("#fig").screenshot()
    assert np.abs(np.array(Image.open(io.BytesIO(shot1)).convert("L")).astype(int) -
                  np.array(Image.open(io.BytesIO(shot2)).convert("L")).astype(int)).max() <= 3


# ---------------------------------------------------------------- contrast
def test_auto_contrast_uses_percentiles_ignoring_padding(tool):
    tool.open(A2)
    tool.page.click("#btnAuto")
    tool.idle()
    c = tool.state()["shared"]["1:uint16"]
    data = raw(A2)
    nz = data[data > 0]
    lo, hi = np.percentile(nz, [0.1, 99.9])
    assert abs(c["min"][0] - lo) <= 2 and abs(c["max"][0] - hi) <= 2


def test_same_contrast_default_on_and_comparable_between_rows(tool):
    tool.open(A2)
    tool.open(C2, "#fileAdd")
    st = tool.state()
    assert st["sameContrast"] is True and st["contrastSource"] == "first"
    shared = st["shared"]["1:uint16"]
    assert shared["min"] == st["rows"][0]["contrast"]["min"]
    assert shared["max"] == st["rows"][0]["contrast"]["max"]
    compare_panel(tool, C2, 1, 2, 300)  # row 2 uses the shared mapping
    # pooled
    tool.page.click("#btnAuto")
    tool.idle()
    tool.page.select_option("#contrastSource", "pooled")
    tool.idle()
    st = tool.state()
    a, c = raw(A2), raw(C2)
    pool = np.concatenate([a[a > 0][::7], c[c > 0][::7]])
    lo, hi = np.percentile(pool, [0.1, 99.9])
    shared = st["shared"]["1:uint16"]
    assert abs(shared["min"][0] - lo) < 40 and abs(shared["max"][0] - hi) < 40
    compare_panel(tool, A2, 0, 1, 300)
    compare_panel(tool, C2, 1, 1, 300)
    # switching it off gives each row its own contrast
    tool.page.uncheck("#sameContrast")
    tool.idle()
    assert not tool.state()["sameContrast"]
    compare_panel(tool, C2, 1, 1, 300)


def test_histogram_handles_drag(tool):
    tool.open(A2)
    tool.page.click("#btnAuto")
    tool.idle()
    r = tool.page.locator("#hist").bounding_box()
    before = tool.state()["shared"]["1:uint16"]
    m = tool.page.mouse
    m.move(r["x"] + r["width"] * 0.9, r["y"] + 30)
    m.down()
    m.move(r["x"] + r["width"] * 0.6, r["y"] + 30, steps=4)
    m.up()
    tool.idle()
    after = tool.state()["shared"]["1:uint16"]
    assert after["max"][0] < before["max"][0] and after["min"] == before["min"]
    tool.page.click("#btnAuto")
    tool.idle()
    assert tool.state()["shared"]["1:uint16"]["max"] == before["max"]


def test_rgb_contrast_per_channel_and_link(tool):
    tool.open(SYN / "rgb_16bit_tiled.tif")
    p = tool.page
    assert p.is_visible("#chanLine")
    c0 = tool.state()["shared"]["3:uint16"]
    p.locator("#chanTabs button").nth(1).click()
    p.fill("#cMax", "33333")
    p.press("#cMax", "Enter")
    tool.idle()
    c1 = tool.state()["shared"]["3:uint16"]
    assert c1["max"][1] == 33333 and c1["max"][0] == c0["max"][0] and c1["max"][2] == c0["max"][2]
    p.check("#chanLink")
    p.fill("#cMax", "44444")
    p.press("#cMax", "Enter")
    tool.idle()
    assert tool.state()["shared"]["3:uint16"]["max"] == [44444, 44444, 44444]


# ---------------------------------------------------------------- export and UI
def test_real_downloads_png_svg_panel_zip(tool):
    tool.open(A2)
    p = tool.page
    p.fill("#expH", "400")
    p.press("#expH", "Enter")
    p.fill("#expDpi", "600")
    p.press("#expDpi", "Enter")
    tool.idle()
    with p.expect_download(timeout=120000) as dl:
        p.click("#btnPNG")
    f = OUT / dl.value.suggested_filename
    dl.value.save_as(f)
    assert f.name == "ZoomFigure_A2.png"
    im = Image.open(f)
    L = tool.layout_for(400)
    assert im.size == (L["W"], L["H"])
    assert abs(im.info["dpi"][0] - 600) < 0.1
    # The pHYs chunk must precede IDAT and carry a valid CRC (PIL would not read it otherwise).
    raw_bytes = f.read_bytes()
    assert raw_bytes.index(b"pHYs") < raw_bytes.index(b"IDAT")

    with p.expect_download(timeout=120000) as dl:
        p.click("#btnSVG")
    g = OUT / dl.value.suggested_filename
    dl.value.save_as(g)
    assert g.suffix == ".svg"
    ET.parse(g)

    with p.expect_download(timeout=120000) as dl:
        p.locator("#panelButtons button").nth(1).click()
    h = OUT / dl.value.suggested_filename
    dl.value.save_as(h)
    assert h.name == "A2_panel2.png"
    pa = np.array(Image.open(h).convert("RGB"))
    # no annotations: panel 2 has no red frame or yellow box pixels at all in a grayscale image
    assert (pa[..., 0] == pa[..., 1]).all() and (pa[..., 1] == pa[..., 2]).all()
    assert pa.shape[0] == 400

    with p.expect_download(timeout=120000) as dl:
        p.click("#btnPanelsZip")
    z = OUT / dl.value.suggested_filename
    dl.value.save_as(z)
    with zipfile.ZipFile(z) as zz:
        assert zz.testzip() is None
        names = zz.namelist()
        assert len(names) == 4
        with zz.open(names[0]) as q:
            assert Image.open(q).size[1] == 400


def test_svg_renders_equal_to_png_and_is_vector(browser):
    t = Tool(browser)
    t.open(A2)

    def ed(s):
        s["pixelSize"] = 0.24

    t.edit(ed)
    H = 330
    svg = t.page.evaluate(f"ZoomFigure.exportSVGString({{panelHeight:{H}}})")
    im, _ = t.png(panelHeight=H)
    path = OUT / "equal_test.svg"
    path.write_text(svg, encoding="utf-8")
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    assert len(list(root.iter(ns + "image"))) == 4
    rects = list(root.iter(ns + "rect"))
    assert sum(r.get("class") == "frame" for r in rects) == 4
    assert sum(r.get("class") == "box" for r in rects) == 3
    assert sum(r.get("class") == "scalebar" for r in rects) == 1
    texts = [e.text for e in root.iter(ns + "text")]
    assert "A2" in texts and any("\u00b5m" in x for x in texts)
    png = np.array(im.convert("RGB")).astype(int)
    h, w = png.shape[:2]
    ctx = browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.goto(path.as_uri())
    page.wait_for_timeout(300)
    shot = np.array(Image.open(io.BytesIO(page.screenshot())).convert("RGB")).astype(int)
    ctx.close()
    assert shot.shape == png.shape
    diff = np.abs(shot - png)
    # Image areas and rects are identical, only text anti-aliasing may differ slightly.
    print("svg vs png mean", diff.mean(), "share of px off by >8:", (diff.max(axis=2) > 8).mean())
    assert diff.mean() < 0.3
    assert (diff.max(axis=2) > 8).mean() < 0.002
    t.close()


def test_upsample_warning_and_fix(tool):
    tool.open(A2)
    p = tool.page
    assert not p.is_visible("#noUpLine") or "upsampled" in p.inner_text("#expWarn")
    # panel 4 is 418 px: at 1200 it is upsampled about 2.87x
    warn = p.inner_text("#expWarn")
    assert "panel 4" in warn and "2.87" in warn
    assert "\u00d7" in warn
    p.click("#btnNoUp")
    tool.idle()
    st = tool.state()
    assert st["export"]["panelH"] == 418
    assert "upsampled" not in p.inner_text("#expWarn")
    table = p.inner_text("#expTable")
    assert "A2" in table and "1.00" in table
    # warning is informational: export still worked at 1200 in other tests


def test_png_and_jpeg_inputs(tool):
    rng = np.random.default_rng(3)
    arr = rng.integers(0, 255, (400, 500, 3), endpoint=True, dtype="u1")
    arr = np.array(Image.fromarray(arr).resize((500, 400), Image.BOX))
    png = SYN / "input_rgb.png"
    Image.fromarray(arr).save(png)
    tool.open(png)
    st = tool.state()
    assert (st["rows"][0]["width"], st["rows"][0]["height"], st["rows"][0]["channels"]) == (500, 400, 3)
    got = tool.read_native(0, 0, 0, 500, 400).reshape(400, 500, 3)
    np.testing.assert_array_equal(got, arr)
    gray = SYN / "input_gray.png"
    g = rng.integers(0, 255, (300, 200), endpoint=True, dtype="u1")
    Image.fromarray(g).save(gray)
    tool.open(gray)
    assert tool.state()["rows"][0]["channels"] == 1
    np.testing.assert_array_equal(tool.read_native(0, 0, 0, 200, 300).reshape(300, 200), g)
    jpg = SYN / "input.jpg"
    Image.fromarray(arr).save(jpg, quality=95)
    tool.open(jpg)
    assert tool.state()["rows"][0]["width"] == 500
    im, _ = tool.png(panelHeight=200)
    assert np.array(im.convert("L")).std() > 1


def test_no_horizontal_scroll_and_resize_keeps_figure(browser):
    t = Tool(browser)
    t.open(A2)
    t.open(C2, "#fileAdd")
    p = t.page
    assert p.evaluate("document.documentElement.scrollWidth") <= 1280
    assert p.evaluate("document.body.scrollWidth") <= 1280
    assert p.evaluate("document.getElementById('stage').scrollWidth<=document.getElementById('stage').clientWidth")
    for vw, vh in [(1280, 800), (1000, 700), (1600, 900), (1280, 800)]:
        p.set_viewport_size({"width": vw, "height": vh})
        t.idle()
        rects = t.rects()
        stage = p.evaluate("(()=>{const r=document.getElementById('stage').getBoundingClientRect();return [r.left,r.right]})()")
        assert rects["rows"][0][3]["left"] + rects["rows"][0][3]["width"] <= stage[1] + 1
        # The aspect of panels stays true
        for row in rects["rows"]:
            for i, q in enumerate(row):
                c = q["crop"]
                assert abs(q["width"] / q["height"] - c["w"] / c["h"]) < 0.02
        shot = np.array(Image.open(io.BytesIO(p.locator("#fig").screenshot())).convert("L"))
        assert shot.std() > 5, "figure blank after resize"
        assert p.evaluate("document.documentElement.scrollWidth") <= vw
    t.close()


def test_rows_share_panel_height_and_panel1_width_varies(tool):
    tool.open(A2)
    tool.open(C2, "#fileAdd")
    L = tool.layout_for(500)
    a, c = L["rows"]
    assert all(p["h"] == 500 for p in a["panels"] + c["panels"])
    assert a["panels"][0]["w"] == round(500 * 11576 / 11275)
    assert c["panels"][0]["w"] == round(500 * 11559 / 11264)
    assert a["panels"][1]["w"] == 500


def test_row_alignment(tool):
    tool.open(A2)
    tool.open(D2, "#fileAdd")
    L = tool.layout_for(800)
    a, c = L["rows"]
    assert a["panels"][0]["w"] != c["panels"][0]["w"]
    for i in (1, 2, 3):
        assert a["panels"][i]["x"] == c["panels"][i]["x"]  # zoom panels form columns by default
    assert max(a["width"], c["width"]) == L["W"]
    tool.edit(lambda s: s["style"].update(rowAlign="left"))
    a, c = tool.layout_for(800)["rows"]
    assert a["panels"][0]["x"] == c["panels"][0]["x"]


def test_new_figure_does_not_inherit_pixel_size(tool):
    tool.open(A2)
    tool.page.fill("#pixelSize", "0.24")
    tool.page.press("#pixelSize", "Enter")
    tool.open(C2)
    assert tool.state()["pixelSize"] is None
    assert "No scale bar" in tool.page.inner_text("#scaleStatus")


def test_loading_a_project_never_reuses_a_wrong_image(browser):
    t = Tool(browser)
    t.open(A2)
    obj = t.page.evaluate("ZoomFigure.projectObject()")
    t.open(C2)  # C2 now open
    obj["state"]["rows"][0]["id"] = t.state()["rows"][0]["id"]  # same row id, different file
    p = OUT / "a2_project.json"
    p.write_text(json.dumps(obj))
    t.page.set_input_files("#fileProject", str(p))
    t.page.wait_for_function("ZoomFigure.getState().rows[0].fileName.includes('A2')")
    t.idle()
    # A2 is already open in this session, so it relinks to A2 and not to C2.
    data = t.read_native(0, 5000, 5000, 64, 64).reshape(64, 64)
    np.testing.assert_array_equal(data, raw(A2)[5000:5064, 5000:5064])
    t.close()


def test_high_dpi_drag_and_export(browser):
    ctx = browser.new_context(viewport=VIEW, device_scale_factor=2)
    page = ctx.new_page()
    page.goto(URL)
    page.wait_for_function("window.ZoomFigure&&ZoomFigure.engineMode()!==null")
    page.set_input_files("#fileOpen", str(A2))
    page.wait_for_function("ZoomFigure.getState().rows.length===1", timeout=120000)
    page.evaluate("ZoomFigure.whenIdle()")
    lay = page.evaluate("ZoomFigure.layout()")
    assert lay["dpr"] == 2
    r = lay["rows"][0][0]
    x0, y0 = r["left"] + r["width"] * 0.1, r["top"] + r["height"] * 0.1
    x1, y1 = r["left"] + r["width"] * 0.3, r["top"] + r["height"] * 0.3
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x1, y1, steps=5)
    page.mouse.up()
    page.evaluate("ZoomFigure.whenIdle()")
    b = page.evaluate("ZoomFigure.getState()")["rows"][0]["chain"][1]
    c = r["crop"]
    assert abs(b["x"] - (c["x"] + 0.1 * c["w"])) <= c["w"] / r["width"] + 1
    assert abs(b["w"] - 0.2 * c["w"]) <= c["w"] / r["width"] + 1
    ctx.close()


def test_drop_files_on_the_window(tool):
    tool.page.evaluate("""async ()=>{
      const c=document.createElement('canvas');c.width=300;c.height=200;
      const x=c.getContext('2d');x.fillStyle='#404040';x.fillRect(0,0,300,200);x.fillStyle='#c0c0c0';x.fillRect(50,50,100,100);
      const b=await new Promise(r=>c.toBlob(r,'image/png'));
      const f=new File([b],'dropped_C3.png',{type:'image/png'});
      const dt=new DataTransfer();dt.items.add(f);
      window.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));
    }""")
    tool.page.wait_for_function("ZoomFigure.getState().rows.length===1")
    tool.idle()
    assert tool.state()["rows"][0]["label"] == "C3"


def test_mixed_gray_and_rgb_rows_keep_separate_shared_contrast(tool):
    path = SYN / "rgb_16bit_tiled.tif"
    if not path.exists():
        tifffile.imwrite(path, _ramp(150, 170, "u2", 3, seed=5), photometric="rgb", tile=(32, 32), metadata=None)
    tool.open(A2)
    tool.open(path, "#fileAdd")
    st = tool.state()
    assert set(st["shared"]) == {"1:uint16", "3:uint16"}
    assert "separate" in tool.page.inner_text("#contrastNote")
    im, _ = tool.png(panelHeight=150)
    assert im.size[1] > 300


def test_removing_every_row_returns_to_empty_state(tool):
    tool.open(A2)
    tool.page.locator("#rowList .rowitem button").nth(2).click()
    tool.idle()
    assert tool.state()["rows"] == []
    assert tool.page.is_visible("#empty")
    assert tool.page.is_disabled("#btnPNG")
    tool.page.click("#btnUndo")
    tool.idle()
    assert len(tool.state()["rows"]) == 1
    assert not tool.page.is_visible("#empty")


def test_drag_shows_overview_at_once_then_refines(tool):
    tool.open(A2)
    p = tool.page
    r = tool.rects()["rows"][0][0]
    b = tool.state()["rows"][0]["chain"][1]
    n = px_native(r)
    sx, sy = r["left"] + (b["x"] + b["w"] / 2) / n, r["top"] + (b["y"] + b["h"] / 2) / n
    p.mouse.move(sx, sy)
    p.mouse.down()
    t0 = time.time()
    for k in range(40):
        p.mouse.move(sx + k, sy + k * 0.5)
    elapsed = time.time() - t0
    q = p.evaluate("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(ZoomFigure.panelQuality()))))")
    p.mouse.up()
    tool.idle()
    assert all(x["quality"] == "raw" for x in p.evaluate("ZoomFigure.panelQuality()"))
    assert elapsed < 4  # 40 pointer moves, each repainting the chain from the overview
    assert any(x["quality"] == "overview" for x in q)  # zoom panels draw from the overview while moving


def test_remove_row_and_undo_restores_it(tool):
    tool.open(A2)
    tool.open(C2, "#fileAdd")
    p = tool.page
    p.locator("#rowList .rowitem").nth(1).locator("button").nth(2).click()
    tool.idle()
    assert len(tool.state()["rows"]) == 1
    p.click("#btnUndo")
    tool.idle()
    assert len(tool.state()["rows"]) == 2
    im, _ = tool.png(panelHeight=120)
    assert np.array(im.convert("L")).std() > 5


def test_style_changes_apply(tool):
    tool.open(A2)

    def ed(s):
        s["style"]["bg"] = "#102030"
        s["style"]["margin"] = 5
        s["style"]["gap"] = 3
        s["style"]["frameColors"] = ["#00ff00", "#0000ff", "#ff00ff", "#00ffff", "#ffff00", "#ffff00"]

    tool.edit(ed)
    im, _ = tool.png(panelHeight=300)
    a = np.array(im.convert("RGB"))
    np.testing.assert_array_equal(a[1, 1], [0x10, 0x20, 0x30])
    L = tool.layout_for(300)
    assert L["margin"] == 15 and L["gap"] == 9
    p = L["rows"][0]["panels"]
    np.testing.assert_array_equal(a[p[0]["y"] + 40, p[0]["x"]], [0, 255, 0])
    np.testing.assert_array_equal(a[p[1]["y"] + 40, p[1]["x"]], [0, 0, 255])
    # gap between panels is background
    np.testing.assert_array_equal(a[p[0]["y"] + 40, p[0]["x"] + p[0]["w"] + 2], [0x10, 0x20, 0x30])


def test_geometry_at_reference_scale(tool):
    """Default style at a 437 px panel reproduces the reference's measured layout."""
    tool.open(A2)
    L = tool.layout_for(437)
    p = L["rows"][0]["panels"]
    assert 2 <= L["frame"] <= 5 and 2 <= L["box"] <= 5
    assert 2 <= L["gap"] <= 5
    assert 3 <= L["margin"] <= 8
    assert p[1]["w"] == p[1]["h"] == 437
    assert abs(p[0]["w"] - 449) <= 1  # natural aspect of A2 (11576/11275)
    im, _ = tool.png(panelHeight=437)
    im.convert("RGB").save(OUT / "reference_scale_figure.png")


# ================================================================ round 1 review regressions
# Each test below failed against the file the reviewers saw. Blockers and majors all have one.
E2 = DATA / "P10_10_27_26_E2_lyophilized.tif"
B2 = DATA / "P5_10_27_26_B2_lyophilized.tif"
R1 = OUT / "r1"
R1.mkdir(exist_ok=True)


def _wait_progress(page, needle, timeout=120000):
    page.wait_for_function(
        "n=>document.getElementById('progressText').textContent.includes(n)", arg=needle, timeout=timeout)


def _centre(page, sel):
    b = page.locator(sel).first.bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def _type_field(page, sel, text, key="Enter"):
    page.fill(sel, str(text))
    page.press(sel, key)


def _val(page, sel):
    return page.input_value(sel)


# ---- blocker: editing during an export
_clean_mid_export = {}


def _mid_export_setup(browser, H):
    t = Tool(browser)
    t.open(A2)
    t.open(D2, "#fileAdd")
    _type_field(t.page, "#expH", H)
    t.idle()
    return t


def _mid_export_clean(browser, H):
    if H not in _clean_mid_export:
        t = _mid_export_setup(browser, H)
        with t.page.expect_download(timeout=300000) as dl:
            t.page.click("#btnPNG")
        f = R1 / f"mid_clean_{H}.png"
        dl.value.save_as(f)
        _clean_mid_export[H] = f.read_bytes()
        t.close()
    return _clean_mid_export[H]


@pytest.mark.parametrize("variant", ["contrast", "drag", "move_row", "remove_row", "panel_plus", "undo"])
def test_r1_editing_during_a_real_export_cannot_change_the_file(browser, variant):
    H = 1700
    clean = _mid_export_clean(browser, H)
    t = _mid_export_setup(browser, H)
    p = t.page
    before = t.state()
    # Typing the height scrolled the sidebar, so bring the control under test back on screen first.
    row0 = p.locator("#rowList .rowitem").nth(0)
    target = {"contrast": p.locator("#cMax"), "move_row": row0.locator("button").nth(1),
              "remove_row": row0.locator("button").nth(2), "panel_plus": p.locator("#btnPanelPlus")}.get(variant)
    if target is not None:
        target.scroll_into_view_if_needed()
        box = target.bounding_box()
        tx, ty = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    p.locator("#btnPNG").scroll_into_view_if_needed()
    r = t.rects()["rows"][0][0]
    b = before["rows"][0]["chain"][1]
    n = px_native(r)
    cx, cy = r["left"] + (b["x"] + b["w"] / 2) / n, r["top"] + (b["y"] + b["h"] / 2) / n
    with p.expect_download(timeout=300000) as dl:
        p.mouse.click(*_centre(p, "#btnPNG"))
        _wait_progress(p, "panel 2")
        if variant == "contrast":
            p.mouse.click(tx, ty)
            p.keyboard.type("30000")
            p.keyboard.press("Tab")
        elif variant == "drag":
            p.mouse.move(cx, cy)
            p.mouse.down()
            p.mouse.move(cx - 60, cy - 60, steps=4)
            p.mouse.up()
        elif variant in ("move_row", "remove_row", "panel_plus"):
            p.mouse.click(tx, ty)
        elif variant == "undo":
            p.keyboard.press("Control+z")
    f = R1 / f"mid_{variant}.png"
    dl.value.save_as(f)
    assert f.read_bytes() == clean, "a file exported while the user tried to edit differs from an undisturbed export"
    assert not t.messages().strip(), t.messages()
    assert t.state() == before  # editing is paused during the export, and nothing was queued up either
    # Control: once the export is over, the very same input does edit, so the attempt above really hit its target.
    if variant in ("move_row", "remove_row", "panel_plus"):
        p.mouse.click(tx, ty)
        t.idle()
        assert t.state() != before
    t.close()


def _snapshot_edit(st):
    """A state that differs from st in every way an export could pick up."""
    e = json.loads(json.dumps(st))
    e["rows"].reverse()
    e["rows"][0]["label"] = "ZZ"
    for k in e["shared"]:
        e["shared"][k]["max"] = [30000]
        e["shared"][k]["gamma"] = 2
    e["rows"][0]["chain"][1] = {"x": 900, "y": 800, "w": 1000, "h": 1000}
    e["interp"] = "nearest"
    e["pixelSize"] = 0.5
    e["style"]["bg"] = "#123456"
    e["style"]["frameColors"][1] = "#00ff00"
    return e


@pytest.mark.parametrize("kind", ["png", "svg", "panel", "zip"])
@pytest.mark.parametrize("edit", ["change", "empty"])
def test_r1_every_export_uses_a_snapshot_taken_when_it_starts(browser, kind, edit):
    t = Tool(browser)
    t.open(A2)
    t.open(D2, "#fileAdd")
    p = t.page
    orig = t.state()
    edited = _snapshot_edit(orig)
    if edit == "empty":
        edited["rows"] = []
    fmt = "new Promise((res,rej)=>{const f=new FileReader();f.onload=()=>res(f.result.split(',')[1]);f.onerror=rej;f.readAsDataURL(b);})"
    start = {
        "png": "ZoomFigure.exportPNGBlob({panelHeight:300})",
        "svg": "ZoomFigure.exportSVGString({panelHeight:300}).then(s=>new Blob([s]))",
        "panel": "ZoomFigure.exportPanelPNGBlob(1,2,{panelHeight:300})",
        "zip": "ZoomFigure.exportPanelsZipBlob({panelHeight:300})",
    }[kind]
    js = "async edited=>{const q=" + start + ";ZoomFigure.setState(edited);const b=await q;return await " + fmt + "}"
    got = p.evaluate(js, edited)
    t.set_state(orig)
    clean = p.evaluate("async ()=>{const q=" + start + ";const b=await q;return await " + fmt + "}")
    assert got == clean
    assert not t.messages().strip(), t.messages()
    t.close()


def test_r1_export_blocks_the_ui_and_can_be_cancelled(browser):
    t = Tool(browser)
    t.open(A2)
    p = t.page
    _type_field(p, "#expH", 3000)
    t.idle()
    got_download = []
    p.on("download", lambda d: got_download.append(d))
    p.click("#btnPNG")
    _wait_progress(p, "panel 1")
    assert p.is_visible("#busy")
    assert p.evaluate("document.getElementById('app').inert") is True
    p.wait_for_timeout(250)
    assert p.is_disabled("#btnPNG") and p.is_disabled("#btnSVG")  # they used to re-enable mid-export
    p.screenshot(path=str(R1 / "busy_overlay.png"))
    p.click("#busyCancel")
    p.wait_for_selector("#busy", state="hidden", timeout=120000)
    t.idle()
    assert not got_download
    assert not t.messages().strip(), t.messages()
    assert "cancelled" in p.inner_text("#statusBar").lower()
    assert not p.is_disabled("#btnPNG")
    assert p.evaluate("document.getElementById('app').inert") is False
    # and the tool still works afterwards
    _type_field(p, "#expH", 200)
    t.idle()
    with p.expect_download(timeout=120000) as dl:
        p.click("#btnPNG")
    assert dl.value.suggested_filename == "ZoomFigure_A2.png"
    t.close()


# ---- blocker: the page shift
def _doc_scroll(page):
    return page.evaluate("""()=>({top:document.getElementById('app').getBoundingClientRect().top,
      x:window.scrollX,y:window.scrollY,de:document.documentElement.scrollTop,body:document.body.scrollTop,
      h:document.documentElement.scrollHeight})""")


def _assert_not_shifted(page, vh):
    s = _doc_scroll(page)
    assert s["top"] == 0 and s["y"] == 0 and s["de"] == 0 and s["body"] == 0, s
    assert s["h"] <= vh, s


@pytest.mark.parametrize("vw,vh,with_image", [
    (1280, 720, True), (1280, 720, False), (1536, 730, True), (1920, 1080, True), (1920, 950, False)])
def test_r1_clicking_file_labels_never_shifts_the_page(browser, vw, vh, with_image):
    t = Tool(browser, viewport={"width": vw, "height": vh})
    p = t.page
    if with_image:
        t.open(A2)
    p.on("filechooser", lambda fc: None)
    for sel in ["label[for=fileProject]", "label[for=fileOpen]", "label[for=fileAdd]"]:
        p.mouse.move(150, vh / 2)
        p.mouse.wheel(0, 3000 if sel.endswith("Project]") else -3000)
        p.wait_for_timeout(50)
        b = p.locator(sel).bounding_box()
        assert 0 <= b["y"] < vh, f"{sel} not on screen"
        p.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
        p.wait_for_timeout(120)
        _assert_not_shifted(p, vh)
    # Nothing a script does can scroll the document either, and focusing a hidden input does nothing.
    p.evaluate("()=>{document.getElementById('fileProject').focus();document.documentElement.scrollTop=500;window.scrollTo(0,500);}")
    p.wait_for_timeout(50)
    _assert_not_shifted(p, vh)
    t.close()


def test_r1_full_project_load_by_mouse_leaves_the_figure_on_screen(browser):
    t = Tool(browser)
    t.open(A2)
    proj = R1 / "shift_project.json"
    proj.write_text(json.dumps(t.page.evaluate("ZoomFigure.projectObject()")))
    t.close()
    vh = 720
    t = Tool(browser, viewport={"width": 1280, "height": vh})
    p = t.page
    p.mouse.move(150, 400)
    p.mouse.wheel(0, 3000)
    p.wait_for_timeout(50)
    b = p.locator("label[for=fileProject]").bounding_box()
    with p.expect_file_chooser() as fc:
        p.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    fc.value.set_files(str(proj))
    p.wait_for_selector("#modal.on")
    _assert_not_shifted(p, vh)
    b = p.locator("label[for=fileRelink]").bounding_box()
    with p.expect_file_chooser() as fc:
        p.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    fc.value.set_files(str(A2))
    p.wait_for_selector("#modal.on", state="hidden", timeout=120000)
    t.idle()
    _assert_not_shifted(p, vh)
    r = p.locator("#fig").bounding_box()
    assert r["y"] >= 0 and r["y"] + r["height"] <= vh
    shot = np.array(Image.open(io.BytesIO(p.screenshot())).convert("L"))
    assert shot[:, 330:].std() > 10, "the figure area is blank"
    t.close()


# ---- major: copy source
def test_r1_copy_box_sizes_keeps_the_tuned_row_and_names_its_source(tool):
    tool.open(A2)
    r = tool.rects()["rows"][0][0]
    drag(tool, r["left"] + r["width"] * 0.2, r["top"] + r["height"] * 0.2, r["left"] + r["width"] * 0.45, r["top"] + r["height"] * 0.45)
    r2 = tool.rects()["rows"][0][1]
    drag(tool, r2["left"] + r2["width"] * 0.1, r2["top"] + r2["height"] * 0.1, r2["left"] + r2["width"] * 0.35, r2["top"] + r2["height"] * 0.35)
    tuned = tool.state()["rows"][0]["chain"]
    tool.open(B2, "#fileAdd")
    tool.open(C2, "#fileAdd")
    assert tool.page.evaluate("ZoomFigure.selection().row") == 0  # adding a row does not take the edit away
    assert "A2" in tool.page.inner_text("#btnCopyBoxes")
    tool.page.click("#btnCopyBoxes")
    tool.idle()
    rows = tool.state()["rows"]
    assert rows[0]["chain"] == tuned
    for row in rows[1:]:
        for i in (1, 2, 3):
            assert (row["chain"][i]["w"], row["chain"][i]["h"]) == (tuned[i]["w"], tuned[i]["h"])
    assert "A2" in tool.page.inner_text("#statusBar")
    # Selecting another row changes the named source.
    tool.page.locator("#rowList .rowitem .rinfo").nth(2).click()
    assert "C2" in tool.page.inner_text("#btnCopyBoxes")


# ---- major: smaller parent
def test_r1_drawing_a_small_parent_keeps_a_usable_child(tool):
    tool.open(A2)
    r = tool.rects()["rows"][0][0]
    x0, y0 = r["left"] + r["width"] * 0.3, r["top"] + r["height"] * 0.3
    drag(tool, x0, y0, x0 + 25, y0 + 25)
    ch = tool.state()["rows"][0]["chain"]
    assert ch[1]["w"] < 3000
    for i in (2, 3):
        assert ch[i]["w"] <= 0.5 * ch[i - 1]["w"], ch  # not a copy of its parent
        assert ch[i]["x"] >= ch[i - 1]["x"] and ch[i]["x"] + ch[i]["w"] <= ch[i - 1]["x"] + ch[i - 1]["w"]
    # Dragging in panel 2 now does something.
    r2 = tool.rects()["rows"][0][1]
    drag(tool, r2["left"] + r2["width"] * 0.05, r2["top"] + r2["height"] * 0.05, r2["left"] + r2["width"] * 0.2, r2["top"] + r2["height"] * 0.2)
    assert tool.state()["rows"][0]["chain"][2] != ch[2]


def test_r1_typing_a_small_parent_keeps_a_usable_child(tool):
    tool.open(A2)
    _type_field(tool.page, "#bw", 1000)
    tool.idle()
    ch = tool.state()["rows"][0]["chain"]
    assert ch[1]["w"] == 1000 and ch[2]["w"] <= 500


def test_r1_drag_inside_a_child_that_fills_its_panel_draws_a_new_box(tool):
    tool.open(A2)

    def ed(s):
        ch = s["rows"][0]["chain"]
        ch[1] = {"x": 3000, "y": 3000, "w": 2000, "h": 2000}
        ch[2] = {"x": 3000, "y": 3000, "w": 2000, "h": 2000}
        ch[3] = {"x": 3500, "y": 3500, "w": 500, "h": 500}

    tool.edit(ed)
    r2 = tool.rects()["rows"][0][1]
    x0, y0 = r2["left"] + r2["width"] * 0.3, r2["top"] + r2["height"] * 0.3
    tool.page.mouse.move(x0, y0)
    assert tool.page.evaluate("document.getElementById('fig').style.cursor") == "crosshair"
    drag(tool, x0, y0, x0 + r2["width"] * 0.3, y0 + r2["height"] * 0.3)
    b = tool.state()["rows"][0]["chain"][2]
    assert abs(b["x"] - 3600) < 40 and abs(b["w"] - 600) < 40


# ---- major: stale label handler
def test_r1_label_field_still_works_after_undo(tool):
    tool.open(A2)
    p = tool.page
    r = tool.rects()["rows"][0][0]
    drag(tool, r["left"] + 10, r["top"] + 10, r["left"] + 60, r["top"] + 60)
    p.keyboard.press("Control+z")
    tool.idle()
    inp = p.locator("#rowList .rowitem input").first
    inp.click()
    p.keyboard.press("Control+a")
    p.keyboard.type("Well 7")
    p.keyboard.press("Tab")
    tool.idle()
    assert _val(p, "#rowList .rowitem input") == "Well 7"
    assert tool.state()["rows"][0]["label"] == "Well 7"
    svg = p.evaluate("ZoomFigure.exportSVGString({panelHeight:100})")
    assert ">Well 7</text>" in svg
    with p.expect_download(timeout=120000) as dl:
        p.click("#btnSVG")
    assert dl.value.suggested_filename == "ZoomFigure_Well_7.svg"


# ---- major: focus loss on another row's label
def test_r1_first_click_on_another_rows_label_keeps_focus(tool):
    tool.open(A2)
    tool.open(B2, "#fileAdd")
    tool.open(C2, "#fileAdd")
    p = tool.page
    p.locator("#rowList .rowitem .rinfo").nth(0).click()
    assert p.evaluate("ZoomFigure.selection().row") == 0
    p.locator("#rowList .rowitem input").nth(1).click()
    assert p.evaluate("document.activeElement.tagName") == "INPUT"
    assert p.evaluate("ZoomFigure.selection().row") == 1
    assert p.locator("#rowList .rowitem").nth(1).get_attribute("class").count("active") == 1
    p.keyboard.press("Control+a")
    p.keyboard.type("QQ")
    p.keyboard.press("Tab")
    assert [r["label"] for r in tool.state()["rows"]] == ["A2", "QQ", "C2"]


# ---- major: fields that show values not in effect
def test_r1_box_fields_show_the_value_in_effect(tool):
    tool.open(A2)
    p = tool.page
    _type_field(p, "#bw", 5)
    assert _val(p, "#bw") == "16" and tool.state()["rows"][0]["chain"][1]["w"] == 16
    assert "16" in p.inner_text("#boxInfo") and "limited" in p.inner_text("#boxInfo")
    p.keyboard.press("Control+z")
    tool.idle()
    assert _val(p, "#bw") == "3758"
    _type_field(p, "#bw", 50000)
    assert _val(p, "#bw") == "11275" and tool.state()["rows"][0]["chain"][1]["w"] == 11275
    p.keyboard.press("Control+z")  # still in the field
    tool.idle()
    assert _val(p, "#bw") == "3758" and tool.state()["rows"][0]["chain"][1]["w"] == 3758


def test_r1_contrast_and_aspect_fields_show_the_value_in_effect(tool):
    tool.open(A2)
    p = tool.page
    max0 = tool.state()["shared"]["1:uint16"]["max"][0]
    _type_field(p, "#cMin", 60000)
    assert _val(p, "#cMin") == str(max0 - 1) and tool.state()["shared"]["1:uint16"]["min"][0] == max0 - 1
    _type_field(p, "#cGamma", 100)
    assert _val(p, "#cGamma") == "5" and tool.state()["shared"]["1:uint16"]["gamma"] == 5
    p.select_option("#zoomAspect", "custom")
    assert p.is_visible("#zoomAspectCustom")  # choosing Custom shows the field and does not bounce back
    assert _val(p, "#zoomAspect") == "custom"
    _type_field(p, "#zoomAspectCustom", 100)
    assert _val(p, "#zoomAspectCustom") == "5" and tool.state()["zoomAspect"] == 5


def test_r1_undo_updates_focused_pixel_size_and_dropdown(tool):
    tool.open(A2)
    p = tool.page
    _type_field(p, "#pixelSize", 0.75)
    p.keyboard.press("Control+z")
    tool.idle()
    assert tool.state()["pixelSize"] is None and _val(p, "#pixelSize") == ""
    assert "No scale bar" in p.inner_text("#scaleStatus")
    p.locator("#panel1Mode").focus()
    p.select_option("#panel1Mode", "square")
    tool.idle()
    assert tool.state()["panel1Mode"] == "square"
    p.locator("#panel1Mode").focus()
    p.keyboard.press("Control+z")
    tool.idle()
    assert tool.state()["panel1Mode"] == "whole" and _val(p, "#panel1Mode") == "whole"
    _type_field(p, "#pixelSize", -3)
    tool.idle()
    assert tool.state()["pixelSize"] is None and _val(p, "#pixelSize") == ""


def test_r1_blur_resyncs_a_field_left_with_unsaved_text(tool):
    tool.open(A2)
    p = tool.page
    p.fill("#bw", "")
    p.keyboard.press("Tab")
    assert _val(p, "#bw") == "3758"


def test_r1_clicking_a_box_tab_right_after_typing_is_not_lost(tool):
    """The tab row used to be rebuilt by the blur from the field, swallowing the click."""
    tool.open(A2)
    p = tool.page
    p.fill("#bw", "3000")
    p.locator("#boxTabs button").nth(2).click()
    assert tool.state()["rows"][0]["chain"][1]["w"] == 3000
    assert p.evaluate("ZoomFigure.selection().box") == 2


# ---- major: shared contrast
def test_r1_retick_and_values_from_keep_a_manual_shared_contrast(tool):
    tool.open(A2)
    tool.open(B2, "#fileAdd")
    p = tool.page
    _type_field(p, "#cMin", 20000)
    _type_field(p, "#cMax", 45000)
    tool.idle()
    get = lambda: tool.state()["shared"]["1:uint16"]
    assert get()["min"] == [20000] and get()["max"] == [45000]
    assert "Fixed" in p.inner_text("#contrastNote")
    p.uncheck("#sameContrast")
    tool.idle()
    p.check("#sameContrast")
    tool.idle()
    assert get()["min"] == [20000] and get()["max"] == [45000]
    assert _val(p, "#cMin") == "20000"
    p.select_option("#contrastSource", "pooled")
    tool.idle()
    assert get()["min"] == [20000] and get()["max"] == [45000]
    assert "Auto" in p.inner_text("#contrastNote") and "pooled" in p.inner_text("#contrastNote")
    p.select_option("#contrastSource", "first")
    tool.idle()
    assert get()["min"] == [20000] and get()["max"] == [45000]
    # Auto now takes them from the named source.
    p.click("#btnAuto")
    tool.idle()
    data = raw(A2)
    nz = data[data > 0]
    lo, hi = np.percentile(nz, [0.1, 99.9])
    assert abs(get()["min"][0] - lo) <= 2 and abs(get()["max"][0] - hi) <= 2
    assert get()["auto"] is True


def test_r1_shared_auto_contrast_follows_row_removal_and_reorder(tool):
    tool.open(A2)
    tool.open(D2, "#fileAdd")
    tool.open(E2, "#fileAdd")
    p = tool.page
    get = lambda: tool.state()["shared"]["1:uint16"]
    # First row: moving another row to the top changes what "first row" means.
    p.locator("#rowList .rowitem").nth(1).locator("button").nth(0).click()
    tool.idle()
    st = tool.state()
    assert [r["label"] for r in st["rows"]] == ["D2", "A2", "E2"]
    assert get()["min"] == st["rows"][0]["contrast"]["min"] and get()["max"] == st["rows"][0]["contrast"]["max"]
    # Pooled: removing a row takes it out of the pool.
    p.click("#btnAuto")
    tool.idle()
    p.select_option("#contrastSource", "pooled")
    tool.idle()
    p.locator("#rowList .rowitem").nth(2).locator("button").nth(2).click()
    tool.idle()
    a, d = raw(A2), raw(D2)
    pool = np.concatenate([a[a > 0][::5], d[d > 0][::5]])
    lo, hi = np.percentile(pool, [0.1, 99.9])
    assert abs(get()["min"][0] - lo) < 40 and abs(get()["max"][0] - hi) < 40
    # A hand-set value stays and the note does not claim a source.
    _type_field(p, "#cMax", 40000)
    p.locator("#rowList .rowitem").nth(1).locator("button").nth(0).click()
    tool.idle()
    assert get()["max"] == [40000]
    assert "Fixed" in p.inner_text("#contrastNote")


# ---- major: relink dead end
def _project_with(browser, name, *paths):
    t = Tool(browser)
    t.open(paths[0])
    for q in paths[1:]:
        t.open(q, "#fileAdd")
    f = R1 / name
    f.write_text(json.dumps(t.page.evaluate("ZoomFigure.projectObject()")))
    st = t.state()
    t.close()
    return f, st


def test_r1_closing_the_relink_dialog_is_not_a_dead_end(browser):
    proj, st = _project_with(browser, "relink_project.json", A2)
    t = Tool(browser)
    p = t.page
    p.set_input_files("#fileProject", str(proj))
    p.wait_for_selector("#modal.on")
    p.click("#modalClose")
    assert not p.is_visible("#modal")
    # A visible control opens it again, and so does the red row text.
    assert p.is_visible("#btnSelectMissing")
    p.click("#btnSelectMissing")
    p.wait_for_selector("#modal.on")
    p.click("#modalClose")
    p.locator("#rowList .rowitem .dim").first.click()
    p.wait_for_selector("#modal.on")
    p.click("#modalClose")
    # Export explains itself and points to the control.
    p.click("#btnPNG")
    p.wait_for_selector("#messages .msg.err")
    assert "no image yet" in t.messages() and "Select missing images" in t.messages()
    # Add row with the matching file links it rather than duplicating the row.
    p.set_input_files("#fileAdd", str(A2))
    p.wait_for_function("!document.querySelector('#rowList .rowitem.missing')", timeout=120000)
    t.idle()
    assert not p.is_visible("#btnSelectMissing")
    got = t.state()
    assert len(got["rows"]) == 1 and got["rows"][0]["chain"] == st["rows"][0]["chain"]
    assert not t.messages().strip(), t.messages()  # the error went away with its cause
    with p.expect_download(timeout=120000) as dl:
        p.click("#btnPNG")
    assert dl.value.suggested_filename == "ZoomFigure_A2.png"
    t.close()


def test_r1_open_image_with_a_missing_file_links_it_too(browser):
    proj, st = _project_with(browser, "relink_project2.json", A2, C2)
    t = Tool(browser)
    p = t.page
    p.set_input_files("#fileProject", str(proj))
    p.wait_for_selector("#modal.on")
    p.click("#modalClose")
    p.set_input_files("#fileOpen", str(C2))
    p.wait_for_function("ZoomFigure.getState().rows.length===2&&document.querySelectorAll('#rowList .rowitem.missing').length===1", timeout=120000)
    t.idle()
    assert [r["fileName"] for r in t.state()["rows"]] == [A2.name, C2.name]
    t.close()


# ---- major: label legibility and the full range preset
def test_bright_wells_open_on_full_range_with_a_readable_label(tool):
    tool.open(A2)
    p = tool.page
    data = raw(A2)
    c = tool.state()["shared"]["1:uint16"]
    assert c["full"] is True and c["auto"] is True
    assert c["min"] == [int(data[data > 0].min())] and c["max"] == [int(data.max())]
    assert not p.is_visible("#labelHint")
    assert p.inner_text("#contrastNote").startswith("Full range, from the first row")
    # A second row follows the first, and pooling takes the full range of all rows.
    tool.open(C2, "#fileAdd")
    assert tool.state()["shared"]["1:uint16"]["min"] == c["min"]
    p.select_option("#contrastSource", "pooled")
    tool.idle()
    d2 = raw(C2)
    pooled = tool.state()["shared"]["1:uint16"]
    assert pooled["full"] is True
    assert pooled["min"] == [int(min(data[data > 0].min(), d2[d2 > 0].min()))]
    assert pooled["max"] == [int(max(data.max(), d2.max()))]
    # Pressing Auto leaves full range for good, including when rows change later.
    p.click("#btnAuto")
    tool.idle()
    after = tool.state()["shared"]["1:uint16"]
    assert after["full"] is False and after["auto"] is True
    assert p.inner_text("#contrastNote").startswith("Auto, from all rows pooled")


def test_dim_and_sparse_images_keep_auto_contrast(tool):
    # Dim backgrounds and sparse fluorescence are not brightfield, so percentiles still apply.
    tool.open(os.path.join(DATA, "P5_10_27_26_B1_Actin_Positive_Control.tif"))
    c = tool.state()["shared"]["1:uint16"]
    assert not c.get("full") and c["auto"] is True
    assert tool.page.inner_text("#contrastNote").startswith("Auto, from the first row")
    tool.open(os.path.join(DATA, "P5_10_27_26_B2_P21_PC_Hoechst.tif"))
    row = tool.state()["rows"][0]
    assert row["channels"] == 3 and not row["contrast"].get("full")


def test_r1_full_range_preset_and_label_hint(tool):
    tool.open(A2)
    p = tool.page
    p.click("#btnAuto")
    tool.idle()
    assert p.is_visible("#labelHint") and "A2" in p.inner_text("#labelHint")
    p.click("#btnFullRange")
    tool.idle()
    data = raw(A2)
    c = tool.state()["shared"]["1:uint16"]
    assert c["min"] == [int(data[data > 0].min())] and c["max"] == [int(data.max())]
    assert c["auto"] is False
    # 5641..56284 is close to the reference's mapping of about 4000..56300, so the label is readable now.
    assert not p.is_visible("#labelHint")
    p.click("#btnAuto")
    tool.idle()
    assert p.is_visible("#labelHint")
    p.click("#btnLabelFlip")
    tool.idle()
    assert tool.state()["style"]["label"]["color"] == "#000000"
    assert not p.is_visible("#labelHint")
    im, _ = tool.png(panelHeight=200)
    assert im.size[1] > 200


def test_r1_scale_bar_hint_on_a_light_background(tool):
    tool.open(A2)
    p = tool.page
    # The mapping is saturated to white under the bar.
    tool.edit(lambda s: (s.update(pixelSize=0.5), s["shared"]["1:uint16"].update(min=[0], max=[1000], auto=False)))
    assert p.is_visible("#scaleHint")
    p.click("#btnBarFlip")
    tool.idle()
    assert tool.state()["style"]["scale"]["color"] == "#000000"
    assert not p.is_visible("#scaleHint")


# ---- minors
def test_r1_bar_that_does_not_fit_is_reported_for_every_row(tool):
    tool.open(_dark_tif())
    tool.open(A2, "#fileAdd")
    tool.open(D2, "#fileAdd")

    def ed(s):
        s["pixelSize"] = 0.5
        s["style"]["scale"]["mode"] = "manual"
        s["style"]["scale"]["lengthUm"] = 100
        for r in s["rows"][1:]:
            ch = r["chain"]
            ch[3] = {"x": ch[2]["x"], "y": ch[2]["y"], "w": 120, "h": 120}

    tool.edit(ed)
    assert tool.page.evaluate("ZoomFigure.selection().row") == 0
    txt = tool.page.inner_text("#scaleStatus")
    assert "A2 panel 4" in txt and "D2 panel 4" in txt and "does not fit" in txt


def test_r1_small_non_square_crops_are_not_stretched(tool):
    y, x = np.mgrid[0:200, 0:200]
    data = (((x - 99.5) ** 2 + (y - 99.5) ** 2) <= 49).astype("u2") * 1000
    path = SYN / "disc14.tif"
    tifffile.imwrite(path, data, metadata=None)
    tool.open(path)

    def ed(s):
        s["zoomAspect"] = 4 / 3
        ch = s["rows"][0]["chain"]
        ch[1] = {"x": 20, "y": 20, "w": 160, "h": 120}
        ch[2] = {"x": 60, "y": 60, "w": 80, "h": 60}
        ch[3] = {"x": 90, "y": 92, "w": 21, "h": 16}
        s["shared"]["1:uint16"].update(min=[0], max=[1000])

    tool.edit(ed)
    L = tool.layout_for(1200)
    assert L["rows"][0]["panels"][3]["w"] == round(1200 * 21 / 16)
    assert L["rows"][0]["panels"][2]["w"] == 1600  # large crops stay on the nominal aspect, so columns line up
    a = tool.panel_png(0, 3, panelHeight=1200)[..., 0] > 127
    ys, xs = np.nonzero(a)
    ratio = (xs.max() - xs.min() + 1) / (ys.max() - ys.min() + 1)
    assert abs(ratio - 1) < 0.005, ratio


def test_r1_relink_to_a_larger_image_keeps_panel1_whole(browser):
    d1, d2 = R1 / "relink_a", R1 / "relink_b"
    d1.mkdir(exist_ok=True)
    d2.mkdir(exist_ok=True)
    tifffile.imwrite(d1 / "same_name_A1.tif", _ramp(400, 500, "u2", seed=1), metadata=None)
    tifffile.imwrite(d2 / "same_name_A1.tif", _ramp(640, 700, "u2", seed=2), metadata=None)
    proj, _ = _project_with(browser, "relink_bigger.json", d1 / "same_name_A1.tif")
    t = Tool(browser)
    p = t.page
    p.set_input_files("#fileProject", str(proj))
    p.wait_for_selector("#modal.on")
    p.set_input_files("#fileRelink", str(d2 / "same_name_A1.tif"))
    p.wait_for_selector("#modal.on", state="hidden", timeout=60000)
    t.idle()
    st = t.state()
    assert st["panel1Mode"] == "whole" and st["rows"][0]["chain"][0] == {"x": 0, "y": 0, "w": 700, "h": 640}
    assert "different dimensions" in t.messages()
    t.close()


@pytest.mark.parametrize("name,arr,want_gray,want_c", [
    ("const16_1000", np.full((64, 64), 1000, "u2"), 4, (0, 65535)),
    ("const16_max", np.full((64, 64), 65535, "u2"), 255, (0, 65535)),
    ("const8_200", np.full((64, 64), 200, "u1"), 200, (0, 255)),
    ("const16_0", np.zeros((64, 64), "u2"), 0, (0, 65535)),
])
def test_r1_constant_images_show_their_true_level(tool, name, arr, want_gray, want_c):
    path = SYN / f"{name}.tif"
    tifffile.imwrite(path, arr, metadata=None)
    tool.open(path)
    k = list(tool.state()["shared"])[0]
    c = tool.state()["shared"][k]
    assert (c["min"][0], c["max"][0]) == want_c
    got = tool.panel_png(0, 1, panelHeight=64)
    assert abs(int(got.mean()) - want_gray) <= 1


def test_r1_sample_format_4_is_read_as_unsigned(tool):
    arr = _ramp(40, 50, "u2", seed=4)
    path = SYN / "sfmt4.tif"
    # tifffile will not write this tag, so the file is built by hand.
    tags = [(256, 3, 50), (257, 3, 40), (258, 3, 16), (259, 3, 1), (262, 3, 1), (273, 4, 8), (277, 3, 1),
            (278, 3, 40), (279, 4, arr.nbytes), (339, 3, 4)]
    with open(path, "wb") as f:
        f.write(b"II*\0" + struct.pack("<I", 8 + arr.nbytes) + arr.tobytes())
        f.write(struct.pack("<H", len(tags)))
        for tag, kind, value in tags:
            f.write(struct.pack("<HHII", tag, kind, 1, value))
        f.write(struct.pack("<I", 0))
    with tifffile.TiffFile(path) as tf:
        assert int(tf.pages[0].tags["SampleFormat"].value) == 4
    tool.open(path)
    assert not tool.messages().strip(), tool.messages()
    np.testing.assert_array_equal(tool.read_native(0, 0, 0, 50, 40).reshape(40, 50), arr)


def test_r1_figures_over_16000_px_export_and_real_limit_warns_early(tool):
    tool.open(A2)
    p = tool.page
    _type_field(p, "#expH", 4000)
    tool.idle()
    assert "too large" not in p.inner_text("#expWarn")
    size = p.evaluate("""async ()=>{const b=await ZoomFigure.exportPNGBlob({panelHeight:4000});
      const d=new DataView(await b.slice(16,24).arrayBuffer());return [d.getUint32(0),d.getUint32(4),b.size];}""")
    L = tool.layout_for(4000)
    assert size[:2] == [L["W"], L["H"]] and L["W"] > 16000 and size[2] > 1000
    assert not tool.messages().strip(), tool.messages()
    # Over the browser's real limit the warning is there as soon as the height is typed.
    for _ in range(2):
        p.click("#btnPanelPlus")
    _type_field(p, "#expH", 8000)
    tool.idle()
    assert "too large" in p.inner_text("#expWarn")


def test_r1_polarity_keeps_a_separate_shared_contrast(tool):
    arr = _ramp(60, 70, "u2", seed=8)
    black, white = SYN / "pol_black.tif", SYN / "pol_white.tif"
    tifffile.imwrite(black, arr, metadata=None, photometric="minisblack")
    tifffile.imwrite(white, arr, metadata=None, photometric="miniswhite")
    for first, second in ((black, white), (white, black)):
        tool.open(first)
        tool.open(second, "#fileAdd")
        st = tool.state()
        assert len(st["shared"]) == 2
        got = {i: tool.page.evaluate("i=>ZoomFigure.effectiveContrast(i).invert", i) for i in range(2)}
        names = [r["fileName"] for r in st["rows"]]
        assert {names[i]: got[i] for i in got} == {"pol_black.tif": False, "pol_white.tif": True}
        assert "polarity" in tool.page.inner_text("#contrastNote")


def test_r1_box_position_is_given_in_um(tool):
    tool.open(A2)
    p = tool.page
    assert "µm" not in p.inner_text("#boxInfo")
    _type_field(p, "#pixelSize", 0.5)
    tool.idle()
    b = tool.state()["rows"][0]["chain"][1]
    info = p.inner_text("#boxInfo")
    assert f"x = {b['x'] * 0.5:g}" in info and f"y = {b['y'] * 0.5:g}" in info


def test_r1_add_row_during_a_slower_open_is_not_lost(browser):
    ctx = browser.new_context(viewport=VIEW)
    ctx.add_init_script("""(()=>{
      const sl=Blob.prototype.slice, ab=Blob.prototype.arrayBuffer;
      Blob.prototype.slice=function(...a){const b=sl.apply(this,a);if(this.name&&this.name.includes('D2')) b.__slow=true;return b;};
      Blob.prototype.arrayBuffer=async function(){if(this.__slow) await new Promise(r=>setTimeout(r,40));return ab.call(this);};
    })()""")
    page = ctx.new_page()
    page.goto(URL + "?engine=inline")
    page.wait_for_function("window.ZoomFigure&&ZoomFigure.engineMode()!==null")
    page.set_input_files("#fileOpen", str(D2))
    page.set_input_files("#fileAdd", str(A2))
    page.wait_for_function("ZoomFigure.getState().rows.length===2", timeout=240000)
    page.evaluate("ZoomFigure.whenIdle()")
    st = page.evaluate("ZoomFigure.getState()")
    assert [r["label"] for r in st["rows"]] == ["D2", "A2"]
    ctx.close()


def test_r1_arrow_keys_work_after_opening_and_after_a_checkbox(tool):
    tool.open(A2)
    p = tool.page
    x0 = tool.state()["rows"][0]["chain"][1]["x"]
    p.keyboard.press("ArrowRight")
    tool.idle()
    assert tool.state()["rows"][0]["chain"][1]["x"] == x0 + 1
    p.click("#cInvert")
    p.keyboard.press("ArrowRight")
    tool.idle()
    assert tool.state()["rows"][0]["chain"][1]["x"] == x0 + 2
    # Not while typing in a number field.
    p.locator("#bx").focus()
    p.keyboard.press("ArrowRight")
    assert tool.state()["rows"][0]["chain"][1]["x"] == x0 + 2


def test_r1_tiny_box_is_moved_by_dragging_it(tool):
    tool.open(A2)
    p = tool.page
    _type_field(p, "#bw", 16)
    tool.idle()
    b = tool.state()["rows"][0]["chain"][1]
    r = tool.rects()["rows"][0][0]
    n = px_native(r)
    sx, sy = r["left"] + (b["x"] + 8) / n, r["top"] + (b["y"] + 8) / n
    p.mouse.move(sx, sy)
    assert p.evaluate("document.getElementById('fig').style.cursor") == "move"
    drag(tool, sx, sy, sx + 40, sy + 30)
    a = tool.state()["rows"][0]["chain"][1]
    assert a["w"] == 16 and a["h"] == 16
    assert abs(a["x"] - b["x"] - 40 * n) <= n + 1 and abs(a["y"] - b["y"] - 30 * n) <= n + 1
    # A handle just outside it still resizes.
    r = tool.rects()["rows"][0][0]
    ex, ey = r["left"] + (a["x"] + 16) / n + 6, r["top"] + (a["y"] + 16) / n + 6
    p.mouse.move(ex, ey)
    assert p.evaluate("document.getElementById('fig').style.cursor") == "nwse-resize"
    drag(tool, ex, ey, ex + 20, ey + 20)
    assert tool.state()["rows"][0]["chain"][1]["w"] > 16


def test_r1_rejected_and_blank_inputs_say_so(tool):
    tool.open(A2)
    p = tool.page
    p.click("#secStyle summary")
    _type_field(p, "#frameT", 999)
    assert "Frame" in p.inner_text("#statusBar") and _val(p, "#frameT") == "0.8"
    _type_field(p, "#expH", 20000)
    assert "Panel height" in p.inner_text("#statusBar") and _val(p, "#expH") == "1200"
    assert "export" in p.inner_text("#interpHint").lower()
    # Choosing Enter length fills in the current length, and a blank length is explained.
    _type_field(p, "#pixelSize", 0.5)
    p.select_option("#scaleMode", "manual")
    tool.idle()
    st = tool.state()["style"]["scale"]
    assert st["lengthUm"] and float(_val(p, "#scaleLen")) == st["lengthUm"]
    _type_field(p, "#scaleLen", "")
    tool.idle()
    assert "blank" in p.inner_text("#scaleStatus").lower()


def test_r1_new_percentile_applies_while_contrast_is_auto(tool):
    tool.open(A2)
    p = tool.page
    before = tool.state()["shared"]["1:uint16"]["max"][0]
    _type_field(p, "#pctHi", 99)
    tool.idle()
    assert tool.state()["shared"]["1:uint16"]["max"][0] < before
    _type_field(p, "#cMax", 40000)
    _type_field(p, "#pctHi", 98)
    tool.idle()
    assert tool.state()["shared"]["1:uint16"]["max"][0] == 40000
    assert "Press Auto" in p.inner_text("#statusBar")


def test_r1_similar_file_names_can_be_told_apart(tool):
    data = _ramp(32, 32, "u2", seed=2)
    names = ["P5_10_27_26_B2_P21_PC_DIC.tif", "P5_10_27_26_B2_P21_PC_Hoechst.tif"]
    for n in names:
        tifffile.imwrite(SYN / n, data, metadata=None)
    tool.open(SYN / names[0])
    tool.open(SYN / names[1], "#fileAdd")
    shown = tool.page.locator("#rowList .rinfo div:first-child").all_inner_texts()
    assert shown[0].endswith("DIC.tif") and shown[1].endswith("Hoechst.tif")
    # Nothing is cut by the sidebar, so the ends really are visible.
    assert tool.page.evaluate("[...document.querySelectorAll('#rowList .rinfo div:first-child')].every(e=>e.scrollWidth<=e.clientWidth)")
    opts = tool.page.locator("#expRow option").all_inner_texts()
    assert opts[0].endswith("DIC.tif") and opts[1].endswith("Hoechst.tif")


def test_r1_reload_prompt_only_with_unsaved_edits(tool):
    tool.open(A2)
    p = tool.page
    asks = "(()=>{const e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);return e.defaultPrevented;})()"
    assert p.evaluate(asks) is False
    p.keyboard.press("ArrowRight")
    tool.idle()
    assert p.evaluate(asks) is True
    with p.expect_download() as dl:
        p.click("#btnSave")
    dl.value.save_as(R1 / "dirty_project.json")
    assert p.evaluate(asks) is False


def test_r1_panel1_crop_typed_in_tab_order(tool):
    tool.open(A2)
    p = tool.page
    p.locator("#boxTabs button").nth(0).click()
    for sel, v in (("#bx", 185), ("#by", 44), ("#bw", 11313), ("#bh", 11053)):
        _type_field(p, sel, v, "Tab")
    tool.idle()
    assert tool.state()["rows"][0]["chain"][0] == {"x": 185, "y": 44, "w": 11313, "h": 11053}
    assert tool.state()["panel1Mode"] == "custom"


def test_r1_default_scale_bar_matches_reference_proportions(tool):
    tool.open(_dark_tif())

    def ed(s):
        ch = s["rows"][0]["chain"]
        ch[1] = {"x": 100, "y": 100, "w": 5000, "h": 5000}
        ch[2] = {"x": 200, "y": 200, "w": 4000, "h": 4000}
        ch[3] = {"x": 300, "y": 300, "w": 1192, "h": 1192}
        s["shared"]["1:uint16"].update(min=[1000], max=[2000])
        s["pixelSize"] = 0.1678  # 50 um is then about 103 of 437 px, as in the reference
        s["style"]["scale"]["mode"] = "manual"
        s["style"]["scale"]["lengthUm"] = 50

    tool.edit(ed)
    im, _ = tool.png(panelHeight=437)
    arr = np.array(im.convert("L")).astype(int)
    p = tool.layout_for(437)["rows"][0]["panels"][3]
    sub = arr[p["y"]:p["y"] + p["h"], p["x"] + 6:p["x"] + p["w"] - 6]
    sub = sub[6:-6]
    ink = sub > 128
    rows = np.flatnonzero(ink.any(axis=1))
    bar_rows = np.flatnonzero(ink.sum(axis=1) > 90)
    assert 5 <= bar_rows.size <= 7, bar_rows.size  # reference 6 px
    text_rows = rows[rows < bar_rows.min()]
    assert 28 <= text_rows.max() - text_rows.min() + 1 <= 36  # reference 34 px
    assert 10 <= bar_rows.min() - text_rows.max() - 1 <= 16  # reference 13 px
    assert 18 <= p["h"] - (bar_rows.max() + 7) <= 26  # reference 22-23 px
