"""Tests for diff_display — the pure directional-significance classification behind the
diff/correlation plots' green (sig increase) / red (sig decrease) / blue (not
significant) point coloring. Pinning it keeps the coloring honest: the three masks must
partition every wavenumber exactly once and respect the SIGN of the effect."""
import numpy as np
import pytest

from raman.analysis.diff_display import (sig_point_classes, legend_html, LEGEND,
                          COLOR_UP, COLOR_DOWN, COLOR_NS,
                          equiv_point_classes, equiv_legend_html, EQUIV_LEGEND,
                          COLOR_EQUIV, COLOR_NOT_EQUIV)


def _partition_ok(cls, n):
    stacked = np.stack([cls["up"], cls["down"], cls["ns"]])
    return stacked.sum(0).tolist() == [1] * n     # exactly one True per column


def test_basic_up_down_ns():
    effect = np.array([1.0, -1.0, 2.0, -3.0, 0.5])
    sig    = np.array([True, True, False, True, False])   # idx2 (+) & idx4 (+) not sig
    cls = sig_point_classes(effect, sig)
    assert cls["up"].tolist()   == [True, False, False, False, False]
    assert cls["down"].tolist() == [False, True, False, True, False]
    assert cls["ns"].tolist()   == [False, False, True, False, True]
    assert _partition_ok(cls, 5)


def test_all_non_significant_all_ns():
    cls = sig_point_classes(np.array([5.0, -5.0, 0.0]), np.zeros(3, dtype=bool))
    assert cls["ns"].all()
    assert not cls["up"].any() and not cls["down"].any()


def test_significant_zero_effect_is_ns():
    # a 'significant' point with exactly-zero effect has no direction -> ns (blue),
    # so the three masks still partition.
    cls = sig_point_classes(np.array([0.0]), np.array([True]))
    assert cls["ns"].tolist() == [True]
    assert _partition_ok(cls, 1)


def test_nan_effect_is_ns():
    cls = sig_point_classes(np.array([np.nan, 1.0]), np.array([True, True]))
    assert cls["ns"].tolist() == [True, False]
    assert cls["up"].tolist() == [False, True]


def test_empty_arrays():
    cls = sig_point_classes(np.array([]), np.array([], dtype=bool))
    assert cls["up"].size == 0 and cls["down"].size == 0 and cls["ns"].size == 0


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        sig_point_classes(np.array([1.0, 2.0]), np.array([True]))


def test_legend_entries_match_colors():
    assert len(LEGEND) == 3
    assert LEGEND[0] == ("▲", "significant increase", COLOR_UP)
    assert LEGEND[1] == ("▼", "significant decrease", COLOR_DOWN)
    assert LEGEND[2] == ("●", "not significant", COLOR_NS)


def test_legend_html_carries_all_three_hex_colors_and_texts():
    html = legend_html()
    for (glyph, text, (r, g, b)) in LEGEND:
        assert ("#%02x%02x%02x" % (r, g, b)) in html
        assert text in html


def test_the_legend_encodes_direction_by_glyph_as_well_as_by_colour():
    """The legend is what TEACHES the encoding, so it must not rest on hue alone: a deuteranope, or
    anyone reading a greyscale print of the panel, has to be able to tell increase from decrease."""
    html = legend_html()
    assert "▲" in html and "▼" in html, "the legend must carry directional glyphs, not just dots"
    assert html.index("▲") < html.index("▼"), "increase is listed before decrease"
    # And the caller can still force one shared bullet (the pre-2026-07-21 look) without the
    # colours drifting — the swatch colours come from LEGEND either way.
    plain = legend_html(bullet="●")
    assert "▲" not in plain and plain.count("●") == 3


def _simulate_dichromat(rgb, kind):
    """Vienot, Brettel & Mollon (1999) dichromat simulation, sRGB in / sRGB out."""
    def _lin(c):
        c = np.asarray(c, dtype=float) / 255.0
        return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    rgb2lms = np.array([[17.8824, 43.5161, 4.11935],
                        [3.45565, 27.1554, 3.86714],
                        [0.0299566, 0.184309, 1.46709]])
    collapse = {"deuteranope": np.array([[1.0, 0.0, 0.0], [0.494207, 0.0, 1.24827], [0.0, 0.0, 1.0]]),
                "protanope": np.array([[0.0, 2.02344, -2.52581], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])}[kind]
    out = np.linalg.inv(rgb2lms) @ (collapse @ (rgb2lms @ _lin(rgb)))
    out = np.clip(out, 0.0, 1.0)
    return 255.0 * np.where(out <= 0.0031308, 12.92 * out, 1.055 * out ** (1 / 2.4) - 0.055)


def _relative_luminance(rgb):
    c = np.asarray(rgb, dtype=float) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return float(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])


def _contrast_ratio(fg, bg):
    a, b = _relative_luminance(fg), _relative_luminance(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


#: The panel background the legend swatches are drawn on, measured off the rendered Results tab.
_PANEL_BG = (239, 235, 233)


def test_the_direction_pair_survives_red_green_colour_blindness():
    """The whole point of the palette change. tab10 green (44,160,44) and red (214,39,40) simulate to
    (138,138,50) and (127,127,19) under deuteranopia — an sRGB distance of 34.7, two indistinguishable
    khaki dots for ~6% of men, on the one encoding that says which way the band moved."""
    for kind in ("deuteranope", "protanope"):
        up = _simulate_dichromat(COLOR_UP, kind)
        down = _simulate_dichromat(COLOR_DOWN, kind)
        ns = _simulate_dichromat(COLOR_NS, kind)
        assert np.linalg.norm(up - down) > 90.0, \
            f"significant increase vs decrease collapse under {kind} (tab10 scored 34.7)"
        assert np.linalg.norm(up - ns) > 50.0, f"increase vs not-significant collapse under {kind}"
        assert np.linalg.norm(down - ns) > 50.0, f"decrease vs not-significant collapse under {kind}"


def test_every_legend_swatch_clears_the_graphical_contrast_floor():
    """WCAG 2.1 SC 1.4.11: 3:1 for graphical objects. tab10 green measured 2.87:1 on this background,
    and the canonical Okabe-Ito bluish green (0,158,115) only reaches 2.89:1 — which is why COLOR_UP
    is a darkened variant rather than the palette value straight off the shelf."""
    for _glyph, text, rgb in LEGEND:
        assert _contrast_ratio(rgb, _PANEL_BG) >= 3.0, \
            f"{text} swatch {rgb} is {_contrast_ratio(rgb, _PANEL_BG):.2f}:1 against the panel"


# ---- equivalence (TOST) coloring, request 2026-07-18 --------------------------------------------

def test_equiv_point_classes_partition_and_polarity():
    equiv_sig = np.array([True, False, True, False])
    cls = equiv_point_classes(equiv_sig)
    assert cls["equiv"].tolist() == [True, False, True, False]
    assert cls["not_equiv"].tolist() == [False, True, False, True]
    # every index is in exactly one class (partition)
    assert np.array_equal(cls["equiv"] | cls["not_equiv"], np.ones(4, dtype=bool))
    assert not np.any(cls["equiv"] & cls["not_equiv"])


def test_equiv_legend_and_colors_distinct_from_difference_palette():
    assert len(EQUIV_LEGEND) == 2
    assert EQUIV_LEGEND[0] == ("equivalent (within margin)", COLOR_EQUIV)
    assert EQUIV_LEGEND[1] == ("not established", COLOR_NOT_EQUIV)
    # equivalence must NOT reuse the difference plot's green/red (inverted meaning would mislead)
    assert COLOR_EQUIV not in (COLOR_UP, COLOR_DOWN, COLOR_NS)
    html = equiv_legend_html()
    for (text, (r, g, b)) in EQUIV_LEGEND:
        assert ("#%02x%02x%02x" % (r, g, b)) in html
        assert text in html
