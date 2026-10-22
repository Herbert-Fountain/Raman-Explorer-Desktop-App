"""experiment.py — the Experiment/Well container that sits ABOVE the single-session AppState. Pure data,
no Qt, no session_io. A WellHandle is LIGHTWEIGHT: metadata + an on-disk bundle reference + status — never
bf_img/labels/FL arrays. Only the active well is materialized into the shared AppState (M2); this module
just holds the plate map. See specs/2026-07-20-phase1-container-design-decisions.md.
"""
from __future__ import annotations

import math as _math
import time as _time
import uuid as _uuid
from dataclasses import dataclass, field

from raman.core.app_logging import get_logger as _get_logger
from raman.session.plate_layout import (
    DEFAULT_LAYOUT,
    PlateLayout,
    layout_from_dict,
    layout_to_dict,
    parse_well_id,
    sorted_well_ids,
)
from raman.session.timeline import Timeline, timeline_from_dict, timeline_to_dict

# The 24-well plate's rows and columns. Each experiment now has its own grid (``Experiment.layout``,
# raman.session.plate_layout); these stay as the grid that WHOLE-SLIDE naming (Find Wells on a picture of
# several wells, slide regions) still names on. Herb loads one well per image (2026-10-22), so that path
# was left as it was.
PLATE_ROWS = "ABCD"           # 24-well plate: rows A-D
PLATE_COLS = range(1, 7)      # cols 1-6


def plate_well_ids(exp=None) -> list[str]:
    """The well ids of ``exp``'s grid, row-major (A1, A2 … B1 …); with no experiment, the 24-well plate's."""
    layout = getattr(exp, "layout", None) or DEFAULT_LAYOUT
    return layout.well_ids()


def _not_on_this_plate(well_id, layout) -> str:
    return (f"{well_id!r} is not a well on this plate ({layout.describe()}: A1 to "
            f"{layout.last_well()})")

_logger = _get_logger("experiment")


@dataclass
class WellHandle:
    """One well = one Sample. Lightweight: no heavy arrays. ``bundle_path`` points at the well's on-disk
    session bundle (the .zip) when acquired; ``metadata`` is the per-well cascade-resolved fields."""
    well_id: str
    bundle_path: str | None = None       # the well's on-disk session bundle, or None (not yet acquired)
    status: str = "empty"                # derived via well_status(); stored for display
    metadata: dict = field(default_factory=dict)
    # Where this well's BRIGHT-FIELD/FLUORESCENCE images come from, as a small tagged dict. Two kinds:
    #   {"kind": "file", "bf": <path>, "fl": <path>|None}      independent per-well tiffs
    #   {"kind": "crop", "capture": <id>, "roi": [x, y, w, h]} a region of a shared multi-well capture
    # Empty = no images attached yet. See the multi-well design §5.
    source: dict = field(default_factory=dict)
    # Does this well's bundle actually hold Raman spectra? TRI-state, and the distinction matters:
    # None = NOT YET DETERMINED (a legacy import records a bundle without opening it), which is not the
    # same as False = determined to hold none. Only an explicit False demotes a bundled well to
    # 'imaged'; None keeps today's 'acquired' reading until the store indexes the well.
    has_spectra: bool | None = None
    view_path: str | None = None         # the well's cross-well comparison record (views/<well>.npz)
    # The bundle's ``{'mtime', 'size'}`` when ``has_spectra`` was last determined. Lets the store skip
    # re-opening an unchanged bundle — painting a 24-well plate must not read 24 zips.
    bundle_stamp: dict | None = None
    # Per-well transient Explore view+group state (named groups / gate / axes / heat), captured on the
    # way OUT of this well by the active-well swap and re-applied on the way back IN (M2 C2). A plain,
    # Qt-free, deep-copied dict (see ExploreWindow.capture_transient_state) or None (never visited).
    # In-memory only at M2 — persisting it to the on-disk index is M3.
    handle_transient: dict | None = None
    # The well's MEASURED area, read from its saved bundle's circle and landmark fit
    # (raman.session.well_area): {"cm2", "diameter_mm", "r_px", "um_per_px", "circle", "why", "stamp"},
    # "cm2" None with "why" when there is none. None = not yet measured. A cached fact like has_spectra:
    # kept in the index beside the bundle stamp it was read against, and re-read when the bundle changes.
    well_area: dict | None = None


def well_status(handle: "WellHandle") -> str:
    """``empty -> configured -> imaged -> acquired``, derived from what the handle carries.

    The rung that matters is **imaged**: a well holds bright-field (and usually fluorescence) images
    for the whole interval between setup and measurement, during which it is neither merely
    'configured' (it has real data) nor 'acquired' (it has no spectra). So status is derived from
    CONTENT, not from the mere existence of a bundle — a saved-but-unmeasured well would otherwise
    paint green while holding no Raman at all.

    ``has_spectra`` is deliberately tri-state: only an explicit ``False`` demotes a bundled well to
    'imaged'. ``None`` means "not yet determined" (a legacy import records a bundle without opening
    it) and keeps the historical 'acquired' reading until the store indexes the well.

    ('in_progress' — targets exported / partial merge — needs acquisition state not present at M1;
    added with M2/acquisition.)
    """
    if handle.bundle_path:
        return "imaged" if handle.has_spectra is False else "acquired"
    if handle.source:
        return "imaged"                  # images attached, nothing saved into the well yet
    if handle.metadata:
        return "configured"
    return "empty"


# ---- the cross-well fluorescence gate ---------------------------------------------------------------
#
# The gate is a property of the EXPERIMENT, not of a well: its whole purpose is that one threshold is
# applied to every well at once so the comparison between them is consistent. It is stored here rather
# than in ``plate_meta`` because ``plate_meta`` is the per-well parameter cascade (cell type, treatment,
# ...), and a gate is not a well parameter — putting it there would make it show up in the well editor
# as a field to type into each well, which is exactly the opposite of what it is for.

#: Which stored readout a threshold can be set on. MIRRORS ``raman.session.well_gate.QUANTITIES`` and is
#: duplicated rather than imported so this module stays dependency-free (``well_gate`` pulls in numpy and
#: the comparability machinery). ``test_experiment`` pins the two tuples equal, so they cannot drift.
GATE_QUANTITIES = ("fl", "fl_raw")

#: The gate an experiment starts on, and the fallback for anything stored that cannot be read. The
#: threshold matches the Gate and Counts panel's own starting value, so an experiment saved before the
#: gate was persisted opens on exactly the gate it used to open on.
#:
#: There is no ``wells`` here, and that is deliberate: a gate that was not narrowed covered every well
#: that carries fluorescence, and that is the ordinary case. The key appears only when the operator
#: ticked "Selected wells only", where the set is the third part of the gate and nothing else in the
#: file records it. Absent means "every well", never "unknown".
DEFAULT_GATE = {"threshold": 1000.0, "quantity": "fl", "selected_only": False}


def normalize_gate(d) -> dict:
    """A complete, usable gate dict from anything that was stored — including ``None``.

    Every field falls back INDEPENDENTLY to :data:`DEFAULT_GATE`, and presence is tested with ``in``,
    never with truthiness: ``0.0`` is a perfectly legitimate threshold (fluorescence values straddle
    zero once a background is subtracted), and ``if d.get("threshold"):`` would silently replace it
    with 1000.0 — a stored scientific claim quietly turned into a different one.

    A gate that is **absent** is the ordinary case (every experiment written before the gate was
    persisted) and passes without comment. A gate that is **present but unusable** is reported: falling
    back in silence would show the operator a threshold their file does not contain.

    A non-finite threshold is rejected along with the unparseable ones. NaN compares false against
    everything, so a NaN gate reports every cell as negative — a plausible-looking plate of zeros
    rather than an error.
    """
    if not isinstance(d, dict):
        if d is not None:
            _logger.warning("the stored gate is %r, not a set of gate settings; using the default "
                            "gate (above %s on %s).", d, DEFAULT_GATE["threshold"],
                            DEFAULT_GATE["quantity"])
        return dict(DEFAULT_GATE)
    out = dict(DEFAULT_GATE)
    if "threshold" in d:
        try:
            value = float(d["threshold"])
        except (TypeError, ValueError):
            value = None
        if value is None or not _math.isfinite(value):
            _logger.warning("the stored gate threshold %r is not a usable number; falling back to "
                            "%s.", d["threshold"], DEFAULT_GATE["threshold"])
        else:
            out["threshold"] = value
    if "quantity" in d:
        quantity = str(d["quantity"])
        if quantity in GATE_QUANTITIES:
            out["quantity"] = quantity
        else:
            _logger.warning("the stored gate was measured on %r, which this build does not know "
                            "(expected one of %s); falling back to %s.", d["quantity"],
                            ", ".join(GATE_QUANTITIES), DEFAULT_GATE["quantity"])
    if "selected_only" in d:
        out["selected_only"] = bool(d["selected_only"])
    wells = _gate_wells(d.get("wells"))
    if wells:
        # Present only when there is a set to name — see :data:`DEFAULT_GATE`. A gate that covered the
        # whole plate says so by not naming wells, and the shape of the default dict does not change.
        out["wells"] = wells
    return out


def _gate_wells(raw) -> list:
    """The well ids a narrowed gate counted, as a clean list. Anything unusable is dropped and said.

    Ids are checked for the same reason ``add_event`` checks them: an id that is not a well makes the
    recorded set silently wrong about which cells produced the percentages, and a reader has no way to
    notice. Order is the order given, duplicates removed.
    """
    if raw is None:
        return []
    if isinstance(raw, (str, bytes)) or not hasattr(raw, "__iter__"):
        _logger.warning("the stored gate names %r as its wells, which is not a list of well ids; "
                        "the gate is recorded as covering every well.", raw)
        return []
    # The id's FORMAT is checked, not the plate: a gate is read before (and apart from) the grid it was
    # set on, and checking against the 24-well plate dropped a gate's E1 with a log line, which the next
    # index write made permanent.
    listed = [str(w) for w in raw]
    kept = list(dict.fromkeys(w for w in listed if parse_well_id(w) is not None))
    dropped = [w for w in listed if parse_well_id(w) is None]
    if dropped:
        _logger.warning("the stored gate names %s, which is not a well id; those are dropped "
                        "from its well list.", ", ".join(sorted(set(dropped))))
    return kept


@dataclass
class Experiment:
    """One plate = one experiment. Holds lightweight WellHandles; only the active well is
    materialized into the shared AppState (M2). Persistence (the on-disk index) is M3 — this is in-memory."""
    experiment_id: str
    name: str = ""
    # The experiment_id this one was FORKED from by File ▸ Save As, or None for an original (2026-10-19).
    # A fork is a new record (its own id, so pooling keyed on (experiment_id, well_id, cell_id) cannot
    # merge it with its source) that is NOT independent of its source; this link is how a reader knows.
    # A copy made in Windows Explorer is the same experiment moved or handed over, not a fork.
    derived_from: str | None = None
    wells: dict = field(default_factory=dict)         # well_id -> WellHandle, insertion-ordered
    active_well_id: str | None = None
    plate_meta: dict = field(default_factory=dict)    # plate-default metadata / timeline (later)
    captures: dict = field(default_factory=dict)
    # The plate-wide fluorescence gate: {'threshold', 'quantity', 'selected_only'} (+ 'wells' when it
    # was narrowed). Read it with gate_settings(), write it with set_gate_settings().
    #
    # None means NO GATE HAS EVER BEEN APPLIED, and that is a different fact from "the gate is the
    # default". gate_settings() reports the default either way — that is what the panel opens on — but
    # only a gate that was actually applied is written to disk, so a file that names a threshold means
    # somebody set it. Storing the default here instead would make every experiment.json assert a
    # method nobody used, which is exactly what it did until 2026-07-29.
    gate: dict | None = None
    # The experiment's TIME COURSE: numbered days anchored to real dates, and the events that
    # happened on them (see raman.session.timeline). Plate-level like the gate, and for the same
    # reason: "Day 5, wells A1/A3/A5 harvested" is a statement about the plate, not a parameter to
    # type into a well. Ask it what day a well is on rather than reading the plate's last day —
    # a harvested well stopped accumulating time course when it left.
    timeline: "Timeline" = field(default_factory=Timeline)
    # Each SLIDE's whole session kept in the experiment: {capture_id: {"file": abs path to
    # slides/<capture_id>.zip, "saved": iso, "bf_name", "bf_source", "wells": [...]}}. Written by the
    # floppy (raman.app.slide_files), listed on the Experiment page with Open Slide.
    slides: dict = field(default_factory=dict)
    # Where this experiment lives on disk (the .rexp folder), or None for an unsaved/in-memory one.
    # Set by experiment_store on create/load. Not serialised — the folder is WHERE it is, not data.
    folder: str | None = None
    # The well grid this plate is drawn and named on (raman.session.plate_layout). 4 x 6 unless asked:
    # that is what an index with no grid means, so code that never asked for one behaves as it always
    # did. File ▸ New Experiment asks for NEW_EXPERIMENT_LAYOUT. Change it with change_layout(), which
    # refuses to leave out a well that holds anything.
    layout: PlateLayout = DEFAULT_LAYOUT

    def add_well(self, handle: "WellHandle") -> "WellHandle":
        if not self.layout.contains(handle.well_id):
            raise ValueError(_not_on_this_plate(handle.well_id, self.layout))
        if handle.well_id in self.wells:
            raise ValueError(f"well {handle.well_id!r} already present")
        self.wells[handle.well_id] = handle
        return handle

    def well(self, well_id: str) -> "WellHandle":
        return self.wells[well_id]

    def set_active(self, well_id: str) -> None:
        if well_id not in self.wells:
            raise ValueError(f"cannot activate unknown well {well_id!r}")
        self.active_well_id = well_id

    @property
    def active(self) -> "WellHandle | None":
        return self.wells.get(self.active_well_id) if self.active_well_id else None

    # ---- metadata entry (the cascade: plate default → per-well override) -----------------------
    def ensure_well(self, well_id: str) -> "WellHandle":
        """Return the handle for ``well_id``, creating an empty one if absent — so metadata can be set on
        a not-yet-acquired well (that is how an empty well becomes 'configured'). Validates the id."""
        if not self.layout.contains(well_id):
            raise ValueError(_not_on_this_plate(well_id, self.layout))
        h = self.wells.get(well_id)
        if h is None:
            h = WellHandle(well_id=well_id)
            self.wells[well_id] = h
        return h

    def resolve_field(self, well_id: str, key: str):
        """Cascade lookup for one field: a well override beats the plate default (most-specific wins).
        Returns ``(value, source)`` with source ``'well'`` / ``'plate'`` / ``''``.

        There used to be a middle tier — named well-GROUPS between the plate and the well. It was
        removed on operator request 2026-07-27: painting parameters across wells and editing a
        multi-well selection together cover what groups were for, and a three-tier cascade the
        operator could not describe is worse than a two-tier one they can. Two tiers is also the
        whole of what the interface now offers: This Well, or All Wells.
        """
        h = self.wells.get(well_id)
        wm = h.metadata if (h is not None and h.metadata) else {}
        if key in wm:
            return wm[key], "well"
        if key in self.plate_meta:
            return self.plate_meta[key], "plate"
        return None, ""

    def set_field(self, well_id: str, key: str, value, scope: str = "well") -> None:
        """Write ``key=value`` at the given cascade ``scope`` (``'well'`` or ``'plate'``). An empty/None
        value CLEARS the field at that scope (a field can be un-set). Updates the well's derived status.
        ``scope='plate'`` sets a plate default that cascades to every well without its own override.
        (Group-scope writes go through :meth:`set_group_field`.)"""
        if scope == "plate":
            if value in (None, ""):
                self.plate_meta.pop(key, None)
            else:
                self.plate_meta[key] = value
            return
        h = self.ensure_well(well_id)
        if value in (None, ""):
            h.metadata.pop(key, None)
        else:
            h.metadata[key] = value
        h.status = well_status(h)

    def well_status_of(self, well_id: str) -> str:
        """Derived status: the same content ladder as :func:`well_status` — 'acquired' / 'imaged'
        from what the well HOLDS, 'configured' from its own metadata. Plate defaults are a background
        default, NOT per-well configuration, so they do not make a well 'configured'."""
        h = self.wells.get(well_id)
        if h is not None and (h.bundle_path or h.source):
            return well_status(h)                 # the content rungs are decided by the handle alone
        if h is not None and h.metadata:
            return "configured"
        return "empty"

    # ---- the cross-well fluorescence gate ------------------------------------------------------
    def gate_settings(self) -> dict:
        """The plate-wide gate, as a complete ``{'threshold', 'quantity', 'selected_only'}`` dict.

        A fresh dict every call, so a caller cannot mutate the experiment's gate by editing what it
        was handed — a gate changed without going through :meth:`set_gate_settings` would never be
        reported as an unsaved change, and would be written or not depending on what else happened.
        """
        return normalize_gate(self.gate)

    def gate_is_set(self) -> bool:
        """Has a gate ever been APPLIED to this experiment?

        Not "is the gate the default": those are different facts and only this one can be read off the
        stored value. It is what decides whether the gate is written to the index at all, so a file
        that names a threshold means an operator applied it.
        """
        return self.gate is not None

    def set_gate_settings(self, *, threshold=None, quantity=None, selected_only=None,
                          wells=None) -> bool:
        """Write the gate and report **whether it actually changed**.

        ``None`` for a field means "leave that one as it is", so a caller can move the threshold
        without restating which quantity it is measured on. ``threshold=0.0`` and
        ``selected_only=False`` are real values and are applied — the check is ``is not None``, not
        truthiness.

        The return value is what drives unsaved-change tracking: a gate is re-applied to the widgets
        every time the panel is shown or an experiment is opened, and marking the experiment dirty
        for a value that did not move would rewrite the index on every visit and report changes the
        operator never made.

        The quantity is stored **beside** the threshold because it is part of the same claim: 1500 on
        corrected fluorescence and 1500 on raw fluorescence are different cuts through different
        numbers, and a percent-positive figure cannot be reproduced from the threshold alone.

        ``wells`` is the third part of that claim and is treated the same way: an empty list means the
        gate covered every well, which is what an untouched "Selected wells only" means, so passing
        ``[]`` CLEARS a previously recorded set rather than leaving a stale one attached to a gate
        that is no longer narrowed.

        The FIRST application of any gate reports ``True`` even when every field matches the default,
        because the experiment moved from "no gate applied" to "this gate applied", and that is a
        change to the durable record whether or not the numbers moved.
        """
        current = self.gate_settings()
        incoming = dict(current)
        if threshold is not None:
            incoming["threshold"] = threshold
        if quantity is not None:
            incoming["quantity"] = quantity
        if selected_only is not None:
            incoming["selected_only"] = selected_only
        if wells is not None:
            incoming["wells"] = wells
        updated = normalize_gate(incoming)
        was_unset = self.gate is None
        self.gate = updated
        return was_unset or updated != current


# ---- changing the grid ----------------------------------------------------------------------------

class LayoutRefused(ValueError):
    """A grid change that would leave out wells holding something. ``wells`` names them, in reading order."""

    def __init__(self, message: str, wells: list):
        super().__init__(message)
        self.wells = list(wells)


def wells_holding_data_outside(exp: "Experiment", layout: PlateLayout) -> dict:
    """``{well_id: [what it holds, …]}`` for every well outside ``layout`` that holds anything, in reading
    order. A well entry with nothing in it is not listed: it has nothing to lose.

    Everything the experiment records against a well id is looked at, because a well left outside the grid
    is a well whose record the plate can no longer show — and whose id is no longer valid when the index
    is read back (:func:`raman.session.experiment_store.load_experiment` checks every id against the grid).
    """
    import os
    held: dict = {}

    def note(wid, what):
        wid = str(wid)
        if layout.contains(wid):
            return
        whats = held.setdefault(wid, [])
        if what not in whats:
            whats.append(what)

    for wid, h in exp.wells.items():
        if h.bundle_path:
            note(wid, "a saved well")
        if h.source:
            note(wid, "images")
        if h.view_path:
            note(wid, "a comparison record")
        if h.metadata:
            note(wid, "parameters")
    if exp.folder:
        where = os.path.join(str(exp.folder), "wells")
        for name in (os.listdir(where) if os.path.isdir(where) else ()):
            stem, ext = os.path.splitext(name)
            if ext.lower() == ".zip" and parse_well_id(stem) is not None:
                note(stem, "a saved well")
    if exp.active_well_id:
        note(exp.active_well_id, "the open well")
    for wid in (exp.gate or {}).get("wells") or ():
        note(wid, "the gate")
    for day in exp.timeline.ordered_days():
        for ev in day.events:
            for wid in ev.wells:
                note(wid, "the time course")
    for rec in (exp.slides or {}).values():
        for wid in (rec or {}).get("wells") or ():
            note(wid, "a slide")
    return {wid: held[wid] for wid in sorted_well_ids(held)}


def change_layout(exp: "Experiment", layout: PlateLayout) -> list:
    """Put ``exp`` on ``layout``, or raise :class:`LayoutRefused` naming the wells it would leave out.

    No well is ever renamed: its id is written into the point lists sent to the WITec (``A3__c62_p0``), and
    the spectra that come back are filed by that tag. So the grid only grows or shrinks around the ids, and
    a shrink past a well that holds anything is refused. Empty well entries outside the new grid are
    dropped (their ids would no longer be valid on this plate), and returned.
    """
    held = wells_holding_data_outside(exp, layout)
    if held:
        named = [f"{wid} ({', '.join(whats)})" for wid, whats in held.items()]
        listed = named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]
        raise LayoutRefused(
            f"This plate cannot change to {layout.describe()}, because {listed} "
            f"{'is' if len(named) == 1 else 'are'} outside it. Wells are never renamed, because their "
            f"names are in the point lists sent to the WITec, so the new grid has to include every well "
            f"that holds something.", list(held))
    dropped = [wid for wid in exp.wells if not layout.contains(wid)]
    for wid in dropped:
        del exp.wells[wid]
    exp.layout = layout
    return dropped


def experiment_meta_dict(exp: "Experiment") -> dict:
    """A JSON-friendly snapshot of an experiment's METADATA only — name + plate defaults + per-well
    overrides + the plate-wide gate — NOT the heavy bundle refs (those are restored from the session on
    load). This is the shape a session round-trip / on-disk index persists (the M3 seam; see the
    plate-architecture design §6).

    The gate travels with the metadata rather than with a well because it is plate-wide, and because it
    is a scientific claim: a percent-positive figure written down from the Gate and Counts table can
    only be reproduced if the threshold AND the quantity it was set on come back with the experiment.

    It is written only when a gate was actually APPLIED (:meth:`Experiment.gate_is_set`). A snapshot
    of an experiment whose Gate and Counts tab was never opened says nothing about a gate, because
    there is nothing to say — writing the shipped default there would put a method in the record that
    nobody used, and no reader could tell it from a threshold the operator chose.

    So does the TIME COURSE, and for a stronger version of the same reason: without it a well
    harvested on Day 5 is indistinguishable from one that ran to Day 9, and the age attached to every
    spectrum in that well is wrong.
    """
    out = {
        "name": exp.name,
        "plate_meta": dict(exp.plate_meta),
        "wells": {wid: dict(h.metadata) for wid, h in exp.wells.items() if h.metadata},
        "timeline": timeline_to_dict(exp.timeline),
    }
    if exp.gate_is_set():
        out["gate"] = exp.gate_settings()
    # The grid, by the index's rule: written only when it is not 4 x 6, so a snapshot without one means
    # the 24-well plate, which is what every snapshot written before grids existed was made on.
    plate = layout_to_dict(exp.layout)
    if plate is not None:
        out["plate"] = plate
    return out


def apply_experiment_meta(exp: "Experiment", d: dict) -> "Experiment":
    """Re-hydrate an experiment's metadata from :func:`experiment_meta_dict` output, IN PLACE. Existing
    bundle refs are preserved (they come from the session, not this dict); only the name, plate defaults,
    per-well metadata and the plate-wide gate are applied, and each touched well's derived status is
    refreshed.

    The gate is restored UNCONDITIONALLY, ahead of the empty-payload return, and that placement is the
    point: ``if d.get("gate"):`` would not mean "restore the gate", it would mean "keep whatever gate
    this container already had" — and since a threshold of ``0.0`` makes the whole dict no less present
    but any truthiness test on the value itself false, the falsy-but-real case is exactly the one that
    would carry a stale gate forward. A payload with no gate in it restores NO GATE, which is a state
    of its own: the container opens on the default like an experiment that never had one, and the
    previous container's threshold is gone either way. The assignment happens on both branches, so the
    carry-forward bug cannot come back through the absent case.
    """
    stored = (d or {}).get("gate")
    exp.gate = None if stored is None else normalize_gate(stored)
    # Restored UNCONDITIONALLY for the same reason as the gate above, and with a sharper edge: a
    # payload with no time course means THIS experiment has none, and carrying the previous
    # container's days forward would attach one plate's harvest days to another plate's wells.
    exp.timeline = timeline_from_dict((d or {}).get("timeline"))
    if not d:
        return exp                       # nothing held: the container keeps the grid it was made on
    # A payload with no grid was written on the 24-well plate (it predates grids, or it IS 4 x 6), so it
    # restores 4 x 6 — never the container's own grid, which may not hold the wells it names. Assigned
    # rather than changed: the wells it names are applied below, and each is checked against it there.
    exp.layout = layout_from_dict(d.get("plate"))
    if d.get("name"):
        exp.name = d["name"]
    exp.plate_meta = dict(d.get("plate_meta") or {})
    # Named well-groups were removed 2026-07-27. An index written before that may still carry some,
    # and their values will no longer cascade to their member wells — so a NON-EMPTY one is reported
    # rather than dropped in silence, which would change resolved metadata with no trace.
    stale = {n: g for n, g in (d.get("groups") or {}).items() if (g or {}).get("metadata")}
    if stale:
        _logger.warning(
            "this experiment carries %d named well-group(s) with values (%s). Groups were removed; "
            "those values no longer apply to their member wells. Re-enter them on the wells "
            "themselves, or as a plate default.", len(stale), ", ".join(sorted(stale)))
    for wid, meta in (d.get("wells") or {}).items():
        h = exp.ensure_well(wid)
        h.metadata = dict(meta or {})
        h.status = well_status(h)
    return exp


def new_experiment(name: str = "", experiment_id: str | None = None,
                   layout: "PlateLayout | None" = None) -> "Experiment":
    """Create an empty experiment with a stable ``experiment_id`` (minted if not supplied — inject it in
    tests for determinism), on ``layout`` (4 x 6 when not given)."""
    return Experiment(experiment_id=experiment_id or _uuid.uuid4().hex, name=name,
                      layout=layout or DEFAULT_LAYOUT)


def import_legacy_session(bundle_path: str, well_id: str = "A1",
                          experiment_id: str | None = None, name: str = "",
                          has_spectra: "bool | None" = None,
                          layout: "PlateLayout | None" = None) -> "Experiment":
    """Wrap an existing single-session bundle (.zip) as a 1-well experiment. M1 records the bundle
    reference + identity ONLY — it does not open the bundle (materialization is M2, via the existing
    load path).

    ``has_spectra`` is what the caller found in the bundle (``experiment_store.bundle_has_spectra``). Left
    None, the well reads 'acquired', the historical reading of "a bundle is present"; but a session that
    holds images and no Raman then painted green "Raman Acquired" (measured 2026-10-02 on Herb's reopened
    A1 session), so the app passes what the manifest says and an image-only session reads 'imaged'."""
    e = new_experiment(name=name or "Imported experiment", experiment_id=experiment_id, layout=layout)
    handle = WellHandle(well_id=well_id, bundle_path=bundle_path)
    handle.has_spectra = has_spectra
    handle.status = well_status(handle)               # 'imaged' with no Raman, else 'acquired'
    e.add_well(handle)
    e.set_active(well_id)
    return e


# Default bound on how long the swap will wait for an in-flight save to settle before ABORTING (never
# swap into a half-written well). Generous — a real save of Herb's ~1.6 GB session is seconds, not
# tens of seconds; the point of the bound is to fail visibly rather than hang forever.
SWAP_SAVE_TIMEOUT_S = 30.0


def swap_active(exp: "Experiment", well_id: str, driver, *,
                save_timeout_s: float = SWAP_SAVE_TIMEOUT_S) -> "dict | None":
    """Switch the active well to ``well_id`` by reusing the single-session load path in place, WITHOUT
    contaminating the destination well. Pure orchestration over an injected ``driver`` protocol so the
    call-order + the two contamination guards are unit-testable with no Qt (the real adapter is
    :class:`raman.app.well_swap.WellSwapDriver`).

    Ordered protocol contract:
      1. ``is_saving()`` — if a save is mid-flight, ``wait_for_save(timeout)`` PUMPS the event loop
         until it settles; a timeout ABORTS (returns ``None``, active unchanged) — never swap into a
         half-written well (C7). This comes FIRST so the dirty flag read next is the truth rather than
         a value the in-flight save has not had the chance to clear yet.
      2. ``is_dirty()`` — if the current well has unsaved edits, ``confirm()``; a decline ABORTS
         (returns ``None``, active well unchanged).
      3. ``quiesce_workers()`` — cancel in-flight compute so a stale worker can't apply well-A's
         result onto well-B (C3).
      4. ``capture()`` — snapshot the OUTGOING well's transient Explore state; stored on its
         ``WellHandle`` (C2).
      5. ``materialize(handle)`` — turn the DESTINATION handle into a live well. The **handle** is
         passed, not a path, because only the handle says which branch applies: load its session
         bundle, or build a fresh well from its image source (a well that has never been saved has no
         path to pass). **Post-condition (BLOCKER-FIX A): the destination well's art is fully built on
         return** (the adapter does ``_load_session_path`` THEN a forced SYNCHRONOUS rebuild, so a
         trailing async band-build cannot wipe the state restored next).
      6. ``restore(snap)`` — re-apply the DESTINATION well's own stored snapshot (or ``None`` if never
         visited), AFTER its art is built.
      7. Advance the active pointer.

    Returns a timing dict ``{"out_ms", "in_ms", "well_id"}`` (swap-out = quiesce+capture, swap-in =
    load+restore; measured apart per C6, where swap-in dominates), or ``None`` if a guard aborted.
    """
    if well_id not in exp.wells:
        raise ValueError(f"cannot swap to unknown well {well_id!r}")
    dest = exp.wells[well_id]
    # ANY well of this experiment is openable, including one that holds nothing yet — opening an empty
    # well is how it GETS something: it becomes active and the workspace is cleared for it, so the
    # bright field loaded next belongs to that well. Refusing here left the operator selecting an empty
    # well, switching to Targeting Setup, and seeing the PREVIOUS well's images with no way to build the
    # new one. The driver decides what "materialize" means for each case (bundle / images / clean).

    # 0. A destination whose file is not on this PC (a partly copied experiment, an unplugged drive) is
    #    refused BEFORE anything is asked, quiesced or captured, so the open well stays exactly as it was.
    #    Optional in the protocol: a driver that cannot tell swaps as it always did.
    missing = getattr(driver, "missing_input", None)
    gone = missing(dest) if callable(missing) else None
    if gone:
        from raman.session.shared_capture import MissingInputError
        raise MissingInputError(
            f"Its file {gone} is not on this PC. If this experiment was copied, copy that file back into "
            f"the experiment folder and open the well again.")

    # 1. Block on an in-flight save (pumped, non-blocking); a timeout aborts the swap. FIRST, because
    #    the dirty flag is only cleared when that save's own callback lands: asked before the wait, it
    #    reports work the app is at that moment writing to disk as unsaved, and the operator is warned
    #    about a save they just asked for (measured 2026-09-28 — the symptom Herb reported, reproduced
    #    by clicking a well the instant Save As returned). After the wait the flag is the truth.
    if driver.is_saving() and not driver.wait_for_save(save_timeout_s):
        return None

    # 2. Dirty guard — a decline leaves the active well untouched.
    if driver.is_dirty() and not driver.confirm():
        return None

    # 3+4. SWAP-OUT: quiesce workers, then snapshot the outgoing well onto its own handle.
    _t_out = _time.perf_counter()
    driver.quiesce_workers()
    current = exp.active
    if current is not None:
        current.handle_transient = driver.capture()
    out_ms = (_time.perf_counter() - _t_out) * 1000.0

    # 5+6. SWAP-IN: materialize the destination (art fully built on return), then restore ITS snapshot.
    _t_in = _time.perf_counter()
    driver.materialize(dest)
    driver.restore(dest.handle_transient)
    in_ms = (_time.perf_counter() - _t_in) * 1000.0

    # 7. Commit the active pointer only after a clean materialize+restore.
    exp.set_active(well_id)
    return {"out_ms": out_ms, "in_ms": in_ms, "well_id": well_id}


def open_slide(exp: "Experiment", slide_path: str, driver, *,
               save_timeout_s: float = SWAP_SAVE_TIMEOUT_S) -> "dict | None":
    """Open a slide's whole session (``slides/<capture id>.zip``) in place of whatever is on screen, and
    leave NO well active: the slide is not a well, so the floppy then treats it as a slide again.

    The same ordered protocol as :func:`swap_active` — dirty guard, wait for a save, quiesce workers,
    snapshot the outgoing well — and the same load (``driver.materialize`` of a handle holding the
    slide's file, which goes through the ordinary session loader: every kept file the slide references
    is size- and SHA-256-verified BEFORE anything is loaded, and a missing or altered one raises
    ``SharedCaptureError`` with nothing changed). Returns ``{"out_ms", "in_ms", "slide"}``, or ``None``
    if a guard aborted (the active well is then unchanged)."""
    from types import SimpleNamespace
    if driver.is_saving() and not driver.wait_for_save(save_timeout_s):
        return None                # the save first, then the guard — see swap_active's step 1
    if driver.is_dirty() and not driver.confirm():
        return None
    _t_out = _time.perf_counter()
    driver.quiesce_workers()
    current = exp.active
    if current is not None:
        current.handle_transient = driver.capture()
    out_ms = (_time.perf_counter() - _t_out) * 1000.0
    _t_in = _time.perf_counter()
    driver.materialize(SimpleNamespace(bundle_path=str(slide_path), source=None,
                                       handle_transient=None))
    driver.restore(None)
    in_ms = (_time.perf_counter() - _t_in) * 1000.0
    exp.active_well_id = None
    return {"out_ms": out_ms, "in_ms": in_ms, "slide": str(slide_path)}
