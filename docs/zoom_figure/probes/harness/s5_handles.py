"""Prove a handle is released: os.replace on a temporary copy while something reads it. Windows only. The real file is only copied from.
Also: is psutil's open_files enough, and does a non-destructive DELETE-access open predict the os.replace result, so a real file need not be replaced?"""
import os, sys, time, shutil, threading, ctypes, gc
from ctypes import wintypes
import numpy as np, psutil, tifffile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SRC = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
TMP = os.path.join(HERE, "tmp_handles")
os.makedirs(TMP, exist_ok=True)
T = os.path.join(TMP, "target.tif")
N = os.path.join(TMP, "new.tif")
PNGSRC = r"E:\11_2_26 Date\Zoom_Figure_Tool\examples\A2_reference_side_by_side.png"
TP = os.path.join(TMP, "target.png")
NP = os.path.join(TMP, "new.png")
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
DELETE = 0x00010000
SHARE_ALL = 1 | 2 | 4
OPEN_EXISTING = 3
INVALID = wintypes.HANDLE(-1).value


def probe_delete_access(path):
    """Opens with DELETE access and closes. Changes nothing. Fails with error 32 when a holder did not share delete."""
    h = k32.CreateFileW(path, DELETE, SHARE_ALL, None, OPEN_EXISTING, 0, None)
    if h == INVALID:
        return ctypes.get_last_error()
    k32.CloseHandle(h)
    return 0


def try_replace(target, new):
    shutil.copyfile(target, new) if not os.path.exists(new) else None
    try:
        os.replace(new, target)
        return "ok"
    except OSError as e:
        return f"{type(e).__name__} {e.winerror}"


def listed(path):
    return any(os.path.normcase(o.path) == os.path.normcase(path) for o in psutil.Process().open_files())


def case(name, target, new, opener, closer):
    obj = opener()
    pr = probe_delete_access(target)
    ls = listed(target)
    r1 = try_replace(target, new)
    closer(obj)
    obj = None
    gc.collect()
    pr2 = probe_delete_access(target)
    ls2 = listed(target)
    r2 = try_replace(target, new)
    print(f"{name:42s} holding: replace {r1:24s} probe {pr:2d} listed {str(ls):5s} | released: replace {r2:24s} probe {pr2:2d} listed {str(ls2):5s}", flush=True)


shutil.copyfile(SRC, T)
shutil.copyfile(PNGSRC, TP)
print("temp copies", os.path.getsize(T) // 10**6, "MB and", os.path.getsize(TP) // 10**6, "MB, on", os.path.splitdrive(T)[0])
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
import cv2
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QImage, QImageReader
from PySide6.QtWidgets import QApplication
app = QApplication([])


def memmap_open():
    return np.memmap(T, dtype=np.uint8, mode="r")


def memmap_close(m):
    m._mmap.close()


class Held:
    def __init__(s, img):
        s.img = img


case("open(rb)", T, N, lambda: open(T, "rb"), lambda f: f.close())
case("tifffile.TiffFile", T, N, lambda: tifffile.TiffFile(T), lambda f: f.close())
case("np.memmap", T, N, memmap_open, memmap_close)
case("PIL.Image.open, not loaded", TP, NP, lambda: Image.open(TP), lambda im: im.close())
case("PIL.Image.open then load()", TP, NP, lambda: (lambda im: (im.load(), im)[1])(Image.open(TP)), lambda im: im.close())
case("tifffile.imread, array kept", T, N, lambda: Held(tifffile.imread(T, key=0)), lambda h: None)
case("tifffile aszarr series open", T, N, lambda: tifffile.TiffFile(T).series[0].aszarr(), lambda z: z.close())
case("cv2.imread, array kept", TP, NP, lambda: Held(cv2.imread(TP, cv2.IMREAD_UNCHANGED)), lambda h: None)
case("QImage(path), image kept", TP, NP, lambda: Held(QImage(TP)), lambda h: None)
case("QImageReader, read not called", TP, NP, lambda: (lambda r: (r.size(), r)[1])(QImageReader(TP)), lambda r: r.setFileName(""))


# --- while a read runs: two reader styles
def churn(style, secs=3.0):
    stop = [False]
    errs = []
    batches = [0]
    shutil.copyfile(T, N)

    def holder():
        with tifffile.TiffFile(T) as tf:
            p = tf.pages[0]
            fh = tf.filehandle
            i = 0
            while not stop[0]:
                fh.seek(p.dataoffsets[i % len(p.dataoffsets)])
                fh.read(p.databytecounts[0])
                batches[0] += 1
                i += 1

    def reopen():
        i = 0
        while not stop[0]:
            try:
                with tifffile.TiffFile(T) as tf:
                    p = tf.pages[0]
                    fh = tf.filehandle
                    for _ in range(8):
                        fh.seek(p.dataoffsets[i % len(p.dataoffsets)])
                        fh.read(p.databytecounts[0])
                        i += 1
                batches[0] += 1
            except OSError as e:
                errs.append(f"{type(e).__name__} {e.winerror}")
                time.sleep(0.001)

    th = threading.Thread(target=holder if style == "hold" else reopen, daemon=True)
    th.start()
    time.sleep(0.05)
    t_end = time.perf_counter() + secs
    ok = fail = 0
    first = None
    t0 = time.perf_counter()
    while time.perf_counter() < t_end:
        if not os.path.exists(N):
            shutil.copyfile(TP, N) if False else None
            # cheap new file: hard copy of target content is slow, so make it once per success
            shutil.copyfile(T, N)
        try:
            os.replace(N, T)
            ok += 1
            if first is None:
                first = time.perf_counter() - t0
        except OSError:
            fail += 1
        time.sleep(0.02)
    stop[0] = True
    th.join(2)
    print(f"reader style {style:7s}: replace ok {ok} fail {fail} first success after {first if first is None else round(first, 3)} s | reader batches {batches[0]} reader errors {len(errs)} {sorted(set(errs))}", flush=True)


churn("hold")
churn("reopen")
shutil.rmtree(TMP, ignore_errors=True)
print("temp copies removed:", not os.path.exists(TMP))
