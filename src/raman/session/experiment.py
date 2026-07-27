"""experiment.py — the Experiment/Well container that sits ABOVE the single-session AppState. Pure data,
no Qt, no session_io. A WellHandle is LIGHTWEIGHT: metadata + an on-disk bundle reference + status — never
bf_img/labels/FL arrays. Only the active well is materialized into the shared AppState (M2); this module
just holds the plate map. See specs/2026-07-20-phase1-container-design-decisions.md.
"""
from __future__ import annotations

import time as _time
import uuid as _uuid
from dataclasses import dataclass, field

PLATE_ROWS = "ABCD"           # 24-well plate: rows A-D
PLATE_COLS = range(1, 7)      # cols 1-6


def plate_well_ids() -> list[str]:
    """The 24 well ids of a 24-well plate, row-major: A1..A6, B1..B6, C1..C6, D1..D6."""
    return [f"{r}{c}" for r in PLATE_ROWS for c in PLATE_COLS]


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


@dataclass
class Experiment:
    """A 24-well plate = one experiment. Holds lightweight WellHandles; only the active well is
    materialized into the shared AppState (M2). Persistence (the on-disk index) is M3 — this is in-memory."""
    experiment_id: str
    name: str = ""
    wells: dict = field(default_factory=dict)         # well_id -> WellHandle, insertion-ordered
    active_well_id: str | None = None
    plate_meta: dict = field(default_factory=dict)    # plate-default metadata / timeline (later)
    groups: dict = field(default_factory=dict)        # name -> {"wells":[id...], "metadata":{...}} — a
                                                      # MIDDLE cascade tier (plate < group < well); a group
                                                      # is a reusable named set of wells (treatment/control)
    # Shared multi-well image acquisitions: capture_id -> {"bf", "fl", "um_per_px", "acquired_at", ...}.
    # One capture = ONE exposure over N wells, which is what makes those wells' fluorescence comparable
    # by construction; wells reference a capture through a {"kind": "crop"} source. See design §9.
    captures: dict = field(default_factory=dict)
    # Where this experiment lives on disk (the .rexp folder), or None for an unsaved/in-memory one.
    # Set by experiment_store on create/load. Not serialised — the folder is WHERE it is, not data.
    folder: str | None = None

    def add_well(self, handle: "WellHandle") -> "WellHandle":
        if handle.well_id not in set(plate_well_ids()):
            raise ValueError(f"{handle.well_id!r} is not a 24-well plate id (A1..D6)")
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
        if well_id not in set(plate_well_ids()):
            raise ValueError(f"{well_id!r} is not a 24-well plate id (A1..D6)")
        h = self.wells.get(well_id)
        if h is None:
            h = WellHandle(well_id=well_id)
            self.wells[well_id] = h
        return h

    def resolve_field(self, well_id: str, key: str):
        """Cascade lookup for one field: a well override beats a named-GROUP value beats the plate default
        (most-specific wins, like CSS). Among multiple groups containing the well, the LAST-DEFINED group
        that sets the field wins — a documented precedence (later groups are treated as more specific).
        Returns ``(value, source)`` with source ``'well'`` / ``'group:<name>'`` / ``'plate'`` / ``''``."""
        h = self.wells.get(well_id)
        wm = h.metadata if (h is not None and h.metadata) else {}
        if key in wm:
            return wm[key], "well"
        for gname in reversed(list(self.groups)):          # last-defined group wins
            g = self.groups[gname]
            if well_id in (g.get("wells") or []) and key in (g.get("metadata") or {}):
                return g["metadata"][key], f"group:{gname}"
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

    # ---- named well-groups (the middle cascade tier: plate < group < well) --------------------
    def add_group(self, name: str, wells) -> dict:
        """Create (or replace the MEMBERSHIP of) a named well-group — a reusable set of wells that share a
        condition (a treatment group, a control set). Validates the ids; de-dupes, preserving order."""
        wells = list(wells)
        valid = set(plate_well_ids())
        for w in wells:
            if w not in valid:
                raise ValueError(f"{w!r} is not a 24-well plate id (A1..D6)")
        g = self.groups.get(name)
        if g is None:
            g = {"wells": [], "metadata": {}}
            self.groups[name] = g
        g["wells"] = list(dict.fromkeys(wells))
        return g

    def set_group_field(self, name: str, key: str, value) -> None:
        """Set/clear a field on a named group — it cascades to every member without its own override."""
        g = self.groups.get(name)
        if g is None:
            raise ValueError(f"unknown group {name!r}")
        meta = g.setdefault("metadata", {})
        if value in (None, ""):
            meta.pop(key, None)
        else:
            meta[key] = value

    def remove_group(self, name: str) -> None:
        """Delete a named group; its members simply lose the group tier (own overrides / plate stay)."""
        self.groups.pop(name, None)

    def groups_of_well(self, well_id: str) -> list:
        """Names of the groups containing ``well_id`` (definition order)."""
        return [n for n, g in self.groups.items() if well_id in (g.get("wells") or [])]

    def well_status_of(self, well_id: str) -> str:
        """Derived status accounting for group membership. Same content-derived ladder as
        :func:`well_status` — 'acquired' / 'imaged' from what the well HOLDS — except that belonging
        to a named group also counts as 'configured'. (Plate defaults are a background default, NOT
        per-well configuration, so they do not count.)"""
        h = self.wells.get(well_id)
        if h is not None and (h.bundle_path or h.source):
            return well_status(h)                 # the content rungs are decided by the handle alone
        if (h is not None and h.metadata) or self.groups_of_well(well_id):
            return "configured"
        return "empty"


def experiment_meta_dict(exp: "Experiment") -> dict:
    """A JSON-friendly snapshot of an experiment's METADATA only — name + plate defaults + per-well
    overrides — NOT the heavy bundle refs (those are restored from the session on load). This is the shape
    a session round-trip / on-disk index persists (the M3 seam; see the plate-architecture design §6)."""
    return {
        "name": exp.name,
        "plate_meta": dict(exp.plate_meta),
        "wells": {wid: dict(h.metadata) for wid, h in exp.wells.items() if h.metadata},
        "groups": {n: {"wells": list(g.get("wells") or []), "metadata": dict(g.get("metadata") or {})}
                   for n, g in exp.groups.items()},
    }


def apply_experiment_meta(exp: "Experiment", d: dict) -> "Experiment":
    """Re-hydrate an experiment's metadata from :func:`experiment_meta_dict` output, IN PLACE. Existing
    bundle refs are preserved (they come from the session, not this dict); only the name, plate defaults,
    and per-well metadata are applied, and each touched well's derived status is refreshed."""
    if not d:
        return exp
    if d.get("name"):
        exp.name = d["name"]
    exp.plate_meta = dict(d.get("plate_meta") or {})
    exp.groups = {n: {"wells": list((g or {}).get("wells") or []),
                      "metadata": dict((g or {}).get("metadata") or {})}
                  for n, g in (d.get("groups") or {}).items()}
    for wid, meta in (d.get("wells") or {}).items():
        h = exp.ensure_well(wid)
        h.metadata = dict(meta or {})
        h.status = well_status(h)
    return exp


def new_experiment(name: str = "", experiment_id: str | None = None) -> "Experiment":
    """Create an empty experiment with a stable ``experiment_id`` (minted if not supplied — inject it in
    tests for determinism)."""
    return Experiment(experiment_id=experiment_id or _uuid.uuid4().hex, name=name)


def import_legacy_session(bundle_path: str, well_id: str = "A1",
                          experiment_id: str | None = None, name: str = "") -> "Experiment":
    """Wrap an existing single-session bundle (.zip) as a 1-well experiment. M1 records the bundle
    reference + identity ONLY — it does not open the bundle (materialization is M2, via the existing
    load path). A legacy session already IS a complete well, so status is 'acquired'."""
    e = new_experiment(name=name or "Imported experiment", experiment_id=experiment_id)
    handle = WellHandle(well_id=well_id, bundle_path=bundle_path)
    handle.status = well_status(handle)               # 'acquired' — a bundle is present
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
      1. ``is_dirty()`` — if the current well has unsaved edits, ``confirm()``; a decline ABORTS
         (returns ``None``, active well unchanged).
      2. ``is_saving()`` — if a save is mid-flight, ``wait_for_save(timeout)`` PUMPS the event loop
         until it settles; a timeout ABORTS (returns ``None``, active unchanged) — never swap into a
         half-written well (C7).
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

    # 1. Dirty guard — a decline leaves the active well untouched.
    if driver.is_dirty() and not driver.confirm():
        return None

    # 2. Block on an in-flight save (pumped, non-blocking); a timeout aborts the swap.
    if driver.is_saving() and not driver.wait_for_save(save_timeout_s):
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
