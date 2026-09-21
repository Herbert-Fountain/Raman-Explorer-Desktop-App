"""debris_exclusion.py — turn a debris VERDICT into an auditable, reversible, re-derivable exclusion.
Pure: no Qt, no I/O, no pixels.

WHERE THE LINE IS. ``debris_filter`` decides which object is debris, from pixels. This module does
everything that makes such a decision safe to keep: it stamps the reason the rest of the app already
understands (``excl_reason``), stores the per-cell METRICS and the POLICY that judged them beside the
cell, re-derives the verdict on demand, and undoes it.

WHY THE METRICS AND THE POLICY ARE STORED. A debris exclusion drops that cell's Raman from every
downstream viewer and statistic at the analysis-ingest choke-point. The thresholds ship in PIXELS with
the scale they were validated at recorded (the objective formula gives 0.755 µm/px on the real slide
against the 0.933 the fitted wells imply — a µm-valued threshold would move 35% in area between them),
so when the scale changes the verdict must be RE-DERIVED from what was measured, never silently
re-labelled and never silently dropped.

WHY THE RULE IS INJECTED. :func:`redecide` takes the deciding callable rather than importing it. That
keeps this module free of the pixel layer, keeps the rule in exactly one place, and lets these tests
exercise the machinery without the thresholds.
"""
from __future__ import annotations

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("debris")

#: The ``excl_reason`` a debris exclusion carries. Named once, because it has to match in four places:
#: the gate recompute's re-derive branch, the canvas's grey bucket, the audit log, and the CSV.
REASON = "debris"

#: Exclusion reasons :func:`mark` never relabels: each persists only while it is written on the cell.
#: This list is :func:`mark`'s alone. The recompute that KEEPS these reasons
#: (``targeting_gating.GatingMixin._recompute_spatial_gates``) tests them one at a time and not against
#: this tuple, because what it does with each differs: "manual" always wins, while "no_nucleus" holds
#: only while the cell still has no nucleus. A reason added here therefore needs a branch added there
#: too, or it will be re-derived away on the operator's next gate change.
_STICKY_REASONS = ("manual", "no_nucleus")


def mark(cells, verdicts: dict, *, policy: dict) -> list:
    """Exclude every cell named in ``verdicts`` as debris; return the cells NEWLY marked.

    ``verdicts`` is ``{cell_id: metrics}`` for the cells the rule judged debris. Each gets
    ``excluded=True``, ``excl_reason="debris"``, its own ``debris_metrics``, and a COPY of the
    ``policy`` that produced them — by value, because it is a record of what judged this cell, not a
    live reference that a later edit could rewrite underneath it.

    A cell already excluded for a STICKY reason is left alone — a reason nothing re-derives from a
    polygon, so relabelling it would lose it:

    * ``"manual"``: a click-exclude always wins and always persists (``_recompute_spatial_gates``), and
      relabelling one as debris would lose the operator's own judgement and make the audit trail
      describe a decision nobody made;
    * ``"no_nucleus"``: kept by the recompute only while the reason is written on the cell. Relabelled,
      a later Restore Debris would clear it and the recompute would re-admit a cell that still has no
      nucleus.

    A cell gated out by a region or include polygon IS marked: the recompute re-applies that gate from
    its polygon, so nothing is lost when the debris exclusion is restored.

    A cell ALREADY excluded as debris is not newly marked, so it is neither returned nor touched. Its
    stored metrics and policy stay as they are: they are the evidence its audited exclusion was made
    on, and rewriting them under a later press would leave the audit row describing a record the cell
    no longer carries.

    Returns the newly-marked cells so the caller can audit-log exactly those, rather than re-logging
    a cell that was already excluded on a previous press.
    """
    marked = []
    for cell in cells or []:
        metrics = verdicts.get(cell.get("id"))
        if metrics is None:
            continue
        if cell.get("excluded") and cell.get("excl_reason") in _STICKY_REASONS:
            continue
        if cell.get("excluded") and cell.get("excl_reason") == REASON:
            continue              # excluded as debris on an earlier press: nothing new to mark or log
        cell["excluded"] = True
        cell["excl_reason"] = REASON
        cell["debris_metrics"] = dict(metrics)
        cell["debris_policy"] = dict(policy)
        marked.append(cell)
    return marked


def redecide(cell, decide):
    """Is this cell STILL debris? ``True`` / ``False``, or ``None`` when it cannot be re-derived.

    ``decide(metrics, policy) -> bool | None`` is the rule, injected. ``None`` is a third answer and
    not a synonym for ``False``: a cell whose metrics or policy were not stored (or whose policy this
    build cannot read) has a verdict that cannot be recomputed. Reading that as "not debris" would
    silently re-admit debris into the dataset; reading it as "debris" without saying so would be a
    label nothing can check. The caller keeps the exclusion AND reports the count.

    The rule may answer ``None`` itself (``debris_filter.is_debris`` does, when the record lacks a
    metric or threshold it needs), and that answer is passed through as ``None``. Coercing it with
    ``bool`` would make it ``False`` and free the cell — the silent re-admission this function exists
    to prevent.
    """
    if cell.get("excl_reason") != REASON:
        return None
    metrics = cell.get("debris_metrics")
    policy = cell.get("debris_policy")
    if not metrics or not policy:
        return None
    try:
        verdict = decide(metrics, policy)
    except Exception:
        _logger.debug("a debris verdict could not be re-derived for cell %r",
                      cell.get("id"), exc_info=True)
        return None
    return None if verdict is None else bool(verdict)


def clear(cell) -> None:
    """Strip the debris exclusion AND its stored verdict from ``cell``, in place.

    The records go with the exclusion. A freed cell that kept ``debris_metrics`` and ``debris_policy``
    would carry a verdict no longer in force, and anything that reads them later (an export, a per-well
    count, a re-mark that merges records) would report a judgement the cell is no longer under.
    """
    cell["excluded"] = False
    cell.pop("excl_reason", None)
    cell.pop("debris_metrics", None)
    cell.pop("debris_policy", None)


def restore(cells) -> list:
    """Undo every debris exclusion; return the cells freed. Other reasons are untouched — this is
    "Restore All" for the debris rule, not for every gate."""
    freed = []
    for cell in cells or []:
        if cell.get("excl_reason") == REASON:
            clear(cell)
            freed.append(cell)
    return freed
