"""Tests for the debris rule's BRIGHT arm — the mirror of the darkness arm, for specular junk.

Two committed feature tables back the validation, and they are not equal evidence:

* ``testdata/debris_labelled_366_bright.csv`` — the 366 BLIND, DOUBLE-LABELLED objects of the
  2026-09-17 slide (``debris_labelled_366.csv``'s own objects, joined on ``well,cell_id``), with the
  brightness features recomputed on 2026-09-28 from that slide's own pixels by the SHIPPED
  ``object_features``. The labels are the 2026-09-17 adjudication's, untouched.
* ``testdata/debris_adjudicated_b5_50.csv`` — the 50 objects of Herb's 40x well B5 whose outlines hold
  at least 5% clipped pixels, labelled by ONE adjudicator from rendered crops. Weaker evidence,
  committed because it is the only labelled evidence of a 40x exposure in the repo and because it is
  what sets where the real cells STOP: the 10x slide's 88 cells hold no clipped pixel at all, so on
  their own they would justify a cutoff that removes half of Herb's well.

Every threshold below is DERIVED. ``BRIGHT_P05`` is ``1 / DARK_P05`` — as far above the object's own
background as the darkness arm asks it to be below — and ``SAT_FRAC`` is the midpoint of the first run
of values, going up from the last labelled real cell, that no object of either image occupies.
"""
import csv
import os

import numpy as np
import pytest

from raman.imaging import debris_filter as dbf
from raman.imaging.debris_filter import (
    BRIGHT_P05, DARK_P05, DARK_WALL_MARGIN_PX, RULE_ID, SAT_FRAC, VALIDATED_UM_PER_PX, classify,
    classify_settings, is_debris, object_features, policy, saturation_level,
)

HERE = os.path.dirname(__file__)
BRIGHT_FIXTURE = os.path.join(HERE, "testdata", "debris_labelled_366_bright.csv")
B5_FIXTURE = os.path.join(HERE, "testdata", "debris_adjudicated_b5_50.csv")
DARK_FIXTURE = os.path.join(HERE, "testdata", "debris_labelled_366.csv")
JUNK_LABELS = {"debris", "wall_or_pdms", "fiber_or_scratch"}
CELL_LABELS = {"cell", "rounded_cell"}

#: The runs the two tables' objects were detected in, so a regeneration cannot re-attribute the counts.
BRIGHT_SOURCE_RUN = "cellpose_default_auto_diameter_2026-09-17"
B5_SOURCE_RUN = "cpsam_auto_diameter_2026-09-28_well_B5_40x"


def _rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="module")
def labelled():
    """The 366, with the committed DARK features and the recomputed BRIGHT ones, joined."""
    dark = {(int(r["well"]), int(r["cell_id"])): r for r in _rows(DARK_FIXTURE)}
    bright = _rows(BRIGHT_FIXTURE)
    assert len(bright) == 366 and len(dark) == 366
    out = {k: [] for k in ("label", "area_px", "d_wall_px", "p05_d", "dark_frac_d", "sat_frac")}
    for r in bright:
        d = dark[(int(r["well"]), int(r["cell_id"]))]
        out["label"].append(d["label"])
        out["area_px"].append(float(d["area_px"]))
        out["d_wall_px"].append(float(d["d_wall_px"]))
        out["p05_d"].append(float(d["p05_d"]))
        out["dark_frac_d"].append(float(d["dark_frac_d"]))
        out["sat_frac"].append(float(r["sat_frac"]))
    return {k: np.array(v) for k, v in out.items()}


@pytest.fixture(scope="module")
def b5():
    rows = _rows(B5_FIXTURE)
    assert len(rows) == 50, f"the 40x adjudication is 50 objects, the table has {len(rows)}"
    return rows


def _thr():
    t = dbf.thresholds_for_scale(VALIDATED_UM_PER_PX)
    return {"min_area_px": t["min_area_px"], "large_area_px": t["large_area_px"]}


def _labels(lab, **kw):
    return classify(lab["area_px"], lab["p05_d"], lab["d_wall_px"], lab["dark_frac_d"],
                    sat_frac=lab["sat_frac"], **{**_thr(), **kw})


def _judge(rows, **kw):
    """The rule on a list of table rows, with the AREA arm switched off so the bright arm is alone."""
    n = len(rows)
    return classify([float(r["area_px"]) for r in rows], [float(r["p05_d"]) for r in rows],
                    [np.nan] * n, [np.nan] * n, sat_frac=[float(r["sat_frac"]) for r in rows],
                    min_area_px=0, large_area_px=10 ** 9, **kw)


# ------------------------------------------------------------- the bar the darkness arm set: 0 cells
def test_the_bright_arm_removes_none_of_the_88_labelled_cells(labelled):
    got = _labels(labelled)
    cells = np.isin(labelled["label"], list(CELL_LABELS))
    assert cells.sum() == 88
    hit = cells & (got == "bright")
    removed = [f"p05_d {p:.3f} sat_frac {s:.3f}"
               for p, s in zip(labelled["p05_d"][hit], labelled["sat_frac"][hit])]
    assert not removed, f"the bright arm removed real cells: {removed}"


def test_the_bright_arm_removes_no_cell_fragment_and_no_uncertain_object(labelled):
    got = _labels(labelled)
    for label, n in (("cell_fragment", 124), ("uncertain", 9)):
        sel = labelled["label"] == label
        assert sel.sum() == n
        assert (got[sel] == "bright").sum() == 0, f"the bright arm removed a {label}"


def test_every_object_the_bright_arm_flags_is_labelled_junk(labelled):
    """The arm ALONE, with the size arm off, so the count is the arm's and not the size arm's.
    Under the whole rule four of these five are ``small`` as well, and size wins.

    Measured with BOTH halves voting, which is what the five is a count of; the shipped default flags
    four of them (see ``test_what_the_DEFAULT_rule_catches_and_what_the_saturation_clause_would_ADD``).
    Either way every one is labelled junk, which is the claim."""
    alone = _labels(labelled, min_area_px=0, remove_saturated=True)
    flagged = labelled["label"][alone == "bright"]
    assert len(flagged) == 5, f"expected 5 flags on the 366, got {sorted(flagged)}"
    assert set(flagged) <= JUNK_LABELS
    assert sorted(flagged) == ["wall_or_pdms"] * 5
    whole = _labels(labelled, remove_saturated=True)
    assert int((whole == "bright").sum()) == 1, "the other four are below the area floor as well"
    assert sorted(labelled["label"][whole == "bright"]) == ["wall_or_pdms"]


def test_the_bright_arm_adds_one_removal_to_the_366(labelled):
    """101 of 145 junk before, 102 after — and the object it adds is named.

    That one object is the SATURATION clause's, not the p05 half's: it is a 655 px^2 wall mark at
    sat_frac 0.645 whose darkest 5% is unremarkable. So this is measured with the clause on, and it is
    the whole of what shipping the clause off costs on the 366 — one wall-or-PDMS object, against the 88
    real cells the clause has no blind evidence about at all."""
    before = _labels(labelled, remove_bright=False)
    after = _labels(labelled, remove_saturated=True)
    junk = np.isin(labelled["label"], list(JUNK_LABELS))
    assert junk.sum() == 145
    assert (before[junk] != "kept").sum() == 101
    assert (after[junk] != "kept").sum() == 102
    added = (before == "kept") & (after != "kept")
    assert added.sum() == 1
    assert labelled["label"][added][0] == "wall_or_pdms"
    assert float(labelled["area_px"][added][0]) == 655.0
    assert float(labelled["sat_frac"][added][0]) == pytest.approx(0.644961, abs=1e-5)


def test_the_bright_arm_keeps_every_cell_of_the_40x_adjudication(b5):
    """The 10x slide's 88 cells hold no clipped pixel at all; these 17 are what set the cutoff."""
    cells = [r for r in b5 if r["label"] == "cell"]
    assert len(cells) == 17
    got = _judge(cells)
    removed = [(r["cell_id"], r["p05_d"], r["sat_frac"]) for r, g in zip(cells, got) if g == "bright"]
    assert not removed, f"the bright arm removed adjudicated 40x cells: {removed}"


def test_the_bright_arm_catches_twenty_of_the_thirty_three_adjudicated_40x_debris(b5):
    """With both halves voting. The shipped DEFAULT catches 6 of the 33: thirteen of the twenty are
    flagged by the saturation clause alone and one more only by both together, and those fourteen are
    exactly the removals whose only evidence is the same 50 objects that chose the cutoff."""
    junk = [r for r in b5 if r["label"] != "cell"]
    assert len(junk) == 33
    assert int((_judge(junk, remove_saturated=True) == "bright").sum()) == 20
    assert int((_judge(junk) == "bright").sum()) == 6, "what the default costs, in catch"


# ------------------------------------------------------------------ where the two cutoffs come from
def test_the_bright_cutoff_is_the_darkness_cutoff_mirrored():
    """Not a picked number: the object must be as far ABOVE its own background as the darkness arm
    asks it to be BELOW."""
    assert BRIGHT_P05 == 1.0 / DARK_P05
    assert BRIGHT_P05 * DARK_P05 == pytest.approx(1.0)


def test_the_bright_cutoff_clears_every_labelled_real_cell_of_both_images(labelled, b5):
    slide = labelled["p05_d"][np.isin(labelled["label"], list(CELL_LABELS))]
    forty = [float(r["p05_d"]) for r in b5 if r["label"] == "cell"]
    brightest = max(float(slide.max()), max(forty))
    assert brightest == pytest.approx(1.0796, abs=5e-4), "the 40x well holds the brightest-through cell"
    assert BRIGHT_P05 - brightest == pytest.approx(0.349, abs=2e-3), (
        "the measured margin between the cutoff and the brightest of the 105 labelled real cells")


def test_the_saturation_cutoff_clears_every_labelled_real_cell_of_both_images(labelled, b5):
    slide = labelled["sat_frac"][np.isin(labelled["label"], list(CELL_LABELS))]
    assert float(slide.max()) == 0.0, "not one of the 88 blind-labelled cells holds a clipped pixel"
    forty = sorted(float(r["sat_frac"]) for r in b5 if r["label"] == "cell")
    assert forty[-1] == pytest.approx(0.2498, abs=5e-4)
    assert SAT_FRAC - forty[-1] == pytest.approx(0.0702, abs=2e-3)


def test_any_saturation_cutoff_in_the_measured_gap_gives_the_SAME_verdicts(labelled, b5):
    """The cutoff is the midpoint of a run of values no labelled object occupies — so it is the RUN
    that is measured, not the number. Moving it anywhere inside changes nothing."""
    vals = np.concatenate([labelled["sat_frac"], [float(r["sat_frac"]) for r in b5]])
    lo, hi = 0.2560, 0.3869        # the labelled debris either side of the run
    assert int(((vals > lo) & (vals < hi)).sum()) == 0, "the run is not empty"
    assert lo < SAT_FRAC < hi
    base = list(_labels(labelled))
    for cut in (lo + 1e-6, 0.28, 0.30, 0.35, hi - 1e-6):
        assert list(_labels(labelled, sat_frac_cut=cut)) == base, f"cutoff {cut} moved a verdict"


def test_the_bright_arm_has_NO_wall_margin_and_that_is_where_its_catch_lives(labelled):
    """The darkness arm's margin exists because the wall's SHADOW darkens honest cells. There is no
    bright counterpart, and every object this arm flags sits inside that margin — applying it would
    catch nothing at all."""
    flagged = _labels(labelled, min_area_px=0, remove_saturated=True) == "bright"
    assert flagged.sum() == 5
    assert (labelled["d_wall_px"][flagged] < DARK_WALL_MARGIN_PX).all()
    assert float(labelled["d_wall_px"][flagged].max()) < 65.0


# --------------------------------------------------------------------------- scale: the arm is free of it
def test_the_bright_arm_is_SCALE_FREE_while_the_area_arm_is_not(labelled):
    """A ratio and a fraction of an object's own pixels: no µm anywhere, and no area rider. Judged at
    four scales spanning Herb's objectives, the bright verdicts are identical and the small ones are
    not."""
    seen_bright, seen_small = set(), set()
    for upp in (0.188721, 0.754884, 0.933, 1.5182):
        t = dbf.thresholds_for_scale(upp)
        # The arm's own decision: the size arm off, the µm²-derived LARGE cutoff still converted at
        # this scale, so a bright arm that read it would show up here.
        arm = classify(labelled["area_px"], labelled["p05_d"], labelled["d_wall_px"],
                       labelled["dark_frac_d"], sat_frac=labelled["sat_frac"], min_area_px=0,
                       large_area_px=t["large_area_px"])
        seen_bright.add(tuple(np.flatnonzero(arm == "bright")))
        whole = classify(labelled["area_px"], labelled["p05_d"], labelled["d_wall_px"],
                         labelled["dark_frac_d"], sat_frac=labelled["sat_frac"],
                         min_area_px=t["min_area_px"], large_area_px=t["large_area_px"])
        seen_small.add(tuple(np.flatnonzero(whole == "small")))
    assert len(seen_bright) == 1, "the bright arm moved with the scale"
    assert len(seen_small) == 4, "the control failed: the area arm should move with the scale"


# ------------------------------------------------------------- the features, on pixels we control
def _blob(value, *, background=20000.0, side=24, sat=None, texture=0.0):
    """A ``side``x``side`` patch of ``value`` on a flat ``background``, in a window with a ring."""
    rng = np.random.default_rng(3)
    img = np.full((120, 120), background, dtype=np.float32)
    obj = np.zeros((120, 120), dtype=bool)
    obj[48:48 + side, 48:48 + side] = True
    img[obj] = value
    if texture:
        img[obj] = (value + rng.normal(0.0, texture, int(obj.sum()))).astype(np.float32)
    if sat is not None:
        rr, cc = np.nonzero(obj)
        n = int(round(sat * rr.size))
        img[rr[:n], cc[:n]] = 65535.0
    return img, obj


def test_features_of_a_specular_blob_are_bright_all_the_way_through():
    """The mirror of ``test_features_of_a_black_crumb_are_dark_all_the_way_through``."""
    img, obj = _blob(20000.0 * 1.9)
    f = object_features(img, obj, saturation_level=65535.0)
    assert f["p05_d"] > BRIGHT_P05, "even its darkest pixels are far above its own background"
    assert f["sat_frac"] == 0.0, "bright is not the same as clipped"


def test_a_bright_but_textured_cell_is_not_flagged():
    """The control: an object that is brighter than its background on average, but still has dark
    pixels in it, is exactly what a real cell looks like and must survive."""
    img, obj = _blob(20000.0 * 1.35, texture=7000.0)
    f = object_features(img, obj, saturation_level=65535.0)
    assert f["p05_d"] < BRIGHT_P05
    assert classify([f["area_px"]], [f["p05_d"]], [np.nan], [np.nan], sat_frac=[f["sat_frac"]],
                    min_area_px=0)[0] == "kept"


def test_object_features_measures_the_fraction_of_the_object_the_camera_CLIPPED():
    # 1.2x its background: brighter than the field, nowhere near BRIGHT_P05, so only the clipped
    # fraction can decide it. Exactly the case the saturation test exists for.
    img, obj = _blob(20000.0 * 1.2, sat=0.25)
    f = object_features(img, obj, saturation_level=65535.0)
    assert f["sat_frac"] == pytest.approx(0.25, abs=1.0 / int(obj.sum()))
    assert f["p05_d"] < BRIGHT_P05, "the rest of it is ordinary: only the clipped arm may act"
    assert classify([f["area_px"]], [f["p05_d"]], [np.nan], [np.nan], sat_frac=[f["sat_frac"]],
                    min_area_px=0, remove_saturated=True)[0] == "kept",         "a quarter clipped is below the measured cutoff"
    img, obj = _blob(20000.0 * 1.2, sat=0.60)
    f = object_features(img, obj, saturation_level=65535.0)
    assert f["p05_d"] < BRIGHT_P05
    # With the clause ON, which is the only setting under which this object is judged at all -- the
    # shipped default keeps it, because 60% clipped is a measurement the p05 half never reads.
    assert classify([f["area_px"]], [f["p05_d"]], [np.nan], [np.nan], sat_frac=[f["sat_frac"]],
                    min_area_px=0, remove_saturated=True)[0] == "bright"
    assert classify([f["area_px"]], [f["p05_d"]], [np.nan], [np.nan], sat_frac=[f["sat_frac"]],
                    min_area_px=0)[0] == "kept", "the DEFAULT does not judge on clipping"


def test_saturation_is_UNMEASURED_when_nothing_says_where_the_camera_clips():
    """NaN, not zero. Zero would assert that the object holds no clipped pixel, which is a
    measurement nobody made — and it is the difference between the arm abstaining and the arm
    voting 'keep'."""
    img, obj = _blob(20000.0 * 1.2, sat=0.60)
    f = object_features(img, obj, saturation_level=None)
    assert np.isnan(f["sat_frac"])
    assert f["p05_d"] < BRIGHT_P05, "the control: only the saturation test could have removed it"
    assert classify([f["area_px"]], [f["p05_d"]], [np.nan], [np.nan], sat_frac=[f["sat_frac"]],
                    min_area_px=0)[0] == "kept"


# ------------------------------------------- the clip level, through the float32 the app actually holds
def test_saturation_level_of_an_integer_image_is_its_dtypes_full_scale():
    assert saturation_level(np.zeros((8, 8), np.uint16)) == 65535.0
    assert saturation_level(np.zeros((8, 8), np.uint8)) == 255.0


def test_saturation_level_survives_the_float32_the_app_converts_the_bright_field_to():
    """``targeting_display._bf_gray_f32`` casts every bright field to float32 before the rule ever
    sees it, so a level read off the DTYPE would silently never fire in the app. Driven through that
    very function."""
    from raman.targeting.targeting_display import _bf_gray_f32
    raw = np.full((200, 200), 30000, np.uint16)
    raw[:40, :40] = 65535
    held = _bf_gray_f32(raw)
    assert held.dtype == np.float32
    assert saturation_level(held) == 65535.0
    assert saturation_level(raw) == saturation_level(held)


def test_a_float_image_that_never_clipped_has_NO_saturation_level():
    rng = np.random.default_rng(0)
    assert saturation_level(rng.normal(30000.0, 500.0, (300, 300)).astype(np.float32)) is None
    assert saturation_level(np.zeros((8, 8), np.float32)) is None


def test_a_single_bright_SPECK_is_not_a_clip_level():
    """A plateau of one pixel is a brightest pixel, not a sensor ceiling. Measured across the 20 crops
    the rule is handed the smallest real plateau is 3,395 px, so MIN_SATURATED_PX sits far inside the
    run where this answer cannot change."""
    field = np.full((400, 400), 20000.0, np.float32)
    field[0, 0] = 65535.0                                  # one pixel: not a plateau
    assert saturation_level(field) is None
    field[:4, :4] = 65535.0                                # 16 px, still under MIN_SATURATED_PX (64)
    assert saturation_level(field) is None
    field[:8, :8] = 65535.0                                # 64 px: the smallest patch we will call one
    assert saturation_level(field) == 65535.0


def test_a_FLAT_FIELD_is_not_read_as_clipped_and_that_is_what_saves_its_cells():
    """THE DANGEROUS CASE, and the only one this arm could get wrong in the direction that matters.

    A near-flat frame's background IS a plateau at its own maximum. Call that the clip level and every
    ordinary object on the frame comes back 100% clipped, and the saturation test removes all of them:
    a false debris removal on a perfectly good image. Driven all the way to the VERDICT, because a
    refusal that is not carried into `classify` is not a guard. Which of the two guards refuses it is
    pinned separately, in the two tests below — here the only claim is that the rule does."""
    flat = np.full((400, 400), 1000.0, np.float32)
    flat[100:140, 100:140] = 900.0                         # one honest, slightly darker object
    obj = np.zeros(flat.shape, bool)
    obj[100:140, 100:140] = True
    assert saturation_level(flat) is None, "a flat field's own background was called a clip level"
    feat = object_features(flat, obj)
    assert feat is not None and np.isnan(feat["sat_frac"]), (
        "with no clip level the clipped fraction is UNMEASURED, never zero")
    assert classify([feat["area_px"]], [feat["p05_d"]], [400.0], [feat["dark_frac_d"]],
                    sat_frac=[feat["sat_frac"]], min_area_px=0)[0] != "bright", (
        "an object on an unclipped flat field was removed as specular junk")


def _strided_field(plateau_on_odd, extra_even):
    """A 2,000,000-pixel frame — enough that ``saturation_level`` SUB-SAMPLES its median at stride 2,
    so the sub-sample is the even flat indices and we can make it disagree with the truth on purpose.
    That disagreement is the only thing the area cap can ever decide; see MAX_SATURATED_FRAC."""
    flat = np.full(2_000_000, 1000.0, np.float32)
    flat[slice(1 if plateau_on_odd else 0, None, 2)] = 65535.0
    if extra_even:
        flat[np.arange(0, 2_000_000, 2)[:extra_even]] = 65535.0
    return flat.reshape(1000, 2000)


def test_the_MEDIAN_guard_alone_refuses_a_ceiling_THE_SUB_SAMPLE_SITS_ON():
    """Exactly half the frame on the maximum, so the area cap PASSES its ``<=`` — and the sub-sampled
    median is that maximum, so the level is the background and is refused. Isolates the median half."""
    img = _strided_field(plateau_on_odd=False, extra_even=0)
    n = int((img == 65535.0).sum())
    assert n == img.size * dbf.MAX_SATURATED_FRAC, "the area cap must not be the guard that fires here"
    assert saturation_level(img) is None, "a ceiling the field itself sits on was called a clip level"


def test_the_AREA_CAP_alone_refuses_a_plateau_THE_SUB_SAMPLE_UNDER_COUNTS():
    """The mirror, and the ONLY case the area cap can decide: 55% of the frame is on the maximum — so
    it is the field and not a highlight — but the stride lands mostly off the plateau, so the
    sub-sampled median is the low value and the median guard would wave it through. The cap catches it.
    This is why MAX_SATURATED_FRAC exists at all, and its docstring says so."""
    img = _strided_field(plateau_on_odd=True, extra_even=100_000)
    stride = max(1, img.size // dbf._MEDIAN_SAMPLE_PX)
    sample = img.reshape(-1)[::stride]
    assert float(np.median(sample)) == 1000.0, "control: the sub-sampled median misses the plateau..."
    assert (img == 65535.0).mean() > dbf.MAX_SATURATED_FRAC, "...while more than half the frame is on it"
    assert saturation_level(img) is None, "a plateau over half the frame was called a clip level"


def test_the_clip_level_is_read_ONCE_per_run_and_recorded_in_the_policy():
    """It is a property of the exposure, not of any detection's window, and the record has to carry it:
    with no level every sat_frac was NaN and the saturation half abstained on every object, which a
    reader of the verdict cannot otherwise tell from "nothing here was clipped"."""
    bf = np.full((300, 300), 20000.0, np.float32)
    bf[:40, :40] = 65535.0
    cells = [{"id": "c1", "x": 150.0, "y": 150.0, "area_px": 900.0,
              "outline": [[135.0, 135.0], [165.0, 135.0], [165.0, 165.0], [135.0, 165.0]]}]
    res = dbf.classify_cells(cells, bf)
    assert res["policy"]["saturation_level"] == 65535.0
    flat = np.full((300, 300), 20000.0, np.float32)
    res2 = dbf.classify_cells(cells, flat)
    assert res2["policy"]["saturation_level"] is None, (
        "an image that cannot say where it clips must record that, not a level invented from its max")
    assert res2["unjudged_clipping"] == 1, "every detection was blind to the saturation test"


# ----------------------------------------------------------------- the record, and what reads it back
def test_policy_records_the_bright_thresholds_and_the_clip_level():
    rec = policy(bright_p05=1.6, sat_frac_cut=0.41, remove_bright=True, saturation_level=4095.0)
    assert rec["rule"] == RULE_ID == "debris/2"
    assert rec["bright_p05"] == 1.6 and rec["sat_frac"] == 0.41
    assert rec["remove_bright"] is True and rec["saturation_level"] == 4095.0


def test_classify_settings_round_trips_the_bright_thresholds():
    kw = {"bright_p05": 1.9, "sat_frac_cut": 0.77, "remove_bright": True}
    got = classify_settings(policy(**kw))
    for k, v in kw.items():
        assert got[k] == v, f"{k} did not survive the record"


def test_a_record_of_the_rule_BEFORE_the_bright_arm_re_derives_with_it_OFF():
    """Every verdict Herb already has on disk was judged by ``debris/1``, which had no bright arm.
    Re-deriving one must reproduce THAT rule — not this build's — and must not become
    'cannot say', which would strand the exclusion."""
    old = policy(min_area_px=517, dark_p05=0.70, wall_margin_px=200.0, large_area_px=2298,
                 large_dark_frac=0.20)
    old["rule"] = "debris/1"
    for key in ("bright_p05", "sat_frac", "remove_bright", "saturation_level"):
        old.pop(key, None)
    settings = classify_settings(old)
    assert settings["remove_bright"] is False, "a debris/1 verdict was never judged on brightness"
    metrics = {"area_px": 900.0, "p05_d": 1.90, "d_wall_px": 400.0, "dark_frac_d": 0.0}
    assert is_debris(metrics, old) is False, (
        "an object this build would call bright must re-derive as the rule that judged it saw it")
    assert is_debris(dict(metrics, sat_frac=0.0), policy()) is True


def test_a_stored_verdict_without_a_clipped_fraction_still_re_derives():
    """``sat_frac`` is a measurement, and an absent one is 'unmeasured', not 'zero'."""
    rec = policy()
    m = {"area_px": 900.0, "p05_d": 0.5, "d_wall_px": 400.0, "dark_frac_d": 0.9}
    assert is_debris(m, rec) is True                      # the darkness arm, with no sat_frac at all
    assert is_debris(dict(m, sat_frac=None), rec) is True


def test_turning_the_bright_arm_off_leaves_the_rule_exactly_as_it_shipped(labelled):
    """Not a tautology: the three counts ``debris/1`` was published on, re-derived with the arm off."""
    off = _labels(labelled, remove_bright=False)
    assert "bright" not in set(off)
    junk = np.isin(labelled["label"], list(JUNK_LABELS))
    cells = np.isin(labelled["label"], list(CELL_LABELS))
    assert (off[junk] != "kept").sum() == 101, "the published 101 of 145"
    assert (off[cells] == "dark").sum() == 0, "the published 0 of 88 on darkness"
    assert (off[cells] == "small").sum() == 5, "the published 5 of 88 on the minimum area"


def test_size_and_darkness_still_win_so_the_counters_never_double_count():
    """One object, small AND dark AND bright: the interface shows it once."""
    assert classify([10.0], [1.9], [400.0], [0.9], sat_frac=[0.9], min_area_px=517)[0] == "small"
    assert classify([900.0], [0.5], [400.0], [0.9], sat_frac=[0.9], min_area_px=517)[0] == "dark"


def test_the_two_fixture_tables_name_the_runs_their_objects_came_from(b5):
    assert {r["source_run"] for r in _rows(BRIGHT_FIXTURE)} == {BRIGHT_SOURCE_RUN}
    assert {r["source_run"] for r in b5} == {B5_SOURCE_RUN}


def test_the_bright_feature_table_holds_the_SAME_objects_as_the_dark_one():
    dark = {(int(r["well"]), int(r["cell_id"])) for r in _rows(DARK_FIXTURE)}
    bright = {(int(r["well"]), int(r["cell_id"])) for r in _rows(BRIGHT_FIXTURE)}
    assert dark == bright and len(bright) == 366


# ==== THE SATURATION CLAUSE SHIPS OFF, AND WHY (2026-09-28 settle pass) ==============================
# Three reviewed blockers, all about the saturation half and none about the p05 half. Measured on Herb's
# own B5 capture, emulating a longer exposure as ``min(raw * g, 65535)`` (his frame has no pedestal:
# percentiles 0.01/0.1/1 of the raw uint16 are all 0.0, so that scaling is the linear model):
#
#   gain  clipped frame  cells at sat>=0.32  max cell sat  p05 half removes  max cell p05_d
#   0.50  0.0000          0                  0.2498        0 of 17           1.0826
#   1.00  0.2920          0                  0.2498        0 of 17           1.0826
#   1.10  0.3330          4 <-- REAL CELLS    0.5864        0 of 17           1.0794
#   1.25  0.3731          8                   0.9150        0 of 17           1.0751
#   1.60  0.4792         13                   1.0000        0 of 17           1.0605
#   3.00  0.8922          0 (abstains)        nan           0 of 17           1.0042
#
# A 10% longer exposure on the well Herb is imaging right now destroys 4 of his 17 adjudicated cells.
# The p05 half removes none of them over a SIXFOLD exposure range and never comes within 0.34 of its
# cutoff. The two halves are not equal evidence, so they no longer ship together.
def test_the_saturation_clause_is_OFF_by_default():
    """The default rule does not judge on clipping at all, and the module says so in one constant.

    Not a weakening of the bar -- the bar is "0 real cells", and the saturation cutoff clears it only at
    the ONE exposure it was measured at. 0.32 sits 28% above the brightest adjudicated cell (0.2498) on a
    quantity that scales with exposure, and 1.10x of Herb's own exposure puts four of his cells over it.
    An operator who wants it turns it on, and is told what it costs."""
    assert dbf.REMOVE_SATURATED_DEFAULT is False
    # An object only the saturation clause could flag: nine tenths clipped, with its darkest 5% sitting
    # comfortably below the brightness cutoff.
    assert classify([9000.0], [1.0], [np.nan], [np.nan], sat_frac=[0.9], min_area_px=517)[0] == "kept"
    assert classify([9000.0], [1.0], [np.nan], [np.nan], sat_frac=[0.9], min_area_px=517,
                    remove_saturated=True)[0] == "bright"


def test_the_p05_half_is_STILL_ON_because_its_cutoff_is_DERIVED_and_not_fitted(labelled, b5):
    """The half that ships is the one with out-of-sample evidence. ``BRIGHT_P05`` is ``1 / DARK_P05`` and
    was never fitted to a brightness observation, so its margin over the labelled cells is an honest
    check rather than a restatement of how it was chosen: 0.446 over the 88 blind double-labelled cells
    and 0.349 over the 17 adjudicated 40x ones."""
    assert BRIGHT_P05 == 1.0 / DARK_P05
    on = _labels(labelled)                                   # the DEFAULT rule
    cells = np.isin(labelled["label"], list(CELL_LABELS))
    assert (on[cells] == "bright").sum() == 0, "the default rule costs a blind-labelled cell"
    assert not [r for r, lab in zip(b5, _judge(b5))
                if lab == "bright" and r["label"] in CELL_LABELS]


def test_what_the_DEFAULT_rule_catches_and_what_the_saturation_clause_would_ADD(labelled, b5):
    """The price of shipping it off, stated rather than hidden. On the 366 the clause is worth ONE more
    object (5 flagged instead of 4, all five wall-or-PDMS); on Herb's 50 adjudicated 40x objects it is
    worth fourteen (20 instead of 6). A real loss, taken on purpose: those fourteen are the removals
    whose only evidence is the same 50 objects that chose the cutoff."""
    # The ARM alone on the 366 (area and darkness switched off), which is how its own catch is counted:
    # under the whole rule an object that is also small or dark is labelled by the arm that wins.
    arm = dict(min_area_px=0, large_area_px=10 ** 9, remove_dark=False)
    lab_off = _labels(labelled, **arm)
    lab_on = _labels(labelled, remove_saturated=True, **arm)
    assert (lab_off == "bright").sum() == 4 and (lab_on == "bright").sum() == 5
    off, on = _judge(b5), _judge(b5, remove_saturated=True)
    assert (off == "bright").sum() == 6 and (on == "bright").sum() == 20
    # Neither setting costs a labelled real cell on either table, which is why the clause is a control
    # and not a deletion.
    for judged in (off, on):
        assert not [r for r, lab in zip(b5, judged)
                    if lab == "bright" and r["label"] in CELL_LABELS]


def test_the_policy_record_says_whether_the_saturation_clause_VOTED():
    """A verdict is re-derived by what judged it, so the switch goes in the record like every threshold.
    Without it a stored verdict cannot be told from one where nothing happened to be clipped."""
    assert policy()["remove_saturated"] is False
    assert policy(remove_saturated=True)["remove_saturated"] is True
    assert classify_settings(policy(remove_saturated=True))["remove_saturated"] is True
    assert classify_settings(policy())["remove_saturated"] is False


def test_a_record_written_with_the_clause_ON_re_derives_with_it_ON():
    """The round trip that matters: an operator who turned it on, whose well is reopened by a build
    whose DEFAULT is off, must not have their exclusions silently freed."""
    metrics = {"area_px": 9000.0, "p05_d": 1.0, "d_wall_px": np.nan, "dark_frac_d": np.nan,
               "sat_frac": 0.9}
    assert is_debris(metrics, policy(remove_saturated=True, saturation_level=65535.0)) is True, \
        "the record's own switch was ignored"
    assert is_debris(metrics, policy(saturation_level=65535.0)) is False


def test_the_policy_record_carries_the_CLIPPED_FRACTION_of_the_frame_the_level_came_from():
    """CIC-1/CIC-6: the clip level is a property of the frame handed in, not of the object, so the record
    has to name the frame. Two runs over the same well -- the whole capture and a crop of it -- read
    different levels and judge the same object differently, and a reader of a stored verdict cannot tell
    without this. It is also the exposure statistic the arm's one measured validation point (Herb's B5,
    29.2% of the frame clipped) has to be compared against."""
    pol = policy(saturation_level=65535.0, saturation_clipped_frac=0.2920,
                 saturation_frame_px=9342 * 10260)
    assert pol["saturation_clipped_frac"] == pytest.approx(0.2920)
    assert pol["saturation_frame_px"] == 9342 * 10260
    assert pol["saturation_validated_clipped_frac"] == pytest.approx(dbf.VALIDATED_CLIPPED_FRAC)
    # PROVENANCE, not thresholds: read back as a rule input, a record from another frame would re-judge.
    assert "saturation_clipped_frac" not in classify_settings(pol)


def test_saturation_level_applies_its_GUARDS_to_an_INTEGER_image_TOO():
    """CIC-5, and it is the one outcome this arm may not produce. A display-stretched or autocontrast
    8-bit export whose BACKGROUND sits on the dtype ceiling used to be handed that ceiling as a clip
    level unconditionally -- no plateau test, no median test, no area cap -- so every ordinary object on
    it read as fully clipped and was removed. The float path has always refused exactly this frame.

    Not reachable from the app today (``bf_img`` is float32 at both of its assignment sites), which is
    why it is minor and not a blocker -- but a CLI, a notebook or a re-analysis script handing the rule
    an 8-bit frame is the reachable version, and the dtype must not be a way around the guard."""
    flat8 = np.full((600, 600), 255, dtype=np.uint8)
    flat8[200:400, 200:400] = 250                 # an ordinary object, 2% below its background
    assert saturation_level(flat8) is None, "an integer frame whose background IS the ceiling"
    assert saturation_level(flat8.astype(np.float32)) is None, "control: the float path already refused"
    # A genuine integer capture still answers from its dtype, plateau or no plateau: unlike a float
    # array, a uint16 frame's ceiling is knowable even when nothing reached it, and "nothing clipped" is
    # a measurement (sat_frac 0.0), not an absence of one.
    ordinary = np.full((600, 600), 8000, dtype=np.uint16)
    ordinary[100:150, 100:150] = 65535
    assert saturation_level(ordinary) == 65535.0
    assert saturation_level(np.full((600, 600), 3000, dtype=np.uint16)) == 65535.0, \
        "an unclipped integer capture knows its own ceiling; that is not a refusal"


def test_the_module_does_not_OVERSTATE_the_size_of_its_evidence_base():
    """CIC-4. "2,764 labelled objects" was printed three times beside the cutoff it justifies; the
    labelled objects are 366 blind + 50 non-blind = 416. Static, because the number a reader checks a
    threshold's provenance against is the one in the source."""
    import inspect
    src = inspect.getsource(dbf)
    assert "2,764" not in src and "2764" not in src, "the overstated evidence base is still quoted"
    assert "416" in src, "the real size of the labelled evidence is not stated"
    n = len(_rows(BRIGHT_FIXTURE)) + len(_rows(B5_FIXTURE))
    assert n == 416, f"the tables hold {n} labelled objects, so 416 is the number to quote"


def test_the_SAT_FRAC_derivation_NAMES_THE_RUN_IT_ACTUALLY_USED(labelled, b5):
    """CIC-4's second half. The docstring said "the midpoint of the FIRST run of values, going up from
    the last labelled real cell, that no object occupies" -- that run is (0.2498, 0.2560) and its
    midpoint is 0.2529, not 0.32. 0.32 is the midpoint of the SECOND run, (0.2560, 0.3869). The shipped
    value is the safer of the two; the sentence printed beside it was not the one that produced it."""
    import inspect
    sats = np.concatenate([labelled["sat_frac"], [float(r["sat_frac"]) for r in b5]])
    lab = list(labelled["label"]) + [r["label"] for r in b5]
    top_cell = max(s for s, l in zip(sats, lab) if l in CELL_LABELS)
    above = sorted({float(s) for s in sats if s > top_cell})
    assert (round(top_cell, 4), round(above[0], 4)) == (0.2498, 0.2560), "the FIRST run"
    assert (round(above[0], 4), round(above[1], 4)) == (0.2560, 0.3869), "the SECOND run"
    assert SAT_FRAC == pytest.approx((above[0] + above[1]) / 2, abs=5e-3), \
        "SAT_FRAC is the midpoint of the SECOND run"
    src = inspect.getsource(dbf)
    assert "0.2529" in src, "the run that was NOT used goes unnamed, so the choice reads as the only one"
    assert "second run" in src.lower(), "the derivation still claims the first run"


def test_the_module_states_what_it_has_NO_labelled_evidence_ABOUT():
    """CIC-3. ``debris_adjudicated_b5_50.csv``'s own label definitions make a rounded, refractile mitotic
    or apoptotic fibroblast DEBRIS by definition ("a blown-out white patch with no internal structure"
    against "a spread or spindly fibroblast with textured cytoplasm"), so "0 of 17 cells" cannot speak
    for rounded cells at 40x -- and the 366's 28 rounded_cell objects are 10x and hold no clipped pixel
    at all, so they constrain nothing in the regime the arm acts in."""
    import inspect
    src = inspect.getsource(dbf)
    assert "rounded" in src.lower() and "40x" in src, "the gap in the evidence goes unstated"
    assert "no labelled evidence" in src.lower(), \
        "the module does not say what it cannot speak for, so a reader will assume it can"


def test_a_run_over_a_frame_that_DID_clip_records_the_fraction_of_it_that_clipped():
    """The measurement, not just the field in the record. The clipped fraction is the exposure statistic
    the saturation clause's cost claim rests on -- one frame, at 29.2% -- so a run has to state its own,
    and a run over an image that clipped must not report None."""
    img = np.full((400, 400), 9000.0, dtype=np.float32)
    img[:40, :] = 65535.0                       # 10% of the frame on the ceiling: a real plateau
    snap = [{"id": 1, "x": 200.0, "y": 200.0, "area_px": 3600.0,
             "outline": [[170.0, 170.0], [230.0, 170.0], [230.0, 230.0], [170.0, 230.0]]}]
    pol = dbf.classify_cells(snap, img, min_area_px=100, large_area_px=10 ** 9)["policy"]
    assert pol["saturation_level"] == 65535.0, "premise: the frame's plateau was read as a clip level"
    assert pol["saturation_clipped_frac"] == pytest.approx(0.10, abs=1e-6), (
        f"the run did not record how much of its own frame clipped: {pol['saturation_clipped_frac']!r}")
    assert pol["saturation_frame_px"] == 400 * 400
    # And a crop of the SAME scene reports a different fraction, which is the whole reason it is recorded:
    # the level is a property of the array handed in, not of any object.
    crop = dbf.classify_cells(snap, img[100:, :], min_area_px=100, large_area_px=10 ** 9)["policy"]
    assert crop["saturation_level"] is None, "the crop holds no plateau at all"
    assert crop["saturation_clipped_frac"] is None, "and reports no fraction, rather than 0.0"


def test_MIN_SATURATED_PX_is_documented_as_a_deliberate_PIXEL_COUNT_dependence():
    """CIC-6's second half. An absolute plateau size inside an arm the header calls scale-free: the same
    scene clips at full resolution and "does not clip" downsampled, and the Keyence saver downsamples
    4.5x. It fails SAFE -- the arm abstains rather than over-removing -- which is why it is kept as a
    pixel count rather than made a fraction, but that has to be written down where the constant is."""
    import inspect
    src = inspect.getsource(dbf)
    # The constant's OWN comment block, not the whole module: a word that appears somewhere in 1,200 lines
    # is not documentation of this constant, and a check that scanned the file would pass for a constant
    # with nothing written beside it at all.
    end = src.index("MIN_SATURATED_PX = ")
    block = src[src.rindex(chr(10) * 2, 0, end):end]
    assert "downsampl" in block.lower(), f"the resolution dependence is not named beside it: {block[-400:]}"
    assert "4.5x" in block, "the measured downsample factor of the saver that causes it is not named"
    assert "abstain" in block.lower(), "the direction the failure fails in is not named"
