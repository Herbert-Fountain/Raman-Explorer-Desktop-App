"""app_state.py — typed application state (roadmap E11), migrated concern-by-concern.

Slice 1 = DisplayState. Each concern is a dataclass with to_dict/from_dict so it round-trips
through the session manifest; nested module-backed dicts (layer_display, scale_bar) delegate to
their existing sanitize() helpers. AppState is the aggregate; later slices add fl / analysis /
image / segmentation concerns and a dict-view shim so the legacy ``_state["..."]`` accesses keep
working during the migration.
"""
from __future__ import annotations

from collections.abc import MutableMapping
from contextlib import contextmanager
from dataclasses import dataclass, field

from raman.core import landmarks as _lmk
from raman.core import layer_display as _ld
from raman.core import scale_bar as _sb


#: Top-level state keys whose WHOLE-VALUE replacement means the saved session changed — the set the
#: unsaved-changes hook (AppState.__setitem__) fires on. Kept in sync with what _save_session persists;
#: excludes derived caches / bookkeeping (which are re-written during navigation and would false-fire)
#: and keys written only during the suppressed load/save windows. Nested in-place mutations of these
#: (e.g. landmarks[i][...], fl['gates'][...]) bypass __setitem__ and are marked explicitly at their
#: handlers. Widget-backed manifest fields (no state key) and Explore-side group edits mark dirty via
#: their own signal / a bridge callback.
SAVABLE_KEYS = frozenset({
    "bf_img", "bf_path", "bf_orig_name", "fl", "landmarks", "avg_cell_diam_px", "mosaic_cells",
    "seg_params",   # the Cellpose settings that produced mosaic_cells; part of the method
    "labels", "nucleus_mask", "nucleus_manual_mask", "nucleus_cell_status", "region_polys",
    "include_polys", "blank_px", "blank_ids", "blank_seq", "layer_display", "scale_bar",
    "stitch",      # persisted only when it carries a "plan" (session_io.write_session_zip), so a
                   # plan-less stitch dict marks the session unsaved and is then not stored. Recorded
                   # here rather than changed: the 2026-09-28 review's probe value was synthetic, so
                   # whether an operator edit can ever produce one is a question for the stitch path.
    "scan_path",   # persisted only while the file it names still exists (targeting_session), and
                   # re-applied on load only if it still parses as a scan.
    "point_list_path", "band_results_npz", "band_results", "bands_exported",
    "bands_collected", "band_npts", "band_timestamps", "band_audit", "measured_ids", "cell_collect_z",
    "last_point_list",   # {"file", "band"} of the round's last export, by name: Export Remaining Targets
                         # names its list after it once a reopen has made point_list_path a temp copy
    "band_accuracy",     # the accuracy setting the focal bands were banded under, the operator's answer to
                         # "Include them anyway?" and the cells the limit held back (2026-10-21): saved so a
                         # reopen re-bands the same cells, and answering marks the session unsaved
    "exported_cell_files", "cells_measured_at_one_focus",   # every coordinate file written (kind, band, set-Z,
                         # cells: export_record) and the cells whose kept spectra are from an all-cells run
    "exported_point_px", "exported_point_seg",   # the planned pixel of every exported point + its
                                                 # segmentation identity (see targeting_session)
    "exported_point_layout",   # HOW each exported cell's points were placed: the A-G rules or the older
                               # spread layout, with parameters + nucleus-layer signature (2026-10-02,
                               # targeting.point_layout). Savable so it round-trips, marks the session
                               # dirty and is cleared with the well it belongs to (well_scoped_keys).
    "group_stats_result", "field_reconstruction_result", "ask_results", "ml_runs", "subtract_background",
    "fit_um_per_px",   # the landmark fit's SCALE (never its registration) — the one number that made
                       # every area in Herb's well A5 4.04x too small by not being saved at all
                       # (2026-09-23). Savable so a fit placed in a well is still the scale its areas
                       # are reported at after the session is closed and reopened, and so placing a fit
                       # marks the session dirty.
    "cell_spectra_figure",   # the Cell Spectra Figure tab's settings (baseline, smoothing, stacking,
                             # crop, annotation marks, the second image). Savable because they are the
                             # figure's METHOD: a figure re-drawn next month from the same session has
                             # to come out of the same processing, and the exported sidecar names these
                             # values as what made the file. Written only through
                             # cell_spectra_figure.restore_settings / read through settings_in.
    "experiment_meta", "view_flip_h", "view_flip_v",
    "view_rot", "tsne_animation", "tsne_gif_store", "acquisition_sessions", "calibration_records",
    "round_backgrounds", "sensor_placement", "collected_band_snapshot",
    "image_layout",    # ONE_WELL / SLIDE / UNANSWERED / None: what the OPERATOR said the bright field
                       # is (raman.session.image_layout). Savable for two reasons — a reopened well
                       # bundle has to know it IS one well without re-deriving that from four invisible
                       # pieces of state (the 2026-09-28 report), and answering the question is an edit
                       # to the session, so it must mark it dirty like any other.
    "slide_regions",   # {well_id: (x, y, w, h)} in PARENT px — the multi-coverslip split. Saved
                       # because Raman acquisition spans sittings: without it, reopening a session
                       # loses the coverslip boxes and re-locks per-coverslip segmentation.
    "slide_region_wells",   # {well_id: {"kind": "circle", cx, cy, r, fit, detector}} in PARENT px —
                            # the SHAPE of each region; absent = rectangle. Saved for the same reason
                            # slide_regions is, and one more: the crop box is DERIVED from the circle
                            # and clipped to the image, so a session that kept the boxes and lost the
                            # circles would judge membership by boxes whose corners are outside every
                            # well. Being here also puts it on the well-reset surface, which is
                            # derived from this set (well_scoped_keys), never hand-listed.
    "crop_origin",     # (x, y) in PARENT px: where this session's image was cut out of the slide it
                       # belongs to — written ONLY when this session's `landmarks` PIXELS were measured
                       # in that parent's frame rather than in this image's own. It is therefore a
                       # CLAIM about the landmarks, not a general record of where the image came from,
                       # and targeting_export's frame interlock reads it as one: an origin stands the
                       # geometric landmark-frame check down, so (0.0, 0.0) means a well AT the
                       # parent's top-left corner and never "no parent".
                       # Exactly one producer makes that claim — capture_split.write_slide_wells,
                       # which re-injects one slide's landmarks shifted into every well's frame — and
                       # targeting_session._restore_landmarks re-establishes it from the bundle
                       # manifest on every session open. The crop swap in well_swap deliberately
                       # writes nothing: its well reset clears the landmarks and the operator then
                       # clicks them on the crop itself, so they are in THIS image's frame and the
                       # interlock has to stay on.
                       # Because the key is SAVED, whatever reads it back out of a bundle
                       # must coerce the list JSON hands it to a tuple again: (45.0, 5.0) does not
                       # equal [45.0, 5.0], so a freshly cut well and the same well reopened would
                       # otherwise hold values that compare unequal.
                       # Savable because nothing else in a well carries it — a crop's shape says
                       # how big the well is, never where it came from — and being savable is also
                       # what puts it in `well_scoped_keys()`, so the well reset clears it: carrying
                       # one well's origin into the next would offset every stage coordinate exported
                       # from that next well by the difference between the two.
})


@dataclass
class DisplayState:
    """The session's "display" block. Backed by the existing layer_display / scale_bar validated
    models for the two nested dicts.

    Named for the block it serialises, NOT for what every field does. The docstring used to read
    "Display-only state: never touches the data or the coordinate math", and that is false:
    `subtract_background` decides whether the mean blank spectrum is subtracted from every cell's
    Raman spectrum, and `explore_window` folds it into the analysis build signature. Everything else
    here really is cosmetic — the flips and the rotation end at `vb.invertX` and a canvas rotation.

    The distinction is not academic. Because the flag lived in a struct labelled display-only, its
    restore was placed inside the display-restore `try`, below thirty-five widget calls that can
    raise, and a cosmetic failure would silently rebuild the analysis with the wrong preprocessing.
    See `TargetingWindow._restore_display_settings`, which now restores it first and separately.
    """
    layer_display: dict = field(default_factory=_ld.default_settings)
    scale_bar: dict = field(default_factory=_sb.default_settings)
    view_flip_h: bool = False
    view_flip_v: bool = False
    view_rot: int = 0
    subtract_background: bool = False      # NOT display-only — see the class docstring

    def to_dict(self) -> dict:
        return {
            "layer_display": _ld.sanitize(self.layer_display),
            "scale_bar": _sb.sanitize(self.scale_bar),
            "view_flip_h": bool(self.view_flip_h),
            "view_flip_v": bool(self.view_flip_v),
            "view_rot": int(self.view_rot) % 360,
            "subtract_background": bool(self.subtract_background),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "DisplayState":
        d = d or {}
        return cls(
            layer_display=_ld.sanitize(d.get("layer_display")),
            scale_bar=_sb.sanitize(d.get("scale_bar")),
            view_flip_h=bool(d.get("view_flip_h", False)),
            view_flip_v=bool(d.get("view_flip_v", False)),
            view_rot=int(d.get("view_rot") or 0) % 360,
            subtract_background=bool(d.get("subtract_background", False)),
        )


def sanitize_gates(gates: dict | None) -> dict:
    """Coerce the nested FL-gate structure to its canonical shape.

    ``{ch_name: {"thresholds": [float, ...],
                 "groups": [{"name": str, "exclude": bool, "target": bool}, ...]}}``

    Well-formed gates (as built in the Gate dialog) pass through unchanged; malformed channel
    entries are dropped and scalar types are coerced, so a hand-edited / schema-drifted session can
    never inject an invalid gate shape."""
    out: dict = {}
    for ch, g in (gates or {}).items():
        if not isinstance(g, dict):
            continue
        thresholds = [float(t) for t in (g.get("thresholds") or [])]
        groups = []
        for grp in (g.get("groups") or []):
            if not isinstance(grp, dict):
                continue
            try:
                _limit = int(grp.get("limit") or 0)      # per-group top-N cap (0 = no cap)
            except (TypeError, ValueError):
                _limit = 0
            groups.append({
                "name": str(grp.get("name", "")),
                "exclude": bool(grp.get("exclude", False)),
                "target": bool(grp.get("target", False)),
                "limit": _limit,
            })
        out[str(ch)] = {"thresholds": thresholds, "groups": groups}
    return out


def _clean_offset(v) -> list:
    """A safe [dx, dy] integer pixel offset from anything (None / bad type / wrong length -> [0, 0]),
    clamped to a sane range so a corrupt session can't shift the FL off into nowhere."""
    try:
        dx, dy = int(v[0]), int(v[1])
    except (TypeError, ValueError, IndexError):
        return [0, 0]
    lim = 100000
    return [max(-lim, min(lim, dx)), max(-lim, min(lim, dy))]


#: How a fluorescence channel's per-cell readouts are measured (only "intensity" is computed today).
_FL_MODES = ("intensity", "object")
#: How a color's file became ONE plane: "plane" = that color's own RGB plane (every new load since
#: schema v4), "max" = the per-pixel max over planes that a schema-v3 session was measured on.
_FL_COLLAPSE_RULES = ("plane", "max")


@dataclass
class FLChannelState:
    """The persisted half of ONE fluorescence color (spec 2026-09-14 §4.2).

    ``cid`` is the color's FIXED id — Blue ``"0"``, Green ``"1"``, Red ``"2"`` — and ``slot`` is always
    derived from it, so a record can never claim one color's id and another color's plane. The runtime
    record ``_state["fl"]["channels"][cid]`` carries more (the plane array, its path, contrast levels,
    the capture-scoped illumination model, a failed-compute ``readout_error``); none of that is
    persisted, so none of it is modelled here. ``collapse`` is part of the method: a v3 session's
    readouts were measured on the per-pixel max of its planes, and re-deriving that color with the plane
    rule would no longer reproduce them."""
    cid: str
    slot: str
    name: str = ""
    mode: str = "intensity"
    rot: int = 0
    # FL-to-BF alignment shift [dx, dy] in full-res pixels for THIS color: applied to its overlay and to
    # its per-cell readout sampling (readouts sample at x - dx), so [0, 0] is a no-op.
    offset: list = field(default_factory=lambda: [0, 0])
    orig_name: str | None = None
    collapse: str = "plane"
    # The operator confirmed placing this colour's file pixel-for-pixel although its canvas differs from the
    # bright field's by more than the automatic 2% (fl_channels.CONFIRMED_CANVAS_TOL; Herb, D1, 2026-10-21).
    canvas_confirmed: bool = False

    def to_dict(self) -> dict:
        out = {
            "cid": str(self.cid),
            "slot": str(self.slot),
            "name": str(self.name or ""),
            "mode": (self.mode if self.mode in _FL_MODES else "intensity"),
            "rot": int(self.rot) % 4,
            "offset": _clean_offset(self.offset),
            "orig_name": (str(self.orig_name) if self.orig_name is not None else None),
            "collapse": (self.collapse if self.collapse in _FL_COLLAPSE_RULES else "plane"),
        }
        if self.canvas_confirmed:                 # written only when given: older records stay byte-identical
            out["canvas_confirmed"] = True
        return out

    @classmethod
    def from_dict(cls, d: dict | None) -> "FLChannelState":
        """Build from a persisted dict, a runtime channel record, or a v4 manifest entry (which names the
        original file ``filename``). Unknown ``mode``/``collapse`` fall back to the defaults and a bad
        rotation/offset to the identity; an id that is not a color, or a ``slot`` that contradicts the
        id, raises ``ValueError`` — guessing a color there would put one stain's data on another."""
        from raman.imaging.fl_slots import SLOT_BY_CID
        d = d or {}
        cid = str(d.get("cid"))
        slot = SLOT_BY_CID.get(cid)
        if slot is None:
            raise ValueError(f"{d.get('cid')!r} is not a fluorescence color id "
                             f"(expected one of {sorted(SLOT_BY_CID)})")
        if d.get("slot") not in (None, slot.key):
            raise ValueError(f"fluorescence color {cid!r} is the {slot.key} row, not {d.get('slot')!r}")
        _orig = d.get("orig_name") if "orig_name" in d else d.get("filename")
        try:
            _rot = int(d.get("rot") or 0) % 4
        except (TypeError, ValueError):
            _rot = 0
        _mode, _collapse = d.get("mode"), d.get("collapse")
        return cls(
            cid=cid, slot=slot.key, name=str(d.get("name") or ""),
            mode=(_mode if _mode in _FL_MODES else "intensity"),
            rot=_rot, offset=_clean_offset(d.get("offset")),
            orig_name=(str(_orig) if _orig is not None else None),
            collapse=(_collapse if _collapse in _FL_COLLAPSE_RULES else "plane"),
            canvas_confirmed=(d.get("canvas_confirmed") is True),
        )


@dataclass
class FLState:
    """Persisted fluorescence concern (session schema v4): one :class:`FLChannelState` per color the
    session holds — loaded, or metadata-only when its file could not be read — plus the cid-keyed gates
    and ``gate_channel``, the ONE color whose gate WITEC targeting uses (spec 2026-09-14 decision 3).

    ``gate_channel`` names a color that HAS a gate or is None, on the way in and on the way out: a
    pointer to a gate that does not exist must never be able to select cells for the laser.

    The runtime ``_state["fl"]`` dict (``new_state_dict``) also carries ``readout_flatfield`` — per-color
    provenance recorded when readouts are computed — which the session save writes into each color's
    manifest entry rather than through this class."""
    channels: dict = field(default_factory=dict)        # cid -> FLChannelState
    gates: dict = field(default_factory=dict)
    gate_channel: str | None = None

    def to_dict(self) -> dict:
        gates = sanitize_gates(self.gates)
        chans = {}
        for ch in (self.channels or {}).values():
            st = ch if isinstance(ch, FLChannelState) else FLChannelState.from_dict(ch)
            chans[st.cid] = st.to_dict()
        gc = self.gate_channel
        return {
            "channels": {c: chans[c] for c in sorted(chans)},
            "gates": gates,
            "gate_channel": (str(gc) if gc is not None and str(gc) in gates else None),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "FLState":
        d = d or {}
        raw = d.get("channels") or {}
        pairs = raw.items() if isinstance(raw, dict) else ((None, item) for item in raw)
        chans = {}
        for key, item in pairs:
            st = FLChannelState.from_dict(item)
            if key is not None and str(key) != st.cid:
                raise ValueError(f"fluorescence channel stored under {key!r} claims color {st.cid!r}")
            chans[st.cid] = st
        gates = sanitize_gates(d.get("gates"))
        gc = d.get("gate_channel")
        return cls(channels=chans, gates=gates,
                   gate_channel=(str(gc) if gc is not None and str(gc) in gates else None))

    @staticmethod
    def new_state_dict() -> dict:
        """The canonical default runtime ``_state['fl']`` dict (a fresh copy each call).

        One record per color slot lives under ``channels`` (``{cid: record}``, see
        ``raman.imaging.fl_slots.new_channel``) — each record carries its own plane, rotation,
        offset, display levels and capture-scoped illumination model, so no color's state can
        leak into another's. ``gates`` / ``readout_flatfield`` are cid-keyed; ``gate_channel`` is
        the one color whose gate drives WITec targeting (None = no fluorescence gate)."""
        return {"channels": {}, "gates": {}, "gate_channel": None, "readout_flatfield": {}}


@dataclass
class AnalysisState:
    """Raman analysis payload. The derived band-image cache (``band_field``, ``band_fill_rgba``) is
    runtime-only and cleared via :meth:`invalidate` — replacing the scattered
    ``_state["band_*"] = None`` invalidations; the results (token / group-stats / ask / selected
    band) round-trip via ``to_dict``/``from_dict``. ``band_results`` (npz-rehydrated) and
    ``background_spectrum`` stay runtime fields, NOT serialized here."""
    # persisted results
    band_results_token: str | None = None
    group_stats_result: dict | None = None
    field_reconstruction_result: dict | None = None
    ask_results: list = field(default_factory=list)
    selected_band: int | None = None
    # runtime-only (never serialized)
    band_results: object = None         # the source dict, rehydrated from the merged npz
    band_field: object = None           # cached overlay field (np.ndarray | None)
    band_fill_rgba: object = None       # cached smoothed fill (np.ndarray | None)
    background_spectrum: object = None  # co-primary RAW background (np.ndarray | None)

    def invalidate(self, *, fill_only: bool = False) -> None:
        """Clear the derived band-image cache. One place instead of the 5 scattered
        ``_state["band_field"|"band_fill_rgba"] = None`` assignments.

        Preserves the verified asymmetry (napari_explorer.py :8395 drops both, vs
        :6094/:8601/:8656 drop the fill only): the smoothed fill (``band_fill_rgba``) re-tints
        whenever the collected/exported set changes, but the coarse index field (``band_field``)
        only needs rebuilding when the plan/transform changes — so a status-only change passes
        ``fill_only=True`` and keeps the (expensive) field."""
        if not fill_only:
            self.band_field = None
        self.band_fill_rgba = None

    def to_dict(self) -> dict:
        _sb = self.selected_band
        return {
            "band_results_token": self.band_results_token,
            "group_stats_result": self.group_stats_result,
            "field_reconstruction_result": self.field_reconstruction_result,
            "ask_results": list(self.ask_results),
            "selected_band": (int(_sb) if _sb is not None else None),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "AnalysisState":
        d = d or {}
        _sb = d.get("selected_band")
        return cls(
            band_results_token=d.get("band_results_token"),
            group_stats_result=d.get("group_stats_result"),
            field_reconstruction_result=d.get("field_reconstruction_result"),
            ask_results=list(d.get("ask_results") or []),
            selected_band=(int(_sb) if _sb is not None else None),
        )


@dataclass
class ImageState:
    """Runtime image concern (roadmap E11): the bright-field mosaic + its metadata. NOT manifest-
    serialized — the BF array round-trips through the session zip binary, not the JSON manifest — so
    these are plain runtime holders (mutable, in-place friendly). Typed via the AppState routing table;
    the ~40 legacy ``_state["bf_img"]`` accesses keep working unchanged (dict-view shim)."""
    bf_img: object = None            # (H, W) float grayscale ndarray
    bf_path: object = None           # str path
    # {"ref": manifest reference, "path": verified absolute path} when bf_path is the experiment's KEPT
    # copy of a slide capture (a well opened from a schema-5 bundle, raman.session.shared_capture), so a
    # Save writes the reference back instead of re-embedding the whole capture; None for any other load.
    # Runtime only, written with bf_path by _apply_bf_loaded; routed so the well reset clears it.
    bf_shared: object = None
    bf_orig_name: object = None      # original filename for display
    bf_base_levels: object = None    # (lo, hi) contrast levels computed at load
    # THE REGISTRATION SCALE: microns per pixel as measured by the WITec landmark fit
    # (abs(cal.transform.a)), or None when no fit stands. It is NOT "the best known pixel size" —
    # four safety interlocks read `um_per_px is None` to mean "this mount is not registered, block
    # the export" (targeting_export.reopen_export_block_reason / apply_reopen_safe_state,
    # targeting_acquisition round-append, targeting_session._restore_acquisition_sessions). A scale
    # that did not come from landmarks must therefore NEVER be written here: it would unblock the
    # laser on a re-mounted slide. Put it in `image_um_per_px` below and read it back through
    # image_scale.measurement_scale().
    um_per_px: object = None
    # THE FITTED SCALE, KEPT AS A MEASUREMENT: the same abs(cal.transform.a) as `um_per_px`, in a slot
    # NO export interlock reads. `um_per_px` answers two questions ("how big is a pixel", "is this mount
    # registered") and the second answer has to be withdrawable without the first: a committed well
    # reopened has its registration stood down (apply_reopen_safe_state), and that also threw away the
    # operator's measurement of this image's pixel, so every area in the well silently reverted to the
    # objective's table value. MEASURED 2026-09-23 on well A5 of Herb's Doxo slide: a 20-landmark fit at
    # 1.5182 µm/px against a recorded 0.754884, every area 4.04x too small, and the debris rule's 450 µm²
    # floor applied as 1821 µm² — 231 real objects discarded as debris. Written by the landmark fit and
    # by a session restore; cleared ONLY by a new bright field, because unmounting a slide does not
    # change how big a pixel is. Read through image_scale.fit_scale / measurement_scale and NEVER by
    # reopen_export_block_reason or any other interlock: putting it there would re-arm the laser on a
    # re-mounted slide, which is the whole reason there are two fields.
    fit_um_per_px: object = None
    # THE CAPTURE'S MEASURED SCALE, and the provenance of the well it was measured in: the same
    # abs(cal.transform.a), obtained in ANOTHER WELL of the same capture. A capture is one image covering N
    # wells, its id IS that image's SHA-256, and a crop does not change µm/px — so a fit placed in any one
    # well measures every well cut from it (Herb's decision, 2026-09-23: use the Raman measured coordinates
    # for the pixel size wherever they exist). MEASURED on the Doxo slide: A5's 20 landmarks fit at
    # 1.518191 µm/px while its 14 siblings carry unpaired landmark rows and reported the objective table's
    # 0.754884, so one plate table pooled µm² converted at two scales 2.011x apart. A SIBLING of
    # fit_um_per_px and never a substitute for it: the well's OWN fit always wins, this reports under its
    # own provenance tag (image_scale.SCALE_SOURCE_CAPTURE_FIT) so a well with no landmarks never claims a
    # fit, and NO export interlock reads it — only the fit's MAGNITUDE travels between wells, never its
    # pixel->stage map, so an unregistered well's areas become measured while its export stays refused.
    # Derived per open from the experiment index (raman.session.capture_scale), so it is NOT savable;
    # written only by image_scale.remember_capture_fit; routed so a well swap cannot carry it.
    capture_fit_um_per_px: object = None
    capture_fit_provenance: object = None
    # THE IMAGE'S OWN SCALE: microns per pixel that is a property of the OPTICS and the FILE, not of
    # the mount — the tiff's embedded metadata (BioTek ImageWidthMicrons / pixel width) or the
    # operator's objective pick. Survives a re-mount, because nothing about unmounting a slide
    # changes how big a pixel is. Legitimate for MEASUREMENTS (cell area in µm², µm gating, the
    # laser-spot overlay); never for a stage coordinate, which needs the registration above.
    image_um_per_px: object = None
    image_um_per_px_source: object = None   # image_scale.SCALE_SOURCE_* naming that origin, or None
    bf_overview_ds: object = 1       # A4c-i: overview downsample factor; read as .get(..., 1) -> 1 default
    stitch: object = None            # A4c-i: stitch-montage config (overview_factor/plan/tiles); .get-read
    # WHAT THIS IMAGE IS, as the operator ANSWERED it: raman.session.image_layout.ONE_WELL (one
    # already-cropped well, filed under the open well) / SLIDE (a slide holding several coverslips,
    # kept as a slide and cut by Find Wells) / UNANSWERED (the question was put and could not be
    # answered) / None (never asked — every image in every experiment that predates the question, and
    # the value that makes floppy_save.classify fall through to exactly what it did before).
    # Read and written ONLY through raman.session.image_layout; savable, so a reopened bundle knows
    # what it is without re-deriving it from pixels, and so answering marks the session dirty.
    image_layout: object = None


@dataclass
class SegmentationState:
    """Runtime segmentation concern (roadmap E11): the label mask + per-cell records + nucleus masks.
    Also NOT manifest-serialized (arrays round-trip via the session zip). ``mosaic_cells`` is mutated in
    place, so this is a mutable holder; the ~50 legacy ``_state["mosaic_cells"]`` accesses are unchanged."""
    labels: object = None            # (H, W) int label mask
    # A real empty list (not None) so ``_state.setdefault("mosaic_cells", [])`` — a routed key is always
    # "present", so setdefault returns the field rather than inserting — hands back a mutable list to
    # append onto (the manual-cell-draw path, targeting_window.py). No site distinguishes None from [].
    mosaic_cells: list = field(default_factory=list)   # list of per-cell dicts
    nucleus_mask: object = None      # (H, W) bool
    nucleus_manual_mask: object = None
    nucleus_cell_status: object = None
    # Runtime nucleus overlays, rebuilt from nucleus_mask + interaction (never persisted). All reads are
    # _state.get(...) (default None) and all direct subscripts are writes, so a None field default matches
    # the current absent-key behaviour exactly.
    nucleus_sel_mask: object = None    # current nucleus-edit selection mask
    nucleus_point_disp: object = None  # acquired nucleus-point display list
    nucleus_mask_disp: object = None   # nucleus-mask display layer
    # True once THIS image's well-slide segmentation defaults (tick "Segment each well separately",
    # 90 px) have been offered — they are offered once per image, never pushed back. Runtime-only.
    # Routed here, rather than left in _extra, so the well reset clears it with the image it belongs
    # to (well_scoped_keys derives from _ROUTED); _apply_bf_loaded clears it too. Kept for the whole
    # process, a second well slide opened in the same run never got the defaults.
    _well_slide_defaults_offered: object = None
    # True while THIS image's well-slide cell diameter is still OWED: the defaults were offered with no
    # trusted scale in force, so the diameter was left at auto, and it is paid at the first moment one
    # is (targeting_segmentation._pay_owed_well_slide_diameter) — unless the operator chooses a diameter
    # first. Routed and cleared per image for the same reason as the key above: a debt to one slide is
    # not owed to the next.
    _well_slide_diameter_owed: object = None


@dataclass
class InteractionState:
    """Transient click-dispatch interaction state (roadmap E11): the mutually-exclusive edit/draw MODE
    flags and the in-progress draw/edit selection. Ephemeral — driven by user interaction, NEVER persisted
    (no ``to_dict``, structurally excluded from the serializer). All reads are ``_state.get(name)`` with no
    default, so a ``None`` field default matches the current absent-key behaviour exactly; no key is
    ``del``/``pop``'d."""
    active_landmark: object = None       # index of the corner landmark being placed
    exclude_mode: object = None          # click toggles cell exclusion
    region_poly_mode: object = None      # drawing an exclude-region polygon
    include_poly_mode: object = None     # drawing an include-region polygon
    blank_pick_mode: object = None       # clicking to place blank spots
    nucleus_edit_mode: object = None     # nucleus draw/redraw/delete mode
    cell_edit_mode: object = None        # cell draw/redraw/delete mode
    cell_edit_selected: object = None    # the currently-selected cell id in edit mode
    cell_draw_active: object = None      # a cell polygon is being drawn
    nuc_draw_active: object = None       # a nucleus polygon is being drawn
    nuc_draw_purpose: object = None      # 'draw' | 'redraw' target for the nucleus draw
    cell_draw_purpose: object = None     # 'draw' | 'redraw' target for the cell draw


@dataclass
class RuntimeFlags:
    """Transient concurrency guards + live Qt keepalive refs (roadmap E11): the ``*_loading`` / ``*_running``
    / ``_saving`` / ``_restoring`` flags, the ``*_sig`` worker/signal objects kept alive during off-thread
    work, the load ``QProgressDialog``, and a bound debounce callback. Ephemeral, MUST NEVER be persisted —
    this holder has **no** ``to_dict`` and is structurally excluded from the serializer, so a live Qt ref can
    never reach save. All reads are ``_state.get(...)`` (or a write-only keepalive); no ``del``/``pop`` — so a
    ``None`` field default matches the current absent-key behaviour. Routing keeps the keepalive lifetime
    identical (the ref lives on the field instead of in ``_extra``)."""
    _bf_loading: object = None
    _bf_load_sig: object = None
    _fl_loading: object = None
    _fl_load_sig: object = None
    _fl_rotating: object = None
    _fl_rot_sig: object = None
    _fl_aligning: object = None
    _fl_align_sig: object = None
    _nuc_seg_running: object = None
    _readouts_running: object = None
    _saving: object = None
    _save_sig: object = None
    _restoring: object = None
    _restore_sig: object = None
    _load_dlg: object = None
    _update_acq_estimate: object = None
    band_click_mode: object = None


@dataclass
class RegistrationState:
    """Landmark registration: the PERSISTED landmark list + the runtime fit-error radius.

    ``landmarks`` is the list of ``{label, pixel|None, stage|None, z|None}`` fiducials, serialised via
    ``landmarks.sanitize_landmarks`` (same helper the session restore uses). ``_fit_worst_px`` is the
    worst-case fit residual in pixels (the error-circle radius), recomputed on every landmark fit — it is
    runtime-only, so it is deliberately absent from ``to_dict`` and can never be persisted.
    """
    landmarks: list = field(default_factory=list)
    _fit_worst_px: object = None      # runtime: error-circle radius, recomputed per fit (never persisted)

    def to_dict(self) -> dict:
        return {"landmarks": _lmk.sanitize_landmarks(self.landmarks)}

    @classmethod
    def from_dict(cls, d: dict | None) -> "RegistrationState":
        d = d or {}
        return cls(landmarks=_lmk.sanitize_landmarks(d.get("landmarks")))


@dataclass
class GatingState:
    """Persisted polygon gates drawn on the targeting mosaic: ``region_polys`` (exclude regions) and
    ``include_polys`` (include regions). Each is a list of polygons, a polygon being a list of ``[x, y]``
    vertices. The Qt overlay curve items (``_region_polys_item`` / ``_include_polys_item``) are separate
    ``TargetingWindow`` attributes, NOT part of ``_state`` — only the vertex data is persisted here.
    """
    region_polys: list = field(default_factory=list)
    include_polys: list = field(default_factory=list)

    def to_dict(self) -> dict:
        # Copy the outer list so the persisted dict never aliases the live field; polygons are plain
        # JSON-ready [x, y]-vertex lists (matches the ad-hoc save, which stored the list directly).
        return {
            "region_polys": list(self.region_polys),
            "include_polys": list(self.include_polys),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "GatingState":
        d = d or {}
        return cls(
            region_polys=list(d.get("region_polys") or []),
            include_polys=list(d.get("include_polys") or []),
        )


@dataclass
class AcquisitionState:
    """Band/blank acquisition bookkeeping. Built in stages: A4a routes the RUNTIME members (recomputable
    caches + in-flight signatures — never in ``to_dict``, so structurally unpersistable); A4b routes the
    PERSISTED members and grows a ``to_dict`` listing ONLY those (A4b-1 = blank bookkeeping so far).

    ``band_results_gen`` and ``blank_seq`` are counters read across the app as ``_state.get(k, 0)`` — hence
    their ``0`` defaults (not ``None``), so a fresh state reads ``0`` exactly as the absent key used to. The
    other runtime members default to ``None``; the persisted collections default to empty.
    """
    # --- runtime (A4a): recomputable caches + in-flight signatures; NEVER in to_dict ---
    band_plan: object = None
    band_results_gen: int = 0
    _band_plan_sig: object = None
    _blank_diag: object = None
    acquired_points_disp: object = None
    _cov_args: object = None
    # --- persisted (A4b): serialized via to_dict. A4b-1 = blank bookkeeping; A4b-2/3 add the rest ---
    blank_ids: list = field(default_factory=list)
    blank_seq: int = 0
    blank_px: list = field(default_factory=list)
    bands_exported: set = field(default_factory=set)
    bands_collected: set = field(default_factory=set)
    band_npts: dict = field(default_factory=dict)
    band_timestamps: dict = field(default_factory=dict)
    band_audit: list = field(default_factory=list)
    # A4b-3: measured_ids + avg_cell_diam_px are pure-data persisted (serialized in to_dict). The path members
    # (scan_path / point_list_path / band_results_npz) and sample_pts_cache are ROUTED but NOT in to_dict —
    # their persistence is FILE-based / mosaic_cells-context-dependent (the ad-hoc save copies the files into
    # the zip and serializes the cache with mosaic_cells; A6 reconciles). measured_ids is None|set (a reset
    # writes None); every read uses `... or set()`.
    measured_ids: object = None
    avg_cell_diam_px: object = None
    scan_path: object = None
    point_list_path: object = None
    band_results_npz: object = None
    sample_pts_cache: dict = field(default_factory=dict)
    # The well's own working files (2026-10-21), routed and NOT in to_dict like the paths above: its exclusions
    # audit trail (bundled as exclusions_log.csv; None until a load installs one or its first row is written)
    # and the key its Results embedding cache is named by. Both were process-wide — one log per process and a
    # cache named for the last session LOADED — so a never-saved well, an empty one, a new experiment or a
    # Discard bundled the previous well's rows (Herb's passage-4 and passage-9 wells). Routed, they are
    # cleared with the well by reset_well_state; a fresh well gets a fresh, unsaved cache key.
    exclusions_log_path: object = None
    results_cache_key: str = field(default_factory=lambda: new_results_cache_key())
    # The rows of OTHER wells a repair moved out of this well's log into exclusions_log_foreign.csv
    # (bytes, verbatim; session.exclusion_log_repair). Carried so a later save keeps them in the bundle.
    exclusions_log_foreign: object = None

    def to_dict(self) -> dict:
        # PERSISTED members only — the runtime members above are recomputable and never serialized. Grown
        # across A4b-1/2/3; shapes match the ad-hoc save (JSON-friendly) so the A6 boundary wiring is a clean
        # swap: blank_px -> list of [x, y] float pairs, blank_ids -> ints, blank_seq -> int.
        return {
            "blank_ids": [int(v) for v in self.blank_ids],
            "blank_seq": int(self.blank_seq),
            "blank_px": [[float(x), float(y)] for x, y in self.blank_px],
            # A4b-2 band lifecycle — ad-hoc-save shapes: sets -> sorted int lists, dicts -> str-keyed.
            "bands_exported": sorted(int(i) for i in self.bands_exported),
            "bands_collected": sorted(int(i) for i in self.bands_collected),
            "band_npts": {str(k): int(v) for k, v in self.band_npts.items()},
            "band_timestamps": {str(k): v for k, v in self.band_timestamps.items()},
            "band_audit": list(self.band_audit),
            # A4b-3 pure-data persisted members. The path members + sample_pts_cache are deliberately absent —
            # they persist via files / a context-dependent blob in the ad-hoc save (A6 reconciles).
            "measured_ids": sorted(int(i) for i in (self.measured_ids or set())),
            "avg_cell_diam_px": self.avg_cell_diam_px,
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "AcquisitionState":
        d = d or {}
        return cls(
            blank_ids=[int(v) for v in (d.get("blank_ids") or [])],
            blank_seq=int(d.get("blank_seq") or 0),
            blank_px=[[float(x), float(y)] for x, y in (d.get("blank_px") or [])],
            bands_exported=set(int(i) for i in (d.get("bands_exported") or [])),
            bands_collected=set(int(i) for i in (d.get("bands_collected") or [])),
            band_npts={int(k): int(v) for k, v in (d.get("band_npts") or {}).items()},
            band_timestamps={int(k): v for k, v in (d.get("band_timestamps") or {}).items()},
            band_audit=list(d.get("band_audit") or []),
            measured_ids=set(int(i) for i in (d.get("measured_ids") or [])),
            avg_cell_diam_px=(float(d["avg_cell_diam_px"]) if d.get("avg_cell_diam_px") is not None else None),
        )


@dataclass
class AppState(MutableMapping):
    """Aggregate typed application state, exposed as a **mutable mapping** — the roadmap-E11
    dict-view shim.

    A routing table (:attr:`_ROUTED`) maps a small allow-list of top-level string keys onto a typed
    sub-object field of the same name; every other key — still-unmigrated nested containers
    (``fl``/``stitch``/…), glue/runtime flags, and un-migrated scalars (``landmarks``/``view_*``/…) —
    falls through to a permissive ``_extra`` dict. This lets the ~750 legacy ``_state[...]`` accesses
    keep working unchanged while a typed sub-object becomes the runtime **source of truth** for its
    concern, migrated one concern at a time.

    This routes the AnalysisState concern (the first consumer, :meth:`AnalysisState.invalidate`) plus
    the image + segmentation concerns (the BF mosaic + label mask, runtime-only holders). No typed
    field ever holds glue — glue lives only in ``_extra``. Because it
    subclasses :class:`collections.abc.MutableMapping`, ``get``/``setdefault``/``pop``/``update``/
    ``keys``/``items``/``values`` are provided in terms of the five methods below and therefore
    always honor the routing (no ``dict`` C-level bypass).
    """
    display: DisplayState = field(default_factory=DisplayState)
    fl: FLState = field(default_factory=FLState)
    analysis: AnalysisState = field(default_factory=AnalysisState)
    image: ImageState = field(default_factory=ImageState)
    segmentation: SegmentationState = field(default_factory=SegmentationState)
    interaction: InteractionState = field(default_factory=InteractionState)
    flags: RuntimeFlags = field(default_factory=RuntimeFlags)
    registration: RegistrationState = field(default_factory=RegistrationState)
    gating: GatingState = field(default_factory=GatingState)
    acquisition: AcquisitionState = field(default_factory=AcquisitionState)
    _extra: dict = field(default_factory=dict)
    # Unsaved-changes tracking. ``_dirty_cb`` (set by the window) is invoked when a WHOLE-VALUE write
    # lands on a key in :data:`SAVABLE_KEYS` — one choke point that catches such edits from ANY window
    # sharing this state (Targeting, Explore, panels). Suppressed while ``_dirty_depth > 0`` (load /
    # save bracket themselves with :meth:`suspend_dirty`). Nested in-place mutations
    # (``landmarks.append``/``fl['gates'][…]=``) bypass ``__setitem__`` and are marked explicitly at
    # their handlers; Explore-side edits that never touch state use a bridge callback.
    _dirty_cb: object = None
    _dirty_depth: int = 0
    # How many edits to saved work this state has seen (see :meth:`savable_revision`). A save
    # compares it against what it held when the data was gathered, because "the operator pressed
    # Save" is not evidence that what is on screen NOW is in the file.
    _savable_edits: int = 0

    # Top-level string key -> the sub-object attribute (same name) that owns it. Extend per concern
    # (DisplayState scalars are a follow-on). Today: AnalysisState + the image/segmentation concerns.
    # Routing a key is transparent to dict access — ``_state["bf_img"]`` reads/writes the typed field —
    # but a routed key is ALWAYS present (returns the field default, never KeyError), so only keys that
    # are already seeded-or-``.get``-guarded are safe to route. bf_img/mosaic_cells/labels et al. are.
    _ROUTED = {
        **{k: "analysis" for k in (
            "band_field", "band_fill_rgba", "selected_band", "band_results_token",
            "group_stats_result", "field_reconstruction_result", "ask_results", "band_results",
            "background_spectrum")},
        **{k: "image" for k in (
            "bf_img", "bf_path", "bf_shared", "bf_orig_name", "bf_base_levels", "um_per_px",
            # The fitted scale kept as a measurement: routed for the same reason as um_per_px, so a
            # well swap cannot carry well A's fitted pixel size into well B.
            "fit_um_per_px",
            # The CAPTURE's measured scale and where it was measured, routed for the same reason: it is a
            # fact about ONE capture's image, and carrying it into a well cut from a different one would
            # report that well's areas at another image's pixel size.
            "capture_fit_um_per_px", "capture_fit_provenance",
            # Well-scoped for free (well_scoped_keys derives from _ROUTED): carrying image A's
            # microns-per-pixel into image B is exactly the corruption 7769bbf fixed for um_per_px.
            "image_um_per_px", "image_um_per_px_source",
            # A4c-i: bf_overview_ds (default 1) + stitch (default None). Runtime BF-derived — ImageState has no
            # to_dict, so stitch persists via the ad-hoc save's `.get` read, not here. Route-safe: reads are
            # `.get(k[, 1])`/`.get(k) or {}`, writes are `_state[k]=`, no del/pop; the "stitch not in _state"
            # test uses a plain-dict `_state` stand-in, so routing does not touch it.
            "bf_overview_ds", "stitch",
            # What the operator SAID this image is (raman.session.image_layout). Routed under "image"
            # for the same reason its neighbours are — it is a fact about ONE image — which also puts
            # it on the well-reset surface for free, so a well swap cannot carry the previous image's
            # answer into the next one and file a slide as a well.
            "image_layout")},
        **{k: "segmentation" for k in (
            "labels", "mosaic_cells", "nucleus_mask", "nucleus_manual_mask", "nucleus_cell_status",
            "nucleus_sel_mask", "nucleus_point_disp", "nucleus_mask_disp",
            "_well_slide_defaults_offered", "_well_slide_diameter_owed")},
        # E11 display slice (view_* scalars 2026-07-12; layer_display/scale_bar dicts 2026-07-12, A1): the
        # DisplayState fields already existed with to_dict/from_dict, but the runtime accesses went to _extra
        # — a duplicate source of truth. Route them so DisplayState is the single source. Verified route-safe:
        # every read is _state.get(...)/subscript/setdefault, every write is _state[...]= (routed to the
        # field) or an in-place nested mutation (object identity preserved), never del/pop (grepped across
        # src/); the targeting save reads them through the mapping (.get) so routing is transparent to save.
        # The two dicts delegate validation to _ld.sanitize/_sb.sanitize in to_dict/from_dict. Only the
        # cross-window subtract_background (A5, drives the Raman build) still follows after its own gate.
        **{k: "display" for k in (
            "view_rot", "view_flip_h", "view_flip_v", "layer_display", "scale_bar")},
        # E11 transient interaction modes (2026-07-12): the mutually-exclusive edit/draw mode flags +
        # in-progress selection. All .get-read (default None), no del/pop → route-safe; InteractionState
        # has NO to_dict so these can never be persisted.
        **{k: "interaction" for k in (
            "active_landmark", "exclude_mode", "region_poly_mode", "include_poly_mode", "blank_pick_mode",
            "nucleus_edit_mode", "cell_edit_mode", "cell_edit_selected", "cell_draw_active",
            "nuc_draw_active", "nuc_draw_purpose", "cell_draw_purpose")},
        # E11 transient runtime flags + Qt keepalives (2026-07-12): .get-read or write-only refs, no del/pop.
        # RuntimeFlags has NO to_dict, so these (incl. live Qt worker/dialog refs) can never be persisted.
        **{k: "flags" for k in (
            "_bf_loading", "_bf_load_sig", "_fl_loading", "_fl_load_sig", "_fl_rotating", "_fl_rot_sig",
            "_fl_aligning", "_fl_align_sig", "_nuc_seg_running", "_readouts_running", "_saving", "_save_sig", "_restoring",
            "_restore_sig", "_load_dlg", "_update_acq_estimate", "band_click_mode")},
        # E11 RegistrationState (2026-07-12, A2b): `landmarks` (PERSISTED — sanitize_landmarks to_dict) + the
        # runtime `_fit_worst_px` (no to_dict). Route-safe: landmarks is subscript-read / appended / element-
        # mutated / whole-list-set, never key-level del/pop (the only del is `del _state["landmarks"][i]`, an
        # element); `_fit_worst_px` is now set-None-cleared (A2a). The targeting save reads landmarks through
        # the mapping (subscript) and restore writes through it, so routing is transparent to persistence.
        **{k: "registration" for k in ("landmarks", "_fit_worst_px")},
        # E11 GatingState (2026-07-12, A3): region_polys + include_polys, the PERSISTED polygon gates (each a
        # list of [x,y]-vertex polygons). Route-safe: read via `_state.get(k) or []`; written via a setdefault-
        # append (object identity preserved) or a whole-list-set; never key-level del/pop, and no `in`-check on
        # a live AppState (the targeting_window unit tests use plain-dict `_state` stand-ins). The targeting
        # save/restore read+write both through the mapping, so routing is transparent to persistence.
        **{k: "gating" for k in ("region_polys", "include_polys")},
        # E11 AcquisitionState — A4a RUNTIME members (2026-07-12): recomputable band/blank caches + in-flight
        # signatures. Route-safe: every read is _state.get(k[, 0]) (band_results_gen uses a non-None 0 default,
        # matched by the field), every write is _state[k]=, never del/pop. This slice has NO to_dict yet, so
        # these are structurally unpersistable; A4b adds the persisted members + a to_dict listing only those.
        **{k: "acquisition" for k in (
            "band_plan", "band_results_gen", "_band_plan_sig", "_blank_diag",
            "acquired_points_disp", "_cov_args",
            # A4b-1 PERSISTED blank bookkeeping. Route-safe: reads are _state.get(k) or [] / .get("blank_seq",
            # 0); writes are _state[k]= or setdefault-append; no del/pop. Save reads via .get and the explore
            # window reads blank_px cross-window via the shared bridge AppState — both transparent.
            "blank_ids", "blank_seq", "blank_px",
            # A4b-2 PERSISTED band lifecycle (sets/dicts/list). Route-safe: reads are _state.get(k) or set()/
            # {}/[]; writes are _state[k]= or setdefault-add/append (object identity preserved); no del/pop.
            # The one bare .get("band_npts") (acquisition_time.estimate) treats None and {} identically.
            "bands_exported", "bands_collected", "band_npts", "band_timestamps", "band_audit",
            # A4b-3 results/scan/caches. Route-safe: reads are _state.get(k)[ or set()/{}], writes are
            # _state[k]= (incl. reset-to-None for measured_ids/scan_path) or setdefault-mutate; no del/pop.
            # measured_ids + avg_cell_diam_px are in to_dict; the path members + sample_pts_cache are routed
            # but NOT in to_dict (file-based / context-dependent persistence stays in the ad-hoc save; A6
            # reconciles). point_list_path / scan_path are read cross-window by explore via the shared bridge.
            "band_results_npz", "measured_ids", "scan_path", "point_list_path",
            "avg_cell_diam_px", "sample_pts_cache",
            # The well's working files (2026-10-21): written through .update / read through .get, never
            # popped. Cleared with the well by reset_well_state because they are routed.
            "exclusions_log_path", "results_cache_key", "exclusions_log_foreign")},
    }

    @classmethod
    def from_runtime(cls, initial: dict | None = None) -> "AppState":
        """Build the runtime state from the legacy seed dict (napari_explorer.py :5387). Each key
        routes through ``__setitem__`` — the image seed keys (``bf_img``/``bf_path``/…) land on the
        typed ``ImageState``, everything else in ``_extra``; the AppState instance is then published by
        identity to the bridge (:5413)."""
        s = cls()
        for k, v in (initial or {}).items():
            s[k] = v
        return s

    # --- MutableMapping surface (routes the analysis keys; everything else -> _extra) ---
    def __getitem__(self, key):
        sub = self._ROUTED.get(key)
        if sub is not None:
            return getattr(getattr(self, sub), key)   # routed keys are always present (never KeyError)
        return self._extra[key]

    def __setitem__(self, key, value):
        sub = self._ROUTED.get(key)
        if sub is not None:
            setattr(getattr(self, sub), key, value)
        else:
            self._extra[key] = value
        # Mark the session unsaved when a persisted input changes. Guarded to a WHOLE-VALUE write of a
        # savable key; navigation/refresh writes derived/transient keys (not in SAVABLE_KEYS), and
        # load/save suppress themselves via _dirty_depth, so this does not false-fire.
        if self._dirty_depth == 0 and key in SAVABLE_KEYS:
            self.note_savable_edit()
            if self._dirty_cb is not None:
                try:
                    self._dirty_cb(key)
                except Exception:
                    pass

    def note_savable_edit(self) -> None:
        """Count one edit to saved work. Called from :meth:`__setitem__` for a whole-value write of a
        savable key, and from the window's ``_mark_dirty`` for the nested in-place mutations
        (``landmarks.append`` and friends) that never reach ``__setitem__`` at all."""
        self._savable_edits += 1

    def savable_revision(self) -> int:
        """A counter that changes whenever saved work is edited — the evidence a save needs.

        A save gathers its data on the main thread and writes it on a worker; on Herb's ~1.5 GB
        sessions that write takes minutes, during which the operator goes on working. Everything the
        save is about to report — the dirty flag, the title bar — describes the state as it is when
        the write LANDS, not as it was when the data was read. Comparing this number across the two
        moments is what tells the difference, so a save can clear the unsaved-changes flag only when
        the file really does hold what is on screen. Monotonic and never reset: only equality is ever
        asked of it.
        """
        return self._savable_edits

    @contextmanager
    def suspend_dirty(self):
        """Suppress dirty-marking for the duration (re-entrant) — bracket the session load/restore and
        the save-time fold so their bulk writes don't mark the just-loaded/just-saved session unsaved."""
        self._dirty_depth += 1
        try:
            yield
        finally:
            self._dirty_depth = max(0, self._dirty_depth - 1)

    def __delitem__(self, key):
        if key in self._ROUTED:
            raise KeyError(f"routed key {key!r} cannot be deleted")   # no del-site exists (verified)
        del self._extra[key]

    def __contains__(self, key):
        return key in self._ROUTED or key in self._extra

    def __iter__(self):
        yield from self._ROUTED
        for k in self._extra:
            if k not in self._ROUTED:
                yield k

    def __len__(self):
        return len(self._ROUTED) + sum(1 for k in self._extra if k not in self._ROUTED)

    def __bool__(self):
        # An AppState is never the empty / "missing" case that the ~20 `_targeting_shared.get(
        # "state") or {}` sites guard against (that idiom is really a None-check). Always truthy, so
        # a populated live state is never silently swapped for a throwaway {} (hazard H1).
        return True


#: The typed slice holding in-flight operation tracking + Qt keepalives rather than well data. It is
#: the ONE slice :func:`reset_well_state` must not touch: clearing ``_saving`` mid-save would make the
#: swap's save-wait return immediately and swap into a half-written well.
_INFLIGHT_SLICE = "flags"


#: The prefix of a Results embedding cache key for a well that has no file of its own yet.
UNSAVED_CACHE_KEY_PREFIX = "unsaved_"


def new_results_cache_key() -> str:
    """A Results embedding cache key for a well with no session file: unique, so no two wells share a cache."""
    import uuid
    return UNSAVED_CACHE_KEY_PREFIX + uuid.uuid4().hex[:16]


def well_scoped_keys() -> frozenset:
    """Every state key that carries data about ONE well, and must therefore be cleared before a
    different well is materialized into this same shared state.

    **Derived, never hand-copied.** It is every routed key whose owning slice is not the in-flight
    flags, unioned with :data:`SAVABLE_KEYS`. A key added to either later is covered automatically —
    a hand-maintained list is precisely how a carrier of the previous well's data gets silently
    missed, and the cost of missing one is attributing one well's cells to another.

    Note this is deliberately WIDER than ``SAVABLE_KEYS``: ``um_per_px`` is re-derived and so is not
    savable, but carrying well A's microns-per-pixel into well B would corrupt every coordinate in it.
    """
    routed_data = {k for k, sub in AppState._ROUTED.items() if sub != _INFLIGHT_SLICE}
    return frozenset(routed_data | set(SAVABLE_KEYS))


def reset_well_state(state) -> None:
    """Clear every carrier of the current well's data from ``state``, in place.

    Required before materializing a well that has images but no saved bundle: that path runs the bare
    bright-field/fluorescence loaders, which — unlike a session load — have no ``_restore_*`` pipeline
    running behind them to overwrite what was there. ``test_session_carryover.py`` records what that
    already cost once: the previous well's nucleus mask, hand-drawn nuclei and ``{cell_id: status}``
    map stayed resident with its outlines drawn over the new image.

    Each key is restored to its **field default** (from a pristine ``AppState``), not blanket-``None``:
    ``mosaic_cells`` and ``landmarks`` default to ``[]`` and are appended to in place, and the display
    dicts default to validated settings. Non-routed keys are removed outright, which is exactly what a
    fresh state looks like. Dirty-marking is suppressed — this is part of materializing a well, not an
    edit to one.
    """
    fresh = AppState()
    suspend = getattr(state, "suspend_dirty", None)
    if suspend is None:                       # a plain-dict stand-in: no hook to suppress
        _reset_keys(state, fresh)
        return
    with suspend():
        _reset_keys(state, fresh)


#: Facts about the previous well's FILE rather than its data, cleared with it. ``_session_bf_path`` is the
#: image that well's bundle holds (written by the session open and save): left behind, an emptied well
#: whose own bundle is on disk read the reload of an image as "the image this well's file holds", so the
#: confirmation that protects that bundle (``image_layout.replacing_image_question``) was skipped and the
#: next Save replaced the well's saved cells and blanks unasked (review 2026-10-02).
_WELL_FILE_FACTS = ("_session_bf_path", "_opened_session")


def _reset_keys(state, fresh: "AppState") -> None:
    for key in _WELL_FILE_FACTS:
        try:
            del state[key]
        except KeyError:
            pass
    for key in well_scoped_keys():
        if key in AppState._ROUTED:
            state[key] = fresh[key]           # routed keys are always present → the field default
        else:
            try:
                del state[key]                # absent IS the pristine state for an _extra key
            except KeyError:
                pass
