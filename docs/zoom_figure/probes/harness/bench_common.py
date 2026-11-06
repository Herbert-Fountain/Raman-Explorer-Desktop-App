"""What the benches share: the disk a file is on and what it read, a file evicted from the Windows cache, the machine's load, a slider's
points, and a run's row and table. Step 1's bench (``s8_feel_bench.py``) wrote these for a panel that is gone, and Task 18's and Task 20's
(``s18_canvas_bench.py``, ``s20_panel_bench.py``) took them from there, so they live here, where no bench has to import another to run.

Files on E: are opened read-only. Nothing here touches Qt until it is asked to."""
import ctypes
from ctypes import wintypes

import psutil

_DRAG_MOVES = 200


def _physical_drive(letter):
    """``PhysicalDriveN`` holding the volume, by name, from a handle opened with no access at all."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.HANDLE]
    kernel.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(rf"\\.\{letter}:", 0, 3, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        return None

    class _Extents(ctypes.Structure):
        _fields_ = [("count", wintypes.DWORD), ("pad", wintypes.DWORD), ("disk", wintypes.DWORD),
                    ("pad2", wintypes.DWORD), ("start", ctypes.c_longlong), ("length", ctypes.c_longlong)]

    extents, got = _Extents(), wintypes.DWORD()
    try:
        ok = kernel.DeviceIoControl(handle, 0x00560000, None, 0, ctypes.byref(extents), ctypes.sizeof(extents),
                                    ctypes.byref(got), None)
    finally:
        kernel.CloseHandle(handle)
    return f"PhysicalDrive{extents.disk}" if ok else None


def _device_read_mb(drive):
    if drive is None:
        return None
    return psutil.disk_io_counters(perdisk=True)[drive].read_bytes / 2**20


def _evict(path):
    """Open and close with FILE_FLAG_NO_BUFFERING, read-only: Windows drops this one file from its cache (probe s6b:
    every read after it went to the device). No bytes are read and nothing is written."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    generic_read, share_all, open_existing, no_buffering = 0x80000000, 7, 3, 0x20000000
    handle = kernel.CreateFileW(path, generic_read, share_all, None, open_existing, no_buffering, None)
    if handle == wintypes.HANDLE(-1).value:
        raise OSError(f"cannot open {path}: {ctypes.get_last_error()}")
    kernel.CloseHandle(handle)


def _handle_centre(slider):
    from qtpy.QtWidgets import QStyle, QStyleOptionSlider
    option = QStyleOptionSlider()
    slider.initStyleOption(option)
    rect = slider.style().subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                         QStyle.SubControl.SC_SliderHandle, slider)
    return rect.center().x(), rect.center().y()


def _slider_points(panel, moves=_DRAG_MOVES):
    """The handle, pressed, then back and forth along the groove, two pixels a move, so every move changes the value and
    a frame is due every time."""
    slider = panel._slider
    x, y = _handle_centre(slider)
    points, low, high = [(x, y)], 15, slider.width() - 15
    at, step = x, -2
    for _ in range(moves):
        step = 2 if at + step < low else -2 if at + step > high else step
        at += step
        points.append((at, y))
    return points


def _load():
    """The machine's CPU over one second, before a run: other agents share it."""
    return psutil.cpu_percent(interval=1.0)


def _row(r):
    def fmt(k):
        v = r[k]
        return f"{v['median']}/{v['p95']}/{v['max']}/{v['over_50']}"
    return {"handler": fmt("handler"), "paint": fmt("paint"), "input_to_painted": fmt("input_to_painted"),
            "paint_gap": fmt("paint_gap"), "heartbeat_longest": r["heartbeat"]["longest"], "paints": r["paints"],
            "composed": r["composed"], "moves_per_s": r["moves_per_s"]}


def _table(runs):
    lines = ["| Run | CPU before % | CPU during % | Handler med/p95/max/>50 | Paint med/p95/max/>50 | Input to painted "
             "med/p95/max/>50 | Paint gap med/p95/max/>50 | Heartbeat longest | Paints | Composed | Moves/s | Disk MB | Pass alive |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        row = _row(r)
        lines.append(f"| {r['scenario']} | {r['cpu_before']} | {r['cpu_during']} | {row['handler']} | {row['paint']} | "
                     f"{row['input_to_painted']} | {row['paint_gap']} | {row['heartbeat_longest']} | {row['paints']} | "
                     f"{row['composed']} | {row['moves_per_s']} | {r.get('disk_read_mb')} | "
                     f"{r.get('pass_alive_after', '')} |")
    return "\n".join(lines)
