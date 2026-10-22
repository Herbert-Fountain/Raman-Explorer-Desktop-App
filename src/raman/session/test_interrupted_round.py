"""Tests for interrupted_round.py — the durable record of an in-progress round (P2-1). Qt-free."""
import json
import os

from raman.session import interrupted_round as ir


def test_write_then_read_round_trips_the_draft_identity(tmp_path):
    sess = str(tmp_path / "well.zip")
    p = ir.write_record(sess, session_id="r2", acq_date="2026-01-11", targeted_ids=[5, 3, 9])
    assert p == sess + ir.SUFFIX and os.path.exists(p)
    rec = ir.read_record(sess)
    assert rec["session_id"] == "r2" and rec["acq_date"] == "2026-01-11"
    assert rec["exported"] is True and rec["committed"] is False
    assert rec["targeted_ids"] == [3, 5, 9]                 # sorted; the laser was SENT to these


def test_targeted_is_not_measured(tmp_path):
    # THE load-bearing invariant: measured == has point spectra. targeted_ids is what the laser was
    # sent to, never a measurement -- measured_cell_ids is the auto-exclude pool, so recording a merely
    # targeted cell as measured would freeze it out of every future round while holding zero spectra.
    sess = str(tmp_path / "well.zip")
    ir.write_record(sess, session_id="r2", acq_date="2026-01-11", targeted_ids=[1, 2])
    rec = ir.read_record(sess)
    assert "measured_cell_ids" not in rec and "measured_ids" not in rec


def test_read_returns_none_when_there_is_no_record(tmp_path):
    # The ordinary case: the last round was committed or discarded, so nothing is pending.
    assert ir.read_record(str(tmp_path / "well.zip")) is None


def test_clear_removes_the_record_and_touches_nothing_else(tmp_path):
    # Discard's ONLY write. The session file itself must be byte-identical afterwards -- that is the
    # whole reason the record is a sidecar rather than a field inside the session.
    sess = tmp_path / "well.zip"
    sess.write_bytes(b"PK-not-a-real-zip-but-must-not-change")
    before = sess.read_bytes()
    ir.write_record(str(sess), session_id="r2", acq_date="2026-01-11", targeted_ids=[1])
    assert ir.clear_record(str(sess)) is True
    assert ir.read_record(str(sess)) is None
    assert sess.read_bytes() == before                      # the session was never rewritten
    assert ir.clear_record(str(sess)) is False              # idempotent: nothing left to remove


def test_an_unsaved_well_has_no_record_and_does_not_raise(tmp_path):
    # No session file to sit beside (a fresh well) -> nothing to protect, and no crash.
    assert ir.sidecar_path(None) is None
    assert ir.write_record(None, session_id="r1", acq_date="2026-01-01", targeted_ids=[1]) is None
    assert ir.read_record(None) is None
    assert ir.clear_record(None) is False


def test_a_corrupt_record_reads_as_none_rather_than_blocking_the_load(tmp_path):
    # An unusable record must never stop the operator opening their well.
    sess = str(tmp_path / "well.zip")
    with open(sess + ir.SUFFIX, "w", encoding="utf-8") as fh:
        fh.write("{not json")
    assert ir.read_record(sess) is None


def test_the_record_feeds_reconcile_action_and_asks_to_reconcile(tmp_path):
    # The point of the record: it is exactly the draft_meta reconcile_action needs, which previously
    # had NO data source (drafts were in-memory only, so on reopen there was never anything to find).
    from raman.targeting.targeting_export import reconcile_action
    sess = str(tmp_path / "well.zip")
    ir.write_record(sess, session_id="r2", acq_date="2026-01-11", targeted_ids=[5, 6, 7])
    rec = dict(ir.read_record(sess), measured_ids=[5])      # only cell 5 came back with spectra
    out = reconcile_action(rec)
    assert out["action"] == "reconcile"
    assert out["measured"] == {5}
    assert out["targeted_not_measured"] == {6, 7}           # exported but never measured -> NOT burned


def test_a_second_export_of_the_same_round_adds_to_the_record(tmp_path):
    # A round exported more than once (Export Remaining Targets; until 2026-10-21 a slide exported well by
    # well under "Wells to export") is SEVERAL exports of ONE draft round. The record is "the set of cells whose coordinates the laser already has", so it
    # has to grow: replacing it per export left only the last well, and a crash then offered the
    # operator 12 cells when the laser held 512.
    sess = str(tmp_path / "well.zip")
    ir.write_record(sess, session_id="r3", acq_date="2026-01-11", targeted_ids=[1, 2, 3])
    ir.write_record(sess, session_id="r3", acq_date="2026-01-11", targeted_ids=[7, 8])
    assert ir.read_record(sess)["targeted_ids"] == [1, 2, 3, 7, 8]


def test_a_different_round_replaces_the_record_rather_than_inheriting_it(tmp_path):
    # The control, and the limit of the union above: two rounds' targets are two rounds' provenance, so
    # a NEW round must not inherit the abandoned one's cells.
    sess = str(tmp_path / "well.zip")
    ir.write_record(sess, session_id="r3", acq_date="2026-01-11", targeted_ids=[1, 2, 3])
    ir.write_record(sess, session_id="r4", acq_date="2026-01-12", targeted_ids=[7])
    rec = ir.read_record(sess)
    assert rec["session_id"] == "r4" and rec["targeted_ids"] == [7]
    # ...and a caller that means "replace" can say so.
    ir.write_record(sess, session_id="r4", acq_date="2026-01-12", targeted_ids=[9], merge=False)
    assert ir.read_record(sess)["targeted_ids"] == [9]
