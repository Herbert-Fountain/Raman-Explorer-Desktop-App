"""round_filter.py — view ONE acquisition round's cells, or all of them combined. Pure, no Qt.

A re-acquired well holds cells from several visits in one dataset, distinguished by the per-cell
``round_id`` obs column. Sometimes that is exactly what you want (compare storage timepoints); other
times you want to look at a single visit on its own — is round 2 well-behaved, does round 1 look like
it did before, is a cluster an artifact of one visit?

The DEFAULT is every round combined. A filter that silently defaulted to one round would quietly
answer a different question than the one asked, and on a legacy single-round well there is nothing to
choose anyway.

This filters a VIEW. It subsets the per-cell arrays and leaves the shared axes (``wn``) and the
non-per-cell entries alone, so a filtered art stays a valid art for every downstream consumer.
"""
from __future__ import annotations

import numpy as np

ALL_ROUNDS = None      # the default: every round combined


def rounds_in(art):
    """The acquisition rounds present in ``art``, in first-appearance order — the order cells were
    ingested, which is round order. Empty when the art has no round column (a legacy well)."""
    rid = (art or {}).get("round_id")
    if rid is None:
        return []
    seen, out = set(), []
    for r in np.asarray(rid, dtype=object).reshape(-1):
        s = str(r)
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def round_table(art, sessions=None):
    """Per-round summary rows for the acquisition-rounds table — one dict per round PRESENT in ``art``,
    in round (first-appearance) order. Pure, no Qt.

    Each row is ``{"round_id", "label", "date", "n_cells", "n_spectra"}``:
      - ``round_id`` — the stored keyspace id (the checkbox value + the ``round_id`` obs value),
      - ``label`` — the eye-formatted round name (``pretty_round_id``: ``"r2"`` → "round 2"),
      - ``date`` — the operator-confirmed ``acq_date`` joined from ``sessions`` (``""`` for a legacy /
        draft round that has no session row),
      - ``n_cells`` — how many cells the art tags with this round,
      - ``n_spectra`` — the total number of point spectra measured across those cells.

    Counts are read from the ART (the aligned, filter-consistent truth), NOT from a session's
    ``measured_cell_ids``: a legacy ``session0`` cell has no session row, and a draft session's id list
    can be empty. Per-cell point count = ``len(point_spectra[cell_id])`` (a dict of sub-index→spectrum)."""
    from raman.core.acquisition_session import pretty_round_id as _pri
    rs = rounds_in(art)
    if not rs:
        return []
    _a = art or {}
    rid = np.asarray(_a.get("round_id"), dtype=object).reshape(-1)
    _ids = _a.get("ids")
    ids = np.asarray(_ids).reshape(-1) if _ids is not None else np.array([], dtype=int)
    ps = _a.get("point_spectra") or {}
    def _pcount(cid):                          # tolerate int- or str-keyed point_spectra
        _d = ps.get(cid)
        if _d is None:
            _d = ps.get(str(cid), {})
        return len(_d or {})
    _date = {}
    for s in (sessions or []):
        _sid = s.get("session_id") if isinstance(s, dict) else getattr(s, "session_id", None)
        _dat = s.get("acq_date") if isinstance(s, dict) else getattr(s, "acq_date", None)
        if _sid is not None:
            _date[str(_sid)] = _dat
    out = []
    for r in rs:
        mask = np.array([str(x) == r for x in rid], dtype=bool)
        cids = [int(c) for c, m in zip(ids, mask) if m]
        _lbl = _pri(r) or r                    # "r2" → "round 2"; capitalise for the eye ("Round 2")
        out.append({"round_id": r, "label": (_lbl[:1].upper() + _lbl[1:]),
                    "date": _date.get(r) or "", "n_cells": int(mask.sum()),
                    "n_spectra": int(sum(_pcount(c) for c in cids))})
    return out


def round_mask(art, selected):
    """Boolean ``(n_cells,)`` mask selecting ``selected`` (a round id, or an iterable of them).
    ``selected is ALL_ROUNDS`` → every cell. Unknown/absent round column → every cell (a legacy well
    has one implicit round, so 'filter' is meaningless rather than empty)."""
    _a = art or {}
    rid = _a.get("round_id")
    _ids = _a.get("ids")
    # NB: `_ids or []` would raise — numpy arrays have no unambiguous truth value. Explicit None check.
    n = 0 if _ids is None else len(np.asarray(_ids).reshape(-1))
    if rid is None or selected is ALL_ROUNDS:
        return np.ones(n, dtype=bool)
    want = {str(selected)} if isinstance(selected, str) else {str(s) for s in selected}
    return np.array([str(r) in want for r in np.asarray(rid, dtype=object).reshape(-1)], dtype=bool)


def filter_art(art, selected):
    """``art`` restricted to ``selected`` rounds. ``ALL_ROUNDS`` (the default) returns the SAME object,
    not a copy — the common path must cost nothing and must not break identity for callers that hold
    the live art.

    Subsets every per-cell entry aligned to ``ids`` and passes the rest through untouched:
      - per-cell ARRAYS (``spectra``, ``xs``/``ys``/``area``, ``round_id``, ``batch_id``,
        ``spectra_raw``) are masked positionally by the generic ndarray/list branch;
      - per-cell POSITIONAL column-dicts (``fl`` = ``{channel: (N,) values}`` and ``sample_meta`` =
        ``{col: (N,) values}``) have each column masked;
      - cid-keyed layers (``point_spectra``/``gate_group`` and the raw + reserved point layers
        ``point_spectra_raw``/``point_xy``/``point_region``/``point_fl``) are filtered BY CELL ID;
      - shared / dataset-level entries pass through untouched: the ``wn`` and ``wn_raw`` axes, the
        ``area_label``, the identity scalars ``experiment_id``/``well_id``, and ``fl_cid``
        (``{channel: cid}`` channel metadata — NOT per-cell, so masking or cid-filtering it would wrongly
        drop FL channels). ``wn_raw`` is the native/uncropped axis (length = #wavenumbers, NOT #cells) and
        must be protected explicitly: were a well ever to have #cells == #wavenumbers, the generic
        ndarray branch would otherwise mask it as if it were per-cell."""
    if selected is ALL_ROUNDS or art is None or not len(art):
        return art
    mask = round_mask(art, selected)
    if mask.all():
        return art
    ids = np.asarray(art.get("ids")).reshape(-1)
    keep_ids = {int(i) for i in ids[mask]}
    out = dict(art)
    for k, v in art.items():
        # `fl_cid` is {channel_name: cid} channel metadata (not per-cell / not cid-keyed); pass it
        # through with the shared axis + label + identity scalars rather than trying to index it.
        if v is None or k in ("wn", "wn_raw", "area_label", "fl_cid"):
            continue
        if isinstance(v, np.ndarray) and v.shape[:1] == mask.shape:
            out[k] = v[mask]
        elif isinstance(v, list) and len(v) == mask.size:
            out[k] = [x for x, m in zip(v, mask) if m]
        elif isinstance(v, dict) and k in ("point_spectra", "gate_group", "point_spectra_raw",
                                           "point_xy", "point_region", "point_fl"):
            # cid-keyed layers (per-point spectra/regions + reserved slots) — filter by CELL ID.
            out[k] = {c: s for c, s in v.items() if int(c) in keep_ids}
        elif isinstance(v, dict) and k in ("fl", "sample_meta"):
            # {channel/col: (n_cells,) values} — each column is per-cell POSITIONAL, so each is masked.
            out[k] = {ch: (np.asarray(a)[mask] if a is not None and len(np.asarray(a)) == mask.size
                           else a) for ch, a in v.items()}
    return out


def locked_calibration_note(scale, from_round, from_date):
    """A one-line disclosure that the pixel scale is INHERITED from the first acquisition, not fit
    fresh this visit. ``""`` when nothing is locked (a first acquisition IS the calibration, so there
    is nothing inherited to disclose, and a note on every ordinary session would be noise).

    Shown because an inherited value is otherwise indistinguishable on screen from a freshly-fitted
    one. The operator needs to know that the µm/px driving every cell area came from round 1's ~40
    landmarks rather than today's handful — that is WHY areas stay comparable across visits, and it is
    also what they would need to question if the objective were ever genuinely changed."""
    if not scale or not from_round:
        return ""
    _when = f", {from_date}" if from_date else ""
    return (f"Pixel scale locked to the first acquisition ({from_round}{_when}): "
            f"{float(scale):.4f} µm/px. Re-registration re-fits position only — µm/px is an optical "
            f"constant, so it is inherited, not re-measured, and cell areas stay comparable across "
            f"rounds.")


def view_banner(art, selected, sessions=None):
    """A one-line note for a viewer: which cells are on screen. ``""`` when there is nothing to
    disambiguate (a legacy well, or one round) — a banner on every pre-re-acquisition session would be
    noise.

    Every window fed by the round selector shows this, because a figure or a statistic read off the
    wrong subset is a SILENT error: the plot looks perfectly normal, it just answers a different
    question. Naming the rounds ("all rounds combined (r1, r2)") rather than only the count means a
    reader can tell WHICH visits a combined view spans."""
    rs = rounds_in(art)
    if len(rs) < 2:
        return ""
    _all = (selected is ALL_ROUNDS
            or (not isinstance(selected, str) and set(str(s) for s in selected) == set(rs)))
    if _all:
        return f"Showing: all rounds combined ({', '.join(rs)})"
    return f"Showing: {describe(art, selected, sessions)} only"


def apply_round_view(art, selected):
    """The art a viewer should render for the current round selection.

    Deliberately the SAME call for every consumer. ``results_window`` builds one ``ctx.get_data()``
    from one art, and Ask / Clustering / Heatmap / Group Stats all read through it, so applying the
    view there gives every Results feature the selector at once — and makes it impossible for two tabs
    to disagree about which cells they are showing."""
    return filter_art(art, selected)


def describe(art, selected, sessions=None):
    """A short label for the current view — what a reader of a figure needs to know about which cells
    it covers. ``ALL_ROUNDS`` names the count so 'combined' is never mistaken for 'one visit'.

    ``selected`` may be ``ALL_ROUNDS`` (every round), a single round id (a str), or an iterable of
    round ids (the multi-select "Show" checkboxes). A set that happens to cover every round reads as
    combined; a strict subset of two-or-more reads as "a + b (2 of N)".

    The round id is formatted for the eye (``r2`` → "Round 2", ``session0`` → "Session 0"); the stored
    id is the keyspace and is never rewritten. Capitalised by slicing rather than ``str.capitalize()``,
    which would lowercase the rest of an id it does not recognise."""
    from raman.core.acquisition_session import pretty_round_id as _pri
    rs = rounds_in(art)
    if selected is ALL_ROUNDS:
        return f"All rounds ({len(rs)})" if len(rs) > 1 else "All cells"
    # An iterable of round ids (multi-select). A str is a single round id and falls through below.
    if not isinstance(selected, str):
        want = {str(s) for s in selected}
        if rs and want == set(rs):             # every round checked ≡ combined
            return f"All rounds ({len(rs)})"
        # Order by round (first-appearance) order so the label is DETERMINISTIC and reads naturally
        # ("round 1 + round 2", never a set's arbitrary iteration order); unknown ids sort in last.
        ordered = [r for r in rs if r in want] + sorted(w for w in want if w not in set(rs))
        if len(ordered) != 1:
            _labels = [(_pri(w) or w) for w in ordered]
            _tail = f" ({len(ordered)} of {len(rs)})" if rs else ""
            return " + ".join(_labels) + _tail
        selected = ordered[0]                  # single-element set → the one-round label below
    _date = None
    for s in (sessions or []):
        _sid = s.get("session_id") if isinstance(s, dict) else getattr(s, "session_id", None)
        if str(_sid) == str(selected):
            _date = s.get("acq_date") if isinstance(s, dict) else getattr(s, "acq_date", None)
    _lbl = _pri(selected) or str(selected)
    return _lbl[:1].upper() + _lbl[1:] + (f" ({_date})" if _date else "")
