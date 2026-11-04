"""Tests for zoom_contrast — the Zoom Figure tool's contrast rules, and which channels share a contrast.

The expected numbers are not this port's own output. The Hoechst ones were measured on the real files
before this port existed (``docs/zoom_figure/zoomfigure_contract.md`` section 13, the design's section 6),
and the hand-made histogram rules follow what the real ``zoomCore()`` answered in
``docs/zoom_figure/probes/probe_out.json``, or under Node on 2026-11-03 for the rows that probe did not ask about.
"""
import json

import numpy as np
import pytest

from raman.session import zoom_contrast as zc

RANGE = (0, 65535)
GRAY = "Bright Field Or DIC"
STAIN = "Stain"
OVERLAY = "Finished Overlay"


def hist(counts, bins=65536):
    """A dense histogram from ``{bin: count}``."""
    h = np.zeros(bins, np.int64)
    for b, n in counts.items():
        h[b] = n
    return h


def bright_hist(median_bin, last_bin):
    return hist({median_bin: 100, last_bin: 1})


# Plane 2 of two real October exports, every pixel counted. Each file holds some 60000 non-empty bins,
# so only the ends are kept, exactly. Bin 32768 stands for all the bins between them: the rules here
# read the two ends and the total, so where that lump sits does not change an answer, and the full
# histograms gave the same answers as these. Read 2026-11-03 from
# E:\Keyence Images\Passage 9 pHDFs\Well A2\P9_10_16_26_A2_Hoechst.tif
HIST_P9_A2_HOECHST = hist({
    0: 111253057, 1: 958, 2: 763, 3: 642, 4: 568, 5: 521, 6: 462, 7: 442, 8: 413,
    32768: 360489,
    65532: 31, 65533: 35, 65534: 37, 65535: 85087,
})
# E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif
HIST_P5_B1_HOECHST = hist({
    0: 121605275, 1: 319, 2: 275, 3: 232, 4: 239, 5: 202, 6: 216, 7: 198, 8: 184,
    32768: 560949,
    65532: 187, 65533: 222, 65534: 281, 65535: 824559,
})


def test_auto_matches_measured_real_values():
    assert zc.auto_from_hist(HIST_P9_A2_HOECHST, RANGE)[:2] == (1, 65535)
    assert zc.auto_from_hist(HIST_P5_B1_HOECHST, RANGE)[:2] == (6, 65535)


def test_full_range_on_a_real_file_starts_above_its_zeros():
    assert zc.full_range_from_hist(HIST_P5_B1_HOECHST, RANGE) == (1, 65535)


@pytest.mark.parametrize("h, zero, saturated", [
    (HIST_P5_B1_HOECHST, 0.9887, 0.594),
    (HIST_P9_A2_HOECHST, 0.996, 0.189),
])
def test_zero_and_saturated_match_the_measured_files(h, zero, saturated):
    assert zc.zero_and_saturated(h) == pytest.approx((zero, saturated), abs=0.0005)
    assert zc.drawn_at_full_color(h, 65535) == pytest.approx(saturated, abs=0.0005)


@pytest.mark.parametrize("counts, ignored", [
    ({0: 21000, 2: 1000, 500: 90000000}, True),   # 21 times its neighbour, above 0.02% of the file
    ({0: 19000, 2: 1000, 500: 90000000}, False),  # 19 times: data that reaches zero, not padding
    ({0: 19000, 1: 1000, 500: 90000000}, False),  # the neighbourhood starts at bin 1
    ({0: 19000, 3: 1000, 500: 90000000}, False),  # and ends at bin 3
    ({0: 19000, 4: 1000, 500: 90000000}, True),   # bin 4 is not a neighbour
    ({0: 19000, 500: 90000000}, True),            # just above 0.02% of the file
    ({0: 17000, 500: 90000000}, False),           # just below it
    ({0: 1000, 500: 90000000}, False),            # too few to be padding
    ({0: 4096}, False),                           # nothing else in the file
])
def test_zero_spike_is_dropped_only_when_it_looks_like_padding(counts, ignored):
    assert zc.hist_ignore_zero(hist(counts)) is ignored


def test_auto_keeps_a_zero_that_is_data():
    assert zc.auto_from_hist(hist({0: 5000, 1: 5000, 500: 90000}), RANGE) == (0, 500)


@pytest.mark.parametrize("fn", [zc.auto_from_hist, zc.full_range_from_hist])
@pytest.mark.parametrize("counts", [{1000: 4096}, {0: 4096}])
def test_a_flat_image_is_shown_on_the_full_data_range(fn, counts):
    assert fn(hist(counts), RANGE) == RANGE


def test_auto_never_lands_on_an_empty_bin():
    # A 0 percent target is met at bin 0, which holds nothing. The tool waits for a bin with pixels.
    assert zc.auto_from_hist(hist({500: 10, 600: 10}), RANGE, lo_pct=0, hi_pct=100) == (500, 600)


def test_full_range_reads_bin_0_only_on_a_float_file():
    h = np.array([3, 0, 1, 0, 2])
    assert zc.full_range_from_hist(h, (-1.0, 3.0)) == (-1.0, 3.0)
    assert zc.full_range_from_hist(h, (0, 4)) == (2, 4)


def test_bright_rule_boundary():
    assert zc.is_bright_background(bright_hist(600, 1000), RANGE)
    assert not zc.is_bright_background(bright_hist(599, 1000), RANGE)


@pytest.mark.parametrize("h, value_range", [
    (hist({0: 200, 600: 100, 1000: 1}), RANGE),  # mostly zeros
    (hist({0: 200}), RANGE),                     # nothing but zeros
    ([bright_hist(600, 1000)] * 3, RANGE),       # RGB never is
    (bright_hist(600, 1000), (-1.0, 1.0)),       # a float file's bin 0 is a real value
])
def test_not_a_bright_background(h, value_range):
    assert not zc.is_bright_background(h, value_range)


def test_only_a_gray_channel_starts_on_the_bright_rule():
    h = hist({0: 5, 5000: 2, 7000: 9000, 9000: 9000, 10000: 2})
    gray, stain = zc.start_contrast(h, RANGE, GRAY), zc.start_contrast(h, RANGE, STAIN)
    assert (gray["min"], gray["max"], gray["auto"], gray["full"]) == ([5000], [10000], True, True)
    assert (stain["min"], stain["max"], stain["auto"], stain["full"]) == ([7000], [9000], True, False)
    assert (stain["gamma"], stain["invert"], stain["linked"]) == (1, False, False)
    assert json.loads(json.dumps(stain)) == stain


def test_a_gray_image_that_is_not_bright_opens_on_auto():
    # As the real B1 Actin Positive Control, a transmitted image, does (contract section 13). Full Range here
    # would be 1000 to 30000, so the values are pinned as well as the flag.
    h = hist({0: 5, 1000: 1, 3000: 5000, 4000: 3000, 20000: 1994, 30000: 1})
    c = zc.start_contrast(h, RANGE, GRAY)
    assert (c["min"], c["max"], c["auto"], c["full"]) == ([3000], [20000], True, False)


def test_a_new_finished_overlay_is_linked_so_neutral_gray_stays_neutral():
    # Contract section 16: stretched per plane, (40000, 40000, 40000) comes out yellow.
    gray = hist({30000: 1000, 50000: 1000})
    c = zc.start_contrast([gray, gray, hist({20000: 1000, 64000: 1000})], RANGE, OVERLAY)
    assert (c["min"], c["max"], c["linked"], c["full"]) == ([20000] * 3, [64000] * 3, True, False)
    pixel = zc.map_raw(np.full((1, 1, 3), 40000.0), c["min"], c["max"], c["gamma"], c["invert"])
    assert len(set(pixel.ravel().tolist())) == 1


def test_an_overlays_planes_keep_their_own_levels():
    pixel = zc.map_raw(np.full((1, 1, 3), 50.0), [0, 0, 50], [100, 50, 100], 1, False)
    assert pixel.ravel().tolist() == [0.5, 1.0, 0.0]


def test_start_contrast_takes_polarity_and_the_figures_percentiles():
    h = hist({500: 10, 600: 10, 700: 10})
    assert zc.start_contrast(h, RANGE, GRAY, min_is_white=True)["invert"] is True
    c = zc.start_contrast(h, RANGE, STAIN, lo_pct=40, hi_pct=80)
    assert (c["min"], c["max"]) == ([600], [700])


# 2000 pixels, so one is 0.05%: a default moved that far either way lands on another bin. The real Hoechst
# files cannot show this at the top end, since they saturate there.
PCT = hist({1000: 1, 1050: 1, 1100: 1995, 1200: 1, 1300: 1, 1350: 1})


def test_auto_defaults_to_the_designs_percentiles():
    assert zc.auto_from_hist(PCT, RANGE) == (1050, 1200)


@pytest.mark.parametrize("role, h", [(STAIN, PCT), (OVERLAY, [PCT] * 3)])
def test_start_contrast_defaults_to_the_designs_percentiles(role, h):
    c = zc.start_contrast(h, RANGE, role)
    assert (set(c["min"]), set(c["max"])) == ({1050}, {1200})


def test_an_overlay_takes_the_figures_percentiles():
    c = zc.start_contrast([PCT] * 3, RANGE, OVERLAY, lo_pct=1, hi_pct=99.95)
    assert (set(c["min"]), set(c["max"])) == ({1100}, {1300})


def test_map_raw_clips_then_gamma_then_invert():
    t = zc.map_raw(np.array([-5.0, 25.0, 200.0]), 0, 100, 2, True)
    assert t.tolist() == pytest.approx([1.0, 0.5, 0.0])


def test_map_raw_with_max_at_min_steps_instead_of_dividing_by_zero():
    assert zc.map_raw(np.array([99.0, 100.0, 101.0]), 100, 100, 1, False).tolist() == [0, 0, 1]


def test_a_float32_buffer_maps_to_the_same_levels_as_float64():
    # Preview buffers are Float32. A port on plain Python numbers stays in Float32 and moves a level or two.
    raw = np.arange(65536, dtype=np.float32)
    assert np.array_equal(zc.to_8bit(zc.map_raw(raw, 12345, 54321, 1.7, True)),
                          zc.to_8bit(zc.map_raw(raw.astype(np.float64), 12345, 54321, 1.7, True)))


def test_8bit_is_round_half_even_not_truncating():
    assert zc.to_8bit(np.array([0.5 / 255, 1.5 / 255])).tolist() == [0, 2]


def test_8bit_clips_instead_of_wrapping():
    out = zc.to_8bit(np.array([-0.2, 1.2]))
    assert out.dtype == np.uint8 and out.tolist() == [0, 255]


def test_drawn_at_full_color_is_a_share_of_the_signal():
    h = hist({0: 100, 10: 1, 20: 1, 30: 2})
    assert [zc.drawn_at_full_color(h, top) for top in (20, 19.5, 31)] == [0.75, 0.75, 0.0]
    assert zc.drawn_at_full_color(hist({0: 5}), 20) == 0.0


def test_zero_and_saturated_read_the_top_bin_of_any_bit_depth():
    assert zc.zero_and_saturated(hist({0: 3, 200: 1, 255: 1}, bins=256)) == (0.6, 0.5)
    assert zc.zero_and_saturated(hist({0: 4})) == (1.0, 0.0)
    assert zc.zero_and_saturated(np.zeros(256)) == (0.0, 0.0)


def test_a_float_file_has_no_zero_bin_and_its_levels_are_scaled():
    h, value_range = np.array([3, 0, 1, 0, 2]), (-1.0, 3.0)
    assert zc.zero_and_saturated(h, value_range) == (0.0, 2 / 6)
    assert zc.drawn_at_full_color(h, 2.0, value_range) == 2 / 6


@pytest.mark.parametrize("a, b", [("Live/Dead", "Live & Dead"), ("Live&Dead", "live dead"), ("Hoechst ", "hoechst")])
def test_spellings_of_one_stain_fold_together(a, b):
    assert zc.fold_name(a) == zc.fold_name(b)


def test_folding_keeps_letters_beyond_ascii():
    assert zc.fold_name("\u03b1-SMA") != zc.fold_name("\u03b2-SMA")  # two stains, alpha and beta
    assert zc.fold_name("Caf\u00e9") == zc.fold_name("Cafe\u0301")   # one name, two encodings


def test_blank_stain_keys_by_color_and_dtype():
    assert zc.share_key("Stain", "", "blue", "uint16", False) != zc.share_key("Stain", "", "green", "uint16", False)


@pytest.mark.parametrize("a, b", [
    ((STAIN, "Live/Dead", "green", "uint16", False), (STAIN, "live & dead", "red", "uint16", False)),
    ((STAIN, " - ", "blue", "uint16", False), (STAIN, "", "blue", "uint16", False)),
    ((STAIN, "", "Blue", "uint16", False), (STAIN, "Blue", "green", "uint16", False)),
    ((GRAY, "DIC", "", "uint16", False), (GRAY, "Bright Field", "", "uint16", False)),
])
def test_channels_that_share_a_contrast(a, b):
    assert zc.share_key(*a) == zc.share_key(*b)


@pytest.mark.parametrize("a, b", [
    ((STAIN, "Hoechst", "blue", "uint16", False), (STAIN, "Actin", "blue", "uint16", False)),
    ((STAIN, "Hoechst", "blue", "uint16", False), (STAIN, "Hoechst", "blue", "uint8", False)),
    ((GRAY, "DIC", "", "uint16", False), (GRAY, "DIC", "", "uint16", True)),
    ((GRAY, "DIC", "", "uint16", False), (STAIN, "Bright Field Or DIC", "", "uint16", False)),
    ((OVERLAY, "", "", "uint16", False), (STAIN, "3", "", "uint16", False)),
])
def test_channels_that_keep_their_own_contrast(a, b):
    assert zc.share_key(*a) != zc.share_key(*b)


def test_a_finished_overlay_keys_as_the_tools_rgb_rows_do():
    assert zc.share_key(OVERLAY, "Anything", "blue", "uint16", False) == "3:uint16"
    assert zc.share_key(OVERLAY, "", "", "uint16", True) == "3:uint16:white"
