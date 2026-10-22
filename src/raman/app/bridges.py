"""bridges.py — typed facades over the two cross-window bridge dicts (roadmap E12).

The Explore window is decoupled from Targeting/Results/Analysis by two untyped dicts:
``_explore_ops`` (an op-registry) and ``_targeting_shared`` (the shared :class:`app_state.AppState`
+ cross-panel callbacks). These facades wrap the underlying dict and centralize each op's *correct*
fallback in one place — so an op/callback called before its producing window is built degrades to a
well-typed empty value ONCE, instead of a scattered ``.get(name, lambda: None)()`` at every call
site. Window builders (E13) take these typed objects in their constructor. Additive: the dicts keep
working; consumers migrate one at a time.

Grounded in the verified bridge map (workflow ``e12-bridge-map``): both dicts are created once and
never reassigned; ``_explore_ops`` registers 7 ops atomically at the end of the Explore builder;
``_targeting_shared["state"]`` is the shared AppState by identity + 5 optional callbacks.
"""
from __future__ import annotations


class ExploreDataSource:
    """Typed view of the Explore op-registry (``_explore_ops``).

    Data ops return the current value, or their established "not built yet" fallback (``get_art`` →
    ``None``; ``get_groups`` → ``{}``; ``band_means`` → ``(None, None)``; ``get_point_spectra`` /
    ``get_gate_group`` → ``None``) when the Explore window isn't built yet; command ops (``autobuild``,
    ``set_selection``) no-op. Holds the live ops dict, so a call always dispatches to whatever is
    currently registered. The fallbacks match the exact per-call-site lambdas they replace, so
    consumers migrate 1:1 (the null-art sinks that motivated this are already safe: ``get_art``'s
    ``None`` is consumed via ``RamanDataset.from_art`` / ``… or {}``)."""

    def __init__(self, ops):
        self._ops = ops        # the _explore_ops dict (populated at the end of the Explore builder)

    # --- data ops ---
    def add_art_rebuilt_listener(self, cb):
        """Register ``cb`` to be called after the Explore art is (re)built — for UIs that read
        ``get_raw_art``/``get_art`` and must refresh once an async build lands (e.g. the rounds table).
        Stored in the shared ops dict, so it works regardless of the explore/targeting build order and
        even before the Explore window's ``open()`` has populated the rest of the registry."""
        self._ops.setdefault("art_rebuilt_listeners", []).append(cb)

    def get_raw_art(self):
        """The UNFILTERED Explore ``art`` — every acquisition round present, before the round-view
        filter. For the rounds table and the round banners, which must reflect the whole dataset (an
        excluded round must still appear, and a "2 of 3" subset must not read as "all combined").
        Same object as :meth:`get_art` unless a strict round-subset is being viewed. Falls back to the
        filtered art before the first build."""
        op = self._ops.get("get_raw_art")
        if op is not None:
            return op()
        return self.get_art()

    def get_art(self):
        """The live Explore ``art`` (a RamanDataset, same object), or ``None`` before the Explore
        window is built (callers handle None via ``RamanDataset.from_art`` / ``… or {}``)."""
        op = self._ops.get("get_art")
        return op() if op is not None else None

    def art_is_current(self):
        """Was the analysis built from the well now on screen? True when the op is not published (a stand-in
        source), so callers behave as before there."""
        op = self._ops.get("art_is_current")
        return True if op is None else bool(op())

    def get_groups(self):
        """A copy of the current ``{cid: group name}`` map; ``{}`` when unbuilt."""
        op = self._ops.get("get_groups")
        return op() if op is not None else {}

    def band_means(self):
        """``(band_a, band_b)`` per-cell window means, or ``(None, None)`` when spectra are empty /
        the window isn't built (a genuine data state the callers already unpack)."""
        op = self._ops.get("band_means")
        return op() if op is not None else (None, None)

    def get_point_spectra(self):
        """``{cell_id: {sub_idx: spectrum}}`` or ``None`` (no banded results imported)."""
        op = self._ops.get("get_point_spectra")
        return op() if op is not None else None

    def get_gate_group(self):
        """``{cell_id: gate label}`` or ``None``. (Dormant — no live bridge consumer today; kept for
        the typed surface / future consolidation of the ctx.gate_group channel.)"""
        op = self._ops.get("get_gate_group")
        return op() if op is not None else None

    def get_acquisition_sessions(self):
        """The well's ``AcquisitionSession`` list (jsonable dicts), or ``[]``. Dates each cell's round,
        which is what turns the per-cell ``round_id`` column into a storage-time variable. ``[]`` — a
        legacy single-round well, or the Explore window not yet built — correctly means "no dated
        rounds", so no storage-time variable is offered."""
        op = self._ops.get("get_acquisition_sessions")
        return op() if op is not None else []

    # --- command ops (legitimately absent until the Explore window is built) ---
    def autobuild(self, sync=False):
        op = self._ops.get("autobuild")
        if op is not None:
            op(sync=sync)

    def set_selection(self, ids):
        op = self._ops.get("set_selection")
        if op is not None:
            op(ids)


class TargetingBridge:
    """Typed view of the Targeting/Explore/Results shared bridge (``_targeting_shared``): the shared
    :class:`app_state.AppState` (exposed by identity) plus the optional cross-panel callbacks (each
    published by its own builder, so genuinely optional until that builder has run)."""

    def __init__(self, shared):
        self._shared = shared

    @property
    def state(self):
        """The published AppState — the SAME live object (never a snapshot), or ``None`` before
        Targeting Setup is built."""
        return self._shared.get("state")

    def _call(self, name, *args):
        cb = self._shared.get(name)
        return cb(*args) if callable(cb) else None

    def reapply_orient(self):
        return self._call("reapply_orient")

    def show_nucleus_points(self, disp=None):
        return self._call("show_nucleus_points", disp)

    def export_targets(self):
        """Run the Targeting-side gated export; ``None`` if the callback isn't published yet (the
        caller then shows an 'open Targeting Setup once' message)."""
        return self._call("export_targets")

    def refresh_export_preview(self):
        """Ask Targeting Setup to re-render its export preview after an Explore-side gate change;
        no-op if Targeting Setup isn't built yet."""
        return self._call("refresh_export_preview")

    def mark_dirty(self):
        """Flag the session as having unsaved changes, from an EXPLORE-side edit that never touches
        the shared state (naming a group, saving/deleting a t-SNE animation) so the whole-value
        AppState hook can't see it. No-op until Targeting Setup has published the callback."""
        return self._call("mark_dirty")

    def reapply_explore_orient(self):
        return self._call("reapply_explore_orient")

    def reapply_results_orient(self):
        return self._call("reapply_results_orient")
