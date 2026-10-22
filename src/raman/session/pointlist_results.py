"""pointlist_results.py — read the operator's per-band WITec point-list results
and merge them into one per-cell spectral dataset.

Pure logic (parse + merge). The one file-format-specific piece,
`read_pointlist_result`, is isolated so it can be pinned to the real WITec
point-list export layout (added in a later task).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.session.plate_layout import WELL_ID_PATTERN, well_sort_key

_logger = _get_logger("pointlist")

# c{cid}_p{k} anchored at the end; any group prefix (may contain '_') precedes it.
_CELL_RE = re.compile(r"c(\d+)_p(\d+)$")
# A leading '{plate_id}__' well token for a multi-coverslip slide export. The DOUBLE underscore is
# what makes it unambiguous: the gate prefix is sanitised with runs of non-alphanumerics collapsed to
# a SINGLE '_' (see targeting_export._safe), so a '__' after a plate id can only be a well tag, never
# part of a group. A cell id is unique only within one coverslip's segmentation, so this token is what
# routes id 17 on A2 apart from id 17 on A4 when they share one exported point list and one result.
# Every id ANY grid can name (A1 to H12, raman.session.plate_layout), not one experiment's: this reads a
# file with no experiment to hand. It was ^([A-D][1-6])__ until 2026-10-22, when experiments got their own
# grids, and an E1 or A10 point would have been filed under no well with no error. Every tag in Herb's
# files (A1, A2, A3, B3, C2, C3) reads exactly as before.
_WELL_RE = re.compile(rf"^({WELL_ID_PATTERN})__(.+)$")
_BLANK_RE = re.compile(r"blank_(\d+)$", re.IGNORECASE)
_SIMPLE_CELL_RE = re.compile(r"cell_(\d+)$", re.IGNORECASE)

# A name that ADVERTISES itself as a background point but does not match _BLANK_RE. Such a
# name must never be quietly skipped or fall through to 'cell': a background measurement
# reclassified as cell signal is worse than no background at all, and a background silently
# dropped costs a whole bench session (the June 2026 acquisition, whose 10 blanks reached the
# instrument, were measured, and were never seen by the analysis).
# `blk`/`b` are here because they are what an operator types at 1 a.m. at the scope, and the
# cost of the two errors is wildly asymmetric: a false positive only produces a more specific
# refusal message for a column that was going to be refused anyway, while a false negative loses
# a background point behind the generic "unparseable" message that the loaders treat as routine
# junk (`X-Axis`). The trailing `[^A-Za-z]` boundary keeps the short forms from firing on real
# words — `Baseline_007` does not match `b`, because a letter follows it — and this pattern is
# only ever consulted AFTER every parse has already failed, so no valid point name reaches it.
_BLANKISH_RE = re.compile(
    r"(?:^|[^A-Za-z])(blanks?|blks?|bkg|backgrounds?|bg|b)(?:[^A-Za-z]|$)",
    re.IGNORECASE)


@dataclass(frozen=True)
class ParsedName:
    kind: str            # "cell" | "blank"
    cell_id: int         # source_label (cellpose/FL id) for cells; blank index for blanks
    sub_point: int       # within-cell sample index (p0 = centre); 0 for blanks/simple
    group: str | None    # FL-gate group label, or None
    well: str | None = None   # coverslip well id (A2..) for a multi-well slide export, else None


def strip_well(name):
    """``(well_id, base_name)`` — peel a leading ``'{plate_id}__'`` well token off a point name.

    ``(None, name)`` when there is none, which is every single-well export. The ``'__'`` delimiter
    cannot occur in a gate prefix (it is collapsed to a single ``'_'`` at export), so a double
    underscore right after a plate id is unambiguously a well tag — a group shaped like ``A2`` is
    followed by a single underscore and is left alone.
    """
    m = _WELL_RE.match(str(name).strip())
    if m:
        return m.group(1), m.group(2)
    return None, str(name).strip()


def well_tagged_name(well, base: str) -> str:
    """``'{well}__{base}'`` for a multi-coverslip slide export, or ``base`` unchanged when ``well`` is
    ``None`` — so a single-well export's point names stay byte-for-byte what they have always been."""
    return f"{well}__{base}" if well else str(base)


def partition_result_by_well(names_spec: dict) -> dict:
    """Split a returned result's ``{point_name: spectrum}`` into ``{well_id: {base_name: spectrum}}``
    by the leading well token, so each coverslip's points can go through the UNCHANGED per-well merge.

    This is the read-back mirror of the slide split: a cell id is unique only within one coverslip, so
    routing by well BEFORE merging is what keeps id 17 on A2 apart from id 17 on A4. The per-well
    subset is keyed by the WELL-STRIPPED base name (plain ``c17_p0``), which is exactly what
    :func:`merge_band_results` already expects — no change to its internals. Points with no well token
    land under ``None`` (an ordinary single-well result).
    """
    out: dict = {}
    for name, spec in names_spec.items():
        well, base = strip_well(name)
        out.setdefault(well, {})[base] = spec
    return out


def parse_point_name(name: str) -> ParsedName:
    """Inverse of the export naming. Handles an optional leading ``{plate_id}__`` well token, then
    `{group}c{cid}_p{k}` (gated export), `blank_{nnn}`, and the simple `cell_{nnnn}` form. Anchors on
    the trailing `c\\d+_p\\d+` so group prefixes containing '_' parse correctly."""
    original = str(name).strip()
    well, rest = strip_well(original)
    m = _CELL_RE.search(rest)
    if m:
        group = rest[:m.start()]
        group = group[:-1] if group.endswith("_") else group
        return ParsedName("cell", int(m.group(1)), int(m.group(2)),
                          group or None, well=well)
    mb = _BLANK_RE.search(rest)
    if mb:
        return ParsedName("blank", int(mb.group(1)), 0, None, well=well)
    ms = _SIMPLE_CELL_RE.search(rest)
    if ms:
        return ParsedName("cell", int(ms.group(1)), 0, None, well=well)
    if _BLANKISH_RE.search(rest):
        raise ValueError(
            f"unparseable point name: {original!r} — this LOOKS LIKE A BACKGROUND (blank) point "
            f"but carries no parseable blank id, so it cannot be classified. Blanks must be "
            f"named blank_<number> (e.g. blank_006) exactly as the exporter writes them. "
            f"Refusing rather than importing it as a cell or skipping it: a mis-classified or "
            f"dropped background point is what makes a whole acquisition unusable.")
    raise ValueError(f"unparseable point name: {original!r}")


def classify_point_names(names):
    """``({name: kind}, [unparseable names])`` for a result file's point columns.

    The loader-facing companion to :func:`parse_point_name`: it never raises, so a caller can
    import the points it CAN classify while still being handed — and being obliged to report —
    the ones it could not. The per-band loader used to swallow those at DEBUG level, which is
    how a background point could vanish between the instrument and the analysis without a
    single visible message. Ordinary non-point columns (``X-Axis``) land in the same list; the
    caller decides how loud to be about each, and :func:`looks_like_blank` separates them.
    """
    kinds, bad = {}, []
    for n in names or ():
        try:
            kinds[n] = parse_point_name(n).kind
        except ValueError:
            bad.append(n)
    return kinds, bad


def looks_like_blank(name) -> bool:
    """True when ``name`` advertises itself as a background/blank point (whether or not it
    parses). Lets a caller escalate an unparseable BACKGROUND column above the routine
    ``X-Axis`` skip."""
    return bool(_BLANKISH_RE.search(str(name)))


@dataclass
class MergedResult:
    spectra: np.ndarray          # (n_cells, n_wn) per-cell mean, raw CCD cts
    wavenumbers: np.ndarray      # (n_wn,)
    cell_ids: np.ndarray         # (n_cells,) int — source_label
    groups: dict = field(default_factory=dict)        # cell_id -> group|None
    point_spectra: dict = field(default_factory=dict)  # (kind,cell_id) -> {sub: spec}
    n_duplicates: int = 0
    n_blanks: int = 0
    n_blank_remapped: int = 0    # blanks whose id collided with an EARLIER ROUND's and were
    # re-keyed to a free id so the new round's background survives (see merge_band_results).
    blank_id_remap: dict = field(default_factory=dict)   # {as-acquired id: stored id} for THIS
    # merge — a diagnostic for the log/report, deliberately NOT persisted to the npz: the
    # scientifically load-bearing provenance is `blank_round`, which IS persisted, and which the
    # remap exists to keep correct.
    round_id: "str | None" = None                     # the round this merge was stamped with (newest)
    cell_round: dict = field(default_factory=dict)     # {cell_id: round_id} per-cell provenance
    blank_round: dict = field(default_factory=dict)    # {blank_id: round_id} per-BLANK provenance —
    # the same rule as cells, because a blank is measured in a round just as a cell is. §4.4 reads each
    # round's cells net of THAT round's OWN background, so a blank with no round cannot be assigned to
    # the background it belongs to, and the mean would silently pool across visits — destroying the
    # cross-visit drift signal that distinguishes a real storage effect from instrument drift.
    sample_points: dict = field(default_factory=dict)  # {cell_id: {sub: (x, y)}} — the PLANNED laser
    # position (full-res BF px) for each measured sub-point, threaded from the export-time sidecar so a
    # dense-grid experiment's kriging reads each spectrum's TRUE location instead of re-deriving a radial
    # pattern from the point count. Cells only (blanks have no provenance); region is NOT frozen here —
    # it is derived at read-back from the current nucleus mask. Empty for a normal (non-sidecar) merge.

    def with_round(self, rid):
        """Return a copy stamped with acquisition round ``rid``: set the scalar ``round_id`` and
        assign ``rid`` to every cell that does not already carry a round (i.e. the cells measured in
        THIS round). A unioned result keeps each earlier cell's own round, so cross-round provenance
        survives across commits (Task 3.3 relies on this)."""
        import dataclasses as _dc
        cr = dict(self.cell_round)
        for c in self.cell_ids:
            cr.setdefault(int(c), rid)
        br = dict(self.blank_round)
        for _kind, _bid in (self.point_spectra or {}):
            if _kind == "blank":
                br.setdefault(int(_bid), rid)    # same rule as cells: only the unstamped
        return _dc.replace(self, round_id=rid, cell_round=cr, blank_round=br)


def _blank_key_id(bid, remap, carried_blank_round, acc):
    """The id an incoming blank ``bid`` is STORED under, re-keying it when it collides with a
    blank that an EARLIER, ALREADY-STAMPED ROUND owns.

    Blank ids are assigned per placement session and legitimately restart, so a second visit's
    ``blank_012`` is a different physical measurement from the first visit's ``blank_012``.
    The merge dedups ``(kind, id, sub)`` first-wins — correct for re-reading a band inside one
    round, and destructive across rounds: the NEW round's background was discarded, after which
    §4.4 (which refuses to borrow another visit's background) left that round with no background
    at all. Cells are protected by an explicit cross-round refusal; blanks cannot be, because
    recurring every round is exactly what a blank is for.

    So the colliding blank is stored under a fresh unused id instead of being dropped. Only an
    id that a *carried* (round-stamped) seed already claims is re-keyed; an unstamped seed is
    this round's own incremental accumulation, where first-wins must still apply. The mapping is
    stable for the whole merge, so every sub-point of one acquired blank lands together.
    """
    bid = int(bid)
    if bid in remap:
        return remap[bid]
    if bid not in carried_blank_round:
        return bid
    used = {int(k[1]) for k in acc if k[0] == "blank"} | set(carried_blank_round)
    new_id = max(used | {bid}) + 1
    remap[bid] = new_id
    _logger.warning(
        "blank id %d is already owned by round %r; storing this round's blank as id %d so its "
        "background is not discarded (blank ids restart each placement session)",
        bid, carried_blank_round.get(bid), new_id)
    return new_id


def merge_band_results(paths, *, reader=None, laser_nm: float = 532.0,
                       seed: "MergedResult | None" = None,
                       sample_points: "dict | None" = None) -> MergedResult:
    """Read each band file and merge into one per-cell dataset.

    - asserts a shared wavenumber axis across bands (never resamples)
    - groups sub-points per cell; per-cell spectrum = mean over its sub-points
    - duplicate (kind, cell_id, sub_point) across bands: first-wins, counted

    ``laser_nm`` is threaded to the default reader so an nm-axis export is
    converted to Raman shift with the ACTUAL excitation line — callers must pass
    the app's configured laser, not rely on the 532 default. An injected
    ``reader`` is called as ``reader(path)`` and owns its own unit handling.

    ``seed`` accumulates the new bands ON TOP of a prior ``MergedResult`` — its
    per-point spectra, groups, and wavenumber axis seed the accumulator, and the
    same first-wins dedup applies — so the app can keep feeding freshly-collected
    bands into the running Raman analysis without re-reading or losing earlier ones.

    ``sample_points`` (optional) maps an EXPORT point NAME (``c{cid}_p{k}``, exactly
    as written to the WITec CSV) to its planned pixel ``(x, y)`` — the export-time
    sidecar. Each cell point that carries a name in this map records its planned XY
    into ``MergedResult.sample_points`` keyed by ``(cell_id, sub_idx)``, joining on
    the SAME name the acquisition used. Absent (a normal acquisition) -> the result's
    ``sample_points`` is whatever the seed carried, so behaviour is unchanged.
    """
    if reader is None:
        def reader(_path):
            return read_pointlist_result(_path, laser_nm=laser_nm)
    wn_ref = None
    # (kind, cell_id) -> {sub_point: spectrum}
    acc: dict = {}
    groups: dict = {}
    n_dup = 0
    # Per-cell round provenance carried from a prior (committed) round via `seed`. Cross-round
    # collision detection (crit-2) hangs off this: any cell already claimed by the seed's round(s)
    # that a NEW band re-reads is a re-measurement of a frozen cell → refuse, rather than silently
    # pooling two rounds' spectra into one mean. Blanks/backgrounds are NOT cells and legitimately
    # recur every round, so the check is cell-only. A seed with no `round_id` (legacy / same-round
    # incremental accumulation) carries no rounds → today's first-wins behavior is unchanged.
    seen_round: dict = {}
    carried_cell_round: dict = {}
    carried_blank_round: dict = {}
    sp_acc: dict = {}                       # cell_id -> {sub: (x, y)} planned laser positions (px)
    name_xy = dict(sample_points or {})     # export point name -> (x, y) (the sidecar)
    if seed is not None:
        _swn = np.asarray(seed.wavenumbers, dtype=float)
        wn_ref = _swn if _swn.size else None
        for _k, _subs in (seed.point_spectra or {}).items():
            acc[_k] = {int(_s): np.asarray(_v, dtype=float)
                       for _s, _v in _subs.items()}
        groups.update(seed.groups or {})
        for _cid, _subs in (seed.sample_points or {}).items():
            sp_acc[int(_cid)] = {int(_s): (float(_xy[0]), float(_xy[1]))
                                 for _s, _xy in _subs.items()}
        carried_cell_round = {int(c): r for c, r in (seed.cell_round or {}).items()}
        carried_blank_round = {int(b): r for b, r in (seed.blank_round or {}).items()}
        seen_round = dict(carried_cell_round)
        if not seen_round and seed.round_id is not None:      # scalar-only seed (defensive)
            seen_round = {int(c): seed.round_id for c in seed.cell_ids}
    blank_remap: dict = {}                  # as-acquired blank id -> the id it is stored under
    for path in paths:
        names_spec, wn = reader(path)
        wn = np.asarray(wn, dtype=float)
        if wn_ref is None:
            wn_ref = wn
        elif wn.shape != wn_ref.shape or not np.allclose(wn, wn_ref):
            raise ValueError(
                f"wavenumber axis mismatch in {path!r}: bands must share one axis")
        for name, spec in names_spec.items():
            p = parse_point_name(name)
            if p.kind == "cell" and int(p.cell_id) in seen_round:
                raise ValueError(
                    f"cell {p.cell_id} measured in more than one round "
                    f"({seen_round[int(p.cell_id)]} and this round)")
            key = (p.kind, p.cell_id)
            if p.kind == "blank":
                key = ("blank", _blank_key_id(int(p.cell_id), blank_remap,
                                              carried_blank_round, acc))
            sub = acc.setdefault(key, {})
            if p.sub_point in sub:
                n_dup += 1                     # first-wins
                continue
            sub[p.sub_point] = np.asarray(spec, dtype=float)
            if p.kind == "cell":
                if p.group is not None:
                    groups.setdefault(p.cell_id, p.group)
                # Join on the parsed (cell_id, sub) identity — via the canonical unprefixed key —
                # so a group-prefixed acquired name still matches the unprefixed sidecar. Fall back to
                # the raw name for any caller that keyed the map by the full name.
                _xy = name_xy.get(f"c{int(p.cell_id)}_p{int(p.sub_point)}") or name_xy.get(name)
                if _xy is not None:
                    sp_acc.setdefault(int(p.cell_id), {})[int(p.sub_point)] = \
                        (float(_xy[0]), float(_xy[1]))

    cell_keys = sorted(k for k in acc if k[0] == "cell")
    n_cells = len(cell_keys)
    n_wn = wn_ref.shape[0] if wn_ref is not None else 0
    spectra = np.full((n_cells, n_wn), np.nan, dtype=float)
    cell_ids = np.zeros(n_cells, dtype=int)
    for row, (kind, cid) in enumerate(cell_keys):
        subs = acc[(kind, cid)]
        spectra[row] = np.mean(np.stack(list(subs.values())), axis=0)
        cell_ids[row] = cid
    n_blanks = sum(1 for k in acc if k[0] == "blank")
    return MergedResult(
        spectra=spectra, wavenumbers=(wn_ref if wn_ref is not None
                                      else np.zeros(0)),
        cell_ids=cell_ids, groups=groups, point_spectra=acc,
        n_duplicates=n_dup, n_blanks=n_blanks,
        n_blank_remapped=len(blank_remap), blank_id_remap=dict(blank_remap),
        # scalar round_id stays None until the caller stamps THIS round via .with_round; the seed's
        # per-cell provenance is carried forward so a unioned result keeps each cell's own round.
        cell_round=carried_cell_round, blank_round=carried_blank_round,
        sample_points=sp_acc,
    )


def merge_band_results_by_well(paths, *, reader=None, laser_nm: float = 532.0) -> dict:
    """Merge a multi-coverslip slide's returned bands into ONE per-cell dataset PER WELL.

    Returns ``{well_id: MergedResult}``. The read-back mirror of the segmentation split: a slide
    exports one point list whose names carry a ``'{plate_id}__'`` well token, so the returned points
    are routed by well (:func:`partition_result_by_well`) BEFORE merging, and each coverslip's subset
    then runs through the ORDINARY :func:`merge_band_results` on its well-stripped names. Routing before
    the merge is what keeps id 17 on A2 apart from id 17 on A4 without touching the merge's dedup,
    round-collision and blank-remap rules. Untagged points route under ``None`` (an ordinary
    single-well result), so a normal acquisition still works through this path unchanged.
    """
    if reader is None:
        def reader(_path):
            return read_pointlist_result(_path, laser_nm=laser_nm)
    cache = {path: reader(path) for path in paths}
    wells = set()
    for names_spec, _wn in cache.values():
        for name in names_spec:
            wells.add(strip_well(name)[0])
    out: dict = {}
    for well in sorted(wells, key=lambda w: (w is None, well_sort_key(w or ""))):   # A2 before A10
        def _well_reader(path, _well=well):
            names_spec, wn = cache[path]
            return partition_result_by_well(names_spec).get(_well, {}), wn
        out[well] = merge_band_results(paths, reader=_well_reader)
    return out


# 'cell_2671--Spectrum--075--Spec.Data 1' -> 'cell_2671'
_SPEC_SUFFIX_RE = re.compile(r"--Spectrum--.*$")


def _point_name_from_label(label: str) -> str:
    return _SPEC_SUFFIX_RE.sub("", str(label)).strip()


@dataclass(frozen=True)
class ScanCensus:
    """Everything a WITec spectra-export HEADER says about what was measured."""
    cell_ids: set = field(default_factory=set)     # cells, by source_label
    blank_ids: set = field(default_factory=set)    # BACKGROUND points, by blank id
    unparsed: list = field(default_factory=list)   # column names that classified as nothing
    blankish_unparsed: list = field(default_factory=list)   # ...of those, the probable blanks


def scan_point_census(header_line: str) -> ScanCensus:
    """Classify EVERY column of a WITec spectra-export header, cells AND blanks.

    The header is the comma-separated first row of a spectra export: an ``X-Axis`` column plus one
    column per acquired point, labelled ``{name}--Spectrum--NNN--Spec.Data 1``. This strips that suffix
    and runs the canonical :func:`parse_point_name`, so it recognises the CURRENT export naming
    ``c{cid}_p{k}`` (and gate-prefixed ``{group}c{cid}_p{k}``) as well as the legacy ``cell_{nnnn}``
    form. Only the header is consumed, so it is instant even on a multi-MB export.

    This returns the blanks rather than dropping them because the whole-population scan loader used to
    ask only :func:`scan_measured_cell_ids` — a function whose entire return type is a set of CELL ids
    — and therefore could not have reported a background point even in principle. The June 2026
    acquisition's 10 ``blank_*`` columns parsed correctly and were discarded at that boundary, in
    silence. A census makes the blanks representable, which is the precondition for reporting them.
    """
    cells, blanks, bad, blankish = set(), set(), [], []
    for label in str(header_line).split(","):
        _nm = _point_name_from_label(label)
        try:
            p = parse_point_name(_nm)
        except ValueError:
            # Already narrow: parse_point_name raises ONLY ValueError on a non-point column (the
            # ever-present X-Axis column, or a malformed label). Skipping it is correct — but a
            # genuinely malformed CELL column would silently vanish from the measured set, so surface
            # it at DEBUG (routine per-column skip; the common X-Axis non-match stays off at default
            # level so it can't spam).
            bad.append(_nm)
            if looks_like_blank(_nm):
                # Escalated above the routine X-Axis skip: this column ADVERTISES itself as a
                # background point and could not be classified, so a blank the instrument
                # actually measured is about to be invisible to the coverage view too.
                blankish.append(_nm)
                _logger.warning("a spectra-export column looks like a BACKGROUND point but its "
                                "name does not parse (%r) — it is not being counted anywhere",
                                _nm)
            else:
                _logger.debug("skipping a spectra-export column whose name did not parse to a point: %r",
                              label, exc_info=True)
            continue
        if p.kind == "cell":
            cells.add(int(p.cell_id))
        elif p.kind == "blank":
            blanks.add(int(p.cell_id))
    return ScanCensus(cell_ids=cells, blank_ids=blanks, unparsed=bad,
                      blankish_unparsed=blankish)


def scan_measured_cell_ids(header_line: str) -> set:
    """The cell ids measured in a WITec spectra-export HEADER line — :func:`scan_point_census`
    narrowed to its cells, which is all the coverage view needs.

    This exists because the coverage/scan path used to inline a ``cell[_]?0*(\\d+)`` regex that matched
    ONLY the legacy ``cell_{id}`` form — so a real WITec scan whose columns are ``c739_p0--Spectrum--…``
    (what this app actually exports) yielded zero measured cells and the coverage view silently failed.
    """
    return scan_point_census(header_line).cell_ids


def point_list_cell_ids(path) -> set:
    """The target cell ids in a WITec point-list CSV (``{name},x,y`` per row), via the same canonical
    parser — so it too handles ``c{cid}_p{k}`` and legacy ``cell_{nnnn}`` names, skipping blanks."""
    import csv as _csv
    out = set()
    with open(path, encoding="latin-1") as f:      # match read_pointlist_result; any byte decodes
        for row in _csv.reader(f):
            if not row:
                continue
            try:
                p = parse_point_name(row[0])
            except ValueError:
                # Already narrow: only a malformed name reaches here (c{cid}_p{k}/blank_N/cell_N all
                # parse). Skipping it is intended, but a corrupt point-list row would otherwise drop
                # silently from the target set — DEBUG-log it (rare; off at default level so no spam).
                _logger.debug("skipping a point-list row whose name did not parse: %r",
                              row[0], exc_info=True)
                continue
            if p.kind == "cell":
                out.add(int(p.cell_id))
    return out


def remaining_point_list_rows(path, measured_ids):
    """Yield the rows of a WITec point-list CSV whose cell is NOT already measured — the "export
    remaining targets" filter. A row is dropped only if its name parses to a *cell* whose id is in
    ``measured_ids``; blanks and rows that don't parse are kept (they are not measured cells).

    Uses the canonical :func:`parse_point_name`, so it drops the right rows for the current
    ``c{cid}_p{k}`` export naming as well as legacy ``cell_{nnnn}``. The previous inline
    ``cell[_]?0*(\\d+)`` filter matched neither the ``c{cid}_p{k}`` names this app exports nor them after
    a group prefix, so it never dropped anything and "export remaining" re-exported already-measured
    points.
    """
    import csv as _csv
    measured = set(int(m) for m in (measured_ids or ()))
    with open(path, encoding="latin-1") as f:      # match read_pointlist_result; any byte decodes
        for row in _csv.reader(f):
            if not row:
                continue
            try:
                p = parse_point_name(row[0])
                drop = p.kind == "cell" and int(p.cell_id) in measured
            except ValueError:
                # Already narrow (parse_point_name's only raise; p.cell_id is already int so the
                # `in measured` test can't raise). Behaviour unchanged: an unparseable row is KEPT
                # (drop=False) — it isn't a measured cell. DEBUG-log so a corrupt name that keeps a
                # row you expected dropped is diagnosable (rare; off at default level so no spam).
                _logger.debug("keeping a point-list row whose name did not parse "
                              "(treated as not-a-measured-cell): %r", row[0], exc_info=True)
                drop = False
            if not drop:
                yield row


def witec_nm_to_shift(axis_nm, laser_nm: float = 532.0):
    """Convert a wavelength axis (nm) to Raman shift (rel. 1/cm)."""
    axis_nm = np.asarray(axis_nm, dtype=float)
    return 1.0e7 * (1.0 / float(laser_nm) - 1.0 / axis_nm)


def read_pointlist_result(path, *, laser_nm: float = 532.0):
    """Read one WITec point-list ASCII export -> ({point_name: spectrum}, wn).

    Verified format (see Task 7): row0 = column labels
    `X-Axis,{name}--Spectrum--NNN--Spec.Data 1,...`; row1 = units; row2+ = numeric
    with column 0 the X axis. Point name = label text before '--Spectrum--'. If the
    X-axis unit (row1, col0) is nm it is converted to Raman shift with `laser_nm`;
    a 'rel. 1/cm' axis passes through unchanged.
    """
    path = Path(path)
    with path.open("r", encoding="latin-1") as f:
        labels = f.readline().rstrip("\r\n").split(",")   # CRLF-safe (Windows export)
        units = f.readline().rstrip("\r\n").split(",")
    if len(labels) < 2:
        raise ValueError(f"no point columns found in {path.name}")
    names = [_point_name_from_label(l) for l in labels[1:]]

    import pandas as pd
    arr = pd.read_csv(path, skiprows=2, header=None, dtype=float,
                      encoding="latin-1").to_numpy()
    axis = arr[:, 0].astype(float)
    cols = arr[:, 1:]                                   # (n_wn, n_points)
    if cols.shape[1] != len(names):
        raise ValueError(
            f"{path.name}: {cols.shape[1]} data columns vs {len(names)} labels")

    unit0 = (units[0].strip().lower() if units else "")
    wn = witec_nm_to_shift(axis, laser_nm) if unit0.startswith("nm") else axis
    names_spec = {name: cols[:, j].astype(float) for j, name in enumerate(names)}
    return names_spec, wn


def band_results_content_hash(res) -> str:
    """Canonical content hash of a merged band-results object — the SINGLE source used by both
    session bundling (copyforward dedup, ``session_io``) and the Explore staleness signature
    (``build_recipe``). Covers every array ``write_merged_npz`` serializes: per-cell means, axis,
    ids, gate-group labels, per-point sub-spectra, planned per-point XY (``sample_points``), and
    round provenance (``round_id``/``cell_round``/``blank_round``). Omitting any would let a re-merge
    that changed only that field copy a STALE bundle forward / reuse a STALE cached art. Returns a
    64-char sha256 hex. Byte-compatible with the historical session_io block (pinned by
    test_pointlist_content_hash)."""
    import hashlib
    h = hashlib.sha256()
    for a in (res.spectra, res.wavenumbers, res.cell_ids):
        h.update(np.ascontiguousarray(a).tobytes())
    h.update(repr(sorted((int(k), str(v))
                         for k, v in (getattr(res, "groups", None) or {}).items())).encode())
    for (knd, cid), subs in sorted((getattr(res, "point_spectra", None) or {}).items()):
        for s in sorted(subs):
            h.update(f"{knd}:{cid}:{s}:".encode())
            h.update(np.ascontiguousarray(subs[s]).tobytes())
    for cid, subs in sorted((getattr(res, "sample_points", None) or {}).items()):
        for s in sorted(subs):
            x, y = subs[s]
            h.update(f"xy:{int(cid)}:{int(s)}:{float(x)!r}:{float(y)!r}:".encode())
    h.update(repr((
        str(getattr(res, "round_id", None)),
        sorted((int(c), str(r)) for c, r in (getattr(res, "cell_round", None) or {}).items()),
        sorted((int(b), str(r)) for b, r in (getattr(res, "blank_round", None) or {}).items()),
    )).encode())
    return h.hexdigest()


def write_merged_npz(res: MergedResult, path) -> None:
    """Serialize a MergedResult to a ``.npz`` — per-cell means, wavenumbers, ids,
    the gate ``groups``, and the flattened per-point spectra — that
    :func:`read_merged_npz` round-trips. Lets a saved session rehydrate the banded
    analysis on reopen (parallel to how the pilot scan file round-trips)."""
    pc, psub, pkind, prows = [], [], [], []
    for (kind, cid), subs in (res.point_spectra or {}).items():
        # Keep BOTH cells and blanks: the blank sub-points are the background points
        # that enable background subtraction, so they MUST survive the session round-trip
        # (dropping them left a reopened session with "no blanks collected"). The kind is
        # stored alongside so read_merged_npz can rebuild the ('blank', id) keys.
        for s in sorted(subs.keys()):
            pc.append(int(cid)); psub.append(int(s)); pkind.append(str(kind))
            prows.append(np.asarray(subs[s], dtype=float))
    kw = dict(spectra=np.asarray(res.spectra), cell_ids=np.asarray(res.cell_ids),
              wavenumbers=np.asarray(res.wavenumbers))
    if res.groups:
        kw["group_cell_ids"] = np.asarray([int(c) for c in res.groups], dtype=int)
        kw["group_labels"] = np.asarray([str(res.groups[c]) for c in res.groups])
    # Cross-session round provenance (crit-2). Stored only when present so old readers/writers stay
    # backward-compatible; the scalar round_id is the newest round, cell_round is per-cell.
    if res.round_id is not None:
        kw["round_id"] = np.asarray(str(res.round_id))
    if res.cell_round:
        kw["round_cell_ids"] = np.asarray([int(c) for c in res.cell_round], dtype=int)
        kw["round_labels"] = np.asarray([str(res.cell_round[c]) for c in res.cell_round])
    if res.blank_round:
        kw["round_blank_ids"] = np.asarray([int(b) for b in res.blank_round], dtype=int)
        kw["round_blank_labels"] = np.asarray([str(res.blank_round[b]) for b in res.blank_round])
    if prows:
        kw["point_cell_ids"] = np.asarray(pc, dtype=int)
        kw["point_sub"] = np.asarray(psub, dtype=int)
        kw["point_kinds"] = np.asarray([str(k) for k in pkind])   # 'cell' | 'blank'
        kw["point_spectra"] = np.stack(prows)
    # Per-point PLANNED XY (§7). Written only when a sidecar-fed merge populated sample_points, so a
    # normal (non-grid) acquisition and every legacy npz stay byte-identical. Cell-only, keyed by
    # (cell_id, sub) — self-contained, independent of the point_spectra ordering (which includes blanks).
    # NOTE: session_io._brhash MUST include point_x/point_y or a re-merge that changes only XY (with the
    # per-cell mean/point_spectra unchanged) copies the stale bundle forward and drops the Phase-2 XY.
    if res.sample_points:
        sxc, sxs, sxx, sxy = [], [], [], []
        for cid, subs in res.sample_points.items():
            for s in sorted(subs.keys()):
                xy = subs[s]
                sxc.append(int(cid)); sxs.append(int(s))
                sxx.append(float(xy[0])); sxy.append(float(xy[1]))
        if sxc:
            kw["point_xy_cell_ids"] = np.asarray(sxc, dtype=int)
            kw["point_xy_sub"] = np.asarray(sxs, dtype=int)
            kw["point_x"] = np.asarray(sxx, dtype=float)
            kw["point_y"] = np.asarray(sxy, dtype=float)
    # Compressed: the per-point spectra array is the dominant, fastest-growing session payload (it drives
    # the ~1.6 GB session size). DEFLATE is a large win on float spectra and the read path is unchanged.
    np.savez_compressed(path, **kw)


def read_merged_npz(path) -> MergedResult:
    """Inverse of :func:`write_merged_npz` → a MergedResult (per-cell means,
    per-point spectra keyed ``(kind, id)->{sub: spec}`` with ``kind`` in
    ``{'cell','blank'}``, and gate groups). Blank sub-points are preserved so
    background subtraction survives the round-trip; an OLD npz that predates the
    ``point_kinds`` array reconstructs everything as ``'cell'`` (backward compatible)."""
    d = np.load(path, allow_pickle=False)
    # Invariant: exactly one mean spectrum per cell id. A partial/corrupt write that breaks this would
    # mis-align every downstream id<->spectrum lookup, so fail loudly rather than silently trust it.
    _sp = np.asarray(d["spectra"])
    _n_sp, _n_id = _sp.shape[0], np.asarray(d["cell_ids"]).shape[0]
    if _n_sp != _n_id:
        raise ValueError(f"corrupt merged npz {path}: {_n_sp} spectra rows vs {_n_id} cell_ids "
                         f"(partial write?) — id<->spectrum alignment cannot be trusted")
    # Var-axis alignment: one spectral column per wavenumber. A truncated/extra column silently shifts
    # every wavenumber label downstream (the alignment the analysis choke-point advertises), so fail loud.
    _n_wn = np.asarray(d["wavenumbers"]).shape[0]
    _n_col = _sp.shape[1] if _sp.ndim > 1 else 0
    if _n_col != _n_wn:
        raise ValueError(f"corrupt merged npz {path}: spectra have {_n_col} wavenumber column(s) vs "
                         f"{_n_wn} wavenumbers — the wavenumber axis is misaligned")
    groups = {}
    if "group_cell_ids" in d and "group_labels" in d:
        groups = {int(c): str(l)
                  for c, l in zip(d["group_cell_ids"], d["group_labels"])}
    point_spectra: dict = {}
    if all(k in d for k in ("point_cell_ids", "point_sub", "point_spectra")):
        _kinds = d["point_kinds"] if "point_kinds" in d else None
        # Invariant: the per-point parallel arrays must be equal length; a partial write that leaves them
        # mismatched would silently zip-truncate and mis-align id<->spectrum. Fail loudly instead.
        _lens = {"point_cell_ids": len(d["point_cell_ids"]), "point_sub": len(d["point_sub"]),
                 "point_spectra": len(d["point_spectra"])}
        if _kinds is not None:
            _lens["point_kinds"] = len(_kinds)
        if len(set(_lens.values())) != 1:
            raise ValueError(f"corrupt merged npz {path}: point_spectra parallel arrays have mismatched "
                             f"lengths {_lens} (partial write?) — id<->spectrum alignment cannot be trusted")
        # Every stored kind must be one this pipeline understands. Coercing an unknown kind to
        # 'cell' would feed measured background into the cell dataset; dropping it would lose an
        # acquired background silently. Both are worse than refusing to open the file.
        if _kinds is not None:
            _unknown = sorted({str(k) for k in _kinds} - {"cell", "blank"})
            if _unknown:
                raise ValueError(
                    f"corrupt merged npz {path}: unknown point kind(s) {_unknown} — expected only "
                    f"'cell' or 'blank'. Refusing to guess: treating an unknown point as a cell "
                    f"would mix measured background into the cell spectra, and dropping it would "
                    f"lose an acquired background point without a trace.")
        for i, (cid, sub, row) in enumerate(zip(d["point_cell_ids"], d["point_sub"],
                                                d["point_spectra"])):
            kind = str(_kinds[i]) if _kinds is not None else "cell"
            point_spectra.setdefault((kind, int(cid)), {})[int(sub)] = \
                np.asarray(row, dtype=float)
    sample_points: dict = {}
    if all(k in d for k in ("point_xy_cell_ids", "point_xy_sub", "point_x", "point_y")):
        _xlens = {k: len(d[k]) for k in ("point_xy_cell_ids", "point_xy_sub", "point_x", "point_y")}
        if len(set(_xlens.values())) != 1:
            raise ValueError(f"corrupt merged npz {path}: per-point XY parallel arrays have mismatched "
                             f"lengths {_xlens} (partial write?) — position<->id alignment cannot be trusted")
        for cid, sub, x, y in zip(d["point_xy_cell_ids"], d["point_xy_sub"],
                                  d["point_x"], d["point_y"]):
            sample_points.setdefault(int(cid), {})[int(sub)] = (float(x), float(y))
    n_blanks = sum(1 for k in point_spectra if k[0] == "blank")
    round_id = str(d["round_id"]) if "round_id" in d else None
    cell_round = {}
    blank_round = {}
    if "round_blank_ids" in d:          # absent on a session written before blanks carried a round
        blank_round = {int(b): str(l) for b, l in zip(d["round_blank_ids"], d["round_blank_labels"])}
    if "round_cell_ids" in d and "round_labels" in d:
        cell_round = {int(c): str(l) for c, l in zip(d["round_cell_ids"], d["round_labels"])}
    return MergedResult(
        spectra=np.asarray(d["spectra"], dtype=float),
        wavenumbers=np.asarray(d["wavenumbers"], dtype=float),
        cell_ids=np.asarray(d["cell_ids"], dtype=int),
        groups=groups, point_spectra=point_spectra, n_blanks=n_blanks,
        round_id=round_id, cell_round=cell_round, blank_round=blank_round,
        sample_points=sample_points)
