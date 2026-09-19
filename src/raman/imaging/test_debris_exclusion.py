"""Tests for the debris EXCLUSION machinery — stamping, re-deriving and undoing a debris verdict.

The classification rule (which object is debris) is debris_filter's. This module is what makes a
verdict an auditable, reversible, re-derivable exclusion, and every test here INJECTS the rule so it
tests the machinery and not the thresholds.

A debris exclusion drops that cell's Raman from every downstream statistic at the analysis-ingest
choke-point, so the per-cell metrics AND the policy that judged them are stored on the cell: a later
scale change must RE-DERIVE the verdict, never silently re-label it, and must never quietly re-admit
debris either.
"""
import pytest

from raman.imaging import debris_exclusion as dbx

_POLICY = {"rule": "debris/1", "min_area_px": 517, "dark_p05": 0.70,
           "validated_um_per_px": 0.933}


def _cells():
    return [{"id": 1, "x": 10.0, "y": 10.0, "area_px": 900},
            {"id": 2, "x": 20.0, "y": 20.0, "area_px": 300},
            {"id": 3, "x": 30.0, "y": 30.0, "area_px": 400, "excluded": True,
             "excl_reason": "manual"}]


def test_mark_stamps_the_reason_the_metrics_and_the_policy():
    cells = _cells()
    marked = dbx.mark(cells, {2: {"area_px": 300, "p05_d": 0.93, "dark_frac_d": 0.02,
                                  "d_wall_px": 640.0}}, policy=_POLICY)
    assert [c["id"] for c in marked] == [2]
    c2 = cells[1]
    assert c2["excluded"] is True and c2["excl_reason"] == dbx.REASON == "debris"
    assert c2["debris_metrics"]["p05_d"] == 0.93
    assert c2["debris_policy"] == _POLICY and c2["debris_policy"] is not _POLICY, \
        "stored by value: the policy is a record of what judged this cell, not a live reference"
    assert cells[0].get("excluded") is not True, "an unjudged cell is untouched"


def test_mark_never_overrides_a_manual_exclusion():
    """A manual click-exclude always wins and always persists (targeting_gating:41). Relabelling one
    as debris would lose the operator's own judgement and make the audit trail lie."""
    cells = _cells()
    marked = dbx.mark(cells, {3: {"area_px": 400, "p05_d": 0.5, "dark_frac_d": 0.4,
                                  "d_wall_px": 900.0}}, policy=_POLICY)
    assert marked == []
    assert cells[2]["excl_reason"] == "manual"


def test_mark_leaves_a_no_nucleus_exclusion_alone_but_takes_over_a_polygon_gate():
    """"no_nucleus" is sticky and nothing re-derives it from a polygon: _recompute_spatial_gates keeps it
    only while the reason is still written on the cell. Overwritten with "debris", a later Restore Debris
    would clear it and the recompute would re-admit a cell that still has no nucleus — measured on the
    real handlers before this guard. A polygon gate is different: the recompute re-applies it from its
    polygon, so a debris verdict can take its place and nothing is lost when the debris is restored."""
    cells = [{"id": 5, "x": 1.0, "y": 1.0, "area_px": 300, "excluded": True, "excl_reason": "no_nucleus"},
             {"id": 6, "x": 2.0, "y": 2.0, "area_px": 300, "excluded": True, "excl_reason": "region"}]
    marked = dbx.mark(cells, {5: {"area_px": 300}, 6: {"area_px": 300}}, policy=_POLICY)
    assert [c["id"] for c in marked] == [6], \
        "only the polygon-gated cell (the control) may be marked; the no-nucleus one must be left alone"
    assert cells[0]["excl_reason"] == "no_nucleus" and "debris_metrics" not in cells[0]


def test_a_second_mark_with_the_same_verdicts_marks_nothing_new():
    """mark returns the NEWLY marked cells, and the caller writes one exclusions_log.csv row and one
    "Excluded N" count per cell it returns. A cell already excluded as debris is not newly marked, so a
    second press of Remove Debris must return nothing: otherwise the audit trail gains a duplicate row
    and the log reports removals that did not happen (measured through the real handler before this
    guard: two "excluded_debris" rows and "Excluded 1 of 2" twice for one cell).

    Its stored record is left as it is, too: it is the evidence the audited exclusion was made on, so a
    later press under another policy must not rewrite it underneath that audit row."""
    cells = _cells()
    first = dbx.mark(cells, {2: {"area_px": 300, "p05_d": 0.93}}, policy=_POLICY)
    assert [c["id"] for c in first] == [2], "control: the first press marks the cell"
    later_policy = dict(_POLICY, min_area_px=600)
    again = dbx.mark(cells, {2: {"area_px": 300, "p05_d": 0.50}}, policy=later_policy)
    assert again == [], "the cell was already excluded as debris: nothing is newly marked"
    assert cells[1]["debris_metrics"] == {"area_px": 300, "p05_d": 0.93}
    assert cells[1]["debris_policy"] == _POLICY


def test_redecide_re_derives_from_the_cells_OWN_stored_metrics():
    cell = {"id": 2, "excluded": True, "excl_reason": "debris",
            "debris_metrics": {"area_px": 300}, "debris_policy": _POLICY}
    assert dbx.redecide(cell, lambda m, p: m["area_px"] < p["min_area_px"]) is True
    assert dbx.redecide(cell, lambda m, p: m["area_px"] > 100000) is False, \
        "a rule that no longer calls it debris must FREE the cell, not preserve the label forever"


def test_redecide_is_None_when_there_is_nothing_to_re_derive_from():
    """The verdict cannot be recomputed. None is not False: the caller keeps the exclusion and says
    so, rather than silently re-admitting debris into the dataset."""
    assert dbx.redecide({"excl_reason": "debris"}, lambda m, p: True) is None
    assert dbx.redecide({"excl_reason": "debris", "debris_metrics": {}}, lambda m, p: True) is None


def test_redecide_is_None_when_the_rule_itself_raises():
    """A policy record from a future build the rule cannot read must not take the load down, and must
    not be read as "not debris" either."""
    cell = {"excl_reason": "debris", "debris_metrics": {"area_px": 300}, "debris_policy": _POLICY}

    def _boom(_m, _p):
        raise KeyError("some_field_this_build_does_not_have")
    assert dbx.redecide(cell, _boom) is None


def test_redecide_is_None_when_the_rule_itself_answers_None():
    """The real rule (debris_filter.is_debris) answers None when a metric or threshold it needs is not
    in the record. bool(None) is False, so passing that answer straight through would FREE the cell:
    the one direction this module exists to prevent, a verdict nothing could re-check silently read as
    "not debris" and the cell's Raman back in every statistic."""
    cell = {"excl_reason": "debris", "debris_metrics": {"area_px": 300}, "debris_policy": _POLICY}
    assert dbx.redecide(cell, lambda m, p: None) is None
    assert dbx.redecide(cell, lambda m, p: False) is False, "control: a real False still frees it"


def test_restore_clears_only_the_debris_exclusions_and_their_records():
    cells = _cells()
    dbx.mark(cells, {2: {"area_px": 300}}, policy=_POLICY)
    freed = dbx.restore(cells)
    assert [c["id"] for c in freed] == [2]
    assert cells[1].get("excluded") is False and "excl_reason" not in cells[1]
    assert "debris_metrics" not in cells[1] and "debris_policy" not in cells[1], \
        "a restored cell carries no stale verdict that a later recompute could resurrect"
    assert cells[2]["excl_reason"] == "manual", "Restore All is about debris, not about every gate"
