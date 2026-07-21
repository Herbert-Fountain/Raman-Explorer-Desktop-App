"""calibration — measuring the ACHIEVED error rate of the tests this app actually ships.

Every statistical test in the app states a nominal alpha. Until 2026-07-21 exactly one of them had
ever been *measured* against that claim (``test_group_stats.py``'s studentized-FWER calibration, the
by-product of one bug fix); the other four shipped un-measured. This package closes that gap as a
standing capability rather than a one-off: generators that make a null TRUE by construction, a
harness that runs a shipped test many times under that null and reports what fraction it rejected,
and a committed ``records.json`` of the results.

Three things make a record evidence rather than an anecdote, and all three are enforced by the
dataclass:

* **a seed** — a durable scientific record you cannot re-run bit-for-bit is not a record;
* **an interval** — an achieved rate of 0.061 from 500 replicates has a Monte-Carlo SE of ~0.011, so
  quoting it bare invites exactly the over-reading these measurements exist to prevent. Every record
  carries a Clopper-Pearson 95% interval and the SE behind it;
* **``max_attainment_fraction``** — for a max-statistic (family-wise) correction, the fraction of the
  wavenumber family that can ever set the bar. A test can be perfectly calibrated in aggregate and
  still be structurally blind across most of the spectrum, and that failure is invisible to an error
  rate alone (``docs/methods/unequal-group-sizes-and-studentized-permutation.md`` §7b).

Phase 0 is pure measurement: nothing here is imported by any shipped code path, and no existing
module was modified to add it.
"""
