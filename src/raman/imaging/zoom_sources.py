"""zoom_sources.py — the Zoom Figure tab's reader: what a file is, one streaming pass over it, and windows of it.

No Qt and no napari. See docs/superpowers/specs/2026-11-03-zoom-figure-tab-design.md sections 7.3, 7.5 and 8.4.

Three rules hold throughout:

* **A file is never held between batches.** Open, read one batch, close: on Windows ``os.replace`` fails with
  WinError 5 while anything holds the file, and that is how the app saves a well. Each re-open checks the file is
  still the one this job started from and raises :class:`FileChanged` if not. Never ``np.memmap``: a USB drive can
  go away.
* **A window is raw float32 values plus coverage, 0 to 1, and is never clamped.** A window hanging off a file is
  read where it meets the file and is blank elsewhere. A smear of the edge pixel would look like signal, and a
  channel's window hangs off its file whenever its offset is non-zero.
* **``key=0`` and ``series[0]`` only,** so a thumbnail or the rest of a Z stack is never picked up. Whole images are
  never decoded for a preview: 4.8 GB against 430 MB on the Deflate overlay.
"""
from __future__ import annotations

import hashlib
import math
import os
import time
from dataclasses import dataclass, replace

import numpy as np

from raman.imaging.fl_channels import fl_size_fit

#: The overview's longest side is at most this, as in the tool (contract section 5).
_OVERVIEW_TARGET = 2048
#: Cell sizes of the pyramid that serves drag frames. Each level is averaged over cells of the file itself.
_PYRAMID_LEVELS = (4, 8, 16, 32)
#: "One plane holds at least 95% of the sum" makes an RGB file a stain (spec 7.3, a starting value). A share of the
#: sum, not a max across planes: an "empty" plane can hold saturated hot pixels (548 in one real file).
_STAIN_SHARE = 0.95
#: How long an open keeps retrying a PermissionError, and how often. A replace of the same path is what it waits out.
_OPEN_BUDGET_S = 2.0
_OPEN_WAIT_S = 0.05
#: The most a window or a hash reads between re-opens. A power of two, to end on a tile row.
_WINDOW_BATCH_ROWS = 2048
_HASH_BATCH_BYTES = 64 * 1024 * 1024


class FileChanged(OSError):
    """The file at this path is no longer the one the job started from. Same-size saves are common here (size follows
    the tile grid), so the check includes the modified time."""

    def __init__(self, path):
        super().__init__(f"{path} changed since it was read.")
        self.filename = path        # as any OSError names its file: a measure reads two, and the engine says which

    def __str__(self):
        return self.args[0]         # or a filename with no errno reads ``[Errno None] None: 'x.tif'``


@dataclass(frozen=True)
class FileIdentity:
    """Which file this is. Size alone does not say: 33 of the 40 Keyence files on E: share a size with another."""
    path: str
    size: int
    mtime_ns: int
    sha256: str | None = None


@dataclass(frozen=True)
class Scan:
    """What one streaming pass learned. ``hists`` has every plane, indexed by plane (65536 bins for uint16 and float,
    256 for uint8, and half a megabyte at most). ``overview`` is ``{plane: array}`` and ``pyramid`` is ``{plane: {level:
    array}}``, in the file's data type: an all-zero plane has no entry, and a plane equal to plane 0 is that plane's
    arrays, not a copy."""
    identity: FileIdentity
    shape: tuple
    dtype: str
    photometric: str
    min_is_white: bool
    kind: str
    plane: int | None
    plane_shares: tuple
    overview: dict
    f: int
    hists: list
    value_range: tuple
    pyramid: dict


class _Stopped(Exception):
    """``should_stop`` said so, part way through a pass."""


def identity(path, with_hash=False) -> FileIdentity:
    """A file's identity now. ``with_hash`` adds the SHA-256, read in batches and digested with the file closed, so a save
    can still land during it: the digest is the gap it lands in, where a re-open alone is a few microseconds."""
    path = os.path.abspath(os.fspath(path))
    st = os.stat(path)
    ident = FileIdentity(path, st.st_size, st.st_mtime_ns)
    if not with_hash:
        return ident
    digest = hashlib.sha256()
    for start in range(0, st.st_size, _HASH_BATCH_BYTES):
        with _open_bytes(ident) as fh:
            fh.seek(start)
            data = fh.read(_HASH_BATCH_BYTES)
        digest.update(data)
    return replace(ident, sha256=digest.hexdigest())


def _open_bytes(ident):
    """The file, open for reading, or :class:`FileChanged`. Retries a PermissionError for a moment. The check asks the
    open handle, so it is about the file actually opened and not whatever the path held a moment before."""
    give_up = time.monotonic() + _OPEN_BUDGET_S
    while True:
        try:
            fh = open(ident.path, "rb")
            break
        except PermissionError:
            if time.monotonic() >= give_up:
                raise
            time.sleep(_OPEN_WAIT_S)
    st = os.fstat(fh.fileno())
    if (st.st_size, st.st_mtime_ns) != (ident.size, ident.mtime_ns):
        fh.close()
        raise FileChanged(ident.path)
    return fh


def _page_of(tf, path):
    """``(page, H, W, samples)`` of key 0 of series 0. A picture has at most 4 samples, as in the tool (contract 16). A
    Keyence file keeps its directory and tile tables at its end, so one cut short has no series, or a page that has lost
    the tables of where its pixels are. tifffile only logs those, and a page with no offsets would read as a blank picture."""
    page = tf.series[0][0] if tf.series else None
    if page is None or not page.dataoffsets or len(page.dataoffsets) != len(page.databytecounts):
        raise ValueError(f"{path} holds no readable picture, so it may be cut short.")
    if page.axes == "YX":
        h, w, s = (*page.shape, 1)
    elif page.axes == "YXS":
        h, w, s = page.shape
    elif page.axes == "SYX":
        s, h, w = page.shape
    else:
        raise ValueError(f"{path} is laid out as {page.axes}, which is not one picture.")
    if s > 4:
        raise ValueError(f"{path} has {s} samples per pixel. Only gray and RGB pictures can be read.")
    return page, int(h), int(w), int(s)


def _raw_float32(a):
    """Raw values as float32. A non-finite pixel reads 0, as in the tool (ZoomFigure.html L527)."""
    out = a.astype(np.float32)
    if a.dtype.kind == "f":
        out[~np.isfinite(out)] = 0
    return out


# ---- the one streaming pass ------------------------------------------------------------------------------------


def _row_runs(page, h, w, s, batch_rows):
    """``(top, bottom, segment indices)`` for runs of whole image rows of at least ``batch_rows``. A tiled file's run
    is a row of tiles. Planes stored apart keep a run's segments together, so one read has every plane of its rows."""
    planes = s if s > 1 and page.planarconfig == 2 else 1      # 2 is PLANARCONFIG.SEPARATE
    across = math.ceil(w / page.tilewidth) if page.is_tiled else 1
    seg_rows = page.tilelength if page.is_tiled else min(page.rowsperstrip or h, h)
    per_plane = len(page.dataoffsets) // planes
    down = per_plane // across
    step = max(1, math.ceil(batch_rows / seg_rows))
    for first in range(0, down, step):
        rows = range(first, min(first + step, down))
        yield (first * seg_rows, min(rows[-1] * seg_rows + seg_rows, h),
               [p * per_plane + r * across + c for p in range(planes) for r in rows for c in range(across)])


class _Batches:
    """A page's rows, batch by batch, in uint8, uint16 or float32, through tifffile's own decoder. The file is open only
    while a batch's bytes are read, and decoding happens after it closes."""

    def __init__(self, ident, page, h, w, s, batch_rows, on_progress, should_stop):
        self.ident, self.w, self.s = ident, w, s
        self.offsets, self.counts, self.decode = page.dataoffsets, page.databytecounts, page.decode
        self.dtype = page.dtype
        self.runs = list(_row_runs(page, h, w, s, batch_rows))
        self.done, self.total = 0, sum(self.counts)
        self.on_progress, self.should_stop = on_progress, should_stop

    def blocks(self):
        """Yields ``(top row, block of shape (rows, W, samples))``. Progress is reported once a block has been used."""
        for top, bottom, segments in self.runs:
            if self.should_stop is not None and self.should_stop():
                raise _Stopped
            block = self._read(top, bottom, segments)
            yield top, block if block.dtype.name in ("uint8", "uint16") else _raw_float32(block)
            self.done += sum(self.counts[i] for i in segments)
            if self.on_progress is not None:
                self.on_progress(self.done, self.total)

    def _read(self, top, bottom, segments):
        with _open_bytes(self.ident) as fh:
            raw = []
            for i in segments:
                fh.seek(self.offsets[i])
                raw.append(fh.read(self.counts[i]) if self.counts[i] else None)
        block = np.zeros((bottom - top, self.w, self.s), self.dtype)
        for i, data in zip(segments, raw):
            seg, (sample, _, y, x, _), _ = self.decode(data, i)
            if seg is None:                                # a sparse segment: zeros
                continue
            rows, cols = min(seg.shape[1], bottom - y), min(seg.shape[2], self.w - x)  # a tile runs past the image
            block[y - top:y - top + rows, x:x + cols, sample:sample + seg.shape[3]] = seg[0, :rows, :cols]
        return block


def overview_factor(w, h) -> int:
    """The tool's overview factor: the smallest whole number that brings the longest side to the target (L531)."""
    return max(1, math.ceil(max(w, h) / _OVERVIEW_TARGET))


def _cell_grid(h, w, size):
    return (math.ceil(h / size), math.ceil(w / size))


def _add_cells(sums, a, top, size):
    """Add to ``sums`` each ``size`` cell's total of ``a``, whose first row is image row ``top``. A batch may end part way
    through a cell, and the next batch adds the rest. Exact integer sums: cv2 would need the batches cut to whole cells."""
    first = -top % size
    rows = np.arange(first, a.shape[0], size)
    if first:
        rows = np.r_[0, rows]
    part = np.add.reduceat(np.add.reduceat(a, rows, axis=0, dtype=sums.dtype), np.arange(0, a.shape[1], size), axis=1)
    sums[top // size:top // size + part.shape[0]] += part


def _cell_means(sums, h, w, size, dtype):
    """Divide by each cell's TRUE area, so the short cells at the bottom and right are right, and round as the tool's
    ``finishScan`` rounds. Float files stay float."""
    ys, xs = np.arange(sums.shape[0]), np.arange(sums.shape[1])
    means = sums / np.outer(np.minimum((ys + 1) * size, h) - ys * size, np.minimum((xs + 1) * size, w) - xs * size)
    if dtype == "float32":
        return means.astype(np.float32)
    return np.floor(means + 0.5).astype(dtype)


def _halved(sums):
    """Cell totals at twice the cell size."""
    return np.add.reduceat(np.add.reduceat(sums, np.arange(0, sums.shape[0], 2), axis=0),
                           np.arange(0, sums.shape[1], 2), axis=1)


def _float_range(blocks, planes):
    """A float file's own range over its planes, which takes a pass of its own, as in the tool. A constant file gets
    ``hi = lo + 1``."""
    lo, hi = math.inf, -math.inf
    for _, block in blocks:
        lo, hi = min(lo, float(block[..., :planes].min())), max(hi, float(block[..., :planes].max()))
    return (lo, hi) if hi > lo else (lo, lo + 1.0)


def _classify(sums, same_as_first):
    """``(kind, plane)``, per spec 7.3, from the whole file."""
    total = sum(sums)
    if not total:
        return "empty", None
    if len(sums) == 1 or all(same_as_first[1:]):
        return "gray", 0
    top = int(np.argmax(sums))
    return ("stain", top) if sums[top] / total >= _STAIN_SHARE else ("overlay", None)


def scan(path, *, batch_rows=64, on_progress=None, should_stop=None):
    """One streaming pass over a whole file: a :class:`Scan`, or None once ``should_stop()`` says True.
    ``on_progress(done, total)`` is in bytes of pixel data. A sample would not do: it calls `B2_P21 Hoechst` empty.

    A float file takes two passes, since its bins depend on its own range. An RGBA file's alpha is not looked at, and
    a two-sample file reads as gray from its first sample, as in the tool. Raises :class:`FileChanged` if a save lands
    during the pass, and the caller restarts."""
    import scipy.sparse  # noqa: F401  (0.3 s, taken here on the worker so the first drag frame does not stall for it)
    import tifffile
    ident = identity(path)
    with _open_bytes(ident) as fh, tifffile.TiffFile(fh) as tf:
        page, h, w, s = _page_of(tf, ident.path)
        dtype, photometric = page.dtype.name, page.photometric
        batches = _Batches(ident, page, h, w, s, batch_rows, on_progress, should_stop)
    planes = 1 if s < 3 else 3
    bins = {"uint8": 256, "uint16": 65536}.get(dtype)
    if bins is None:
        batches.total *= 2
    try:
        value_range = (0, bins - 1) if bins else _float_range(batches.blocks(), planes)
        hists, sums, cells, same = _gather(batches, h, w, planes, dtype, value_range)
    except _Stopped:
        return None
    if bins:
        sums = [float(np.dot(hist, np.arange(bins))) for hist in hists]
    kind, plane = _classify(sums, same)
    overview, pyramid = _averages(cells, same, h, w, dtype if bins else "float32")
    total = sum(sums)
    return Scan(identity=ident, shape=(h, w) if s == 1 else (h, w, s), dtype=dtype, photometric=photometric.name.lower(),
                min_is_white=photometric == tifffile.PHOTOMETRIC.MINISWHITE, kind=kind, plane=plane,
                plane_shares=tuple(v / total if total else 0.0 for v in sums), overview=overview, f=overview_factor(w, h),
                hists=hists, value_range=value_range, pyramid=pyramid)


def _gather(batches, h, w, planes, dtype, value_range):
    """The pass's running totals: per plane a histogram, a sum (floats only, integers read it off the histogram), the
    cell totals, and whether the plane has matched plane 0 so far. A plane with nothing in a batch costs next to
    nothing, which is most of the work on a stain file."""
    integer = dtype in ("uint8", "uint16")
    bins = 256 if dtype == "uint8" else 65536
    lo, per_unit = value_range[0], (bins - 1) / max(1e-30, value_range[1] - value_range[0])
    zero_bin = 0 if integer else int(np.clip(math.floor((0.0 - lo) * per_unit + 0.5), 0, bins - 1))
    f = overview_factor(w, h)
    sizes = {f, _PYRAMID_LEVELS[0]}
    hists = [np.zeros(bins, np.int64) for _ in range(planes)]
    sums = [0.0] * planes
    cells = [{} for _ in range(planes)]
    same = [True] * planes
    for top, block in batches.blocks():
        for p in range(planes):
            a = block[..., p]
            if p and same[p]:
                same[p] = np.array_equal(block[..., 0], a)
            if not a.any():
                hists[p][zero_bin] += a.size
                continue
            if integer:
                hists[p] += np.bincount(a.ravel(), minlength=bins)
            else:
                sums[p] += float(np.abs(a).sum(dtype=np.float64))
                index = np.floor((a.astype(np.float64) - lo) * per_unit + 0.5).astype(np.int64)
                hists[p] += np.bincount(np.clip(index, 0, bins - 1).ravel(), minlength=bins)
            for size in sizes:
                if size not in cells[p]:
                    # uint32 holds a cell of 16 bit values up to 256 px a side, and the pyramid's top cell is 32.
                    kind = np.uint32 if integer and size < 256 else np.float64
                    cells[p][size] = np.zeros(_cell_grid(h, w, size), kind)
                _add_cells(cells[p][size], a, top, size)
    return hists, sums, cells, same


def _averages(cells, same, h, w, dtype):
    """``(overview, pyramid)`` from the cell totals. Planes that were all zero have no entry, and a duplicate of plane 0
    shares its arrays, so R==G costs one plane's memory (spec 8.4)."""
    overview, pyramid = {}, {}
    f = overview_factor(w, h)
    for p, totals in enumerate(cells):
        if not totals:
            continue
        if p and same[p]:
            overview[p], pyramid[p] = overview[0], pyramid[0]
            continue
        overview[p] = _cell_means(totals[f], h, w, f, dtype)
        pyramid[p], sums = {}, totals[_PYRAMID_LEVELS[0]]
        for level in _PYRAMID_LEVELS:
            pyramid[p][level] = _cell_means(sums, h, w, level, dtype)
            sums = _halved(sums)
    return overview, pyramid


# ---- windows ---------------------------------------------------------------------------------------------------


def _cover(start, length, limit, out_n):
    """Each output cell's edges on one axis, clipped to ``[0, limit)``, and the share of it they keep. Edges are worked
    out as ``o * length / out_n``, so a cell edge that falls on a whole pixel is exactly that pixel."""
    edges = start + np.arange(out_n + 1) * length / out_n
    a, b = np.clip(edges[:-1], 0, limit), np.clip(edges[1:], 0, limit)
    return a, b, (b - a) * out_n / length


def _axis_weights(start, length, limit, n, out_n, interp):
    """One axis of the tool's ``axisTable`` (ZoomFigure.html L591-620), as ``(cell, pixel, weight, cover)``: a box over
    the covered pixels when reducing, otherwise bilinear or nearest, which never read outside the window. The one change
    is that a cell the file does not reach has no weights at all, where the tool clamps to the edge. ``limit`` is where
    the file really ends, in this array's units: it can fall part way through the last pyramid cell, ``n`` is the size
    of the array."""
    a, b, cover = _cover(start, length, limit, out_n)
    live = np.flatnonzero(cover > 0)
    scale = length / out_n
    if scale >= 1:
        first = np.floor(a[live]).astype(np.intp)
        count = np.ceil(b[live]).astype(np.intp) - first
        cell = np.repeat(live, count)
        pixel = np.repeat(first, count) + np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count)
        weight = (np.minimum(b[cell], pixel + 1) - np.maximum(a[cell], pixel)) / (b[cell] - a[cell])
        return cell, pixel, weight, cover
    lo, hi = max(0, math.floor(start)), min(n - 1, math.ceil(start + length) - 1)
    centre = start + (live + 0.5) * scale
    if interp == "nearest":
        return live, np.clip(np.floor(centre).astype(np.intp), lo, hi), np.ones(live.size), cover
    left = np.floor(centre - 0.5).astype(np.intp)
    t = centre - 0.5 - left
    t[(left < lo) | (left >= hi)] = 0
    left = np.clip(left, lo, hi)
    keep = t > 0
    return np.r_[live, live[keep]], np.r_[left, left[keep] + 1], np.r_[1 - t, t[keep]], cover


def _coverage(start_x, w, limit_x, out_w, start_y, h, limit_y, out_h):
    return np.outer(_cover(start_y, h, limit_y, out_h)[2].astype(np.float32),
                    _cover(start_x, w, limit_x, out_w)[2].astype(np.float32))


def _table_resample(src, start_x, start_y, w, h, out_w, out_h, limit_x, limit_y, interp="bilinear"):
    """``(values, coverage)`` of a window of ``src``, each axis on its own. Handles what cv2 cannot: fractional windows,
    an enlarged axis, and one axis reduced with the other enlarged. All in float32, since this is what a drag frame runs
    on: 8 ms against 29 ms in float64 for a 1200 px panel, and at most 0.012 of 65535 apart."""
    from scipy.sparse import csr_matrix
    cell_x, pixel_x, weight_x, _ = _axis_weights(start_x, w, limit_x, src.shape[1], out_w, interp)
    cell_y, pixel_y, weight_y, _ = _axis_weights(start_y, h, limit_y, src.shape[0], out_h, interp)
    cover = _coverage(start_x, w, limit_x, out_w, start_y, h, limit_y, out_h)
    if not (cell_x.size and cell_y.size):
        return np.zeros((out_h, out_w), np.float32), cover
    x0, x1 = int(pixel_x.min()), int(pixel_x.max()) + 1
    y0, y1 = int(pixel_y.min()), int(pixel_y.max()) + 1
    across = csr_matrix((weight_x.astype(np.float32), (cell_x, pixel_x - x0)), shape=(out_w, x1 - x0))
    down = csr_matrix((weight_y.astype(np.float32), (cell_y, pixel_y - y0)), shape=(out_h, y1 - y0))
    rows = down @ np.ascontiguousarray(src[y0:y1, x0:x1], np.float32)
    return np.ascontiguousarray((across @ rows.T).T), cover


def _read_region(out, ident, axes, plane, x0, y0, x1, y1):
    """Fill ``out``, float32 or the file's own data type, with the file's rows ``y0`` to ``y1`` and columns ``x0`` to ``x1``,
    through tifffile's zarr view. Open, read one batch, close: a whole-image panel on a cold USB drive takes seconds, and
    a save must be able to land during it. Batches end on multiples of a power of two, so no tile row is decoded twice."""
    import tifffile
    import zarr
    top = y0
    while top < y1:
        bottom = min((top // _WINDOW_BATCH_ROWS + 1) * _WINDOW_BATCH_ROWS, y1)
        where = {"YX": (slice(top, bottom), slice(x0, x1)),
                 "YXS": (slice(top, bottom), slice(x0, x1), plane),
                 "SYX": (plane, slice(top, bottom), slice(x0, x1))}[axes]
        with _open_bytes(ident) as fh, tifffile.TiffFile(fh) as tf, tf.aszarr(series=0, key=0) as store:
            rows = np.asarray(zarr.open(store, mode="r")[where])
        part = out[top - y0:bottom - y0]
        part[...] = rows
        if rows.dtype.kind == "f":                        # a non-finite pixel reads 0, as in the tool (L527)
            part[~np.isfinite(part)] = 0
        top = bottom


def read_window(identity, plane, x, y, w, h, *, out_w, out_h, interp="bilinear"):
    """``(values, coverage)``, each ``(out_h, out_w)`` float32, of the file window at ``(x, y)`` of size ``w`` by ``h``.

    Values are raw, never clamped, and each is the average over the pixels it really covers, with coverage saying how
    much of the output pixel that is. Outside the file both are 0. Asks the file for no more than the part of the window
    inside it. Raises :class:`FileChanged` if the file is no longer ``identity``, and OSError if it has gone.

    A whole-pixel window reduced on both axes goes through ``cv2.resize(INTER_AREA)`` on float32, 100 times faster than
    numpy on real crops: a window hanging off the file goes through zeros and is then divided by its coverage. Anything
    else takes the tool's table (:func:`_axis_weights`)."""
    import cv2
    import tifffile
    if plane is None or min(w, h, out_w, out_h) <= 0 or interp not in ("bilinear", "nearest"):
        raise ValueError(f"No window can be read for plane {plane}, {w} x {h} px, to {out_w} x {out_h} px, {interp}.")
    with _open_bytes(identity) as fh, tifffile.TiffFile(fh) as tf:
        page, file_h, file_w, samples = _page_of(tf, identity.path)
        axes = page.axes
    if not 0 <= plane < samples:
        raise ValueError(f"{identity.path} has {samples} planes, so plane {plane} cannot be read.")
    x0, y0 = max(math.floor(x), 0), max(math.floor(y), 0)
    x1, y1 = min(math.ceil(x + w), file_w), min(math.ceil(y + h), file_h)
    if x1 <= x0 or y1 <= y0:
        return np.zeros((out_h, out_w), np.float32), np.zeros((out_h, out_w), np.float32)
    if not (w >= out_w and h >= out_h and all(float(n).is_integer() for n in (x, y, w, h))):
        region = np.empty((y1 - y0, x1 - x0), np.float32)
        _read_region(region, identity, axes, plane, x0, y0, x1, y1)
        return _table_resample(region, x - x0, y - y0, w, h, out_w, out_h, x1 - x0, y1 - y0, interp)
    x, y, w, h = int(x), int(y), int(w), int(h)
    canvas = np.zeros((h, w), np.float32)
    _read_region(canvas[y0 - y:y1 - y, x0 - x:x1 - x], identity, axes, plane, x0, y0, x1, y1)
    values = cv2.resize(canvas, (out_w, out_h), interpolation=cv2.INTER_AREA)
    if (x1 - x0, y1 - y0) == (w, h):
        return values, np.ones((out_h, out_w), np.float32)
    cover = _coverage(x - x0, w, x1 - x0, out_w, y - y0, h, y1 - y0, out_h)
    return np.divide(values, cover, out=np.zeros_like(values), where=cover > 0), cover


def _pick_level(ratio, f):
    """The coarsest stored level that does not enlarge at ``ratio`` file pixels per output pixel, else the finest
    stored. The overview counts as a level, so a small file's factor 1 serves everything it can."""
    levels = sorted({f, *_PYRAMID_LEVELS})
    usable = [level for level in levels if level <= ratio]
    return usable[-1] if usable else levels[0]


def pyramid_window(scan, plane, x, y, w, h, out_w, out_h):
    """``(values, coverage)`` as :func:`read_window` gives them, from the pass's cells and with no file touched: this is
    what a drag frame shows. A window's position lands part way through a cell at most levels, and it stays there, so a
    shifted stain does not jump against the bright field during a drag. Bilinear when it enlarges, as in the tool."""
    if plane is None or not 0 <= plane < len(scan.hists) or min(w, h, out_w, out_h) <= 0:
        raise ValueError(f"No window can be read for plane {plane}, {w} x {h} px, to {out_w} x {out_h} px.")
    file_h, file_w = scan.shape[:2]
    if plane not in scan.pyramid:                         # an all-zero plane: it reads as what it is
        return np.zeros((out_h, out_w), np.float32), _coverage(x, w, file_w, out_w, y, h, file_h, out_h)
    level = _pick_level(min(w / out_w, h / out_h), scan.f)
    src = scan.overview[plane] if level == scan.f else scan.pyramid[plane][level]
    return _table_resample(src, x / level, y / level, w / level, h / level, out_w, out_h, file_w / level, file_h / level)


# ---- orientation and canvas ------------------------------------------------------------------------------------


def to_file_rect(box, W, H, flip_h, flip_v, rot) -> tuple[int, int, int, int]:
    """The rectangle of a well frame ``W`` by ``H`` shown by an on-screen ``box``, a tuple or a stored ``{x, y, w, h}``,
    under Targeting Setup's orientation (spec 7.5). The turn is undone first and the flips after it, the reverse of
    :func:`orient`. Undoing in forward order is the tempting mistake, and it fails on exactly Herb's three non-identity
    orientations."""
    x, y, w, h = (box["x"], box["y"], box["w"], box["h"]) if isinstance(box, dict) else box
    rx, ry, rw, rh = {0: (x, y, w, h),
                      90: (y, H - x - w, h, w),
                      180: (W - x - w, H - y - h, w, h),
                      270: (W - y - h, x, h, w)}[int(rot) % 360]
    if flip_h:
        rx = W - rx - rw
    if flip_v:
        ry = H - ry - rh
    return int(rx), int(ry), int(rw), int(rh)


def orient(arr, flip_h, flip_v, rot) -> np.ndarray:
    """An array as the canvas shows it: flips, then ``rot`` degrees clockwise. Values and coverage both go through this
    before blending. May be a view."""
    if flip_h:
        arr = arr[:, ::-1]
    if flip_v:
        arr = arr[::-1]
    return np.rot90(arr, k=-(int(rot) // 90))


def canvas_fit(reference_hw, file_shape, confirmed=False) -> str | None:
    """How a file meets its reference: ``"exact"``, ``"canvas"``, ``"resampled"`` or None, by the app's own rules."""
    return fl_size_fit(reference_hw, file_shape, canvas_confirmed=confirmed)
