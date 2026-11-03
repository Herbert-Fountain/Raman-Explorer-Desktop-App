"""Control run: does opening with FILE_FLAG_NO_BUFFERING and closing, read-only, evict just this file from the Windows cache?
Then time a real windowed tifffile read cold and warm. Read-only on E:. The NTFS test uses a temp copy in the scratch folder."""
import os, sys, time, shutil
import numpy as np, tifffile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from s6_coldwarm import physical_drive, observed, buffered_read, open_close_nobuf, nobuf_read

HERE = os.path.dirname(os.path.abspath(__file__))
DIC = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
drive = physical_drive("E")
size = os.path.getsize(DIC)
print("--- exFAT E:", drive)
buffered_read(DIC)
for i in range(3):
    print(i, "warm control       ", observed(lambda: buffered_read(DIC), drive, size), flush=True)
    open_close_nobuf(DIC)
    print(i, "after open+close   ", observed(lambda: buffered_read(DIC), drive, size), flush=True)
    print(i, "next read          ", observed(lambda: buffered_read(DIC), drive, size), flush=True)


def read_window(path, x, y, w, h):
    """Windowed read of an uncompressed tiled TIFF: open, read the tiles needed, close. Read-only."""
    with tifffile.TiffFile(path) as tf:
        p = tf.pages[0]
        tw, tl = p.tilewidth, p.tilelength
        H, W = p.shape[:2]
        spp = p.samplesperpixel
        dt = p.dtype
        across = (W + tw - 1) // tw
        out = np.zeros((h, w, spp) if spp > 1 else (h, w), dt)
        fh = tf.filehandle
        for ty in range(y // tl, (y + h - 1) // tl + 1):
            for tx in range(x // tw, (x + w - 1) // tw + 1):
                idx = ty * across + tx
                fh.seek(p.dataoffsets[idx])
                buf = np.frombuffer(fh.read(p.databytecounts[idx]), dt)
                t = buf.reshape((tl, tw, spp) if spp > 1 else (tl, tw))
                x0, y0 = tx * tw, ty * tl
                sx0, sy0 = max(x, x0), max(y, y0)
                sx1, sy1 = min(x + w, x0 + tw), min(y + h, y0 + tl)
                out[sy0 - y:sy1 - y, sx0 - x:sx1 - x] = t[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0]
    return out


print("--- real windowed tifffile read, 3000x3000 at (4000,4000), 9 bytes-per-tile cost shown by device MB")
win_bytes = 3000 * 3000 * 2
for i in range(2):
    open_close_nobuf(DIC)
    print(i, "window cold        ", observed(lambda: read_window(DIC, 4000, 4000, 3000, 3000), drive, win_bytes), flush=True)
    print(i, "window warm        ", observed(lambda: read_window(DIC, 4000, 4000, 3000, 3000), drive, win_bytes), flush=True)
    print(i, "other window cold? ", observed(lambda: read_window(DIC, 1000, 1000, 500, 500), drive, 500 * 500 * 2), flush=True)

print("--- NTFS C: temp copy")
tmp = os.path.join(HERE, "tmp_ntfs_copy.tif")
shutil.copyfile(DIC, tmp)
try:
    d2 = physical_drive(os.path.splitdrive(tmp)[0][0])
    s2 = os.path.getsize(tmp)
    print("drive", d2)
    buffered_read(tmp)
    print("warm control       ", observed(lambda: buffered_read(tmp), d2, s2), flush=True)
    print("NO_BUFFERING read  ", observed(lambda: nobuf_read(tmp), d2, s2), flush=True)
    print("buffered after     ", observed(lambda: buffered_read(tmp), d2, s2), flush=True)
    open_close_nobuf(tmp)
    print("after open+close   ", observed(lambda: buffered_read(tmp), d2, s2), flush=True)
    print("next read          ", observed(lambda: buffered_read(tmp), d2, s2), flush=True)
finally:
    os.remove(tmp)
