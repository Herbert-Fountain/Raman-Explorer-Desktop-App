"""Tests for blank_ids — the stable per-blank id bookkeeping that keeps per-band exports
from colliding on a blank number when blanks are added/removed between exports. The
invariant under test: ids never renumber a surviving blank and never reuse a retired id."""
from raman.core.blank_ids import assign_fresh, add_one, remove_at, synced


def test_assign_fresh_monotonic():
    assert assign_fresh(3, 0) == ([1, 2, 3], 3)
    assert assign_fresh(2, 5) == ([6, 7], 7)
    assert assign_fresh(0, 4) == ([], 4)


def test_add_one_appends_next_and_never_reuses():
    assert add_one([1, 2], 2) == ([1, 2, 3], 3)
    assert add_one([], 0) == ([1], 1)
    # seq (not max(ids)) drives the next id, so a gap left by a removal is NOT reused:
    assert add_one([1, 3], 3) == ([1, 3, 4], 4)


def test_remove_at_leaves_survivors_unchanged():
    assert remove_at([1, 2, 3], 1) == [1, 3]      # middle removed → 1 and 3 keep their id
    assert remove_at([1, 2, 3], 0) == [2, 3]
    assert remove_at([1, 2, 3], 2) == [1, 2]
    assert remove_at([1, 2, 3], 9) == [1, 2, 3]   # out of range → unchanged
    assert remove_at([], 0) == []


def test_synced_pads_and_truncates():
    assert synced([1, 2], 4, 2) == ([1, 2, 3, 4], 4)     # pad two new positions
    assert synced([1, 2, 3], 2, 3) == ([1, 2], 3)         # truncate extra
    assert synced([1, 2, 3], 3, 3) == ([1, 2, 3], 3)      # exact → unchanged
    assert synced([], 2, 10) == ([11, 12], 12)            # empty → fresh from seq


def test_remove_then_add_does_not_collide():
    # The scenario the whole module exists for: remove a middle blank, add a new one —
    # the new blank must NOT reuse the retired id (which may already be exported/acquired).
    ids, seq = [1, 2, 3], 3
    ids = remove_at(ids, 1)          # -> [1, 3]  (id 2 retired)
    ids, seq = add_one(ids, seq)     # -> [1, 3, 4]
    assert ids == [1, 3, 4] and seq == 4
    assert 2 not in ids              # retired id never comes back
