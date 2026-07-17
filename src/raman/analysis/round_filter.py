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

    Subsets every per-cell array/dict aligned to ``ids`` and passes the rest through untouched:
    ``wn`` is a shared axis, and the per-cell dicts (``point_spectra``, ``gate_group``, ``fl_cid``) are
    keyed BY CELL ID, so they are filtered by key rather than position."""
    if selected is ALL_ROUNDS or art is None or not len(art):
        return art
    mask = round_mask(art, selected)
    if mask.all():
        return art
    ids = np.asarray(art.get("ids")).reshape(-1)
    keep_ids = {int(i) for i in ids[mask]}
    out = dict(art)
    for k, v in art.items():
        if v is None or k in ("wn", "area_label"):
            continue
        if isinstance(v, np.ndarray) and v.shape[:1] == mask.shape:
            out[k] = v[mask]
        elif isinstance(v, list) and len(v) == mask.size:
            out[k] = [x for x, m in zip(v, mask) if m]
        elif isinstance(v, dict) and k in ("point_spectra", "gate_group", "fl_cid"):
            out[k] = {c: s for c, s in v.items() if int(c) in keep_ids}
        elif isinstance(v, dict) and k == "fl":
            # {channel: (n_cells,) values} — each channel is per-cell, so each is masked.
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
    if selected is ALL_ROUNDS:
        return f"Showing: all rounds combined ({', '.join(rs)})"
    return f"Showing: {describe(art, selected, sessions)} only"


def apply_round_view(art, selected):
    """The art a viewer should render for the current round selection.

    Deliberately the SAME call for every consumer. ``results_window`` builds one ``ctx.get_data()``
    from one art, and Ask / Clustering / Heatmap / Group Stats all read through it, so applying the
    view there gives every Results feature the selector at once — and makes it impossible for two tabs
    to disagree about which cells they are showing."""
    return filter_art(art, selected)


def round_choices(art, sessions=None):
    """``[(label, value), …]`` for a round selector — ``("All rounds (N)", ALL_ROUNDS)`` FIRST, then one
    entry per round labelled with its date.

    Combined is first because it is the default: it is the whole dataset, and the honest landing state.
    Returns ``[]`` when there is nothing to choose (a legacy well, or a single round) — offering a
    one-entry combo would imply a choice that does not exist."""
    rs = rounds_in(art)
    if len(rs) < 2:
        return []
    return ([(describe(art, ALL_ROUNDS), ALL_ROUNDS)]
            + [(describe(art, r, sessions), r) for r in rs])


def describe(art, selected, sessions=None):
    """A short label for the current view — what a reader of a figure needs to know about which cells
    it covers. ``ALL_ROUNDS`` names the count so 'combined' is never mistaken for 'one visit'.

    The round id is formatted for the eye (``r2`` → "Round 2", ``session0`` → "Session 0"); the stored
    id is the keyspace and is never rewritten. Capitalised by slicing rather than ``str.capitalize()``,
    which would lowercase the rest of an id it does not recognise."""
    from raman.core.acquisition_session import pretty_round_id as _pri
    rs = rounds_in(art)
    if selected is ALL_ROUNDS:
        return f"All rounds ({len(rs)})" if len(rs) > 1 else "All cells"
    _date = None
    for s in (sessions or []):
        _sid = s.get("session_id") if isinstance(s, dict) else getattr(s, "session_id", None)
        if str(_sid) == str(selected):
            _date = s.get("acq_date") if isinstance(s, dict) else getattr(s, "acq_date", None)
    _lbl = _pri(selected) or str(selected)
    return _lbl[:1].upper() + _lbl[1:] + (f" ({_date})" if _date else "")
