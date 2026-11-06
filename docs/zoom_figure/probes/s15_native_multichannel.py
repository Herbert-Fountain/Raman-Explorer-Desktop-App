"""The target case: a three row, four panel figure where each row is a THREE CHANNEL overlay read from separate files (real files of different sizes).
Native prototype: per panel read each channel, area reduce on raw values, LUT, additive composite, paint, PNG with DPI. Also runs on the Deflate overlay's two samples.
usage: s15_native_multichannel.py [threads] [panelH]"""
import os, sys, time, json, threading
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from concurrent.futures import ThreadPoolExecutor
import numpy as np, tifffile, cv2, imagecodecs
from rlib import *
from PySide6.QtCore import QRectF, QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QColor, QPen, QFont
from PySide6.QtWidgets import QApplication

app = QApplication([])
THREADS = int(sys.argv[1]) if len(sys.argv) > 1 else 8
PANEL_H = int(sys.argv[2]) if len(sys.argv) > 2 else 1200
pool = ThreadPoolExecutor(THREADS)
cpool = ThreadPoolExecutor(8)
tls = threading.local()
E = r"E:\11_2_26 Date"
COL = [(0, 220, 0), (40, 90, 255), (230, 0, 230)]


class Src:
    def __init__(self, path, sample=0):
        self.path = path
        self.sample = sample
        self.tf = tifffile.TiffFile(path)
        pg = self.tf.pages[0]
        s = self.tf.series[0]
        self.H, self.W = s.shape[:2]
        self.C = 1 if s.ndim == 2 else s.shape[2]
        self.offs = np.asarray(pg.dataoffsets)
        self.cnts = np.asarray(pg.databytecounts)
        self.tiled = pg.is_tiled
        self.comp = pg.compression.name
        if self.tiled:
            self.tw, self.tl = pg.tilewidth, pg.tilelength
            self.ntx = int(np.ceil(self.W / self.tw))
        else:
            self.rps = pg.rowsperstrip

    def read(self, x0, y0, x1, y1):
        """one plane, (y1-y0, x1-x0), uint16"""
        out = np.empty((y1 - y0, x1 - x0), np.uint16)
        segs = []
        if self.tiled:
            for ty in range(y0 // self.tl, (y1 - 1) // self.tl + 1):
                for tx in range(x0 // self.tw, (x1 - 1) // self.tw + 1):
                    segs.append((ty * self.ntx + tx, tx * self.tw, ty * self.tl, self.tl, self.tw))
        else:
            for i in range(y0 // self.rps, (y1 - 1) // self.rps + 1):
                segs.append((i, 0, i * self.rps, min(self.rps, self.H - i * self.rps), self.W))

        def one(s):
            i, sx, sy, sh, sw = s
            if not hasattr(tls, "fhs"):
                tls.fhs = {}
            fh = tls.fhs.get(self.path)
            if fh is None:
                fh = tls.fhs[self.path] = open(self.path, "rb", buffering=0)
            fh.seek(int(self.offs[i]))
            raw = fh.read(int(self.cnts[i]))
            if self.comp == "ADOBE_DEFLATE":
                raw = imagecodecs.zlib_decode(raw, out=sh * sw * self.C * 2)
            a = np.frombuffer(raw, np.uint16).reshape(sh, sw, self.C)
            ax0, ay0, ax1, ay1 = max(x0, sx), max(y0, sy), min(x1, sx + sw), min(y1, sy + sh)
            out[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0] = a[ay0 - sy:ay1 - sy, ax0 - sx:ax1 - sx, self.sample]

        list(pool.map(one, segs))
        return out


def lut_packed(lo, hi, col):
    t = np.clip((np.arange(65536, dtype=np.float32) - lo) / max(1.0, hi - lo), 0, 1)
    return ((t * col[0] + .5).astype(np.uint32) << 20) | ((t * col[1] + .5).astype(np.uint32) << 10) | (t * col[2] + .5).astype(np.uint32)


def composite(planes, luts):
    H_, W_ = planes[0].shape
    out = np.empty((H_, W_), np.uint32)
    bands = np.linspace(0, H_, 9).astype(int)

    def band(k):
        y0, y1 = bands[k], bands[k + 1]
        s = np.take(luts[0], planes[0][y0:y1])
        for p, l in zip(planes[1:], luts[1:]):
            s += np.take(l, p[y0:y1])
        r, g, b = np.minimum(s >> 20, 255), np.minimum((s >> 10) & 1023, 255), np.minimum(s & 1023, 255)
        out[y0:y1] = 0xFF000000 | (r << 16) | (g << 8) | b

    list(cpool.map(band, range(8)))
    return out


# three rows of real files: tiled uncompressed on USB, and Deflate strips on NVMe
ROWS = {
    "tiled_usb_3ch": [
        [Src(os.path.join(E, "P5_10_27_26_B1_Actin_Positive_Control.tif")), Src(os.path.join(E, "P5_10_27_26_B1_Actin_PC_Hoechst.tif"), 2), Src(os.path.join(E, "P5_10_27_26_B2_P21_PC_DIC.tif"))],
        [Src(os.path.join(E, "P5_10_27_26_A2_lyophilized.tif")), Src(os.path.join(E, "P5_10_27_26_B2_P21_PC_Hoechst.tif"), 2), Src(os.path.join(E, "P5_10_27_26_B2_lyophilized.tif"))],
        [Src(os.path.join(E, "P5_10_27_26_C2_lyophilized.tif")), Src(os.path.join(E, "P5_10_27_26_B1_Actin_PC_Hoechst.tif"), 2), Src(os.path.join(E, "P10_10_27_26_F2_lyophilized.tif"))],
    ],
    "deflate_strips_nvme_2ch": [
        [Src(F["deflate"], 0), Src(F["deflate"], 2)],
    ],
}
res = {}
for name, rows in ROWS.items():
    t_all = time.perf_counter()
    tim = dict(read=0.0, reduce=0.0, composite=0.0)
    built = []
    for chs in rows:
        Hm = min(c.H for c in chs)
        Wm = min(c.W for c in chs)
        chain = [(0, 0, Wm, Hm), (2000, 2000, 3600, 3600), (3000, 3000, 1500, 1500), (3400, 3400, 612, 612)]
        panels = []
        for (x, y, w, h) in chain:
            pw = round(w * PANEL_H / h)
            planes = []
            for c in chs:
                t0 = time.perf_counter()
                a = c.read(x, y, x + w, y + h)
                tim["read"] += time.perf_counter() - t0
                t0 = time.perf_counter()
                o = cv2.resize(a, (pw, PANEL_H), interpolation=cv2.INTER_AREA if h >= PANEL_H else cv2.INTER_LINEAR)
                tim["reduce"] += time.perf_counter() - t0
                planes.append(o)
                del a
            t0 = time.perf_counter()
            luts = [lut_packed(int(np.percentile(p[::8, ::8], .35)), int(np.percentile(p[::8, ::8], 99.65)), COL[i]) for i, p in enumerate(planes)]
            img = composite(planes, luts)
            tim["composite"] += time.perf_counter() - t0
            panels.append((img, pw))
        built.append(panels)
    W = max(sum(p[1] for p in row) + 8 * 3 for row in built) + 24
    H = (PANEL_H + 8) * len(built) + 24
    t0 = time.perf_counter()
    fig = QImage(W, H, QImage.Format.Format_RGB32)
    fig.fill(QColor("#FFFFFF"))
    dpm = int(round(300 / 0.0254))
    fig.setDotsPerMeterX(dpm)
    fig.setDotsPerMeterY(dpm)
    p = QPainter(fig)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    y = 12
    for row in built:
        x = 12
        for img, pw in row:
            q = QImage(img.data, pw, PANEL_H, pw * 4, QImage.Format.Format_RGB32)
            p.drawImage(x, y, q)
            pen = QPen(QColor(255, 0, 0))
            pen.setWidthF(10)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(x + 5, y + 5, pw - 10, PANEL_H - 10))
            x += pw + 8
        y += PANEL_H + 8
    p.end()
    tim["paint"] = time.perf_counter() - t0
    t_pix = time.perf_counter() - t_all
    pth = os.path.join(SCRATCH, "native_mc.png")
    t0 = time.perf_counter()
    arr = np.frombuffer(fig.constBits(), np.uint8).reshape(H, fig.bytesPerLine())[:, :W * 4].reshape(H, W, 4)[..., [2, 1, 0]]
    from PIL import Image
    Image.fromarray(arr).save(pth, dpi=(300, 300), compress_level=6)
    t_png = time.perf_counter() - t0
    sz = os.path.getsize(pth)
    os.remove(pth)
    res[name] = dict(figure=(W, H), Mpx=round(W * H / 1e6, 1), channels=len(rows[0]), rows=len(rows), pixels_s=round(t_pix, 2), timing={k: round(v, 3) for k, v in tim.items()}, png_pillow_s=round(t_png, 2), png_MB=round(sz / 1e6, 1), peak_so_far=mem())
    print(name, res[name], flush=True)
    del built, fig
record(test="native_multichannel", threads=THREADS, panelH=PANEL_H, res=res, peak=mem())
