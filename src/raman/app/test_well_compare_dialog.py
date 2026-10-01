"""Exercises WellCompareView — the comparison CONTENT, which now also backs the Compare Wells tab.

The dialog is a thin window around this view; testing the view is testing what both surfaces show.
Headless tests for the well-comparison viewer.

Built with the compare result injected, so it renders with no files on disk. The property under test
is that the VERDICT leads: putting two wells next to each other implies they are comparable whether
or not they are, so the banner has to say which — and a ratio shown without that context is exactly
the overclaim this window exists to prevent.
"""
import numpy as np
import pytest
from qtpy.QtGui import QImage
from qtpy.QtWidgets import QApplication, QLabel

from raman.app import well_compare_dialog as wcd


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _rendered(view, well_id):
    """The greys actually ON SCREEN for a well's fluorescence panel, read back off its pixmap.

    Deliberately not the array handed to the renderer: pyqtgraph/Qt keep their last state, and the
    question here is what the operator sees, not what we meant to draw.
    """
    lbl = next(w for w in view.findChildren(QLabel)
               if (w.toolTip() or "").startswith(f"Fluorescence: {well_id}"))
    img = lbl.pixmap().toImage().convertToFormat(QImage.Format.Format_Grayscale8)
    h, w, bpl = img.height(), img.width(), img.bytesPerLine()
    buf = np.frombuffer(bytes(img.constBits())[: bpl * h], dtype=np.uint8)
    return buf.reshape(h, bpl)[:, :w].astype(np.float64)


def _texts(view):
    return [w.text() for w in view.findChildren(QLabel)]


def _ramp(level, shape=(60, 80)):
    """A fixed texture sitting at ``level`` — same shape everywhere, so only the LEVEL differs."""
    n = shape[0] * shape[1]
    return (np.linspace(0.0, 40.0, n, dtype=np.float32).reshape(shape) + float(level))


def _well(wid, median, capture="cap_001", scope="capture", n=10):
    return {"well_id": wid, "capture_id": capture, "n_cells": n, "fl_median": median,
            "fl_n": n, "um_per_px": 0.65, "flatfield_scope": scope}


def _result(wells, comparable=True, reason="cut from one capture", caveat=None, ratio=None,
            unreadable=(), channel_caveat=None):
    return {"wells": wells, "unreadable": list(unreadable), "ratio": ratio,
            "comparability": {"comparable": comparable, "reason": reason, "caveat": caveat,
                              "channel_caveat": channel_caveat}}


def test_the_verdict_is_shown_for_comparable_wells(_app):
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 150.0)],
                                       reason="cut from one capture (cap_001)"))
    assert "one capture" in d.banner_text()


def test_a_caveat_is_appended_to_the_banner(_app):
    """Sharing an exposure is necessary but not sufficient — a per-crop correction leaves the
    between-well difference in place, and the operator has to be told."""
    d = wcd.WellCompareView(_result(
        [_well("A1", 100.0, scope="image"), _well("A3", 150.0, scope="image")],
        caveat="Their illumination correction was not fitted over the whole capture."))
    assert "not fitted over the whole capture" in d.banner_text()


def test_non_comparable_wells_are_flagged(_app):
    d = wcd.WellCompareView(_result(
        [_well("A1", 100.0, capture=""), _well("A3", 150.0, capture="")],
        comparable=False, reason="imaged separately, so exposure and gain are unverified"))
    assert "unverified" in d.banner_text()


def test_the_ratio_is_labelled_descriptive_when_the_wells_are_not_comparable(_app):
    """The number itself is fine to show; presenting it WITHOUT that qualifier is the overclaim."""
    d = wcd.WellCompareView(_result(
        [_well("A1", 100.0, capture=""), _well("A3", 150.0, capture="")],
        comparable=False, reason="imaged separately", ratio=1.5))
    assert "1.50" in d.ratio_text() and "Descriptive only" in d.ratio_text()


def test_the_ratio_of_comparable_wells_carries_no_disclaimer(_app):
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 150.0)], ratio=1.5))
    assert "1.50" in d.ratio_text() and "descriptive" not in d.ratio_text()


def test_no_ratio_line_for_more_than_two_wells(_app):
    d = wcd.WellCompareView(_result([_well(w, 100.0) for w in ("A1", "A3", "A5")], ratio=None))
    assert d.ratio_text() == ""


# --- the ratio must show the two numbers it divided -----------------------------------------------
#
# The per-well "Median fluorescence" line the ratio used to sit above was replaced by the gate's
# counts, and the ratio was left asserting a relation between two numbers that had left the page. A
# reader could not check it, which is the entire reason a derived number is printed rather than just
# said. The operands come back beside it, read from the same summary dicts the ratio was divided from.

def _operands(line):
    """The two medians and the ratio, parsed back out of the printed line as a reader would."""
    import re
    got = re.search(r"Median .*?: (\w+) ([\d,.]+) and (\w+) ([\d,.]+)\. "
                    r"(\w+) / (\w+) = ([\d.]+)×", line)
    assert got, f"the line does not print two named operands and a ratio: {line!r}"
    first, low, second, high, num, den, ratio = got.groups()
    return {"first": first, "second": second, "numerator": num, "denominator": den,
            "low": float(low.replace(",", "")), "high": float(high.replace(",", "")),
            "ratio": float(ratio)}


def test_the_ratio_prints_the_two_medians_it_was_computed_from(_app):
    """DISTINCT medians, and the printed pair must divide to the printed answer.

    2,500 / 1,000 = 2.50, and none of those three numbers can stand in for another, so a line that
    prints one well's median twice, or divides them the wrong way up, fails here.
    """
    d = wcd.WellCompareView(_result([_well("A1", 1000.0), _well("A3", 2500.0)], ratio=2.5))
    got = _operands(d.ratio_text())
    assert (got["first"], got["low"]) == ("A1", 1000.0), got
    assert (got["second"], got["high"]) == ("A3", 2500.0), got
    assert abs(got["high"] / got["low"] - got["ratio"]) < 0.005, got
    assert d.ratio_text() in _texts(d), "the operands must be on screen, not only on the object"


def test_the_ratio_divides_the_two_wells_the_way_round_it_says_it_does(_app):
    """The CONTROL for the binding: swap which well is bright and the whole line must follow.

    Names AND numbers are read back, so a line that keeps the labels and moves the values (or the
    reverse) cannot pass by agreeing with the fixture in one of the two.
    """
    d = wcd.WellCompareView(_result([_well("A1", 2500.0), _well("A3", 1000.0)], ratio=0.4))
    got = _operands(d.ratio_text())
    assert (got["low"], got["high"]) == (2500.0, 1000.0), got
    assert (got["numerator"], got["denominator"]) == ("A3", "A1"), got
    assert abs(got["high"] / got["low"] - got["ratio"]) < 0.005, got


def test_the_ratio_names_the_readout_the_gate_menu_names(_app):
    """Which readout a number is on is part of the method. The gate line above this one may say a
    threshold was set on Raw Fluorescence, while this median is always the corrected column, so an
    unlabelled "median fluorescence" invites the reader to join the two.

    Spelled from the gate menu's own constant, so the two tabs cannot drift into two names for one
    readout.
    """
    d = wcd.WellCompareView(_result([_well("A1", 1000.0), _well("A3", 2500.0)], ratio=2.5))
    assert wcd._QUANTITY_LABEL["fl"] in d.ratio_text(), d.ratio_text()


def test_no_ratio_is_printed_when_its_operands_are_missing(_app):
    """A ratio whose inputs cannot be shown is the defect, not a lesser version of it. Unreachable
    from ``compare_records`` (it only sets a ratio when both medians exist), which is the point: the
    line has one rule, and it is the same rule whoever built the dict."""
    d = wcd.WellCompareView(_result([_well("A1", None), _well("A3", 2500.0)], ratio=2.5))
    assert d.ratio_text() == ""


def test_the_operands_come_from_the_result_and_are_not_re_derived(_app):
    """The printed pair has to be the pair the ratio was divided from, so feeding a ratio that
    disagrees with its own medians must print the numbers it was GIVEN. Deriving them here would be a
    second copy of the arithmetic, free to drift from ``compare_records``."""
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 400.0)], ratio=99.0))
    got = _operands(d.ratio_text())
    assert (got["low"], got["high"], got["ratio"]) == (100.0, 400.0, 99.0), got


def test_unreadable_records_are_reported_not_hidden(_app):
    d = wcd.WellCompareView(_result([_well("A1", 100.0)], unreadable=["/x/A3.npz"]))
    texts = [w.text() for w in d.findChildren(type(d._banner))]
    assert any("could not be read" in t for t in texts)


def test_a_well_with_no_cells_renders_a_count_not_a_crash(_app):
    """No pictures and no gate: the column falls back to the reading count the comparison itself
    holds, and 0 prints as 0. The old spelling of this test asserted an em dash under a "Median
    fluorescence" line that the operator asked to be replaced by counts."""
    d = wcd.WellCompareView(_result([_well("A1", None, n=0), _well("A3", 12.0)]))
    texts = [w.text() for w in d.findChildren(type(d._banner))]
    assert "Measured: 0" in texts, texts


def test_images_are_rendered_when_supplied(_app):
    rng = np.random.default_rng(0)
    imgs = {"A1": {"bf": rng.random((60, 80)).astype(np.float32), "fl": None},
            "A3": {"bf": rng.random((60, 80)).astype(np.float32),
                   "fl": rng.random((60, 80)).astype(np.float32)}}
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 150.0)]), images=imgs)
    pixmaps = [w for w in d.findChildren(type(d._banner)) if w.pixmap() and not w.pixmap().isNull()]
    assert len(pixmaps) == 3, "one BF for A1, plus BF and FL for A3"


def test_a_flat_image_does_not_divide_by_zero(_app):
    """A blank or saturated thumbnail has no percentile spread; it must still render."""
    imgs = {"A1": {"bf": np.full((20, 20), 7.0, dtype=np.float32)}}
    d = wcd.WellCompareView(_result([_well("A1", 1.0)]), images=imgs)
    assert d is not None


# --- the shared fluorescence display range -------------------------------------------------------
# The scientific claim of this view is "that well is brighter than this one". Per-panel auto-scaling
# makes that claim unreadable in BOTH directions at once — identical wells look different, and a well
# ten times brighter looks the same — so the range is pooled and the panels are checked against each
# other, never each against itself.

def _two_wells(low=100.0, high=900.0, shape=(60, 80), **verdict):
    imgs = {"A1": {"bf": _ramp(0.0, shape), "fl": _ramp(low, shape)},
            "A3": {"bf": _ramp(0.0, shape), "fl": _ramp(high, shape)}}
    return wcd.WellCompareView(_result([_well("A1", low), _well("A3", high)], **verdict),
                               images=imgs)


def test_a_brighter_well_renders_brighter_than_a_dimmer_one(_app):
    """DISTINCT levels, identical texture: the only thing that can separate the two rendered panels
    is the intensity, and it must separate them the same way round as the data.

    Under per-panel auto-scaling both panels render pixel-identically (each stretched onto its own
    ends), so this is the test that catches a range that is not actually shared.
    """
    d = _two_wells(low=100.0, high=900.0)
    dim, bright = _rendered(d, "A1").mean(), _rendered(d, "A3").mean()
    assert bright > dim + 100.0, (dim, bright)


def test_swapping_the_two_wells_swaps_which_panel_is_brighter(_app):
    """A control for the test above: the ordering has to follow the DATA, not the column order."""
    d = _two_wells(low=900.0, high=100.0)      # A1 is now the bright one
    assert _rendered(d, "A1").mean() > _rendered(d, "A3").mean() + 100.0


def test_every_fluorescence_panel_is_drawn_with_the_same_range(_app):
    d = _two_wells()
    assert d.fl_range("A1") is not None
    assert d.fl_range("A1") == d.fl_range("A3") == d.display_range()


def test_the_shared_range_is_stated_in_numbers(_app):
    """A greyscale with no stated range is not a measurement."""
    d = _two_wells(low=100.0, high=900.0)
    lo, hi = d.display_range()
    assert 100.0 <= lo < hi <= 940.0, (lo, hi)
    text = d.range_text()
    assert f"{lo:,.1f}" in text and f"{hi:,.1f}" in text
    assert text in _texts(d), "the range must be on screen, not only on the object"


def test_the_range_caption_claims_a_brighter_well_only_when_the_wells_are_comparable(_app):
    """The comparable case keeps the strong claim, and this is the CONTROL for the test below — run
    first so a caption that never made the claim at all cannot pass as a fix."""
    d = _two_wells(low=100.0, high=900.0)
    assert d.banner_text() and "not necessarily a brighter well" not in d.range_text()
    assert "A brighter panel is a brighter well" in d.range_text()


def test_the_range_caption_does_not_contradict_a_negative_verdict(_app):
    """Wells imaged separately: a brighter panel may be a longer exposure, not a brighter well. The
    caption sits two widgets under a banner saying exactly that, so stating it as fact contradicts the
    banner — the overclaim this whole view exists to prevent.

    Pictures are passed (the two comparable=False tests above pass none, which is why this path had no
    coverage at all): the caption only exists once something is drawn.
    """
    d = _two_wells(low=100.0, high=900.0, comparable=False,
                   reason="imaged separately, so exposure and gain are unverified")
    text = d.range_text()
    assert text, "there are pictures, so there must be a caption"
    assert "unverified" in d.banner_text()
    assert "A brighter panel is a brighter well" not in text, (
        "the caption asserts a between-well measurement the banner has just denied")
    assert "not necessarily a brighter well" in text
    assert text in _texts(d), "the qualifier must be on screen, not only on the object"


def _caveat_wells(**verdict):
    """Two wells in the configuration the app SHIPS IN.

    Flat-field correction is off by default, so ``_flatfield_scope`` records ``''`` and
    ``fl_comparability`` answers ``comparable=True`` **with** a caveat. That middle state is neither of
    the two the older tests covered, and it is the one an operator meets first.
    """
    verdict.setdefault("caveat", "Their illumination correction was not fitted over the whole "
                                 "capture, so the between-well illumination difference has not been "
                                 "removed.")
    return _two_wells(low=100.0, high=900.0, comparable=True,
                      reason="cut from one capture (cap_001)", **verdict)


def test_the_range_caption_does_not_claim_a_brighter_well_under_a_caveat(_app):
    """comparable=True AND a caveat — the default configuration, and the gap between the two gates.

    The banner is amber here (``comparable and not caveat``) and says the between-well illumination
    difference has not been removed; the caption two widgets below used ``comparable`` alone and
    answered "A brighter panel is a brighter well". The thumbnails carry no correction at all, so it
    was the strongest possible claim printed over the weakest possible pixels.
    """
    d = _caveat_wells()
    text = d.range_text()
    assert text, "there are pictures, so there must be a caption"
    assert "illumination" in d.banner_text(), "the banner is the thing being contradicted"
    assert "A brighter panel is a brighter well" not in text, (
        "the caption asserts a between-well measurement the banner has just qualified")
    assert "not necessarily a brighter well" in text
    assert "illumination" in text, "the caption must name the reason that actually applies"
    assert "not imaged together" not in text, (
        "these wells WERE imaged together — reusing the separately-imaged wording states a new "
        "falsehood instead of fixing the old one")
    assert text in _texts(d), "the qualifier must be on screen, not only on the object"


def test_the_ratio_is_qualified_when_the_verdict_carries_a_caveat(_app):
    """The same gate, one widget down: the ratio comes from readouts a per-crop correction leaves
    exactly as uncorrected as no correction at all, so a bare ratio under an amber banner overclaims
    in the same way. ``test_the_ratio_of_comparable_wells_carries_no_disclaimer`` is the control."""
    d = _caveat_wells(ratio=9.0)
    line = d.ratio_text()
    assert "9.00" in line
    assert "Descriptive only" in line
    assert "illumination" in line
    assert "not imaged together" not in line, "these wells were imaged together"


def _one_well(shape=(60, 80)):
    """The single-well page. ``fl_comparability`` answers "Only one well" with ``comparable=False``
    and no caveat, which is the same shape a pair of separately-imaged wells returns."""
    return wcd.WellCompareView(
        _result([_well("A1", 500.0)], comparable=False, caveat=None,
                reason="Only one well. There is nothing to compare it with."),
        images={"A1": {"bf": _ramp(0.0, shape), "fl": _ramp(500.0, shape)}})


def test_one_well_is_not_captioned_with_a_claim_about_two(_app):
    """A single well became comparable when the tab stopped demanding two, and the caption under its
    picture fell through to the two-well wording: "These wells were not imaged together, so a longer
    exposure or a higher gain looks the same." printed over ONE well, under a banner correctly saying
    there is nothing to compare it with. The module's own standard for the caveat case applies here:
    a caption that does not apply is a fresh false claim, not a fallback.
    """
    d = _one_well()
    text = d.range_text()
    assert text, "there is a picture, so there must be a caption"
    assert "Only one well" in d.banner_text(), "the banner is the thing being contradicted"
    assert "not imaged together" not in text, (
        "a caption about how two wells were photographed, printed over one well")
    assert "A brighter panel is a brighter well" not in text, (
        "one well licenses no between-well claim in either direction")
    assert "One well is shown" in text, text
    assert text in _texts(d), "the caption must be on screen, not only on the object"


def test_two_wells_still_get_the_two_well_caption(_app):
    """The CONTROL for the test above. The single-well branch must not be a blanket suppression: two
    separately-imaged wells still get told why their panels are not comparable."""
    d = _two_wells(low=100.0, high=900.0, comparable=False,
                   reason="imaged separately, so exposure and gain are unverified")
    assert "not imaged together" in d.range_text()
    assert "One well is shown" not in d.range_text()


def test_nothing_on_the_single_well_page_describes_a_pair(_app):
    """The caption was the reachable half of the defect; this is the whole page.

    Allowing one well made every two-well sentence in this view reachable over a page with no pair on
    it. Swept across everything on screen, tooltips included, rather than over the one string that was
    caught: a plural claim is as false in the ratio line or a tooltip as it is in the caption.
    """
    d = _one_well()
    assert d.ratio_text() == "", "a ratio between one well and nothing was printed"
    offenders = [s for s in _every_string_on_screen(d)
                 if "these wells" in s.lower() or "not imaged together" in s.lower()]
    assert not offenders, offenders


def test_one_real_record_reaches_the_single_well_caption(_app, tmp_path):
    """The whole path, from the writer through ``fl_comparability`` to the caption on screen.

    The fixture above injects the verdict; this checks the fixture is still describing reality. The
    single-well branch exists because ONE record comes back ``comparable=False`` with NO caveat, which
    is the same shape two separately-imaged wells return, and a hand-made dict cannot notice when the
    function stops producing it. Allowing a single well is what made this path reachable at all.
    """
    from raman.session.well_compare import compare_wells
    from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record

    state = {"bf_img": np.zeros((240, 320), dtype=np.float32),
             "fl": fl_state_from_planes({"0": np.full((240, 320), 500.0, dtype=np.float32)}),
             "mosaic_cells": [{"id": 1, "x": 3, "y": 4, "area_px": 20, "fl": {"0": 500.0},
                               "fl_raw": {"0": 500.0}}]}
    path = write_view_record(state, str(tmp_path / "A1.npz"), well_id="A1", capture_id="cap_001")
    rec = read_view_record(path)
    result = compare_wells([path])
    verdict = result["comparability"]
    assert verdict["comparable"] is False and verdict["caveat"] is None, (
        f"one record no longer returns the shape this caption branch was written for: {verdict}")

    d = wcd.WellCompareView(result, images={"A1": {"bf": rec.get("bf"), "fl": rec.get("fl_image")}})
    assert "Only one well" in d.banner_text(), d.banner_text()
    assert "One well is shown" in d.range_text(), d.range_text()
    assert "not imaged together" not in d.range_text(), d.range_text()
    assert d.ratio_text() == ""


def test_the_banner_and_the_caption_never_disagree_across_every_verdict(_app):
    """The property behind both fixes: the confident caption appears on EXACTLY the verdicts the
    banner paints green. Walks all three states rather than trusting one example.

    Green/amber is read off the banner's own stylesheet, not off the verdict dict, so a caption gated
    on a second copy of the rule cannot pass by agreeing with the copy instead of with the screen.
    """
    stains = "Not the same stain in every well: A1 reads Blue, A3 reads Green."
    cases = [
        dict(comparable=True, caveat=None, reason="cut from one capture"),      # green
        dict(comparable=True, caveat="Their illumination correction was per crop.",
             reason="cut from one capture"),
        dict(comparable=False, caveat=None, reason="imaged separately"),
        dict(comparable=True, caveat=stains, channel_caveat=stains, reason="cut from one capture"),
    ]
    seen = set()
    for case in cases:
        d = _two_wells(low=100.0, high=900.0, **case)
        green = wcd._OK[0].lower() in d._banner.styleSheet().lower()
        confident = "A brighter panel is a brighter well" in d.range_text()
        bare_ratio = "Descriptive only" not in wcd.WellCompareView(
            _result([_well("A1", 100.0), _well("A3", 900.0)], ratio=9.0, **case)).ratio_text()
        assert confident is green, (case, green, confident)
        assert bare_ratio is green, (case, green, bare_ratio)
        seen.add(green)
    assert seen == {True, False}, "the walk must cover both a green and an amber verdict"


def test_the_pooled_range_spans_both_wells_not_just_one(_app):
    """Pooled means the ends come from every panel: the dim well's floor and the bright well's ceiling."""
    d = _two_wells(low=100.0, high=900.0)
    lo, hi = d.display_range()
    assert lo < 200.0 and hi > 800.0, (lo, hi)


def test_a_well_with_no_fluorescence_says_so_in_its_panel(_app):
    d = wcd.WellCompareView(
        _result([_well("A1", 100.0), _well("A3", 150.0)]),
        images={"A1": {"bf": _ramp(0.0), "fl": None},
                "A3": {"bf": _ramp(0.0), "fl": _ramp(150.0)}})
    assert "No fluorescence recorded" in d.fl_note("A1")
    assert any("No fluorescence recorded" in t for t in _texts(d)), "the panel must SAY it"
    assert d.fl_note("A3") == ""


def test_a_malformed_thumbnail_says_so_rather_than_showing_nothing(_app):
    """The historical breakage: a channels-first stack strided over its CHANNEL axis, leaving the
    width unstrided — a picture three times too wide for its field of view."""
    bf = _ramp(0.0, (60, 80))
    broken = _ramp(100.0, (1, 60 * 240)).reshape(1, 60, 240)
    d = wcd.WellCompareView(_result([_well("A1", 100.0)]), images={"A1": {"bf": bf, "fl": broken}})
    assert "cannot be read as this well's fluorescence" in d.fl_note("A1")
    assert any("cannot be read as this well's fluorescence" in t for t in _texts(d))
    assert d.display_range() is None, "a damaged thumbnail must not set the range for the others"


def test_the_repair_message_does_not_diagnose_a_shape_fault_it_cannot_know(_app):
    """The message is returned for FIVE conditions and only two are a shape mismatch. It used to
    assert "the stored image is not the shape of this well's bright field" for all of them — a false
    statement about the operator's record in the other three, one of which (an all-NaN plane) the
    comment above _REPAIR_TEXT explicitly lists as reaching this message.

    Probed with an all-NaN thumbnail of the CORRECT shape, so a message that still names shape is
    provably wrong rather than merely vague."""
    import numpy as np
    bf = _ramp(0.0, (60, 80))
    nan_plane = np.full((1, 60, 80), np.nan, dtype=np.float32)
    d = wcd.WellCompareView(_result([_well("A1", 100.0)]),
                            images={"A1": {"bf": bf, "fl": nan_plane}})
    note = d.fl_note("A1")
    assert note, "an unshowable thumbnail must still say something"
    assert "not the shape" not in note, note


def test_a_healthy_single_channel_stack_still_renders(_app):
    """The same layout, correctly downsampled — (1, H, W) is what the record writes; it is NOT damage."""
    d = wcd.WellCompareView(
        _result([_well("A1", 100.0)]),
        images={"A1": {"bf": _ramp(0.0, (60, 80)), "fl": _ramp(100.0, (60, 80))[None, ...]}})
    assert d.fl_note("A1") == ""
    assert d.display_range() is not None


def test_a_multi_channel_stack_shows_channel_zero_not_an_average(_app):
    """Channel 0 is the one the 'Median fluorescence' under the picture is computed from, so it is the
    one the picture has to be. An average over the planes would land between the two."""
    ch0, ch1 = _ramp(100.0), _ramp(5000.0)
    d = wcd.WellCompareView(_result([_well("A1", 100.0)]),
                            images={"A1": {"bf": _ramp(0.0), "fl": np.stack([ch0, ch1])}})
    lo, hi = d.display_range()
    assert 100.0 <= lo and hi <= 141.0, (lo, hi)


def test_a_channels_last_stack_is_resolved_against_the_bright_field(_app):
    """Layout is decided the way as_channel_stack decides it — the axis that is not a BF spatial dim."""
    ch0, ch1 = _ramp(100.0), _ramp(5000.0)
    d = wcd.WellCompareView(_result([_well("A1", 100.0)]),
                            images={"A1": {"bf": _ramp(0.0), "fl": np.stack([ch0, ch1], axis=-1)}})
    lo, hi = d.display_range()
    assert 100.0 <= lo and hi <= 141.0, (lo, hi)


def test_wells_without_pictures_get_no_fluorescence_panel_at_all(_app):
    """Numbers-only mode (no images argument) must not sprout 'No fluorescence recorded' everywhere."""
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 150.0)]))
    assert d.fl_note("A1") == ""
    assert not any("No fluorescence recorded" in t for t in _texts(d))
    assert d.range_text() == ""


def test_real_view_records_render_a_fluorescence_picture(_app, tmp_path):
    """End to end against the actual writer: the panel that used to show a caption and no image.

    Written against ``write_view_record``/``read_view_record`` rather than a hand-made array, because
    the defect was a disagreement between the writer's shape and this reader's — a test that builds
    its own input cannot see that class of bug.
    """
    from raman.session.well_compare import compare_wells
    from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record

    paths = []
    for wid, level in (("A1", 100.0), ("A3", 900.0)):
        state = {"bf_img": np.zeros((900, 1200), dtype=np.float32),
                 "fl": fl_state_from_planes({"0": np.full((900, 1200), level, dtype=np.float32)}),
                 "mosaic_cells": [{"id": 1, "x": 3, "y": 4, "area_px": 20, "fl": {"0": level},
                                   "fl_raw": {"0": level}}]}
        paths.append(write_view_record(state, str(tmp_path / f"{wid}.npz"), well_id=wid,
                                       capture_id="cap_001"))
    images = {}
    for path in paths:
        rec = read_view_record(path)
        images[str(rec["well_id"])] = {"bf": rec.get("bf"), "fl": rec.get("fl_image")}

    d = wcd.WellCompareView(compare_wells(paths), images=images)
    assert d.fl_note("A1") == "" and d.fl_note("A3") == "", (d.fl_note("A1"), d.fl_note("A3"))
    assert d.fl_range("A1") == d.fl_range("A3") == d.display_range()
    assert _rendered(d, "A3").mean() > _rendered(d, "A1").mean() + 100.0


def test_the_shipped_default_never_prints_the_confident_claim(_app, tmp_path):
    """The whole defect, measured end to end from the real writer in the DEFAULT configuration.

    Flat-field correction ships off, so nothing populates ``readout_flatfield``, ``_flatfield_scope``
    records ``''`` and ``fl_comparability`` returns comparable-with-a-caveat. Built from
    ``write_view_record`` and ``compare_wells`` rather than a hand-made verdict dict, because "this is
    what the operator sees out of the box" is a claim about the writer and the verdict function, not
    about a literal this test chose.
    """
    from raman.session.well_compare import compare_wells
    from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record

    paths = []
    for wid, level in (("A1", 100.0), ("A3", 900.0)):
        state = {"bf_img": np.zeros((240, 320), dtype=np.float32),
                 "fl": fl_state_from_planes({"0": np.full((240, 320), level, dtype=np.float32)}),
                 "mosaic_cells": [{"id": 1, "x": 3, "y": 4, "area_px": 20, "fl": {"0": level},
                                   "fl_raw": {"0": level}}]}
        paths.append(write_view_record(state, str(tmp_path / f"{wid}.npz"), well_id=wid,
                                       capture_id="cap_001"))
    images = {}
    for path in paths:
        rec = read_view_record(path)
        images[str(rec["well_id"])] = {"bf": rec.get("bf"), "fl": rec.get("fl_image")}

    result = compare_wells(paths)
    verdict = result["comparability"]
    assert verdict["comparable"] and verdict["caveat"], (
        "the shipped default is meant to be comparable-WITH-a-caveat; if it is not, this test is no "
        "longer exercising the gap it was written for")
    d = wcd.WellCompareView(result, images=images)
    assert "A brighter panel is a brighter well" not in d.range_text(), d.range_text()
    assert "not necessarily a brighter well" in d.range_text()


def test_the_display_calls_a_thumbnail_broken_exactly_when_the_repair_does(_app, tmp_path):
    """One property, one rule. ``view_repair`` decides whether a record gets rebuilt on File ▸ Open
    Experiment by demanding ``fl_image.shape[1:] == bf.shape[:2]`` EXACTLY; this display used to
    accept ±15% of aspect drift, so a record the repair calls broken (and silently rewrites) could
    render here without comment, and a plane tens of pixels short in one axis passed as the well's
    picture. Walked over cases that straddle the old tolerance, with the healthy case as the control.
    """
    from raman.session.view_repair import record_needs_repair

    bf = _ramp(0.0, (60, 80)).astype(np.float32)
    #      name              shape        inside the old ±15% aspect window?
    cases = {"exact": (1, 60, 80),        # yes — and genuinely healthy
             "one_row_short": (1, 59, 80),   # yes — 1.7% of aspect drift, rendered by the old rule
             "shrunk_both": (1, 58, 78),     # yes — 0.9% drift, both axes wrong
             "channel_strided": (1, 60, 240)}  # no — the historical breakage
    verdicts = {}
    for name, shape in cases.items():
        fl = np.full(shape, 100.0, dtype=np.float32)
        path = str(tmp_path / f"{name}.npz")
        np.savez_compressed(path, bf=bf, fl_image=fl)
        display_broken = wcd._fl_plane(fl, bf)[0] is None
        assert display_broken == record_needs_repair(path), (
            f"{name}: the display and the repair disagree about whether {shape} is damaged")
        verdicts[name] = display_broken
    assert verdicts == {"exact": False, "one_row_short": True, "shrunk_both": True,
                        "channel_strided": True}, verdicts


def test_a_damaged_thumbnail_is_not_told_to_re_open_the_experiment(_app, tmp_path):
    """File ▸ Open Experiment is exactly what runs ``repair_experiment_views``, so an operator who can
    read this message has already done what the old wording told them to do.

    Proven rather than asserted: a record the display calls damaged is put through the repair pass and
    comes out still damaged, so the instruction would have been advice to repeat a no-op. The message
    must instead name something that does rewrite the record — leaving the well while it is resident,
    which is when ``_write_active_view`` runs.
    """
    from raman.session.view_repair import repair_experiment_views

    exp = tmp_path / "exp"
    (exp / "views").mkdir(parents=True)
    (exp / "wells").mkdir()
    bf = _ramp(0.0, (60, 80)).astype(np.float32)
    fl = np.full((1, 58, 78), 100.0, dtype=np.float32)
    np.savez_compressed(exp / "views" / "A1.npz", bf=bf, fl_image=fl)

    outcome = repair_experiment_views(str(exp))
    assert outcome["repaired"] == [] and "A1" in outcome["unrepairable"], outcome
    after = np.load(exp / "views" / "A1.npz")
    assert after["fl_image"].shape == (1, 58, 78), "the repair left it exactly as it was"

    note = wcd.WellCompareView(_result([_well("A1", 100.0)]),
                               images={"A1": {"bf": bf, "fl": fl}}).fl_note("A1")
    assert note, "the panel must say why there is no picture"
    assert "re-open the experiment" not in note.lower(), (
        "the message tells the operator to do the one thing that has provably just failed")
    assert "Open the well from the plate and return to the plate" in note, (
        "the message must name an action that actually rewrites the record")


def test_no_dialog_wrapper_survives_to_be_re_used(_app):
    """The modal is gone from the panel; a ready-made wrapper class is how it comes back.

    ``_WellCompareDialog`` had no production caller once the comparison moved into a tab, and the
    operator's complaint was precisely a window popping over the plate. Checked as "no QDialog
    subclass in the module" rather than by name, so re-adding one under a different name fails too.
    """
    from qtpy.QtWidgets import QDialog

    assert not hasattr(wcd, "_WellCompareDialog")
    subclasses = sorted(n for n, obj in vars(wcd).items()
                        if isinstance(obj, type) and issubclass(obj, QDialog))
    assert subclasses == [], subclasses


def test_the_bright_field_keeps_its_own_stretch(_app):
    """Sharing the FL range must not drag the bright field along: two wells' BF are never compared,
    and a shared BF stretch would render a dim-but-focused well as a black square."""
    imgs = {"A1": {"bf": _ramp(10.0), "fl": _ramp(100.0)},
            "A3": {"bf": _ramp(9000.0), "fl": _ramp(900.0)}}
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 900.0)]), images=imgs)
    bf = [w for w in d.findChildren(QLabel) if (w.toolTip() or "").startswith("Bright field")]
    means = []
    for lbl in bf:
        img = lbl.pixmap().toImage().convertToFormat(QImage.Format.Format_Grayscale8)
        h, w, bpl = img.height(), img.width(), img.bytesPerLine()
        arr = np.frombuffer(bytes(img.constBits())[: bpl * h], dtype=np.uint8).reshape(h, bpl)[:, :w]
        means.append(float(arr.mean()))
    assert len(means) == 2 and abs(means[0] - means[1]) < 5.0, means


# --- _pixmap must never draw a non-2-D buffer -------------------------------------------------------
#
# QImage is told the buffer is h*w grayscale bytes. Hand it an (h, w, 3) and it does NOT complain: it
# renders the first third of the interleaved RGB as the picture. A wrong image reaches the screen with
# no error at any layer. Guarded 2026-07-28 as defence in depth behind the writer's own enforcement.

def test_a_three_channel_buffer_is_refused_rather_than_drawn(_app):
    import numpy as np
    from raman.app.well_compare_dialog import _pixmap
    assert _pixmap(np.zeros((40, 30, 3), dtype=np.float32)).isNull()


def test_a_two_dimensional_buffer_still_draws(_app):
    """The control, run against the SAME call. Without it the guard could refuse everything."""
    import numpy as np
    from raman.app.well_compare_dialog import _pixmap
    pm = _pixmap(np.arange(40 * 30, dtype=np.float32).reshape(40, 30))
    assert not pm.isNull() and pm.width() > 0


def test_the_refusal_is_reported_not_silent(_app):
    """A picture that vanishes with no explanation is indistinguishable from a broken app."""
    import logging
    import numpy as np
    from raman.app.well_compare_dialog import _pixmap
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    # NOT caplog: raman/core/app_logging.py sets propagate=False, so caplog.text is "" here and this
    # assertion would pass against a warning that was never emitted.
    lg = logging.getLogger("raman.well_compare")
    sink = _Sink(level=logging.WARNING)
    lg.addHandler(sink)
    try:
        _pixmap(np.zeros((40, 30, 3), dtype=np.float32))
    finally:
        lg.removeHandler(sink)
    assert any("3-D" in m or "refusing" in m.lower() for m in records), records


# ==================================================================================================
# The rendering the operator complained about (2026-07-28), in three parts.
# ==================================================================================================
#
# (1) The columns did not line up: every well's bright field started at a different height, the
#     captions sat at different heights, and the two picture rows were ragged. Real records differ
#     slightly in pixel size (measured: 694x723, 707x710, 711x706), and a column of self-sized
#     widgets therefore drifted out of step with its neighbours.
# (2) The fluorescence was grayscale only.
# (3) "Median fluorescence" was not the number wanted. Positive count, total, percent positive and
#     percent negative are, and they have to be the Gate and Counts tab's numbers.

#: The three real thumbnail sizes, which is the point: they are close enough that the ragged row
#: looked like a bug in the images and far enough apart to knock every baseline out of line.
_REAL_SHAPES = ((694, 723), (707, 710), (711, 706))


def _grid_widget(view, row, col):
    """The widget the layout actually put in one cell, or ``None`` for an empty cell."""
    item = view._grid.itemAtPosition(row, col)
    return None if item is None else item.widget()


def _laid_out(view, width=1600, height=1400):
    """Show the view offscreen at a size that squeezes nothing, so geometry is real.

    Positions are read AFTER this. A grid whose rows have never been laid out reports zeros for
    every widget, and "all the y values are equal" is then true of a comparison that was never
    drawn: the shape of assertion that cannot fail.
    """
    view.resize(width, height)
    view.show()
    QApplication.processEvents()
    return view


def _three_real_wells(counts=None, **verdict):
    imgs, wells = {}, []
    for i, (wid, shape) in enumerate(zip(("A1", "A3", "A5"), _REAL_SHAPES)):
        imgs[wid] = {"bf": _ramp(10.0 * (i + 1), shape), "fl": _ramp(100.0 * (i + 1), shape)}
        wells.append(_well(wid, 100.0 * (i + 1)))
    return _laid_out(wcd.WellCompareView(_result(wells, **verdict), images=imgs, counts=counts))


def test_every_column_puts_its_elements_on_the_same_baselines(_app):
    """THE alignment property, read off the laid-out widgets rather than off the code that built them.

    Every row of the grid must sit at ONE y across all three columns, and the columns must actually
    be side by side (distinct x), so a layout that stacked everything into one column cannot pass.
    Probed with the three real thumbnail sizes, which is what made the row ragged in the first place.
    """
    view = _three_real_wells()
    rows = [wcd._ROW_TITLE, wcd._ROW_BF, wcd._ROW_BF_CAPTION, wcd._ROW_FL, wcd._ROW_FL_CAPTION,
            wcd._ROW_COUNTS_FIRST, wcd._ROW_SCOPE]
    seen_y = []
    for row in rows:
        widgets = [_grid_widget(view, row, col) for col in range(3)]
        assert all(w is not None for w in widgets), f"row {row} is missing a cell: {widgets}"
        ys = {w.y() for w in widgets}
        assert len(ys) == 1, f"row {row} sits at {sorted(ys)} across the three columns"
        xs = [w.x() for w in widgets]
        assert xs[0] < xs[1] < xs[2], f"row {row} is not three side-by-side columns: {xs}"
        seen_y.append(ys.pop())
    assert seen_y == sorted(seen_y) and len(set(seen_y)) == len(seen_y), (
        f"the rows are not stacked in order, so the geometry was never laid out: {seen_y}")


def test_every_picture_is_drawn_into_the_same_box(_app):
    """Panels are padded to one box, not scaled to one box: the box is identical everywhere."""
    view = _three_real_wells()
    for row in (wcd._ROW_BF, wcd._ROW_FL):
        sizes = {(_grid_widget(view, row, col).width(), _grid_widget(view, row, col).height())
                 for col in range(3)}
        assert sizes == {(wcd._THUMB_MAX, wcd._THUMB_MAX)}, sizes
    # ...and the columns are the same WIDTH as each other, which the boxes alone do not settle: a
    # wider column shifts every picture in it sideways relative to its neighbours' even when each
    # picture is drawn in an identical box.
    xs = [_grid_widget(view, wcd._ROW_BF, col).x() for col in range(3)]
    assert xs[1] - xs[0] == xs[2] - xs[1], f"the columns are not evenly pitched: {xs}"
    for row in (wcd._ROW_COUNTS_FIRST, wcd._ROW_SCOPE):
        widths = {_grid_widget(view, row, col).width() for col in range(3)}
        assert widths == {wcd._THUMB_MAX}, (row, widths)


def test_no_panel_is_stretched_and_none_is_cropped(_app):
    """Aspect ratio kept and the whole image kept: the padding is the LABEL's, not the pixmap's.

    Each well's drawn pixmap must carry its own record's shape (so nothing was stretched to a common
    box) and its longest edge must land exactly on the box (so nothing was cropped to one). Read off
    ``QLabel.pixmap()``, which is the padded label's actual content.
    """
    view = _three_real_wells()
    for col, (wid, (h, w)) in enumerate(zip(("A1", "A3", "A5"), _REAL_SHAPES)):
        for row in (wcd._ROW_BF, wcd._ROW_FL):
            pm = _grid_widget(view, row, col).pixmap()
            assert abs(pm.width() / pm.height() - w / h) < 0.01, (
                f"{wid} row {row} drawn at {pm.width()}x{pm.height()} but its record is {w}x{h}")
            assert max(pm.width(), pm.height()) == wcd._THUMB_MAX, (wid, pm.width(), pm.height())
            assert pm.width() <= wcd._THUMB_MAX and pm.height() <= wcd._THUMB_MAX


def test_the_three_real_sizes_would_have_broken_a_naive_layout(_app):
    """A control for the three tests above: the fixture's wells really do render at different sizes,
    so an alignment that holds is holding despite a difference rather than because there is none."""
    view = _three_real_wells()
    drawn = {(_grid_widget(view, wcd._ROW_BF, col).pixmap().width(),
              _grid_widget(view, wcd._ROW_BF, col).pixmap().height()) for col in range(3)}
    assert len(drawn) == 3, f"the fixture no longer gives the wells different panel sizes: {drawn}"


def test_a_well_with_no_pictures_keeps_the_row_aligned(_app):
    """A missing thumbnail must cost a placeholder, not a row.

    Drawing picture rows only for the wells that have them is what let one column pull its captions
    and counts a whole panel higher than its neighbours'.
    """
    view = _laid_out(wcd.WellCompareView(
        _result([_well("A1", 100.0), _well("A3", 150.0)]),
        images={"A1": {"bf": _ramp(0.0), "fl": _ramp(100.0)}, "A3": {}}))
    for row in (wcd._ROW_BF, wcd._ROW_FL, wcd._ROW_COUNTS_FIRST, wcd._ROW_SCOPE):
        a, b = _grid_widget(view, row, 0), _grid_widget(view, row, 1)
        assert a is not None and b is not None, (row, a, b)
        assert a.y() == b.y(), f"row {row}: {a.y()} vs {b.y()}"
    assert (_grid_widget(view, wcd._ROW_BF, 1).width(),
            _grid_widget(view, wcd._ROW_BF, 1).height()) == (wcd._THUMB_MAX, wcd._THUMB_MAX)
    assert "No bright field" in _grid_widget(view, wcd._ROW_BF, 1).text()


# --- (2) the fluorescence colour map --------------------------------------------------------------

def _fl_rgb(view, well_id):
    """The fluorescence panel AS DRAWN, as an ``(h, w, 3)`` array of bytes.

    Read back off the pixmap on screen rather than off ``_fl_planes``: the question is what the
    operator sees, and a colour map applied to the wrong copy would still leave the plane correct.
    """
    from qtpy.QtWidgets import QLabel
    lbl = next(w for w in view.findChildren(QLabel)
               if (w.toolTip() or "").startswith(f"Fluorescence: {well_id}"))
    img = lbl.pixmap().toImage().convertToFormat(QImage.Format.Format_RGB888)
    h, w, bpl = img.height(), img.width(), img.bytesPerLine()
    buf = np.frombuffer(bytes(img.constBits())[: bpl * h], dtype=np.uint8).reshape(h, bpl)
    return buf[:, : w * 3].reshape(h, w, 3).astype(np.int16)


def _luminance(rgb):
    return 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]


def _rgb_spread(rgb):
    """Per pixel, how far apart its three channels are. Exactly 0 everywhere IS grayscale.

    The measurement the "is it actually coloured?" question needs: a grayscale byte is written into
    all three channels, so R equals G equals B and the spread is 0 for every pixel of the panel. Any
    palette that is not a grey ramp separates them somewhere.
    """
    return rgb.max(axis=-1) - rgb.min(axis=-1)


def test_the_fluorescence_is_coloured_out_of_the_box(_app):
    """The operator asked to SEE the fluorescence in colour. An option they have to find first leaves
    them looking at grey, which is the thing they asked to change.

    Measured on the drawn pixels, not on the setting: the default is only a default if the panels
    come out of construction coloured, with nothing touched.
    """
    d = _two_wells()
    assert d.fluorescence_colormap() == "inferno", "the default is not a colour map"
    assert d._cmap_combo.currentText() == "Inferno", "the menu does not show what was drawn"
    spread = _rgb_spread(_fl_rgb(d, "A3"))
    assert spread.max() > 40, f"the default panel has a channel spread of {spread.max()}"
    assert float((spread > 0).mean()) > 0.5, "barely any pixel of the default panel is coloured"


def test_the_bright_field_is_not_coloured_by_the_fluorescence_default(_app):
    """The colour is a fluorescence readout's ramp, and the bright field is not that readout. It is
    also on its own stretch, so colouring it would imply a scale it does not carry."""
    d = _two_wells()
    lbl = next(w for w in d.findChildren(QLabel) if (w.toolTip() or "").startswith("Bright field"))
    img = lbl.pixmap().toImage().convertToFormat(QImage.Format.Format_RGB888)
    h, w, bpl = img.height(), img.width(), img.bytesPerLine()
    buf = np.frombuffer(bytes(img.constBits())[: bpl * h], dtype=np.uint8).reshape(h, bpl)
    rgb = buf[:, : w * 3].reshape(h, w, 3).astype(np.int16)
    assert int(_rgb_spread(rgb).max()) == 0, "the bright field was painted in the fluorescence map"


def test_grayscale_is_still_one_click_away_and_really_is_grey(_app):
    """The CONTROL for the default, and the operator's escape hatch: every earlier reading of this
    tab was made against grayscale, so it has to stay reachable and it has to be exactly grey."""
    d = _two_wells()
    offered = [d._cmap_combo.itemText(i) for i in range(d._cmap_combo.count())]
    assert "Grayscale" in offered and len(offered) >= 2, offered
    assert d.set_fluorescence_colormap("Grayscale")
    assert d.fluorescence_colormap() is None
    assert int(_rgb_spread(_fl_rgb(d, "A3")).max()) == 0, "Grayscale did not give a grey panel"


def test_choosing_the_colour_map_back_again_recolours_the_panel(_app):
    """Round trip: the choice is a live control, not a one-way switch out of the default."""
    d = _two_wells()
    assert d.set_fluorescence_colormap("Grayscale")
    assert d.set_fluorescence_colormap("Inferno")
    assert d.fluorescence_colormap() == "inferno"
    assert _rgb_spread(_fl_rgb(d, "A3")).max() > 40, "the panel stayed grey after choosing Inferno"


def test_every_offered_colour_map_gets_lighter_as_the_signal_gets_stronger(_app):
    """A brighter pixel must always read as more signal, whichever map is chosen.

    Checked on the lookup table itself, over every map the menu offers, because this is the property
    the shared display range depends on: a map whose lightness dips in the middle invents a dark band
    inside a smooth gradient, and a reader sees structure in the specimen that is not there.

    The tolerance is one 8-bit step, which is quantisation, not a dip.
    """
    for label, name in wcd._FL_COLORMAPS:
        if name is None:
            continue
        lum = _luminance(np.asarray(wcd._lut(name), dtype=float))
        assert np.diff(lum).min() > -1.0, f"{label} is not monotonic in lightness"
        assert lum[-1] - lum[0] > 150.0, f"{label} barely changes lightness end to end"


def test_a_rainbow_map_fails_that_same_check(_app):
    """The control for the test above: without it, a checker that passed everything would look green.

    Jet is the map the brief rules out. It must FAIL the rule the offered maps pass.
    """
    lum = _luminance(np.asarray(wcd._lut("jet"), dtype=float))
    assert np.diff(lum).min() < -1.0 or lum[-1] - lum[0] < 150.0, (
        "the monotonic-lightness check accepts jet, so it cannot be rejecting anything")


def test_a_colour_map_changes_no_number_and_no_stored_pixel(_app):
    """Colour is a display transform. Every printed number, the shared range, and the arrays the
    panels were drawn from must come out the far side untouched."""
    d = _two_wells(low=100.0, high=900.0)
    before = (d.range_text(), d.ratio_text(), d.gate_text(), d.display_range(),
              d.fl_range("A1"), d.fl_range("A3"))
    planes = {wid: np.array(p, copy=True) for wid, p in d._fl_planes.items()}
    assert d.set_fluorescence_colormap("Inferno")
    after = (d.range_text(), d.ratio_text(), d.gate_text(), d.display_range(),
             d.fl_range("A1"), d.fl_range("A3"))
    assert before == after, (before, after)
    for wid, original in planes.items():
        assert np.array_equal(d._fl_planes[wid], original), f"{wid}'s stored plane was rewritten"


def test_the_shared_range_still_orders_the_panels_under_colour(_app):
    """The one claim the pictures make has to survive the palette: brighter well, lighter panel."""
    d = _two_wells(low=100.0, high=900.0)
    assert d.set_fluorescence_colormap("Inferno")
    dim, bright = _luminance(_fl_rgb(d, "A1")).mean(), _luminance(_fl_rgb(d, "A3")).mean()
    assert bright > dim + 60.0, (dim, bright)


def test_the_colour_choice_is_not_offered_when_there_is_nothing_to_colour(_app):
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 150.0)]))
    assert d._cmap_combo is None
    assert d.set_fluorescence_colormap("Inferno") is False


# --- the reported map must be the map that was PAINTED --------------------------------------------
#
# _lut falls back to grayscale when a colormap cannot be built, and logs why. It could not correct the
# NAME: fluorescence_colormap() and the menu both went on saying "Inferno" over panels drawn in grey.
# Now that colour is the DEFAULT, that lie is what an operator meets on a machine with no matplotlib.

@pytest.fixture
def _no_colormaps(monkeypatch):
    """Make every colormap unbuildable, for real, through the path production uses.

    ``_lut`` is left alone and matplotlib is broken underneath it, so the fallback under test is the
    module's own except-branch rather than a stub standing in for it. The cache is emptied too, or an
    "inferno" table built by an earlier test in this module answers before the failure is reached.
    """
    import matplotlib
    monkeypatch.setattr(wcd, "_LUT_CACHE", {})
    monkeypatch.setattr(matplotlib, "colormaps", {})
    return monkeypatch


def test_a_map_that_cannot_be_built_is_reported_as_the_grayscale_it_is_drawn_in(_app, _no_colormaps):
    """Name, menu and pixels, all three, checked together.

    The window is the one surface whose whole job is to stop pictures implying more than they show,
    so a window misdescribing its own pictures is the defect in miniature.
    """
    d = _two_wells()
    assert int(_rgb_spread(_fl_rgb(d, "A3")).max()) == 0, (
        "the fixture did not actually break the colour map, so nothing below is being tested")
    assert d.fluorescence_colormap() is None, "the window names a map its panels are not drawn in"
    assert d._cmap_combo.currentText() == "Grayscale", "the menu names a map nothing is drawn in"


def test_choosing_an_unbuildable_map_at_runtime_reports_grayscale_too(_app, _no_colormaps):
    """The same rule on the other entry point. Construction is not the only way the name is set."""
    d = _two_wells()
    assert d.set_fluorescence_colormap("Inferno"), "the menu no longer offers the map"
    assert d.fluorescence_colormap() is None
    assert d._cmap_combo.currentText() == "Grayscale"
    assert int(_rgb_spread(_fl_rgb(d, "A3")).max()) == 0


def test_the_fallback_is_reported_not_silent(_app, _no_colormaps):
    """A picture that quietly comes out in the wrong palette is worse than one that says so."""
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    # NOT caplog: raman/core/app_logging.py sets propagate=False, so caplog.text is "" here and this
    # assertion would pass against a warning that was never emitted.
    lg = logging.getLogger("raman.well_compare")
    sink = _Sink(level=logging.WARNING)
    lg.addHandler(sink)
    try:
        _two_wells()
    finally:
        lg.removeHandler(sink)
    assert any("grayscale" in m.lower() for m in records), records


def test_a_working_colour_map_is_the_control_for_all_three(_app):
    """Run without the fixture: the checks above must be able to see a map that DOES build."""
    d = _two_wells()
    assert d.fluorescence_colormap() == "inferno"
    assert d._cmap_combo.currentText() == "Inferno"
    assert _rgb_spread(_fl_rgb(d, "A3")).max() > 40


def test_the_colour_tooltip_makes_no_ungated_claim_about_wells(_app):
    """Every quantitative sentence in this view is gated on the comparability verdict. A tooltip
    cannot be read against the banner, so it makes the claim that needs no gate: one about PIXELS.

    "A brighter panel always means more signal" is a claim about WELLS, and it is false for these
    wells, which were imaged separately. Checked on the negative verdict for that reason.
    """
    d = _two_wells(comparable=False, reason="imaged separately, so exposure and gain are unverified")
    tip = d._cmap_combo.toolTip()
    assert "pixel" in tip.lower(), tip
    assert "well" not in tip.lower(), (
        f"the tooltip makes a between-well claim with no verdict beside it: {tip}")
    assert "not necessarily a brighter well" in d.range_text(), (
        "the gated between-well statement must still be on the page, where the banner is visible")


# --- (3) the counts, from the cross-well gate ------------------------------------------------------

def _counts(threshold, wells, quantity="fl"):
    """The counts payload the Experiment panel builds, made the same way it makes it.

    Built by calling ``gate_wells`` rather than by writing per-well dicts by hand: the view must show
    that function's own numbers, and a fixture that invents them cannot tell whether it does.
    """
    from raman.session.well_gate import gate_wells
    records = []
    for wid, (values, excluded) in wells.items():
        records.append({"well_id": wid, "capture_id": "cap_001",
                        "fl": np.asarray(values, dtype=float),
                        "fl_raw": np.asarray(values, dtype=float),
                        "excluded": np.asarray(excluded, dtype=bool)})
    gated = gate_wells(records, threshold=(0.0 if threshold is None else threshold),
                       quantity=quantity)
    rows = {}
    for rec, row in zip(records, gated["wells"]):
        if threshold is None:
            row = {k: v for k, v in row.items()
                   if k not in ("n_positive", "n_negative", "pct_positive", "pct_negative")}
        rows[rec["well_id"]] = row
    return {"threshold": threshold, "quantity": quantity, "wells": rows}, gated


#: Ten cells: one omitted, one with no reading, four above 500 and four at or below it. So the four
#: counts are all DIFFERENT numbers (10 cells, 8 measured, 4 positive, 4 negative) and none of them
#: can stand in for another by accident.
_A1_FL = ([100.0, 200.0, 300.0, 400.0, 600.0, 700.0, 800.0, 900.0, np.nan, 5000.0],
          [False] * 9 + [True])
#: A second well with a DELIBERATELY different shape, so a column drawn from the wrong well's row
#: fails: 6 cells, 5 measured, 1 positive, 4 negative.
_A3_FL = ([10.0, 20.0, 30.0, 40.0, 5000.0, np.nan], [False] * 6)


def _counted_view(threshold=500.0, **kw):
    counts, gated = _counts(threshold, {"A1": _A1_FL, "A3": _A3_FL})
    view = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 900.0)]), counts=counts,
                               **kw)
    return view, gated


def _column_texts(view):
    """Only the strings inside the per-well COLUMNS, which is where the median used to be.

    Read off the grid rather than off every label in the view: the ratio line at the foot of the page
    legitimately prints a median now (it is the ratio's operand), and a whole-view search would let
    that one sentence answer for the per-well rows the operator asked to have replaced.
    """
    out = []
    for i in range(view._grid.count()):
        widget = view._grid.itemAt(i).widget()
        if widget is not None and hasattr(widget, "text"):
            out.append(widget.text())
    return out


def test_the_gate_counts_replace_the_median_under_each_well(_app):
    """Positive count, total, percent positive and percent negative, per well, and NO median line."""
    view, gated = _counted_view()
    texts = _texts(view)
    rows = {w["well_id"]: w for w in gated["wells"]}
    for wid in ("A1", "A3"):
        row = rows[wid]
        assert f"Cells: {row['n_cells']:,}" in texts, (wid, texts)
        assert f"Measured: {row['n_measured']:,}" in texts, (wid, texts)
        assert (f"Positive: {row['n_positive']:,} ({row['pct_positive']:.2f}% of Measured)"
                in texts), (wid, texts)
        assert (f"Negative: {row['n_negative']:,} ({row['pct_negative']:.2f}% of Measured)"
                in texts), (wid, texts)
    columns = _column_texts(view)
    assert columns, "no column text was found at all, so this guard checks nothing"
    assert not any("Median" in t for t in columns), columns


def test_each_well_gets_its_own_counts(_app):
    """The well to counts binding, probed with DISTINCT numbers per well (house rule 4).

    A1 is 10/8/4/4 and A3 is 6/5/1/4, so handing every column the first well's row, or looking the
    row up under the wrong key, changes what is printed.
    """
    view, _gated = _counted_view()
    texts = _texts(view)
    assert "Cells: 10" in texts and "Cells: 6" in texts, texts
    assert "Positive: 4 (50.00% of Measured)" in texts, texts
    assert "Positive: 1 (20.00% of Measured)" in texts, texts


def test_every_percentage_names_its_denominator(_app):
    """A bare "40%" lets the reader supply whichever denominator they had in mind. The gate divides
    by Measured, so every percentage on this page says so, and the shared line says what Measured is.
    """
    view, _gated = _counted_view()
    percentages = [t for t in _texts(view) if "%" in t]
    assert percentages, "no percentage was printed at all"
    for text in percentages:
        assert "of Measured" in text, text
    assert "Measured" in view.gate_text() and "not omitted" in view.gate_text(), view.gate_text()


def test_the_threshold_is_stated_with_the_quantity_it_was_set_on(_app):
    view, _gated = _counted_view()
    assert "above 500.0" in view.gate_text(), view.gate_text()
    assert "Corrected Fluorescence" in view.gate_text(), view.gate_text()
    assert "Gate and Counts" in view.gate_text(), view.gate_text()
    assert view.gate_text() in _texts(view), "the threshold must be on screen, not only on the object"


def test_the_raw_quantity_is_named_as_raw(_app):
    """A control for the line above: the quantity shown follows the gate, it is not a constant."""
    counts, _gated = _counts(500.0, {"A1": _A1_FL, "A3": _A3_FL}, quantity="fl_raw")
    view = wcd.WellCompareView(_result([_well("A1", 1.0), _well("A3", 2.0)]), counts=counts)
    assert "Raw Fluorescence" in view.gate_text(), view.gate_text()


def test_the_two_tabs_spell_the_measured_on_readouts_the_same_way(_app):
    """One concept, one wording, one capitalisation, on both surfaces.

    Read out of the Gate and Counts control's own source rather than from a literal repeated here, so
    renaming a readout over there reddens this instead of quietly leaving the operator with two names
    for one number. Which readout a threshold was set on is part of the method.

    Static (a regex over the source) rather than by constructing that panel on purpose: this is a
    property of two spellings, and a guard on wording must not be able to fail for an unrelated
    runtime reason in the other tab.
    """
    import pathlib
    import re

    from raman.app import gate_panel
    source = pathlib.Path(gate_panel.__file__).read_text(encoding="utf-8")
    pairs = re.findall(r'addItem\(\s*"([^"]+)",\s*"(fl|fl_raw)"\s*\)', source)
    offered = {key: label for label, key in pairs}
    assert set(offered) == {"fl", "fl_raw"}, (
        f"the Measured on menu could not be read out of gate_panel.py: {pairs}")
    assert offered == wcd._QUANTITY_LABEL, (
        f"the two tabs name the same readouts differently. Gate and Counts offers {offered}; "
        f"Compare Wells prints {wcd._QUANTITY_LABEL}. Gate and Counts is the surface that OWNS the "
        f"choice, so the fix is to copy its spelling into _QUANTITY_LABEL in well_compare_dialog.py, "
        f"not to change the menu to match this file.")


def test_the_gate_line_uses_the_gate_controls_own_phrase(_app):
    """"Measured on" is the label on the control that sets this. Restating it in other words on the
    other tab reads as a second setting the operator has not seen."""
    view, _gated = _counted_view()
    assert "measured on" in view.gate_text().lower(), view.gate_text()


def test_no_threshold_shows_the_totals_and_says_plainly_that_none_is_set(_app):
    """The operator asked not to be shown a percentage of nothing. With no threshold applied there
    is no positive count to show, so the totals stand alone and the reason is stated."""
    counts, _gated = _counts(None, {"A1": _A1_FL, "A3": _A3_FL})
    view = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 900.0)]), counts=counts)
    texts = _texts(view)
    assert "Cells: 10" in texts and "Measured: 8" in texts, texts
    assert wcd._NO_THRESHOLD_CELL in texts, texts
    assert "No gate threshold is set" in view.gate_text(), view.gate_text()
    assert view.gate_text() in texts, "the statement must be on screen"
    assert not any("%" in t for t in texts), f"a percentage was printed with no threshold: {texts}"


def test_a_well_with_nothing_measured_gets_no_percentage_of_nothing(_app):
    counts, _gated = _counts(500.0, {"A1": ([np.nan, np.nan], [False, False])})
    view = wcd.WellCompareView(_result([_well("A1", None, n=0)]), counts=counts)
    texts = _texts(view)
    assert "Cells: 2" in texts and "Measured: 0" in texts, texts
    assert wcd._NO_READING_CELL in texts, texts
    assert not any("%" in t for t in texts), texts


def test_omitted_cells_are_outside_the_denominator_but_inside_the_total(_app):
    """The two totals are different numbers and the view must not swap them. A1 has 10 segmented
    cells, one omitted by hand and one with no reading, so Cells is 10 and Measured is 8."""
    view, gated = _counted_view()
    row = {w["well_id"]: w for w in gated["wells"]}["A1"]
    assert (row["n_cells"], row["n_excluded"], row["n_measured"]) == (10, 1, 8), row
    assert "Cells: 10" in _texts(view) and "Measured: 8" in _texts(view)


def test_the_counts_are_gate_wells_output_and_not_recomputed_here(_app):
    """Every printed count has to be a field of the row it was handed. Feeding rows whose fields
    disagree with each other proves the view is reading them rather than deriving its own: it must
    print the (impossible) numbers it was given, because deriving any of them is a second copy of the
    arithmetic that can drift from the Gate and Counts tab."""
    row = {"well_id": "A1", "capture_id": "c", "n_cells": 99, "n_excluded": 0, "n_measured": 40,
           "n_unmeasured": 0, "n_positive": 7, "n_negative": 33, "pct_positive": 17.5,
           "pct_negative": 82.5, "median": 1.0}
    view = wcd.WellCompareView(_result([_well("A1", 1.0)]),
                               counts={"threshold": 1.0, "quantity": "fl", "wells": {"A1": row}})
    texts = _texts(view)
    assert "Cells: 99" in texts and "Measured: 40" in texts, texts
    assert "Positive: 7 (17.50% of Measured)" in texts, texts
    assert "Negative: 33 (82.50% of Measured)" in texts, texts


def test_a_view_built_with_no_counts_at_all_still_renders(_app):
    """Numbers-only construction (diagnostics, and the state before the gate has anything to say)."""
    view = wcd.WellCompareView(_result([_well("A1", 100.0, n=7)]))
    assert "Measured: 7" in _texts(view)
    assert view.gate_text() == ""


# --- the operator's writing style ------------------------------------------------------------------

def _every_string_on_screen(view):
    from qtpy.QtWidgets import QLabel
    strings = [w.text() for w in view.findChildren(QLabel)]
    strings += [w.toolTip() for w in view.findChildren(QLabel)]
    if view._cmap_combo is not None:
        strings.append(view._cmap_combo.toolTip())
        strings += [view._cmap_combo.itemText(i) for i in range(view._cmap_combo.count())]
    return [s for s in strings if s]


def _fully_loaded(**verdict):
    """A view with everything switched on: pictures, a damaged panel, counts, a threshold, a ratio
    and an unreadable record, so every conditional string is built at once."""
    counts, _gated = _counts(500.0, {"A1": _A1_FL, "A3": _A3_FL})
    bf = _ramp(0.0, (60, 80))
    return wcd.WellCompareView(
        _result([_well("A1", 100.0), _well("A3", 900.0)], ratio=9.0, unreadable=["/x/A5.npz"],
                **verdict),
        images={"A1": {"bf": bf, "fl": _ramp(100.0, (60, 80))},
                "A3": {"bf": bf, "fl": np.full((1, 58, 78), 5.0, dtype=np.float32)}},
        counts=counts)


def test_no_string_this_view_puts_on_screen_uses_a_dash(_app):
    """No em dash, no en dash, no dash joining clauses, tooltips included, because they are read too.

    Walked over ALL FOUR verdicts, because three of the strings are chosen by the verdict and a
    single fixture leaves two of them unbuilt. Checked when this guard was written: with only the
    caveat case, an em dash put back into the confident caption went completely unnoticed.
    """
    seen = set()
    stains = "Not the same stain in every well: A1 reads Blue, A3 reads Green."
    for verdict in (dict(comparable=True, caveat=None, reason="cut from one capture"),
                    dict(comparable=True, caveat="Fitted per crop.", reason="cut from one capture"),
                    dict(comparable=False, caveat=None, reason="imaged separately"),
                    dict(comparable=True, caveat=stains, channel_caveat=stains,
                         reason="cut from one capture")):
        view = _fully_loaded(**verdict)
        strings = _every_string_on_screen(view)
        assert any("cannot be read as this well" in s for s in strings), (
            "the fixture stopped exercising the damaged-panel message, so this guard covers less "
            "than it claims")
        seen.add(view.range_text())
        offenders = [s for s in strings if "—" in s or "–" in s or " - " in s]
        assert not offenders, (verdict, offenders)
    assert len(seen) == 4, f"the walk did not reach four different captions: {seen}"


def test_the_shared_range_caption_is_one_short_paragraph(_app):
    """It used to run to three lines and lean on dashes. It must stay short, and it must still be
    gated on the verdict (which ``test_the_banner_and_the_caption_never_disagree...`` walks)."""
    d = _two_wells(low=100.0, high=900.0)
    text = d.range_text()
    assert len(text) < 320, f"{len(text)} characters: {text}"
    assert "A brighter panel is a brighter well." in text
    assert "black" not in text and "white" not in text, (
        "the caption names a colour, but the map is the operator's choice")


def test_wells_reporting_different_stains_say_so_in_banner_caption_and_ratio(_app, tmp_path):
    """End to end from the real writer: A1's only readouts are Blue, A3's only readouts are Green, both
    cut from one capture and corrected at capture scope. Every other reason to hedge is absent, so the
    stain difference is the ONLY thing between the reader and a confident claim."""
    from raman.session.well_compare import compare_wells
    from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record

    paths = []
    for wid, cid, name, level in (("A1", "0", "EdU", 100.0), ("A3", "1", "LaminB1", 900.0)):
        state = {"bf_img": np.zeros((240, 320), dtype=np.float32),
                 "fl": fl_state_from_planes({cid: np.full((240, 320), level, np.float32)},
                                            names={cid: name},
                                            readout_flatfield={cid: {"applied": True,
                                                                     "scope": "capture"}}),
                 "mosaic_cells": [{"id": 1, "x": 3, "y": 4, "area_px": 20, "fl": {cid: level},
                                   "fl_raw": {cid: level}}]}
        paths.append(write_view_record(state, str(tmp_path / f"{wid}.npz"), well_id=wid,
                                       capture_id="cap_001"))
    images = {}
    for path in paths:
        rec = read_view_record(path)
        images[str(rec["well_id"])] = {"bf": rec.get("bf"), "fl": rec.get("fl_image")}

    d = wcd.WellCompareView(compare_wells(paths), images=images)
    assert "A1 reads Blue (EdU)" in d.banner_text() and "A3 reads Green (LaminB1)" in d.banner_text()
    assert wcd._WARN[0].lower() in d._banner.styleSheet().lower(), "a different-stain pair is not green"
    assert "not the same stain" in d.range_text(), d.range_text()
    assert "A brighter panel is a brighter well" not in d.range_text()
    assert "not the same stain" in d.ratio_text(), d.ratio_text()
