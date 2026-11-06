"""mem.py — the true peak of a job, whether a file is held, and whether a read was really cold.

Windows only, as what it measures is: ``peak_wset``, ``os.replace`` being refused and the file cache are all Windows
behaviour, and timings taken on a warm file under the name of cold are what this exists to prevent. No Qt (design section
9.2, Memory, handles, cold reads).

* **The peak comes from a fresh child,** because the OS peak of a long-lived process never falls: 832 MB stayed 832 after
  a smaller job. It catches what a sampler misses: a 150 MB, 30 ms spike read 182 MB here and nothing on a 50 ms sampler.
  ``peak_pagefile`` is no use for a budget, as it starts near 790 MB from imports alone.
* **A read-only DELETE-access open says whether a file is held,** with nothing replaced: it predicted ``os.replace`` in 20
  of 20 states on temporary copies. It sees a holder that did not share delete, which is every Python reader.
* **A NO_BUFFERING open and close evicts one file** from the Windows cache, with no admin rights: 3 of 3 cycles on E:
  (exFAT) and once on C: (NTFS). That is observed behaviour, not documented, and a USB drive's own cache stays as it is.
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys

#: Of the bytes this process read, the share that must have come off the disk for a read to be COLD, and the most for it
#: to be WARM. A real cold read is 1.0 or more (read-ahead), and a warm one 0.
_COLD_SHARE = 0.9
_WARM_SHARE = 0.1

_MB = 1 << 20
_DELETE = 0x00010000
_GENERIC_READ = 0x80000000
_SHARE_ALL = 0x1 | 0x2 | 0x4
_OPEN_EXISTING = 3
_NO_BUFFERING = 0x20000000
_SHARING_VIOLATION = 32
_VOLUME_DISK_EXTENTS = 0x00560000       # IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS

#: Runs in the child. Only ``psutil`` and the standard library before ``base``, so the job's own imports count as the job's.
_CHILD = """
import dataclasses, importlib, json, sys, time
import psutil
me = psutil.Process()
base = me.memory_info().rss
module, _, name = sys.argv[1].partition(":")
fn = getattr(importlib.import_module(module), name)
started = time.perf_counter()
result = fn(*json.loads(sys.argv[2]))
secs = time.perf_counter() - started
info = me.memory_info()
if dataclasses.is_dataclass(result):
    result = dataclasses.asdict(result)
sys.stdout.write("\\n" + json.dumps(dict(secs=secs, base_mb=base / (1 << 20), peak_mb=info.peak_wset / (1 << 20),
                                         end_mb=info.rss / (1 << 20), result=result), default=repr))
"""


def touch_mb(mb) -> int:
    """A job of a known size, to run through :func:`peak_in_child`: ``mb`` MiB, every page touched, then freed."""
    import numpy as np
    block = np.ones(int(mb) * _MB, np.uint8)
    return int(block.size)


def peak_in_child(fn_path, *args, timeout=900) -> dict:
    """Run ``fn_path``, ``"package.module:function"``, with ``args`` (JSON-able) in a fresh Python, and return
    ``{job, secs, base_mb, peak_mb, end_mb, result}`` for one JSON line per job. Raises RuntimeError if the job fails, so
    a job that fell over can never read as a job with a low peak. The child inherits this process's ``PYTHONPATH``,
    with this tree's ``src`` first, and never goes through a shell, so a path holding ``&`` is only a path."""
    src = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, (src, os.environ.get("PYTHONPATH")))))
    done = subprocess.run([sys.executable, "-B", "-c", _CHILD, fn_path, json.dumps(args)], capture_output=True, text=True,
                          env=env, timeout=timeout)
    if done.returncode:
        raise RuntimeError(f"{fn_path} failed in its child: {done.stderr[-2000:]}")
    return {"job": fn_path, **json.loads(done.stdout.rsplit("\n", 1)[-1])}


def _kernel32():
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    return k32


def _try_open(k32, path, access, flags=0):
    """``(handle, 0)``, or ``(None, Windows error number)``."""
    import ctypes
    from ctypes import wintypes
    handle = k32.CreateFileW(path, access, _SHARE_ALL, None, _OPEN_EXISTING, flags, None)
    if handle == wintypes.HANDLE(-1).value:
        return None, ctypes.get_last_error()
    return handle, 0


def is_held(path) -> bool:
    """Does a holder refuse ``os.replace`` over ``path`` right now? Opens it for DELETE and closes it, which changes nothing.
    True is certain. False speaks only for holders that did not share delete, which is every Python reader: a program
    that shares delete reads False here and the replace is still refused, so False is not "nobody holds this file". Any
    failure but a sharing violation raises: a path that cannot be asked about is not a file nobody holds."""
    import ctypes
    k32 = _kernel32()
    handle, error = _try_open(k32, os.path.abspath(os.fspath(path)), _DELETE)
    if handle is not None:
        k32.CloseHandle(handle)
        return False
    if error == _SHARING_VIOLATION:
        return True
    raise ctypes.WinError(error)


def evict(path) -> None:
    """Drop one file from the Windows cache: a read-only open with NO_BUFFERING, and a close. Reads no bytes."""
    import ctypes
    k32 = _kernel32()
    handle, error = _try_open(k32, os.path.abspath(os.fspath(path)), _GENERIC_READ, _NO_BUFFERING)
    if handle is None:
        raise ctypes.WinError(error)
    k32.CloseHandle(handle)


def _physical_drive(path) -> str:
    """psutil's name for the disk holding ``path``, ``"PhysicalDrive2"``, asked of the volume. Needs no admin rights."""
    import ctypes
    from ctypes import wintypes
    letter = os.path.splitdrive(os.path.abspath(os.fspath(path)))[0]
    k32 = _kernel32()
    handle, error = _try_open(k32, rf"\\.\{letter}", 0)
    if handle is None:
        raise ctypes.WinError(error)
    out = ctypes.create_string_buffer(64)
    returned = wintypes.DWORD()
    answered = k32.DeviceIoControl(handle, _VOLUME_DISK_EXTENTS, None, 0, out, len(out), ctypes.byref(returned), None)
    error = ctypes.get_last_error()
    k32.CloseHandle(handle)
    if not answered:
        raise ctypes.WinError(error)
    return f"PhysicalDrive{struct.unpack_from('<L', out, 8)[0]}"     # DISK_EXTENT.DiskNumber, after the 8-byte count


def read_counters(path) -> dict:
    """What :func:`classify_read` compares, taken just before and just after a read in this process: the bytes this
    process has read, cached or not, and the bytes the disk holding ``path`` has read for anyone."""
    import psutil
    disk = _physical_drive(path)
    return {"disk": disk, "disk_read": psutil.disk_io_counters(perdisk=True)[disk].read_bytes,
            "process_read": psutil.Process().io_counters().read_bytes}


def classify_read(before, after) -> str:
    """``"COLD"``, ``"WARM"`` or ``"MIXED"``: how much of what this process read came off the disk. The disk's counter is
    everyone's, so another reader on that disk can push a warm read towards MIXED or COLD and never a cold one towards
    WARM: WARM is certain, and COLD is as good as the disk was quiet. A run that read nothing is WARM, so it can never be
    reported as cold."""
    if before["disk"] != after["disk"]:
        raise ValueError(f"These counters are of two disks, {before['disk']} and {after['disk']}.")
    asked = after["process_read"] - before["process_read"]
    from_disk = after["disk_read"] - before["disk_read"]
    if asked <= 0 or from_disk <= _WARM_SHARE * asked:
        return "WARM"
    return "COLD" if from_disk >= _COLD_SHARE * asked else "MIXED"
