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

from raman.targeting import targeting_window as tw


class TestSamplePointsForCell:
    """``_sample_points_for_cell`` — MUST exist as a resolvable module global. It was left behind in
    ``napari_explorer`` during the E13 extraction while its call sites moved here, so the references
    were dangling (NameError, silently swallowed → the sample-points preview / band / export paths
    did nothing). This test is the regression guard that it stays defined + behaves."""

    def test_is_defined_in_targeting_window(self):
        # The whole point of the bug: this name must resolve in THIS module's globals.
        assert hasattr(tw, "_sample_points_for_cell")

    def test_returns_points_with_centre_first(self):
        cell = {"x": 50.0, "y": 50.0, "outline": [(40, 40), (60, 40), (60, 60), (40, 60)]}
        pts = tw._sample_points_for_cell(cell, 3)
        assert len(pts) == 3
        assert pts[0] == (50.0, 50.0)          # centre/body anchor first

    def test_no_outline_falls_back_to_centroid(self):
        assert tw._sample_points_for_cell({"x": 7.0, "y": 9.0, "outline": None}, 3) == [(7.0, 9.0)]

    def test_n_one_is_a_single_point_INSIDE_the_cell_not_the_raw_centroid(self):
        """Changed deliberately 2026-09-27 (was ``test_n_one_is_single_centroid``, asserting the raw
        centroid). ``n == 1`` used to short-circuit the whole rasterisation, so the one mode where a
        single misplaced point IS the measurement was the one mode with no inside-the-mask test and no
        edge margin. On the 715 real exported outlines of well A5, three centroids (cells 754, 1144,
        1204) fall OUTSIDE their own cell mask, 20-84 µm from the interior anchor, and four more sit
        one pixel from the boundary. It now falls through to the same interior anchor ``n >= 2``
        already puts its first point on.

        The outline here is a square whose stored centroid (1, 2) is deliberately off-centre — the
        shape of a real mis-centroided cell — so the anchor and the centroid cannot coincide."""
        cell = {"x": 1.0, "y": 2.0, "outline": [(0, 0), (4, 0), (4, 4), (0, 4)]}
        pts = tw._sample_points_for_cell(cell, 1)
        assert len(pts) == 1
        assert pts != [(1.0, 2.0)]                        # NOT the stored centroid
        assert pts == tw._sample_points_for_cell(cell, 2)[:1]   # the same anchor n >= 2 uses
        x, y = pts[0]
        assert 0.0 <= x <= 4.0 and 0.0 <= y <= 4.0        # and inside the outline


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

    def test_empty_and_nonnumeric_and_none(self):
        assert tw._lm_num("") is None
        assert tw._lm_num("   ") is None
        assert tw._lm_num("abc") is None
        assert tw._lm_num(None) is None

    # --- ambiguity is REFUSED, not guessed (2026-07-10, dual-review finding) --------------------
    #
    # These are stage coordinates in µm, fed to the pixel↔stage similarity fit; every acquisition
    # target is a bright-field pixel pushed through that transform. A mis-parse does not look like
    # corruption — it moves measured spots by a plausible amount. Each input below previously
    # returned a silently wrong number. `_lm_stage_from_fields` maps None -> drop this landmark,
    # which is VISIBLE in the table.
    #
    # (The old suite asserted `_lm_num("1,234") == 1.0`, calling it documenting-not-endorsing. It is
    # now refused.)

    def test_decimal_comma_is_refused_not_truncated(self):
        assert tw._lm_num("8280,9") is None        # was 8280.0 — 0.9 µm silently lost
        assert tw._lm_num("12,5") is None

    def test_digit_grouping_comma_is_refused(self):
        assert tw._lm_num("1,234") is None         # was 1.0
        assert tw._lm_num("8,280") is None         # was 8.0
        assert tw._lm_num("1,234.5") is None       # was 234.5 — off by 1000 µm
        assert tw._lm_num("1,000,000") is None     # was 1.0

    def test_scientific_notation_is_refused(self):
        # Stage coords never use it, and truncating "3.2e3" to 3.2 is a 1000x error.
        assert tw._lm_num("3.2e3") is None
        assert tw._lm_num("1E5") is None
        assert tw._lm_num("2.5e-3") is None
        assert tw._lm_num("3.14e") == 3.14         # a trailing 'e' with no digits is not an exponent

    def test_two_dots_is_not_a_number(self):
        assert tw._lm_num("1.2.3") is None         # was 1.2

    def test_unicode_minus_is_honoured_not_dropped(self):
        # THE dangerous one: U+2212 MINUS SIGN is what most UIs, PDFs and spreadsheets emit for a
        # negative number. The old regex did not match it, so -636.1 µm parsed as +636.1 — a 1,272 µm
        # error in one landmark, well inside the fit's tolerance and invisible in the reported RMS.
        assert tw._lm_num("−636.1") == -636.1      # U+2212 minus sign
        assert tw._lm_num("–636.1") == -636.1      # en dash
        assert tw._lm_num("—636.1") == -636.1      # em dash
        assert tw._lm_num("‐636.1") == -636.1      # U+2010 hyphen
        assert tw._lm_num("-636.1") == -636.1      # ASCII, unchanged

    def test_refusal_reaches_the_caller_as_a_dropped_landmark(self):
        """`_lm_stage_from_fields` turns an unparseable field into None -> the landmark is not fitted.
        A missing landmark is visible in the table; a wrong one is not."""
        import inspect
        src = inspect.getsource(tw.TargetingWindow._lm_stage_from_fields)
        assert "if xv is None or yv is None:" in src and "return None" in src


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
    """``_exclusions_log_path`` — the OPEN WELL's working copy of its exclusions audit trail (2026-10-21; it was
    one per-process temp file shared by every well, test_exclusions_log_per_well)."""

    def test_an_absolute_csv_in_the_session_scratch_held_in_the_wells_state(self):
        from raman.session import session_io
        state = {}
        p = tw._exclusions_log_path(state)
        assert os.path.isabs(p) and p.endswith(".csv") and os.path.exists(p)
        assert os.path.commonpath([p, session_io._scratch_root()]) == session_io._scratch_root()
        assert state["exclusions_log_path"] == p

    def test_stable_for_one_well_and_new_for_another(self):
        state = {}
        assert tw._exclusions_log_path(state) == tw._exclusions_log_path(state)
        assert tw._exclusions_log_path({}) != tw._exclusions_log_path(state)


def test_the_sampler_passes_the_scale_through_to_the_optical_floor():
    """``_sample_points_for_cell`` is where the app's µm/px reaches the geometry. Without
    it the sampler cannot convert its 3.0 µm optical spacing floor or its spot-sized edge
    margin out of micrometres, and says so (``floor_source == "pixels"``) rather than
    claiming a physical limit it did not apply. Probed with two DISTINCT scales so a
    dropped argument cannot hide behind a matching value."""
    from raman.imaging import cell_sampling as cs
    from raman.targeting.targeting_common import _sample_points_for_cell
    import numpy as _np
    t = _np.linspace(0.0, 2.0 * _np.pi, 64)
    cell = {"id": 1, "x": 100.0, "y": 100.0,
            "outline": [(100.0 + 40.0 * _np.cos(a), 100.0 + 40.0 * _np.sin(a)) for a in t]}
    # A 14x7 px sliver: at 0.5 µm/px the floor is 6 px and it cannot take 10 points; with
    # no scale passed the floor is 1 px and it can. The two answers differ ONLY through
    # the argument under test.
    sliver = {"id": 2, "x": 50.0, "y": 50.0,
              "outline": [(43.0, 46.5), (57.0, 46.5), (57.0, 53.5), (43.0, 53.5)]}
    assert len(_sample_points_for_cell(sliver, 10, um_per_px=0.5)) < 10
    assert len(_sample_points_for_cell(sliver, 10)) == 10
    # ...and on a cell with room, the scale changes nothing about the count.
    assert len(_sample_points_for_cell(cell, 10, um_per_px=1.5182)) == 10
    assert cs.spacing_floor_px(0.5)[0] == 2.0 * cs.spacing_floor_px(1.0)[0]
