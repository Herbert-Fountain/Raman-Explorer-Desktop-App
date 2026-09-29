"""Tests for blank_ids — the stable per-blank id bookkeeping that keeps per-band exports
from colliding on a blank number when blanks are added/removed between exports. The
invariant under test: ids never renumber a surviving blank and never reuse a retired id."""
from raman.core.blank_ids import (add_one, assign_fresh, clear_for_new_image, remove_at,
                                  synced)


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


def test_clear_for_new_image_drops_the_spots_and_ids_but_keeps_the_counter():
    """The accessor `_apply_bf_loaded` calls when a NEW bright field lands.

    Two halves that pull opposite ways, which is why they are asserted together: the POSITIONS and
    their parallel IDS are facts about one image and go (a spot carried over measures background at a
    coordinate that means nothing on the new image), while the monotonic COUNTER is a session-wide
    high-water mark and stays (resetting it lets the next blank reuse a `blank_NNN` already exported,
    and the per-band merge dedups first-wins on `(kind, id)`, silently dropping one of the two).
    """
    state = {"blank_px": [[1.0, 2.0], [3.0, 4.0]], "blank_ids": [7, 8], "blank_seq": 8}
    clear_for_new_image(state)
    assert state["blank_px"] == [] and state["blank_ids"] == []
    assert state["blank_seq"] == 8, "the high-water mark is not an image fact"
    assert add_one(state["blank_ids"], state["blank_seq"]) == ([9], 9)


def test_clear_for_new_image_is_idempotent_on_an_image_that_had_none():
    """Every bright-field load calls it, including the first. It must not invent keys or raise."""
    state = {"blank_px": [], "blank_ids": [], "blank_seq": 0}
    clear_for_new_image(state)
    assert state == {"blank_px": [], "blank_ids": [], "blank_seq": 0}
