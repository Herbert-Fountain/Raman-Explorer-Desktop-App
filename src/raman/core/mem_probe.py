"""mem_probe.py — how a test measures what ONE call allocates, without borrowing the process's peak.

Several tests in this repo defend a memory property rather than a value: the bright-field loader
must accumulate its channel mean in one ``(H, W)`` float32 buffer, ``labels_sha256`` must not build
two copies of a 40 MB mask, ``object_features`` must allocate its window and not the whole crop, and
the debris driver's window ceiling must actually bound the bytes one detection costs. numpy
registers its data allocations with ``tracemalloc``, so peak traced memory measures all four
directly — and every one of those tests got the bookkeeping wrong in the same three ways
(2026-09-20).

``tracemalloc`` is ONE interpreter-wide tracer, not a per-caller one, and that is the whole
problem:

1. **The peak is per PROCESS.** Read straight from ``get_traced_memory()[1]``, a test measures
   whatever anything else in the process has allocated since tracing began. With 64 MB outstanding,
   the bright-field test reported "peaked at 46.13x one (H, W) float32 buffer" for a call that
   peaks at 1.00x — a red test accusing production code of a ~10 GB regression that does not exist.

2. **``reset_peak()`` alone does not fix that, and looks like it does.** It sets peak := *current*,
   and current already includes another owner's outstanding allocation. A baseline has to be read
   after the reset and subtracted. The session test had the ``reset_peak()`` and not the
   subtraction, and still reported "hashing a 40 MB mask allocated 115 MB" against a 10 MB bound.

3. **``start()`` is a no-op while tracing is already on, but ``stop()`` is not.** A test that
   unconditionally stops tracing switches off interpreter-wide tracing a developer asked for with
   ``PYTHONTRACEMALLOC=1``, and inside a suite it zeroes the NEXT probe's measurement instead. So
   tracing is stopped only when this block is what started it — and stopped in a ``finally``, since
   the call being measured is exactly the kind of call that raises.

Hence one context manager with the recipe in it, rather than four transcriptions of it::

    with traced_peak() as probe:
        out = load_the_thing(path)
    assert probe.peak < 1.5 * one_buffer, f"peaked at {probe.peak / one_buffer:.2f}x"

What it reports is the peak ABOVE the baseline: the bytes this block's own allocations added to the
process's traced total, in bytes (``.peak``) or MiB (``.peak_mb``). It is frozen when the block
ends, so it can still be read after the probe has stopped tracing, and it is frozen even when the
block raises.

This is test support — nothing in the app imports it — and it lives beside ``qt_wait`` for the same
reason: the recipe is subtle, it was got wrong independently in four files, and it should have
exactly one implementation to keep right.
"""
from __future__ import annotations

import contextlib
import tracemalloc
from typing import Iterator


class TracedPeak:
    """The measurement handed to a ``traced_peak`` block. See ``peak``."""

    __slots__ = ("_base", "_peak")

    def __init__(self) -> None:
        self._base = 0
        self._peak = 0

    @property
    def peak(self) -> int:
        """Bytes this block allocated above the baseline — frozen when the block ends, 0 before that.

        It is computed once, in the probe's ``finally``, so it is a measurement only AFTER the block;
        a read from inside the block answers 0, not a running total. Frozen rather than recomputed on
        demand because by the time the bound is checked the probe may have stopped tracing, and
        ``get_traced_memory()`` on a stopped tracer answers 0 — so a recomputed read would quietly
        turn ``assert probe.peak < bound`` into a guard that cannot fail. Both halves are pinned by
        ``test_mem_probe``. (This docstring used to advertise a live read as well, which the code has
        never done; corrected 2026-09-20.)
        """
        return self._peak

    @property
    def peak_mb(self) -> float:
        """``peak`` in MiB, for messages that quote a number a human recognises."""
        return self._peak / 2 ** 20


@contextlib.contextmanager
def traced_peak() -> Iterator[TracedPeak]:
    """Measure the peak traced memory the enclosed block allocates, and nothing else's.

    Starts ``tracemalloc`` if it is not already running, resets the peak, records a baseline, and on
    the way out reports the peak above that baseline. Tracing is stopped only if this block started
    it, so a probe nested inside another probe — or a run under ``PYTHONTRACEMALLOC=1`` — leaves the
    outer tracer exactly as it found it.
    """
    ours = not tracemalloc.is_tracing()      # never stop tracing this block did not start
    tracemalloc.start()                      # a no-op while something else is already tracing
    probe = TracedPeak()
    try:
        tracemalloc.reset_peak()
        probe._base = tracemalloc.get_traced_memory()[0]
        yield probe
    finally:
        # Freeze before stopping: a stopped tracer reports 0, and the block may have raised.
        probe._peak = tracemalloc.get_traced_memory()[1] - probe._base
        if ours:
            tracemalloc.stop()
