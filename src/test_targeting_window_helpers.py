"""Unit tests for the pure leaf helpers lifted out of ``targeting_window.open()`` in the
Phase-B decomposition (see ``docs/CODEBASE_HEALTH.md``).

These functions were previously nested closures inside the ~7k-line ``open()`` builder, so they
could not be exercised without standing up the whole Qt window. ``symtable`` proved them
self-contained (zero free variables), which is exactly why they could move to module scope — and
why importing ``targeting_window`` here needs no Qt environment (every Qt import lives inside
``open()``). Characterization tests: they lock in the *existing* behaviour so the move is provably
behaviour-preserving and the helpers can't silently regress as decomposition continues.
"""
import os
import types

import targeting_window as tw


class TestLmNum:
    """``_lm_num`` — tolerant numeric parser for hand-typed / pasted stage-coordinate fields.
    Takes the FIRST numeric token so a stray label or delimiter doesn't reject the whole paste
    (a plain QDoubleValidator would)."""

    def test_plain_and_padded_decimal(self):
        assert tw._lm_num("13.78") == 13.78
        assert tw._lm_num("  13.78  ") == 13.78            # surrounding whitespace stripped

    def test_label_prefix_is_ignored(self):
        assert tw._lm_num("P6 13.78") == 13.78             # 'P6' skipped, first number wins
        assert tw._lm_num("x -3.5 y") == -3.5

    def test_integer_and_sign(self):
        assert tw._lm_num("42") == 42.0
        assert tw._lm_num("-5") == -5.0
        assert tw._lm_num("+7") == 7.0

    def test_decimal_preferred_over_earlier_integer(self):
        # The parser searches for a decimal ANYWHERE first, then falls back to an integer — so a
        # decimal token wins even when a bare integer appears earlier in the string.
        assert tw._lm_num("5 then 3.14") == 3.14
        assert tw._lm_num("100 200.5") == 200.5

    def test_first_token_only_no_thousands_grouping(self):
        # A comma is treated as a delimiter, not a thousands separator: the first token wins.
        # This documents (not endorses) existing behaviour; µm stage coords never use grouping.
        assert tw._lm_num("1,234") == 1.0

    def test_empty_and_nonnumeric_and_none(self):
        assert tw._lm_num("") is None
        assert tw._lm_num("   ") is None
        assert tw._lm_num("abc") is None
        assert tw._lm_num(None) is None


class TestBandOfIndex:
    """``_band_of_index`` — which focal Z-band a given input-target index was assigned to."""

    def _plan(self):
        B = types.SimpleNamespace
        return B(bands=[B(index=0, target_indices={0, 1}),
                        B(index=2, target_indices={2, 3, 4})])   # non-contiguous band indices

    def test_returns_assigned_band_index(self):
        plan = self._plan()
        assert tw._band_of_index(plan, 0) == 0
        assert tw._band_of_index(plan, 1) == 0
        assert tw._band_of_index(plan, 4) == 2               # honours the band's own .index, not position

    def test_dropped_index_returns_none(self):
        assert tw._band_of_index(self._plan(), 99) is None

    def test_empty_plan(self):
        empty = types.SimpleNamespace(bands=[])
        assert tw._band_of_index(empty, 0) is None


class TestExclusionsLogPath:
    """``_exclusions_log_path`` — per-process temp path for the exclusions audit trail."""

    def test_absolute_per_process_csv_in_tempdir(self):
        import tempfile
        p = tw._exclusions_log_path()
        assert os.path.isabs(p)
        assert p.endswith(f"raman_explorer_exclusions_log_{os.getpid()}.csv")
        assert os.path.dirname(p) == tempfile.gettempdir()

    def test_stable_within_process(self):
        assert tw._exclusions_log_path() == tw._exclusions_log_path()
