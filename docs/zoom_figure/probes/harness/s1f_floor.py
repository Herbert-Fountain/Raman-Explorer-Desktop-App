"""Why did the 2 ms heartbeat read 15.6 ms in one run and 2.0 in another? Measures the idle floor per process state.
Usage: s1f_floor.py windows|offscreen none|timebegin|throttle|both
  timebegin = winmm.timeBeginPeriod(1)
  throttle  = SetProcessInformation(ProcessPowerThrottling, IGNORE_TIMER_RESOLUTION): the documented way to keep timer resolution in a process with no visible window
Also a heartbeat that does not use a Qt timer: a Python thread sleeping 2 ms, posting a queued signal to the GUI thread."""
import os, sys, time, threading, ctypes
from ctypes import wintypes
os.environ["QT_QPA_PLATFORM"] = sys.argv[1]
mode = sys.argv[2]
import numpy as np
from PySide6.QtCore import Qt, QTimer, QEventLoop, QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget
pc = time.perf_counter
if mode in ("timebegin", "both"):
    print("timeBeginPeriod(1) ->", ctypes.windll.winmm.timeBeginPeriod(1))
if mode in ("throttle", "both"):
    class S(ctypes.Structure):
        _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    st = S(1, 0x4, 0)
    ok = k.SetProcessInformation(k.GetCurrentProcess(), 4, ctypes.byref(st), ctypes.sizeof(st))
    print("SetProcessInformation IGNORE_TIMER_RESOLUTION ->", ok, ctypes.get_last_error())
app = QApplication([])
w = QWidget()
w.setAttribute(Qt.WA_DontShowOnScreen, True)
w.resize(200, 200)
w.show()
app.processEvents()


class B(QObject):
    beat = Signal()


def window(kind, secs=1.5, stall=0):
    hb = []
    loop = QEventLoop()
    QTimer.singleShot(int(secs * 1000), loop.quit)
    if stall:
        QTimer.singleShot(700, lambda: time.sleep(stall / 1000))
    if kind == "qtimer":
        t = QTimer()
        t.setTimerType(Qt.PreciseTimer)
        t.setInterval(2)
        t.timeout.connect(lambda: hb.append(pc()))
        t.start()
        loop.exec()
        t.stop()
    else:
        b = B()
        b.beat.connect(lambda: hb.append(pc()), Qt.QueuedConnection)
        stop = [False]

        def run():
            while not stop[0]:
                time.sleep(0.002)
                b.beat.emit()

        th = threading.Thread(target=run, daemon=True)
        th.start()
        loop.exec()
        stop[0] = True
        th.join(1)
    g = np.diff(hb) * 1000
    return round(float(np.median(g)), 2), round(float(np.percentile(g, 95)), 2), round(float(g.max()), 2), len(hb)


for i in range(4):
    print(sys.argv[1], mode, "round", i, "qtimer med/p95/max/n", window("qtimer"), "| thread+signal med/p95/max/n", window("thread"), flush=True)
print("seeded GUI stall 150 ms: qtimer", window("qtimer", stall=150), "| thread+signal", window("thread", stall=150), flush=True)
w.close()
app.processEvents()
