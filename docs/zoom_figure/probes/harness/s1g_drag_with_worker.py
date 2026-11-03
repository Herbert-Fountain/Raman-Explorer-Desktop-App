"""End to end: a synthetic drag at 16 ms while a worker thread runs, hidden window, floor fixed. Does the drag report tell a harmless worker from a harmful one?
Worker jobs include a real windowed read of the real DIC file, warm and cold (file-scoped eviction), read-only. Usage: s1g_drag_with_worker.py windows|offscreen"""
import os, sys, time, threading, ctypes
from ctypes import wintypes
os.environ["QT_QPA_PLATFORM"] = sys.argv[1]
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np, cv2
from PySide6.QtCore import Qt, QPoint, QTimer, QEventLoop, QRect
from PySide6.QtGui import QImage, QPainter, QColor, QPen
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtTest import QTest
import zf_read
from s6_coldwarm import open_close_nobuf
DIC = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
pc = time.perf_counter


class S(ctypes.Structure):
    _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]


k = ctypes.WinDLL("kernel32", use_last_error=True)
k.GetCurrentProcess.restype = wintypes.HANDLE
k.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
st = S(1, 0x4, 0)
k.SetProcessInformation(k.GetCurrentProcess(), 4, ctypes.byref(st), ctypes.sizeof(st))
app = QApplication([])


class C(QWidget):
    def __init__(s):
        super().__init__()
        s.resize(1600, 1000)
        s.setAttribute(Qt.WA_OpaquePaintEvent, True)
        s.setAttribute(Qt.WA_DontShowOnScreen, True)
        s.box = QRect(100, 100, 200, 150)
        s.ends = []
        s.pt = []
        s.img = None

    def install(s):
        d = s.devicePixelRatioF()
        w, h = int(s.width() * d), int(s.height() * d)
        g = np.random.default_rng(1).integers(0, 255, (h // 8 + 1, w // 8 + 1), dtype=np.uint8)
        g = np.kron(g, np.ones((8, 8), np.uint8))[:h, :w].astype(np.uint32)
        s.buf = (0xFF000000 | (g << 16) | (g << 8) | g).astype(np.uint32)
        s.img = QImage(s.buf.data, w, h, w * 4, QImage.Format_RGB32)
        s.img.setDevicePixelRatio(d)

    def mouseMoveEvent(s, e):
        s.box.moveTopLeft(e.position().toPoint())
        s.update()

    def paintEvent(s, e):
        if s.img is None:
            return
        t0 = pc()
        p = QPainter(s)
        p.drawImage(s.rect(), s.img)
        p.setPen(QPen(QColor(255, 255, 0), 2))
        p.drawRect(s.box)
        p.end()
        t1 = pc()
        s.pt.append(t1 - t0)
        s.ends.append(t1)


big = (np.random.default_rng(0).integers(0, 255, (6000, 8000), dtype=np.uint32) | 0xFF000000).astype(np.uint32)
qimg = QImage(big.data, 8000, 6000, 32000, QImage.Format_RGB32)
f32 = np.random.default_rng(2).random((2000, 2000), dtype=np.float32)
stop = [False]
counts = [0]


def w_none():
    while not stop[0]:
        time.sleep(0.01)


def w_cv2():
    a = big.view(np.uint8).reshape(6000, 8000, 4)
    while not stop[0]:
        cv2.resize(a, (1600, 1000), interpolation=cv2.INTER_AREA)
        counts[0] += 1


def w_numpy():
    while not stop[0]:
        out = f32.copy()
        for k_ in (0.2, 0.5, 0.8):
            out = 1 - (1 - out) * (1 - f32 * k_)
        counts[0] += 1


def w_read_warm():
    while not stop[0]:
        zf_read.read_window(DIC, 4000, 4000, 3000, 3000)
        counts[0] += 1


def w_read_cold():
    while not stop[0]:
        open_close_nobuf(DIC)
        zf_read.read_window(DIC, 4000, 4000, 3000, 3000)
        counts[0] += 1


def w_python():
    while not stop[0]:
        x = 0
        for i in range(200000):
            x += i
        counts[0] += 1


def w_hog():
    while not stop[0]:
        sum(range(25_000_000))
        counts[0] += 1
        time.sleep(0.1)


def w_qscaled():
    while not stop[0]:
        qimg.scaled(1600, 1000, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        counts[0] += 1


def drag(worker, moves=180):
    c = C()
    c.show()
    for _ in range(5):
        app.processEvents()
    c.install()
    wh = c.windowHandle()
    hb = []
    t = QTimer()
    t.setTimerType(Qt.PreciseTimer)
    t.setInterval(2)
    t.timeout.connect(lambda: hb.append(pc()))
    drv = QTimer()
    drv.setTimerType(Qt.PreciseTimer)
    drv.setInterval(16)
    loop = QEventLoop()
    i = [0]

    def tick():
        i[0] += 1
        if i[0] > moves:
            drv.stop()
            QTest.mouseRelease(wh, Qt.LeftButton, Qt.NoModifier, QPoint(200, 200))
            QTimer.singleShot(60, loop.quit)
            return
        QTest.mouseMove(wh, QPoint(300 + int(250 * np.sin(i[0] / 13)), 300 + int(100 * np.cos(i[0] / 8))))

    drv.timeout.connect(tick)
    stop[0] = False
    counts[0] = 0
    th = threading.Thread(target=worker, daemon=True)
    QTest.mousePress(wh, Qt.LeftButton, Qt.NoModifier, QPoint(200, 200))
    th.start()
    t.start()
    drv.start()
    t0 = pc()
    loop.exec()
    dur = pc() - t0
    stop[0] = True
    t.stop()
    th.join(10)
    gaps = np.diff(c.ends) * 1000
    hg = np.diff(hb) * 1000
    pt = np.array(c.pt) * 1000
    print(f"{worker.__name__:12s} worker loops {counts[0]:4d} | paints {len(c.ends):3d} {moves / dur:3.0f} moves/s | paint gap med {np.median(gaps):6.2f} p95 {np.percentile(gaps, 95):7.2f} max {gaps.max():7.2f} over50 {(gaps > 50).sum():3d} "
          f"| paint cost med {np.median(pt):5.2f} p95 {np.percentile(pt, 95):6.2f} | heartbeat med {np.median(hg):5.2f} p95 {np.percentile(hg, 95):6.2f} LONGEST {hg.max():7.2f}", flush=True)
    c.close()
    app.processEvents()


print("platform", app.platformName())
for w in (w_none, w_cv2, w_numpy, w_read_warm, w_read_cold, w_qscaled, w_python, w_hog):
    drag(w)
