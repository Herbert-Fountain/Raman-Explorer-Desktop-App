"""What ``traced_peak`` has to get right, and why each part of it is load-bearing.

Four tests in this repo measure a memory claim with ``tracemalloc``. Every one of them had some
part of the recipe wrong, in a way that turns one unrelated red test into a SECOND red one that
reports a false "memory regression" in production code (2026-09-20 notebook entry). The recipe
is now in one place; these are the properties that make it correct.
"""
import tracemalloc

import numpy as np
import pytest

from raman.core.mem_probe import traced_peak

MB = 2 ** 20


def _play_the_other_owner():
    """Turn tracing on as "some other owner", and report whether WE are that owner.

    Two tests below need tracing already running before the probe opens, and they must leave it
    exactly as they found it — under ``PYTHONTRACEMALLOC=1`` an unconditional ``stop()`` here would
    switch off the developer's own tracing and make the two skip-guarded tests further down run as
    if tracing were off, i.e. it would silently disarm this very file (caught that way, 2026-09-20).

    The recipe is spelled out by hand rather than delegated to ``traced_peak``, because setting up
    the scenario with the code under test would let a broken ``traced_peak`` hide its own bug.
    """
    ours = not tracemalloc.is_tracing()
    tracemalloc.start()                      # a no-op when something else is already tracing
    return ours


def test_it_reports_the_bytes_allocated_inside_the_block():
    """The happy path, and the control for everything below: an 8 MB array is 8 MB. Also that the
    number survives the block — when the probe owns tracing it stops it on the way out, so a peak
    read AFTER ``stop()`` would report 0."""
    with traced_peak() as probe:
        a = np.zeros(8 * MB, dtype=np.uint8)
        a[:] = 1
    assert 8 * MB <= probe.peak < 10 * MB, probe.peak
    assert probe.peak_mb == pytest.approx(probe.peak / MB)


def test_the_peak_is_not_a_measurement_until_the_block_ends():
    """``peak`` is computed once, in the probe's ``finally``, so inside the block it is still 0.

    Pinned because the property's docstring used to advertise a live read as well, and no caller had
    ever used one (2026-09-20 review). A helper written to that contract — reading ``probe.peak``
    inside the block and asserting it against a bound — would be asserting ``0 < bound``: a guard that
    passes whatever the production code under it does, which is the failure mode this whole module
    exists to stop. If a live read is ever wanted, this test is the one that has to change with the
    docstring."""
    with traced_peak() as probe:
        a = np.zeros(8 * MB, dtype=np.uint8)
        a[:] = 1
        inside, inside_mb = probe.peak, probe.peak_mb
    assert inside == 0, f"read inside the block reported {inside} B — the frozen contract changed"
    assert inside_mb == 0.0, inside_mb
    assert 8 * MB <= probe.peak < 10 * MB, probe.peak   # control: it IS a measurement afterwards


def test_the_peak_excludes_memory_another_owner_already_holds():
    """tracemalloc's peak is per PROCESS, and ``reset_peak()`` does NOT clear an outstanding
    allocation — it sets peak := current, which already includes it. So ``reset_peak()`` alone is
    the trap that looks like the fix: the absolute peak still carries another owner's 64 MB, and a
    test with a 10 MB bound then fails and blames whatever it happened to be measuring.

    Only subtracting the baseline gives this block's own cost. Both numbers are asserted here, so
    the test cannot pass by the outstanding memory quietly not being traced."""
    ours = _play_the_other_owner()
    try:
        outstanding = np.zeros(64 * MB, dtype=np.uint8)   # ...and still holds 64 MB, traced
        outstanding[:] = 1
        with traced_peak() as probe:
            small = np.zeros(1 * MB, dtype=np.uint8)
            small[:] = 2
        assert probe.peak < 4 * MB, f"{probe.peak_mb:.1f} MB — the outside 64 MB leaked into the peak"
        # control: the ABSOLUTE peak really is dominated by the outstanding 64 MB, which is what
        # every one of the four sites used to read.
        assert tracemalloc.get_traced_memory()[1] > 32 * MB
        assert outstanding[0] == 1            # keep it alive and traced across the block
    finally:
        if ours:
            tracemalloc.stop()


def test_the_peak_is_reset_so_an_earlier_transient_does_not_carry_over():
    """The baseline subtraction and ``reset_peak()`` cover two different neighbours, which is why
    both are needed. Memory another owner still HOLDS is in ``current``, so subtracting a baseline
    removes it. Memory another owner has already FREED is not in current at all — it only survives
    in the historic peak, so no baseline can subtract it and it has to be reset away."""
    ours = _play_the_other_owner()
    try:
        transient = np.zeros(64 * MB, dtype=np.uint8)     # another owner's 64 MB...
        transient[:] = 1
        del transient                                     # ...already freed: peak only, not current
        assert tracemalloc.get_traced_memory()[1] > 32 * MB, "control: the historic peak holds it"
        with traced_peak() as probe:
            small = np.zeros(1 * MB, dtype=np.uint8)
            small[:] = 2
        assert probe.peak < 4 * MB, f"{probe.peak_mb:.1f} MB — a freed 64 MB transient carried over"
    finally:
        if ours:
            tracemalloc.stop()


def test_it_leaves_tracing_it_did_not_start_running():
    """Stopping tracing another owner started is the second half of the bug: under
    ``PYTHONTRACEMALLOC=1`` it switches off interpreter-wide tracing the developer asked for, and
    inside a suite it silently zeroes a later probe's measurement."""
    ours = _play_the_other_owner()
    try:
        with traced_peak():
            pass
        assert tracemalloc.is_tracing(), "the probe stopped tracing it did not start"
    finally:
        if ours:
            tracemalloc.stop()


def test_it_stops_tracing_it_started_even_when_the_block_raises():
    """The concrete leaker this whole entry came from: a traced section with no ``try/finally``
    leaves tracing ON for the rest of the process when the call under test raises. One red test then
    becomes two, the extra one accusing production code of a memory regression that does not exist —
    two and not more only because the NEXT such test in collection order stopped tracing
    unconditionally, which is the other half of this same bug."""
    if tracemalloc.is_tracing():
        pytest.skip("needs tracing off to exercise the start-and-stop path (PYTHONTRACEMALLOC set?)")
    with pytest.raises(ZeroDivisionError):
        with traced_peak():
            raise ZeroDivisionError("the call under test blew up")
    assert not tracemalloc.is_tracing(), "tracing leaked out of a block that raised"


def test_a_probe_nested_in_another_leaves_the_outer_one_tracing():
    """Two probes in one call stack — a helper that measures, called from a test that measures — must
    not have the inner one stop tracing under the outer one's feet."""
    if tracemalloc.is_tracing():
        pytest.skip("needs tracing off so the OUTER probe is the owner")
    with traced_peak() as outer:
        with traced_peak() as inner:
            a = np.zeros(4 * MB, dtype=np.uint8)
            a[:] = 1
        assert tracemalloc.is_tracing(), "the inner probe stopped the outer probe's tracing"
        assert 4 * MB <= inner.peak < 6 * MB, inner.peak
        del a
    assert 4 * MB <= outer.peak < 6 * MB, outer.peak
    assert not tracemalloc.is_tracing()
