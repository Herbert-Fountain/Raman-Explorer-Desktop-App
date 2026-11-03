"""Drag-frame harness prototype. Plain PySide6 QWidget, uint32 Format_RGB32 QImage, blit paintEvent. No napari.
Usage: s1b_drag.py windows|offscreen [--dpr1] [--offdesk]
  --dpr1     force QT_ENABLE_HIGHDPI_SCALING=0 (emulate a 100% display)
  --offdesk  extra: a REAL mapped HWND placed far off every monitor (no focus), to see what flush adds
"""
import os, sys, time, json, argparse
ap = argparse.ArgumentParser()
ap.add_argument("plat")
ap.add_argument("--dpr1", action="store_true")
ap.add_argument("--offdesk", action="store_true")
ap.add_argument("--opaque", action="store_true")
a = ap.parse_args()
os.environ["QT_QPA_PLATFORM"] = a.plat
if a.dpr1:
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
import numpy as np
from PySide6.QtCore import Qt, QPoint, QTimer, QEventLoop, QEvent, QRect
from PySide6.QtGui import QImage, QPainter, QColor, QPen, QCursor
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtTest import QTest
pc = time.perf_counter
app = QApplication([])


def spin(ms):
    end = pc() + ms / 1000
    while pc() < end:
        pass


def make_buf(w, h, seed=1):
    rng = np.random.default_rng(seed)
    # textured, not constant, so nothing can take a solid-fill shortcut
    g = (rng.random((h // 8 + 1, w // 8 + 1)) * 255).astype(np.uint8)
    g = np.kron(g, np.ones((8, 8), np.uint8))[:h, :w].astype(np.uint32)
    return (0xFF000000 | (g << 16) | (g << 8) | g).astype(np.uint32)


class Canvas(QWidget):
    def __init__(s, lw, lh, mode="blit", handler_ms=0, paint_ms=0, stall_at=None, stall_ms=0, work=None):
        super().__init__()
        s.resize(lw, lh)
        s.mode = mode
        s.handler_ms = handler_ms
        s.paint_ms = paint_ms
        s.stall_at = stall_at
        s.stall_ms = stall_ms
        s.work = work
        s.nmove = 0
        s.box = QRect(100, 100, 200, 150)
        s.t_send = []
        s.t_handler = []
        s.t_paint = []
        s.t_paint_end = []
        s.t_sync = []
        s.pending = []
        s.latency = []
        s.buf = None
        s.img = None

    def install(s):
        dpr = s.devicePixelRatioF()
        if s.mode == "blit":
            bw, bh = int(s.width() * dpr), int(s.height() * dpr)
        elif s.mode == "blit_nodpr":
            bw, bh = s.width(), s.height()
        else:
            bw, bh = 8000, 6000
        s.buf = make_buf(bw, bh)
        s.img = QImage(s.buf.data, bw, bh, bw * 4, QImage.Format_RGB32)
        if s.mode == "blit":
            s.img.setDevicePixelRatio(dpr)

    def mousePressEvent(s, e):
        s.box.moveTopLeft(e.position().toPoint())

    def mouseMoveEvent(s, e):
        t0 = pc()
        s.nmove += 1
        if s.handler_ms:
            spin(s.handler_ms)
        if s.stall_at == s.nmove:
            spin(s.stall_ms)
        if s.work:
            s.work()
        s.box.moveTopLeft(e.position().toPoint())
        s.update()
        s.t_handler.append(pc() - t0)
        s.pending.append(t0)

    def event(s, e):
        if e.type() == QEvent.UpdateRequest:
            t0 = pc()
            r = super().event(e)
            s.t_sync.append(pc() - t0)
            return r
        return super().event(e)

    def paintEvent(s, e):
        if s.img is None:
            return
        t0 = pc()
        p = QPainter(s)
        if s.mode == "smooth":
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        if s.mode == "qscaled":
            p.drawImage(s.rect(), s.img.scaled(s.width(), s.height(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        else:
            p.drawImage(s.rect(), s.img)
        p.setPen(QPen(QColor(255, 255, 0), 2))
        p.drawRect(s.box)
        if s.paint_ms:
            spin(s.paint_ms)
        p.end()
        t1 = pc()
        s.t_paint.append(t1 - t0)
        s.t_paint_end.append(t1)
        if s.pending:
            s.latency.append(t1 - s.pending[0])
            s.pending.clear()


def stat(x):
    x = list(x)
    if len(x) == 0:
        return dict(n=0)
    v = np.array(x) * 1000
    return dict(n=int(v.size), med=round(float(np.median(v)), 2), p95=round(float(np.percentile(v, 95)), 2),
                max=round(float(v.max()), 2), over50=int((v > 50).sum()))


def run(name, lw=1600, lh=1000, mode="blit", moves=200, cadence=16, **kw):
    c = Canvas(lw, lh, mode=mode, **kw)
    if a.offdesk:
        c.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        c.setAttribute(Qt.WA_ShowWithoutActivating, True)
        c.move(-30000, -30000)
    else:
        c.setAttribute(Qt.WA_DontShowOnScreen, True)
    if a.opaque:
        c.setAttribute(Qt.WA_OpaquePaintEvent, True)
    c.show()
    for _ in range(5):
        app.processEvents()
    if a.offdesk:
        import ctypes
        from ctypes import wintypes
        rc = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(int(c.winId()), ctypes.byref(rc))
        vx, vy, vw, vh = [ctypes.windll.user32.GetSystemMetrics(k) for k in (76, 77, 78, 79)]
        on_desk = rc.left < vx + vw and rc.right > vx and rc.top < vy + vh and rc.bottom > vy
        print("offdesk hwnd rect", (rc.left, rc.top, rc.right, rc.bottom), "virtual screen", (vx, vy, vw, vh), "intersects desktop:", on_desk,
              "exposed", c.windowHandle().isExposed(), "IsWindowVisible", ctypes.windll.user32.IsWindowVisible(int(c.winId())), flush=True)
        if on_desk:
            c.close()
            raise SystemExit("window landed on the desktop; stopped")
    c.install()
    wh = c.windowHandle()
    cur0 = QCursor.pos()
    hb = []
    hbt = QTimer()
    hbt.setTimerType(Qt.PreciseTimer)
    hbt.setInterval(2)
    hbt.timeout.connect(lambda: hb.append(pc()))
    loop = QEventLoop()
    i = [0]
    tt = []
    drv = QTimer()
    drv.setTimerType(Qt.PreciseTimer)
    drv.setInterval(cadence)
    x0, y0 = 200, 200

    def tick():
        i[0] += 1
        if i[0] > moves:
            drv.stop()
            QTest.mouseRelease(wh, Qt.LeftButton, Qt.NoModifier, QPoint(x0, y0))
            QTimer.singleShot(100, loop.quit)
            return
        t0 = pc()
        QTest.mouseMove(wh, QPoint(x0 + int(300 * np.sin(i[0] / 15)), y0 + int(100 * np.cos(i[0] / 9))))
        tt.append(pc() - t0)

    drv.timeout.connect(tick)
    QTest.mousePress(wh, Qt.LeftButton, Qt.NoModifier, QPoint(x0, y0))
    hbt.start()
    drv.start()
    t0 = pc()
    loop.exec()
    dur = pc() - t0
    hbt.stop()
    gaps = np.diff(hb) if len(hb) > 1 else np.array([0.0])
    res = dict(name=name, plat=app.platformName(), dpr=c.devicePixelRatioF(), visible_hwnd=None,
               moves=c.nmove, paints=len(c.t_paint), dur_s=round(dur, 2),
               handler=stat(c.t_handler), paint=stat(c.t_paint), sync=stat(c.t_sync), latency=stat(c.latency),
               paint_gap=stat(np.diff(c.t_paint_end)), drive_call=stat(tt), hb_n=len(hb),
               hb_med=round(float(np.median(gaps)) * 1000, 2), hb_p95=round(float(np.percentile(gaps, 95)) * 1000, 2),
               hb_longest=round(float(gaps.max()) * 1000, 2), cursor_moved=QCursor.pos() != cur0)
    if a.plat == "windows":
        import ctypes
        res["visible_hwnd"] = int(ctypes.windll.user32.IsWindowVisible(int(c.winId())))
    c.close()
    app.processEvents()
    return res


def show(r):
    print(f"{r['name']:38s} dpr {r['dpr']} moves {r['moves']:3d} paints {r['paints']:3d} {r['moves'] / r['dur_s']:5.0f}/s | handler med {r['handler'].get('med')} "
          f"| paint med {r['paint'].get('med')} p95 {r['paint'].get('p95')} max {r['paint'].get('max')} "
          f"| sync med {r['sync'].get('med')} p95 {r['sync'].get('p95')} "
          f"| input->painted med {r['latency'].get('med')} p95 {r['latency'].get('p95')} max {r['latency'].get('max')} over50 {r['latency'].get('over50')} "
          f"| paintgap med {r['paint_gap'].get('med')} p95 {r['paint_gap'].get('p95')} "
          f"| hb med {r['hb_med']} p95 {r['hb_p95']} LONGEST {r['hb_longest']} "
          f"| hwnd_vis {r['visible_hwnd']} cursor_moved {r['cursor_moved']}", flush=True)


# Real-ish work: Screen blend of DIC + 3 stains at 2 Mpx in float32 (design section 8.1 calls this the risk)
rng = np.random.default_rng(3)
H = W = 1414
chan = [rng.random((H, W), dtype=np.float32) for _ in range(4)]
col = [np.array(c, dtype=np.float32) / 255 for c in [(40, 90, 255), (0, 220, 0), (255, 40, 40)]]


def screen_work():
    out = np.repeat(chan[0][..., None], 3, axis=2)
    for v, c in zip(chan[1:], col):
        out = 1 - (1 - out) * (1 - v[..., None] * c)


print("platform", app.platformName(), "style", app.style().objectName(), "primary dpr", app.primaryScreen().devicePixelRatio(),
      "screen", app.primaryScreen().size().toTuple(), "logical dpi", app.primaryScreen().logicalDotsPerInch())
print("screens:", [(s.name(), s.size().toTuple(), s.devicePixelRatio(), s.geometry().getRect()) for s in app.screens()])
results = []
tests = [("1600x1000 logical blit", dict()),
         ("3840x2160 logical blit", dict(lw=3840, lh=2160)),
         ("no dpr match (painter scales)", dict(mode="blit_nodpr")),
         ("SEED handler spin 30ms", dict(handler_ms=30)),
         ("SEED paint spin 30ms", dict(paint_ms=30)),
         ("SEED one 150ms stall at frame 60", dict(stall_at=60, stall_ms=150)),
         ("flood: next move as soon as idle", dict(cadence=0, moves=400)),
         ("flood, WA_Opaque not set, 3840x2160", dict(cadence=0, moves=200, lw=3840, lh=2160)),
         ("seed spin 30ms, moves asked at 8 ms", dict(cadence=8, handler_ms=30, moves=100)),
         ("smooth drawImage 48Mpx (hint on)", dict(mode="smooth", moves=60)),
         ("QImage.scaled 48Mpx in paint (bad paint)", dict(mode="qscaled", moves=20)),
         ("real work: Screen 3 stains 2Mpx float", dict(work=screen_work, moves=60)),
         ]
if a.offdesk or a.opaque:
    tests = tests[:2]
for name, kw in tests:
    r = run(name, **kw)
    results.append(r)
    show(r)
tag = f"{a.plat}{'_dpr1' if a.dpr1 else ''}{'_offdesk' if a.offdesk else ''}{'_opaque' if a.opaque else ''}"
json.dump(results, open(f"s1b_{tag}.json", "w"), indent=1)
