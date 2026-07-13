"""Unit tests for the pure leaf helpers lifted out of ``napari_explorer.main()`` in the
Phase-B decomposition (series B4; see ``docs/CODEBASE_HEALTH.md``).

These functions were previously nested closures inside the ~3.3k-line ``main()`` builder, so they
could not be exercised without booting the whole napari app. ``symtable`` proved them
self-contained (zero free variables), which is exactly why they could move to module scope with
their call sites unchanged. Characterization tests: they lock in the *existing* behaviour so the
lift is provably behaviour-preserving and the helpers can't silently regress as decomposition
continues.
"""
import types

import numpy as np

from raman.app import napari_explorer as ne


class TestSilhouetteIndicatorHtml:
    """``_silhouette_indicator_html`` — maps a silhouette score to a colored dot + descriptor using the
    Kaufman & Rousseeuw (1990) interpretation thresholds. These are SCIENTIFIC thresholds surfaced in the
    Help tab, so pin the exact boundaries (strict ``>``) and the color codes."""

    def test_strong_above_0_7(self):
        html = ne._silhouette_indicator_html(0.8)
        assert "Strong Clustering" in html and "#2ca02c" in html and "●" in html

    def test_reasonable_between_0_5_and_0_7(self):
        html = ne._silhouette_indicator_html(0.6)
        assert "Reasonable Clustering" in html and "#7fbf3f" in html

    def test_weak_between_0_25_and_0_5(self):
        html = ne._silhouette_indicator_html(0.3)
        assert "Weak Clustering" in html and "#ff9f00" in html

    def test_poor_at_or_below_0_25(self):
        html = ne._silhouette_indicator_html(0.1)
        assert "Poor Clustering" in html and "#d62728" in html

    def test_boundaries_are_strict_greater_than(self):
        # 0.7 is NOT > 0.7 -> reasonable, not strong; 0.5 is NOT > 0.5 -> weak, not reasonable;
        # 0.25 is NOT > 0.25 -> poor. Pin the exact strict-inequality thresholds.
        assert "Reasonable Clustering" in ne._silhouette_indicator_html(0.7)
        assert "Weak Clustering" in ne._silhouette_indicator_html(0.5)
        assert "Poor Clustering" in ne._silhouette_indicator_html(0.25)

    def test_non_finite_is_na_gray(self):
        html = ne._silhouette_indicator_html(np.nan)
        assert "N/A" in html and "gray" in html


class TestColorForCid:
    """``_color_for_cid`` — the group/selection palette: red for group A, green for group B, cyan for the
    live selection, gray otherwise. Reads only the passed ``ctx``'s selection sets. Priority (checked in
    order) is group_a > group_b > selected > default."""

    @staticmethod
    def _ctx(a=(), b=(), sel=()):
        return types.SimpleNamespace(group_a=set(a), group_b=set(b), selected=set(sel))

    def test_group_a_is_red(self):
        assert ne._color_for_cid(1, self._ctx(a={1})) == (214, 39, 40, 200)

    def test_group_b_is_green(self):
        assert ne._color_for_cid(2, self._ctx(b={2})) == (44, 160, 44, 200)

    def test_selected_is_cyan(self):
        assert ne._color_for_cid(3, self._ctx(sel={3})) == (0, 200, 255, 200)

    def test_default_is_gray(self):
        assert ne._color_for_cid(9, self._ctx(a={1}, b={2}, sel={3})) == (80, 80, 80, 160)

    def test_group_a_wins_over_selected(self):
        # A cell in BOTH group A and the live selection colors as group A (red) — group_a is checked first.
        assert ne._color_for_cid(5, self._ctx(a={5}, sel={5})) == (214, 39, 40, 200)

    def test_group_b_wins_over_selected(self):
        assert ne._color_for_cid(6, self._ctx(b={6}, sel={6})) == (44, 160, 44, 200)
