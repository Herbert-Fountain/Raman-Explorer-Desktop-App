"""seg_finish.py — Segment Cells' finishing work, done ON THE WORKER, and the dialog's words (2026-10-22).

Herb, 2026-10-21: "Even though the message here says complete the process continued to take more time". On
Well A1 (11544 x 11490, one well, 375 cells) the bar was full and read "about 0s left" when the worker's last
step ended, and the GUI thread then spent ~24 s putting the cells in the session, so Windows marked the window
"Not Responding". That time went to what the session derives from the new cells: each cell's own-nucleus link
(``nucleus_link.link_nuclei``), the label image (``fl_channels.outlines_to_labels``, 5.5 s), each cell's nucleus
status (``nucleus_seg.status_from_mask``, 1.4 s), the nucleus overlay (1 s) and the A–G points of every cell
(``point_layout.place_ag``, 9.7 s) — plus a spread-layout plan of every cell (6.3 s) made before the run's nuclei
were in the nucleus layer and replaced moments later, which the install no longer makes at all.

His decision: no freeze, with the step that is running named and a busy bar. So :func:`prepare` makes those
products on the worker, right after the cells are found, from the run's own cells and a snapshot of what they
depend on taken on the GUI thread at launch (:func:`launch_snapshot`): the nucleus layer, the hand-drawn nuclei,
the wells, the segmentation record, and — for one well under "Apply to" — the cells it keeps. Each product is the
output of the very function the GUI thread called, on the same inputs, so the results are bit-identical.

The install (``targeting_segmentation``) uses a product only when what it was made from is STILL what the session
holds — the very objects (the nucleus layer, the hand-drawn nuclei, each cell's outline and nucleus record) and
the same wells — and otherwise computes it on the GUI thread exactly as before (the operator can edit while a run
is out). Nothing here writes into anything the session holds: the worker reads its own copies of the cells.

Cancel is answered between steps and inside the two long ones (the label image, the A–G points): the run then
ends as a cancelled run, and the session is left exactly as it was.
"""
from __future__ import annotations

import copy as _copy
from typing import Optional

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("targeting")

#: :func:`prepare` was cancelled.
CANCELLED = object()

# ------------------------------------------------------------------------------------------ the dialog's words
#: The nucleus-seeded segmenter's four steps, in order (``nucleus_seeded.segment_nucleus_seeded`` reports
#: ``progress(k, 4)`` as step k ENDS, so step k + 1 is the one running).
SEEDED_STEPS = ("finding the nuclei", "separating touching nuclei", "finding where the cells are",
                "growing a cell from each nucleus")
STEP_LINK = "linking each cell to its own nucleus"
STEP_LABELS = "drawing the cells into the label image"
STEP_STATUS = "finding which cells hold a nucleus"
STEP_OVERLAY = "outlining the nuclei"


def step_ag(n: int) -> str:
    return f"placing the A–G points in {int(n)} cell{'' if int(n) == 1 else 's'}"


def step_install(n: int) -> str:
    return f"putting the {int(n)} cell{'' if int(n) == 1 else 's'} on the image"


def fmt_duration(s) -> str:
    """Human-readable duration: s -> '45s' / '3m 05s' / '2h 11m'."""
    s = max(0, int(round(s)))
    if s < 90:
        return f"{s}s"
    m, sec = divmod(s, 60)
    if m < 90:
        return f"{m}m {sec:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"


def where_text(unit: str, well, index: int, count: int) -> str:
    """Which well the run is in: "Well B3" alone, "Well A2 (2 of 6)" on a slide, "" for the whole image."""
    if well is None:
        return ""
    head = f"{unit.capitalize()} {well}"
    return head if int(count) <= 1 else f"{head} ({int(index)} of {int(count)})"


def seeded_step_text(done: int) -> str:
    """The step running once the segmenter has reported ``progress(done, 4)``."""
    done = int(done)
    if done >= len(SEEDED_STEPS):
        return "done"
    return f"step {done + 1} of {len(SEEDED_STEPS)}: {SEEDED_STEPS[done]}"


def block_step_text(done: int, total: int) -> str:
    """Cellpose's step: the block running (``progress(done, total)`` arrives as block ``done`` ENDS)."""
    done, total = int(done), int(total)
    if total and done >= total:
        return "done"
    return f"segmenting block {done + 1} of {total}" if total else "segmenting"


def dialog_text(where: str, step: str, elapsed_s) -> str:
    """The dialog's label: where the run is, the step running, and the time so far — never a percentage or a
    time left (Herb, 2026-10-21: the estimate read "about 0s left" with half the job still to do)."""
    head = f"{where} — {step}" if where else (step[:1].upper() + step[1:] if step else "")
    return f"{head}\nelapsed {fmt_duration(elapsed_s)}"


# ------------------------------------------------------------------------------------------ the launch snapshot
def launch_snapshot(win, *, model, one_well=None, first_id=None) -> dict:
    """What the finishing products depend on, read on the GUI thread as the run starts. The nucleus layer and
    the hand-drawn nuclei are kept as the very objects (an edit replaces them, never writes into them), so the
    install can tell whether they are still the session's; the wells and the record are copied. For one well
    under "Apply to", the cells it keeps (shallow copies: the outline and nucleus objects are the session's)
    and the id the new cells start from."""
    st = win._state
    bf = st.get("bf_img")
    prev = getattr(win, "_ag_placements", None)
    snap = {"model": model, "one_well": one_well,
            "nm": st.get("nucleus_mask"), "manual": st.get("nucleus_manual_mask"),
            "shape": None if bf is None else tuple(int(v) for v in bf.shape[:2]),
            "overview_factor": (st.get("stitch") or {}).get("overview_factor", 1) or 1,
            "regions": _copy.deepcopy(st.get("slide_regions")),
            "region_wells": _copy.deepcopy(st.get("slide_region_wells")),
            "seg_params": _copy.deepcopy(st.get("seg_params")),
            "prev_ag": dict(prev) if isinstance(prev, dict) else {}}
    if one_well:
        status = st.get("nucleus_cell_status")
        snap.update(cells=[dict(c) for c in (st.get("mosaic_cells") or [])],
                    status=None if status is None else dict(status), first_id=first_id)
    return snap


def _predicted_seg_params(snap) -> dict:
    """The segmentation record as the install will write it, as far as the A–G wall reads it (the model of the
    run that cut each well's cells): the slide-wide record replaced, or one well's own under ``per_well``."""
    model = snap.get("model")
    one = snap.get("one_well")
    if not one:
        return {"model": model}
    sp = dict(snap.get("seg_params") or {})
    sp["per_well"] = {**(sp.get("per_well") or {}), str(one): {"model": model}}
    return sp


def _predicted_status(snap, final, removed):
    """The nucleus-status map the install hands ``status_from_mask`` as the prior: none after a whole-slide run
    (it is invalidated); for one well, the map without the replaced cells, the new cells seeded "auto"."""
    if not snap.get("one_well"):
        return None
    status = snap.get("status")
    if status:
        gone = {str(c.get("id")) for c in removed}
        status = {k: v for k, v in status.items() if str(k) not in gone}
    if status is None:
        return None
    known = {str(k) for k in status}
    return {**status, **{int(c["id"]): "auto" for c in final
                         if c.get("id") is not None and str(c["id"]) not in known}}


def merged_layer(old, mask, boxes):
    """The nucleus layer after a nucleus-seeded run: only the boxes the run covered replaced when the layer
    already holds one of the same size, else the run's own mask — ``_install_seeded_nuclei``'s rule."""
    if boxes and old is not None and np.shape(old) == np.shape(mask):
        new = np.asarray(old, dtype=bool).copy()
        for x, y, w, h in boxes:
            new[y:y + h, x:x + w] = mask[y:y + h, x:x + w]
        return new
    return np.asarray(mask, dtype=bool)


def _keys(cells) -> list:
    """Each cell as the products saw it: its id, and its outline and nucleus record as OBJECTS."""
    return [(c.get("id"), c.get("outline"), c.get("nucleus")) for c in cells]


def _same(cells, keys, *, nucleus=True) -> bool:
    if len(cells) != len(keys):
        return False
    for c, (cid, outline, rec) in zip(cells, keys):
        if c.get("id") != cid or c.get("outline") is not outline or (nucleus and c.get("nucleus") is not rec):
            return False
    return True


# ------------------------------------------------------------------------------------------ the overlay
#: Rows of pixel squares :func:`mask_contours` hands skimage's scanner at a time. The scanner holds the GIL for
#: as long as it runs: over Well A1's whole 11490-row frame that was 0.47-0.69 s, the one stall the worker
#: still caused the window; a band of 512 rows holds it for ~25 ms.
_CONTOUR_BAND_ROWS = 512


def mask_contours(m):
    """``skimage.measure.find_contours(m.astype(float), 0.5)`` of a bool mask ``m``, exactly — the same contours,
    the same points, in the same order — with the frame scanned in bands of rows. skimage scans pixel squares row
    by row and joins the segments in that order; here each band's squares are scanned in turn and every segment
    is joined in the same order. On 0/1 data at 0.5 every point is a whole or a half pixel, so moving a band's
    points by its first row is exact. (Pinned against ``find_contours`` in ``test_seg_finish``; skimage 0.26.)"""
    from skimage.measure import _find_contours as _fc
    m = np.asarray(m, dtype=bool)
    if m.ndim != 2 or m.shape[0] < 2 or m.shape[1] < 2:
        return _fc.find_contours(m.astype(float), 0.5)           # its own error, as before
    segments = []
    for a in range(0, m.shape[0] - 1, _CONTOUR_BAND_ROWS):
        b = min(m.shape[0] - 1, a + _CONTOUR_BAND_ROWS)          # squares a..b-1 read pixel rows a..b
        got = _fc._get_contour_segments(m[a:b + 1].astype(np.float64), 0.5, False, mask=None)
        segments.extend(got if not a else [((p[0] + a, p[1]), (q[0] + a, q[1])) for p, q in got])
    return _fc._assemble_contours(segments)


def nucleus_overlay(mask, footprint, manual):
    """``(in-cell nucleus mask, its outline path, the hand-drawn nuclei's outline path)`` — the nucleus overlay
    ``_show_nucleus_overlay`` draws: the nuclei inside cells (``footprint``, labels > 0, when it has the mask's
    shape) as one vector path whose fill and outline share the full-resolution boundary, and the hand-drawn ones
    as a second path. Qt's QPainterPath is reentrant, so this runs on the worker too."""
    from qtpy.QtGui import QPainterPath as _QPP
    m = np.asarray(mask, dtype=bool)
    if footprint is not None and footprint.shape == m.shape:
        m = m & footprint
    path = _QPP()
    try:
        for c in mask_contours(m):
            # c is (row, col) = (y, x) in full-res pixel coords
            path.moveTo(float(c[0, 1]), float(c[0, 0]))
            for k in range(1, len(c)):
                path.lineTo(float(c[k, 1]), float(c[k, 0]))
            path.closeSubpath()
    except Exception as _ce:
        _logger.debug(f"[nucleus] contour path skipped: {_ce}")
    mpath = _QPP()
    try:
        if manual is not None:
            mm = np.asarray(manual, dtype=bool)
            if footprint is not None and footprint.shape == mm.shape:
                mm = mm & footprint
            if mm.any():
                for c in mask_contours(mm):
                    mpath.moveTo(float(c[0, 1]), float(c[0, 0]))
                    for k in range(1, len(c)):
                        mpath.lineTo(float(c[k, 1]), float(c[k, 0]))
                    mpath.closeSubpath()
    except Exception as _mce:
        _logger.debug(f"[nucleus] manual contour skipped: {_mce}")
    return m, path, mpath


# ------------------------------------------------------------------------------------------ the products
class Ready:
    """What :func:`prepare` made, and what each product was made from. Each ``*_for`` method hands a product
    back — installing it where it lives — only while its inputs are still the session's, else None (the
    caller then computes it on the GUI thread, as before)."""

    def __init__(self, *, old_nm, nm, manual, shape, cells_keys):
        self.old_nm, self.nm, self.manual, self.shape = old_nm, nm, manual, shape
        self.cells_keys = cells_keys            # every cell before the link: (id, outline, nucleus)
        self.links = None                       # each cell after the link, in order: (has a record, the record)
        self.labels = None
        self.cids = self.prev_status = self.status = None
        self.overlay = None
        self.placed = self.wells = self.ag_keys = self.sig = None
        self.stale = []                         # what was computed on the GUI thread after all, and why

    def _gone(self, what, why):
        self.stale.append(f"{what}: {why}")
        _logger.info("segmentation finishing: %s computed on the GUI thread (%s)", what, why)

    def layer_for(self, old):
        """The merged nucleus layer, when the layer it was merged into is still the session's."""
        if self.nm is None or old is not self.old_nm:
            return None
        return self.nm

    def apply_links(self, win) -> bool:
        """Write each cell's own-nucleus record as the worker derived it. False — nothing written — when the
        layer or a cell is not the one it was derived from."""
        if self.links is None:
            return False
        cells = win._state.get("mosaic_cells") or []
        if win._state.get("nucleus_mask") is not self.nm or not _same(cells, self.cells_keys):
            self._gone("the cell-nucleus link", "the nucleus layer or a cell changed during the run")
            return False
        for c, (has, rec) in zip(cells, self.links):
            if not has:
                c.pop("nucleus", None)
            elif c.get("nucleus") is not rec:
                c["nucleus"] = rec
        return True

    def labels_for(self, win):
        """The label image, installed, when the session's cells are those it was drawn from (ids and outlines,
        in order) and no mask is held yet."""
        st = win._state
        bf = st.get("bf_img")
        if self.labels is None or st.get("labels") is not None:
            return None
        if bf is None or tuple(bf.shape[:2]) != tuple(self.shape) or not _same(
                st.get("mosaic_cells") or [], self.cells_keys, nucleus=False):
            self._gone("the label image", "the cells or the image changed during the run")
            return None
        st.update(labels=self.labels)
        return self.labels

    def status_for(self, nm, labels, cids, prev):
        if self.status is None:
            return None
        if nm is not self.nm or labels is not self.labels or list(cids) != self.cids or prev != self.prev_status:
            self._gone("the nucleus status", "its layer, labels, cells or prior status changed during the run")
            return None
        return dict(self.status)

    def show_overlay(self, win, nm) -> bool:
        """Put the nucleus overlay on screen (``_put_nucleus_overlay``) when it was drawn from this layer, these
        labels and these hand-drawn nuclei."""
        if self.overlay is None:
            return False
        st = win._state
        if nm is not self.nm or st.get("labels") is not self.labels or st.get("nucleus_manual_mask") is not self.manual:
            self._gone("the nucleus overlay", "its layer, labels or hand-drawn nuclei changed during the run")
            return False
        win._put_nucleus_overlay(*self.overlay)
        return True

    def ag_for(self, nm, cells, wells, ids):
        """``(store, nucleus signature)`` for the A–G layout of ``ids`` — exactly what ``place_ag(cells, nm, ids,
        reuse=…)`` gives, unhashed — when the layer, every cell (id, outline, own-nucleus record) and every cell's
        well and wall are those the points were placed against."""
        if self.placed is None:
            return None
        if nm is not self.nm or wells != self.wells or not _same(cells, self.ag_keys):
            self._gone("the A–G points", "the nucleus layer, a cell or the wells changed during the run")
            return None
        from raman.targeting import point_layout as _pl
        return _pl.select_placed(self.placed, ids), self.sig


def prepare(cells, nuclei_out, snap, *, step=None, stop=None):
    """The finishing products of a run whose cells are ``cells`` (``nuclei_out``: the nucleus-seeded run's
    ``mask`` and ``boxes``, empty for Cellpose), ON THE WORKER — a :class:`Ready`, :data:`CANCELLED`, or None
    when there is nothing to make. ``step(k, n, text)`` names each step as it starts; ``stop()`` is Cancel.

    What is made is what the install's GUI-thread code would make next, in its order: for a nucleus-seeded run
    the link of every cell without an exact record (not for one well merged into an existing layer, which
    relinks only the cells reaching into that well, normally none), the label image, the nucleus status and
    the overlay; for any run whose nucleus layer then lets the A–G rules run, every cell's A–G points."""
    from raman.imaging import fl_channels as _flc
    from raman.imaging import nucleus_link as _nl
    from raman.imaging import nucleus_seg as _nucseg
    from raman.targeting import point_layout as _pl
    if not isinstance(cells, list) or snap.get("shape") is None:
        return None
    one = snap.get("one_well")
    if one:
        from raman.session.capture_split import replace_well_cells
        final, removed, _added = replace_well_cells(snap.get("cells") or [], one, cells, snap.get("regions") or {},
                                                    snap.get("region_wells"), first_id=snap.get("first_id") or 1)
    else:
        final, removed = cells, []
    mask = (nuclei_out or {}).get("mask")
    seeded = mask is not None
    old = snap.get("nm")
    nm = merged_layer(old, mask, (nuclei_out or {}).get("boxes")) if seeded else old
    merged_one = bool(one and seeded and (nuclei_out or {}).get("boxes") and old is not None
                      and np.shape(old) == np.shape(mask))
    shape = snap["shape"]
    ag = nm is not None and _pl.choose_layout(nm, image_shape=shape,
                                              overview_factor=snap.get("overview_factor", 1))[0] == _pl.LAYOUT_AG
    if not seeded and not ag:
        return None
    copies = [dict(c) for c in final]                  # the session's cells are never written from here
    ready = Ready(old_nm=old, nm=nm, manual=snap.get("manual"), shape=shape, cells_keys=_keys(copies))
    plan = ([STEP_LINK] if seeded and not merged_one else []) + (
        [STEP_LABELS, STEP_STATUS, STEP_OVERLAY] if seeded else []) + ([step_ag(len(copies))] if ag else [])

    def _next(text):
        if stop is not None and stop():
            return False
        if step is not None:
            step(plan.index(text) + 1, len(plan), text)
        return True

    if seeded:
        if STEP_LINK in plan:
            if not _next(STEP_LINK):
                return CANCELLED
            _nl.link_nuclei(copies, nm)
            ready.links = [("nucleus" in c, c.get("nucleus")) for c in copies]
        if not _next(STEP_LABELS):
            return CANCELLED
        labels = None                                  # no cells: _ensure_blank_labels draws no image either
        if copies:
            labels = _flc.outlines_to_labels(copies, shape, stop=stop)
            if labels is None:
                return CANCELLED
        ready.labels = labels
        if not _next(STEP_STATUS):
            return CANCELLED
        ready.cids = [int(c["id"]) for c in copies if c.get("id") is not None]
        ready.prev_status = _predicted_status(snap, copies, removed)
        if labels is not None and ready.cids:
            ready.status = _nucseg.status_from_mask(nm, labels, ready.cids, ready.prev_status)
        if not _next(STEP_OVERLAY):
            return CANCELLED
        ready.overlay = nucleus_overlay(nm, None if labels is None else labels > 0, snap.get("manual"))
    if ag:
        if not _next(step_ag(len(copies))):
            return CANCELLED
        regions, region_wells = snap.get("regions"), snap.get("region_wells")
        wells = _pl.well_circles_for_cells(copies, regions, region_wells, _predicted_seg_params(snap))
        ids = [c["id"] for c in copies if c.get("id") is not None]
        placed = _pl.place_ag(copies, nm, ids, all_cells=copies, wells=wells, reuse=snap.get("prev_ag"), stop=stop)
        if placed is None:
            return CANCELLED
        ready.placed, ready.wells, ready.ag_keys = placed, wells, _keys(copies)
        ready.sig = _pl.nucleus_signature(nm)
    return ready
