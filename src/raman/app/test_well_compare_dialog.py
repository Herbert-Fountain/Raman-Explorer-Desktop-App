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
               if (w.toolTip() or "").startswith(f"Fluorescence — {well_id}"))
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
            unreadable=()):
    return {"wells": wells, "unreadable": list(unreadable), "ratio": ratio,
            "comparability": {"comparable": comparable, "reason": reason, "caveat": caveat}}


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
    assert "1.50" in d.ratio_text() and "descriptive only" in d.ratio_text()


def test_the_ratio_of_comparable_wells_carries_no_disclaimer(_app):
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 150.0)], ratio=1.5))
    assert "1.50" in d.ratio_text() and "descriptive" not in d.ratio_text()


def test_no_ratio_line_for_more_than_two_wells(_app):
    d = wcd.WellCompareView(_result([_well(w, 100.0) for w in ("A1", "A3", "A5")], ratio=None))
    assert d.ratio_text() == ""


def test_unreadable_records_are_reported_not_hidden(_app):
    d = wcd.WellCompareView(_result([_well("A1", 100.0)], unreadable=["/x/A3.npz"]))
    texts = [w.text() for w in d.findChildren(type(d._banner))]
    assert any("could not be read" in t for t in texts)


def test_a_well_with_no_cells_renders_a_dash_not_a_crash(_app):
    d = wcd.WellCompareView(_result([_well("A1", None, n=0), _well("A3", 12.0)]))
    texts = [w.text() for w in d.findChildren(type(d._banner))]
    assert any("Median fluorescence: —" in t for t in texts)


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
    assert "a brighter panel is a brighter well" in d.range_text()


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
    assert "a brighter panel is a brighter well" not in text, (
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
    answered "a brighter panel is a brighter well". The thumbnails carry no correction at all, so it
    was the strongest possible claim printed over the weakest possible pixels.
    """
    d = _caveat_wells()
    text = d.range_text()
    assert text, "there are pictures, so there must be a caption"
    assert "illumination" in d.banner_text(), "the banner is the thing being contradicted"
    assert "a brighter panel is a brighter well" not in text, (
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
    assert "descriptive only" in line
    assert "illumination" in line
    assert "not imaged together" not in line, "these wells were imaged together"


def test_the_banner_and_the_caption_never_disagree_across_every_verdict(_app):
    """The property behind both fixes: the confident caption appears on EXACTLY the verdicts the
    banner paints green. Walks all three states rather than trusting one example.

    Green/amber is read off the banner's own stylesheet, not off the verdict dict, so a caption gated
    on a second copy of the rule cannot pass by agreeing with the copy instead of with the screen.
    """
    cases = [
        dict(comparable=True, caveat=None, reason="cut from one capture"),      # green
        dict(comparable=True, caveat="Their illumination correction was per crop.",
             reason="cut from one capture"),
        dict(comparable=False, caveat=None, reason="imaged separately"),
    ]
    seen = set()
    for case in cases:
        d = _two_wells(low=100.0, high=900.0, **case)
        green = wcd._OK[0].lower() in d._banner.styleSheet().lower()
        confident = "a brighter panel is a brighter well" in d.range_text()
        bare_ratio = "descriptive only" not in wcd.WellCompareView(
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
    from raman.session.well_view import read_view_record, write_view_record

    paths = []
    for wid, level in (("A1", 100.0), ("A3", 900.0)):
        state = {"bf_img": np.zeros((900, 1200), dtype=np.float32),
                 "fl": {"stack": np.full((1, 900, 1200), level, dtype=np.float32)},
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
    from raman.session.well_view import read_view_record, write_view_record

    paths = []
    for wid, level in (("A1", 100.0), ("A3", 900.0)):
        state = {"bf_img": np.zeros((240, 320), dtype=np.float32),
                 "fl": {"stack": np.full((1, 240, 320), level, dtype=np.float32)},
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
    assert "a brighter panel is a brighter well" not in d.range_text(), d.range_text()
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
