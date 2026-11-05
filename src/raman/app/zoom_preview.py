"""zoom_preview.py — the pixels the Zoom Figure canvas draws: the pyramid during a drag, and the file's own once settled.

No widgets. Everything goes through ``zoom_render.panel_rgb``, the one route the export takes too, and only the ``reader``
differs, so a preview cannot disagree with an export about where a stain sits. What it reads is the Task 8 feel check's,
which came out under the target, and is kept here because its panel went away:

* **Raw values are cached by their read** (spec 8.2), so a contrast tick hands a panel's ``Merger`` the arrays it already
  has, and only remaps and blends. A panel's ``Merger`` is kept while it is on screen for the same reason.
* **A panel is composed only when what it is made of has changed,** one thread per zoom level, each writing only its own
  panels, inside the paint that needs it. So a burst of moves costs one composite, and a box drag recomposes only the
  levels below the box.
* **A Merged panel swaps once:** it stays on the pyramid until all its reads are exact, so it is never half refined. A
  refine reads for one panel, and writes each read here as it gets it, so a read two panels share is read once.
* **The GUI thread never touches a file here.** With no pass yet a panel has no pixels and the canvas says Image Needed.

:func:`hard_to_see` asks of those pixels what the tool's hint asks after each paint: has a label, a bar or a box nearly gone on the
picture under it (contract section 19, spec 7.6)?
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import cv2
import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.core.channel_merge import Merger
from raman.imaging import zoom_sources
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_render as zr

_logger = _get_logger("raman.app.zoom_preview")

_REFINE_BELOW = 2             # The tool's rule: a crop under this times the overview's factor per output pixel is refined.
_MAX_LEVELS = 6               # zoom_project clamps Panels to 6, the tool's limit.

#: One thread per level of a frame. Nothing here submits to this pool from it, so a frame waits on its slowest level and no
#: two levels share anything.
_LEVEL_POOL = ThreadPoolExecutor(_MAX_LEVELS, thread_name_prefix="zoom-figure-level")

# What a panel on screen is drawn from: ``panel_quality`` in the panel's read-only seam.
EXACT = "exact"               # the file's own pixels at this panel's size
OVERVIEW = "overview"         # the pyramid, and by the tool's rule that is enough
WAITING = "waiting"           # the pyramid, and the file's own pixels are wanted
NO_PIXELS = "none"            # no pass yet, so the canvas draws the tool's gray
BLANK = "blank"               # no such channel in this well

_FAINT_LEVELS = 20            # The tool's, of 255: a mark this close in gray to what is under it has nearly gone.
_FAINT_SHARE = 0.4            # Not the tool's, and a starting value: this much of it that close has too, whatever the rest is.
_FAINT_WORDS = {"label": "The Label", "scale": "The Scale Bar", "box": "The Box"}


class _NoPixels(Exception):
    """A panel asked for a file whose pass has not landed."""


def _scan_key(identity) -> tuple:
    return identity.path, identity.size, identity.mtime_ns


def _composite_key(S, panel, reads) -> tuple:
    """Spec 8.2: each raw buffer, each channel's contrast and color, the orientation and the blend."""
    well = zm._find_well(S, panel["well"])
    channels = []
    for c in zm.view_channels(S, well, panel["view"]):
        contrast = zm.resolved_contrast(S, c)
        channels.append((c["id"], c["color"], tuple(contrast["min"]), tuple(contrast["max"]), contrast["gamma"],
                         contrast["invert"]))
    return tuple(reads), tuple(channels), tuple(well["orientation"].values()), S["blend"]


class FigurePixels:
    """The preview of one figure. ``show`` says what is on screen, and :meth:`images` is what the canvas calls inside its
    paint. Use from the main thread, except :meth:`refine_work`, which the engine runs on its worker."""

    def __init__(self):
        self.scans = {}         # (path, size, mtime_ns) -> Scan, which every drag frame is drawn from
        self._exact = {}        # PanelRead -> (values, coverage), written by a refine on the worker
        self._pyramid = {}      # PanelRead -> (values, coverage), what the pyramid gave for it
        self._mergers = {}      # (well, view, level) -> Merger
        self._held = {}         # (well, view, level) -> (BGRA, the same memory as uint32), the panel's last pixels
        self._drawn = {}        # (well, view, level) -> the composite key of what is in _held
        self._S = None
        self._panels = []
        self.held_out = None    # the channel Hold To Hide has out of Merged: a look, in no figure and on no save

    # --- what it is told --------------------------------------------------------------------------------------------

    def add_scan(self, scan):
        self.scans[_scan_key(scan.identity)] = scan

    def has_scan(self, identity) -> bool:
        return _scan_key(identity) in self.scans

    def scan_of(self, channel):
        """A channel's pass, or ``None`` before it has landed."""
        file = channel["file"]
        return self.scans.get((file["path"], file["size"], file["mtime_ns"]))

    def hists_of(self, channel) -> tuple | None:
        """``(histograms by plane, value range)`` of a channel's file, or ``None`` before its pass has landed: what
        ``zoom_ops`` works out Auto, Full Range and a pool from, since ``S`` holds no histogram."""
        scan = self.scan_of(channel)
        return None if scan is None else (scan.hists, scan.value_range)

    def keep_scans_of(self, S):
        """A scan is up to 132 MB, kept as long as a figure names its file. Only New and Open let any go, so an undo after
        them reads the file again rather than holding every file ever opened."""
        named = {(c["file"]["path"], c["file"]["size"], c["file"]["mtime_ns"]) for w in S["wells"] for c in w["channels"]}
        self.scans = {key: scan for key, scan in self.scans.items() if key in named}

    def show(self, S, layout):
        self._S, self._panels = S, layout.panels if layout is not None else []

    # --- the paint --------------------------------------------------------------------------------------------------

    def images(self) -> dict:
        """``{(row, panel): uint32 array}`` for the canvas, each composed only if what it is made of has changed. A panel
        with no pixels yet is left out, or keeps its last image if it has one of that size."""
        S, levels, on_screen = self._S, {}, set()
        for p in self._panels:
            if p["blank"]:
                continue
            reads = zr.panel_reads(S, p)
            on_screen.update(reads)        # a stain held out is still on screen, or letting go would read it again
            look = self._as_held(S, p)
            reads = zr.panel_reads(look, p) if look is not S else reads
            slot = (p["well"], p["view"], p["level"])
            key = (_composite_key(look, p, reads), all(r in self._exact for r in reads))
            if self._drawn.get(slot) != key:
                levels.setdefault(p["level"], []).append((p, slot, key))
        if len(levels) > 1:
            list(_LEVEL_POOL.map(lambda work: self._draw_level(S, work), levels.values()))
        else:
            for work in levels.values():
                self._draw_level(S, work)
        self._forget_all_but(on_screen)
        shown = {}
        for p in self._panels:
            held = self._held.get((p["well"], p["view"], p["level"]))
            if not p["blank"] and held is not None and held[1].shape == (p["img"]["h"], p["img"]["w"]):
                shown[p["row"], p["column"]] = held[1]
        return shown

    def _as_held(self, S, panel) -> dict:
        """``S``, or for a Merged panel with a stain held out, a copy with no such channel in that well, which only this panel sees."""
        if self.held_out is None or panel["view"] != zm.MERGED:
            return S
        well = zm._find_well(S, panel["well"])
        if not any(c["id"] == self.held_out for c in well["channels"]):
            return S
        kept = {**well, "channels": [c for c in well["channels"] if c["id"] != self.held_out]}
        return {**S, "wells": [kept if w["id"] == well["id"] else w for w in S["wells"]]}

    def _draw_level(self, S, work):
        for panel, slot, key in work:
            try:
                self._draw_panel(S, panel, slot, key)
            except _NoPixels:
                pass                # the last image stays, or the canvas's gray
            except Exception:
                _logger.exception("the Zoom Figure could not draw panel %s of well %s", panel["column"] + 1, panel["well"])

    def _draw_panel(self, S, panel, slot, key):
        reader = self._read_exact if key[1] else self._read_pyramid
        rgb = zr.panel_rgb(self._as_held(S, panel), panel, reader, merger=self._mergers.setdefault(slot, Merger()))
        h, w = rgb.shape[:2]
        held = self._held.get(slot)
        if held is None or held[1].shape != (h, w):
            bgra = np.empty((h, w, 4), np.uint8)
            held = self._held[slot] = (bgra, bgra.view(np.uint32).reshape(h, w))
        cv2.cvtColor(rgb, cv2.COLOR_RGB2BGRA, dst=held[0])
        self._drawn[slot] = key

    def _read_exact(self, identity, plane, x, y, w, h, *, out_w, out_h, interp):
        return self._exact[zr.PanelRead(identity, plane, x, y, w, h, out_w, out_h, interp)]

    def _read_pyramid(self, identity, plane, x, y, w, h, *, out_w, out_h, interp):
        """The same arrays for the same read, or a panel's ``Merger`` would lose what it kept on every contrast tick."""
        read = zr.PanelRead(identity, plane, x, y, w, h, out_w, out_h, interp)
        held = self._pyramid.get(read)
        if held is None:
            scan = self.scans.get(_scan_key(identity))
            if scan is None:
                raise _NoPixels
            held = self._pyramid[read] = zoom_sources.pyramid_window(scan, plane, x, y, w, h, out_w, out_h)
        return held

    def _forget_all_but(self, on_screen):
        """A window's values are only worth keeping while a panel shows it. A refine still running may yet add one, and
        the next frame lets that go."""
        for cache in (self._exact, self._pyramid):
            for read in [read for read in list(cache) if read not in on_screen]:
                cache.pop(read, None)
        slots = {(p["well"], p["view"], p["level"]) for p in self._panels}
        for table in (self._mergers, self._held, self._drawn):
            for slot in [slot for slot in table if slot not in slots]:
                del table[slot]

    # --- the file's own pixels --------------------------------------------------------------------------------------

    def _quality_of_reads(self, reads) -> str:
        if not reads:
            return BLANK
        if all(r in self._exact for r in reads):
            return EXACT
        scans = [self.scans.get(_scan_key(r.identity)) for r in reads]
        if None in scans:
            return NO_PIXELS
        wanted = any(s.f > 1 and min(r.w / r.out_w, r.h / r.out_h) < _REFINE_BELOW * s.f for r, s in zip(reads, scans))
        return WAITING if wanted else OVERVIEW

    def quality(self, panel) -> str:
        return BLANK if panel["blank"] else self._quality_of_reads(zr.panel_reads(self._S, panel))

    def wanted_refines(self) -> list:
        """``(panel, reads)`` for each panel that wants the file's own pixels and can have them, smallest window first, so
        the deepest panel sharpens at once. A file known to have gone is not asked for: its panel keeps what it has."""
        wanted = []
        for p in self._panels:
            if p["blank"]:
                continue
            reads = zr.panel_reads(self._S, p)
            channels = zm.view_channels(self._S, zm._find_well(self._S, p["well"]), p["view"])
            if self._quality_of_reads(reads) == WAITING and not any(c.get("file_problem") for c in channels):
                wanted.append((p, tuple(reads)))
        return sorted(wanted, key=lambda item: item[1][0].w * item[1][0].h)

    def refine_work(self, reads):
        """What the engine runs on its worker for one panel. Read through the job, so that a failure names the file."""
        def work(job):
            for r in reads:
                if job.cancelled:
                    return None
                if r not in self._exact:
                    self._exact[r] = job.read_window(r.identity, r.plane, r.x, r.y, r.w, r.h, out_w=r.out_w,
                                                     out_h=r.out_h, interp=r.interp)
            return True
        return work


# --- a mark that has nearly gone ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Faint:
    """One line of the hint. ``part`` is ``label``, ``scale`` or ``box``, ``color`` what it is drawn in, ``names`` the rows it has
    gone on, and ``levels``, for a box, the frame colors of the boxes. One press takes it to black if it is light, and to white."""
    part: str
    color: str
    names: tuple
    levels: tuple = ()

    @property
    def text(self) -> str:
        return f"{_FAINT_WORDS[self.part]} On {', '.join(self.names)} Is Hard To See On This Background."

    @property
    def use(self) -> str:
        return "#000000" if zg.color_gray(self.color) > 127 else "#ffffff"

    @property
    def word(self) -> str:
        return "Use Black" if self.use == "#000000" else "Use White"


def _is_lost(pixels, rects, img, gray) -> bool:
    """Whether a mark of ``gray`` has nearly gone on those rectangles of a panel's 0xffRRGGBB ``pixels``, clipped to it, by the tool's
    weights, each of a box's lines counting for its length. The tool asks only of the mean, which reads a label half on a white corner
    and half on a dark well as 207 under its 255, plain as can be, when P5 B1's is hard to read (measured, hidden)."""
    under = []
    for x0, y0, x1, y1 in rects:
        left, top = max(0, int(x0 - img["x"])), max(0, int(y0 - img["y"]))
        part = pixels[top:max(top, int(np.ceil(y1 - img["y"]))), left:max(left, int(np.ceil(x1 - img["x"])))]
        under.append((0.299 * ((part >> 16) & 255) + 0.587 * ((part >> 8) & 255) + 0.114 * (part & 255)).ravel())
    under = np.concatenate(under)
    if not under.size:
        return False
    return abs(under.mean() - gray) < _FAINT_LEVELS or np.mean(np.abs(under - gray) < _FAINT_LEVELS) >= _FAINT_SHARE


def hard_to_see(S, layout, images) -> tuple:
    """A :class:`Faint` per part and color, from ``images``, what :meth:`FigurePixels.images` gave for ``layout``. It takes one rule to
    all three, on gray alone: a box in red on a picture of the same gray can be told by its hue, but not in print or by every eye. A
    panel with no pixels yet says nothing."""
    panels = {(p["row"], p["column"]): p for p in layout.panels}
    groups = {}
    for mark in zg.mark_regions(zm.figure_state(S), layout):
        panel, pixels = panels[mark["row"], mark["panel"]], images.get((mark["row"], mark["panel"]))
        if pixels is not None and _is_lost(pixels, mark["rects"], panel["img"], zg.color_gray(mark["color"])):
            names, levels = groups.setdefault((mark["part"], mark["color"]), ({}, {}))
            names[zm._panel_name(S, panel)] = True
            if "level" in mark:
                levels[mark["level"]] = True
    return tuple(Faint(part, color, tuple(names), tuple(sorted(levels))) for (part, color), (names, levels) in groups.items())


# --- the hidden stain ---------------------------------------------------------------------------------------------------

def panels_to_judge(S) -> list:
    """The Merged panels at export size whose stain nothing else in the figure shows (spec 7.7), with every file there.
    ``zoom_render.hidden_shares`` wants that size, since reducing averages a stain into its surroundings, and under Stain On
    Top has no share to give, so the longest read there is would be spent on nothing."""
    if S["layout"] != zm.LAYOUT_ZOOM or not S["wells"] or S["blend"] == "on_top":
        return []
    judged = []
    for p in zm.panels(S):
        if p["view"] != zm.MERGED or p["blank"]:
            continue
        well = zm._find_well(S, p["well"])
        channels = zm.view_channels(S, well, zm.MERGED)
        own_panels = zm.views_for(S, well)
        if (any(zm._kind_of(c) is not None and zm._kind_of(c) not in own_panels and c["role"] != zc.ROLE_GRAY
                for c in channels) and not any(c.get("file_problem") for c in channels)):
            judged.append(p)
    return judged


def hidden_steps(job, S, panels, memory):
    """The engine's generator for ``zoom_model.figure_status``'s ``hidden``. A step per panel, so a refine a hand has just
    asked for waits for one panel's reads at most, and when the state moves the job goes at its next step.

    ``memory`` is ``{composite key: shares}``, the worker's alone: a box drag leaves panel 1's window as it was, and at
    export size that is the longest read of all, so only the panels the drag moved are read again."""
    keys = [_composite_key(S, p, zr.panel_reads(S, p)) for p in panels]
    for key in [key for key in memory if key not in keys]:
        del memory[key]
    shares = {}
    for panel, key in zip(panels, keys):
        if key not in memory:
            memory[key] = zr.hidden_shares(S, [panel], job.read_window)
            yield
        for stain, share in memory[key].items():
            shares[stain] = max(shares.get(stain, 0.0), share)
    yield shares
