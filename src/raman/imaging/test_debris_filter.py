"""Tests for debris_filter — the validated debris rule and the background surface it rests on.

The fixture ``testdata/debris_labelled_366.csv`` is the feature table of the 366 objects that were blind
double-labelled on 2026-09-17 (see its README for how it was made). It is a table of numbers, not images:
one row per object with its label and the four features the rule reads. Reproducing the published outcome
from it is what stops a "harmless" threshold or unit change from quietly moving the science.
"""
import csv
import os

import numpy as np
import pytest

from raman.imaging.debris_filter import (
    BACKGROUND_PAD_PX, DARK_P05, DARK_PIXEL_RATIO, DARK_WALL_MARGIN_PX, LARGE_AREA_PX,
    LARGE_DARK_FRAC, MIN_AREA_PX, MIN_BACKGROUND_SAMPLES, RULE_ID, VALIDATED_UM_PER_PX,
    area_um2, classify, object_features, policy, wall_distance_px,
)

FIXTURE = os.path.join(os.path.dirname(__file__), "testdata", "debris_labelled_366.csv")
JUNK_LABELS = {"debris", "wall_or_pdms", "fiber_or_scratch"}
CELL_LABELS = {"cell", "rounded_cell"}


@pytest.fixture(scope="module")
def labelled():
    with open(FIXTURE, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 366, f"the validation set is 366 objects, the fixture has {len(rows)}"
    return {"label": np.array([r["label"] for r in rows]),
            "area_px": np.array([int(r["area_px"]) for r in rows], dtype=float),
            "d_wall_px": np.array([float(r["d_wall_px"]) for r in rows]),
            "p05_d": np.array([float(r["p05_d"]) for r in rows]),
            "dark_frac_d": np.array([float(r["dark_frac_d"]) for r in rows])}


def _labels(labelled, **kw):
    return classify(labelled["area_px"], labelled["p05_d"], labelled["d_wall_px"],
                    labelled["dark_frac_d"], **kw)


# --------------------------------------------------------------- the published validation, reproduced
def test_the_rule_removes_101_of_the_145_labelled_junk_objects(labelled):
    out = _labels(labelled)
    junk = np.isin(labelled["label"], sorted(JUNK_LABELS))
    assert int(junk.sum()) == 145
    assert int((out[junk] != "kept").sum()) == 101


def test_the_darkness_arm_removes_none_of_the_88_labelled_cells(labelled):
    """The claim the rule actually rests on. The minimum-area arm removes 5 cells, every one of them
    below the cutoff by design — so that is asserted separately, not hidden inside this one."""
    out = _labels(labelled)
    cells = np.isin(labelled["label"], sorted(CELL_LABELS))
    assert int(cells.sum()) == 88
    assert int((out[cells] == "dark").sum()) == 0


def test_every_object_the_darkness_arm_flags_is_labelled_junk(labelled):
    out = _labels(labelled)
    flagged = out == "dark"
    assert int(flagged.sum()) == 14
    assert set(labelled["label"][flagged]) == {"debris"}


def test_the_only_cells_removed_are_removed_by_the_minimum_area_policy(labelled):
    out = _labels(labelled)
    cells = np.isin(labelled["label"], sorted(CELL_LABELS))
    removed = cells & (out != "kept")
    assert int(removed.sum()) == 5
    assert set(out[removed]) == {"small"}
    assert sorted(labelled["area_px"][removed].astype(int)) == [214, 251, 324, 467, 499]
    assert labelled["area_px"][removed].max() < MIN_AREA_PX


def test_the_minimum_area_threshold_is_in_pixels_not_square_microns(labelled):
    """450 is the µm^2 number; 517 px^2 is what 450 µm^2 IS at 0.933 µm/px. Using 450 as a pixel count
    leaves 13 of the 14 objects between 450 and 517 px^2 in (the fourteenth is still caught by the
    darkness arm), 6 of those 13 junk, and the validated outcome no longer holds."""
    assert MIN_AREA_PX == 517
    assert abs(area_um2(MIN_AREA_PX, VALIDATED_UM_PER_PX) - 450.0) < 1.0
    junk = np.isin(labelled["label"], sorted(JUNK_LABELS))
    as_um2_by_mistake = _labels(labelled, min_area_px=450)
    assert int((as_um2_by_mistake[junk] != "kept").sum()) == 95


def test_the_large_object_threshold_is_in_pixels_not_square_microns(labelled):
    """2000 is the µm^2 number; 2298 px^2 is what 2000 µm^2 IS at 0.933 µm/px. It is pinned by value and
    by that conversion because the 366-object set CANNOT see this constant move: the only four objects in
    it that are large, dark by p05 and far from the wall are 65-94% dark, all four labelled debris, so
    every threshold from 600 to 100,000 px^2 reproduces the same 101 of 145 and 0 of 88. The behavioural
    half of the guard is test_a_large_object_needs_a_dark_fraction_not_just_a_dark_fifth_percentile, which
    is written relative to the constant on purpose; these two equalities are what stop the µm^2 number
    being pasted in as a pixel count."""
    assert LARGE_AREA_PX == 2298
    assert abs(area_um2(LARGE_AREA_PX, VALIDATED_UM_PER_PX) - 2000.0) < 1.0
    large_dark_far = ((labelled["area_px"] >= LARGE_AREA_PX) & (labelled["p05_d"] < DARK_P05)
                      & (labelled["d_wall_px"] >= DARK_WALL_MARGIN_PX))
    assert int(large_dark_far.sum()) == 4, "why this set cannot pin the threshold behaviourally"
    assert labelled["dark_frac_d"][large_dark_far].min() > 0.65 > LARGE_DARK_FRAC, (
        "all four sit far above the rider, so the rider never decides a verdict in this set")


def test_size_wins_over_darkness_so_the_two_counters_never_double_count(labelled):
    out = _labels(labelled)
    both = ((labelled["area_px"] < MIN_AREA_PX) & (labelled["p05_d"] < DARK_P05)
            & (labelled["d_wall_px"] >= DARK_WALL_MARGIN_PX))
    assert int(both.sum()) == 18, "the fixture must actually contain small-AND-dark objects"
    assert set(out[both]) == {"small"}


def test_turning_the_darkness_arm_off_leaves_only_the_size_arm(labelled):
    out = _labels(labelled, remove_dark=False)
    assert "dark" not in set(out)
    junk = np.isin(labelled["label"], sorted(JUNK_LABELS))
    assert int((out[junk] != "kept").sum()) == 87


# ------------------------------------------------------------------------- the rule's two guard clauses
def test_the_wall_margin_keeps_darkness_out_of_the_walls_shadow():
    near, far = 150.0, 5000.0
    assert classify([900.0], [0.30], [far], [0.90])[0] == "dark"
    assert classify([900.0], [0.30], [near], [0.90])[0] == "kept"


def test_a_large_object_needs_a_dark_fraction_not_just_a_dark_fifth_percentile():
    """A black crumb resting on a big spread cell darkens ~4% of the cell's mask; a large black crumb is
    at least 65% dark. Both have a dark p05, so p05 alone would remove the cell."""
    big = float(LARGE_AREA_PX + 700)
    assert classify([big], [0.30], [5000.0], [0.04])[0] == "kept"
    assert classify([big], [0.30], [5000.0], [0.65])[0] == "dark"
    assert LARGE_DARK_FRAC == 0.20


def test_an_unmeasurable_object_is_kept_not_dropped():
    """object_features returns None when it cannot fit a background; the caller passes NaN, and absence
    of evidence must never remove a cell."""
    assert classify([900.0], [float("nan")], [5000.0], [float("nan")])[0] == "kept"


def test_classify_refuses_arrays_of_different_lengths():
    with pytest.raises(ValueError, match="same shape"):
        classify([1.0, 2.0], [0.1], [1.0], [0.5])


def test_wall_distance_is_positive_inside_and_negative_outside():
    d = wall_distance_px([100.0, 100.0], [100.0, 900.0], cx=100.0, cy=100.0, r=300.0)
    assert d[0] == pytest.approx(300.0) and d[1] == pytest.approx(-500.0)


def test_policy_records_the_thresholds_and_both_scales():
    rec = policy(um_per_px=1.11)
    assert rec["rule"] == RULE_ID == "debris/1"
    assert rec["min_area_px"] == 517 and rec["dark_p05"] == 0.70
    assert rec["validated_um_per_px"] == 0.933 and rec["um_per_px"] == 1.11


def test_policy_records_every_threshold_classify_was_actually_given():
    """The record exists so a later scale change can RE-DERIVE a verdict rather than silently re-label it,
    which it can only do if it quotes the thresholds that produced that verdict. So every override
    classify honours has to be an override policy honours too: one settings dict, passed to both."""
    settings = {"min_area_px": 400, "dark_p05": 0.50, "wall_margin_px": 10.0,
                "large_area_px": 1000, "large_dark_frac": 0.40, "remove_dark": True}
    assert classify([900.0], [0.30], [50.0], [0.10])[0] == "kept", (
        "the control: at the shipped thresholds this object is well inside the wall margin")
    assert classify([900.0], [0.30], [50.0], [0.10], **settings)[0] == "dark"
    rec = policy(**settings, um_per_px=0.933)
    assert rec["min_area_px"] == 400 and rec["dark_p05"] == 0.50
    assert rec["dark_wall_margin_px"] == 10.0
    assert rec["large_area_px"] == 1000 and rec["large_dark_frac"] == 0.40


# ------------------------------------------------------------ the background surface, against a gradient
def _shadow_ramp_with_a_faint_cell():
    """A window whose background rises quadratically from 3,000 to 36,000 — the wall's shadow ramp — with
    an ordinary cell on the dark side at 92% of its OWN local background. Across the cell's own footprint
    the background varies two-fold, which is what defeats a single median."""
    h = w = 240
    yy, xx = np.mgrid[0:h, 0:w]
    bg = 3000.0 + 33000.0 * (xx / (w - 1)) ** 2
    rng = np.random.default_rng(0)
    img = bg + rng.normal(0, 50, bg.shape)
    obj = ((yy - 120) ** 2 + (xx - 46) ** 2) <= 30 ** 2
    img[obj] = bg[obj] * 0.92 + rng.normal(0, 50, int(obj.sum()))
    return img, obj, bg


def test_the_quadratic_background_beats_a_median_background_on_a_gradient():
    img, obj, bg = _shadow_ramp_with_a_faint_cell()
    assert bg[obj].max() / bg[obj].min() > 2.0, "the scene must really ramp across the object itself"
    feat = object_features(img, obj)
    assert feat["p05_d"] > 0.85, f"the fitted surface should read this cell near 1.0, got {feat['p05_d']}"
    assert feat["grad"] > 1.0, "and it must report the ramp it removed"
    assert classify([feat["area_px"]], [feat["p05_d"]], [5000.0], [feat["dark_frac_d"]])[0] == "kept"

    # The median background this replaced, over the SAME window object_features used — hence the constant
    # rather than a literal 40, so the two halves of the comparison cannot drift apart if the pad changes.
    # The comparison is genuinely tied to the ring's width, which is why it must follow it: the further out
    # the median is taken on a ramp the more wrong it is, so a narrower ring would understate how badly the
    # median rule fails and this half would go red rather than silently weaken.
    rr, cc = np.nonzero(obj)
    r0, r1 = max(0, rr.min() - BACKGROUND_PAD_PX), min(img.shape[0], rr.max() + BACKGROUND_PAD_PX + 1)
    c0, c1 = max(0, cc.min() - BACKGROUND_PAD_PX), min(img.shape[1], cc.max() + BACKGROUND_PAD_PX + 1)
    win, empty = img[r0:r1, c0:c1], ~obj[r0:r1, c0:c1]
    median_ratio = img[rr, cc] / float(np.median(win[empty]))
    median_p05 = float(np.percentile(median_ratio, 5))
    assert median_p05 < DARK_P05, "the median rule really does call this cell dark"
    assert classify([int(obj.sum())], [median_p05], [5000.0],
                    [float((median_ratio < 0.60).mean())])[0] == "dark"


def test_features_of_an_ordinary_object_on_a_flat_field_are_about_one():
    rng = np.random.default_rng(1)
    img = np.full((200, 200), 20000.0) + rng.normal(0, 30, (200, 200))
    obj = np.zeros((200, 200), bool)
    obj[90:120, 90:120] = True
    feat = object_features(img, obj)
    assert feat["area_px"] == 900
    assert feat["p05_d"] == pytest.approx(1.0, abs=0.01) and feat["dark_frac_d"] == 0.0
    assert feat["grad"] < 0.01


def test_features_of_a_black_crumb_are_dark_all_the_way_through():
    img = np.full((200, 200), 20000.0)
    obj = np.zeros((200, 200), bool)
    obj[90:120, 90:120] = True
    img[obj] = 20000.0 * 0.30
    feat = object_features(img, obj)
    assert feat["mean_d"] == pytest.approx(0.30, abs=0.01)
    assert feat["dark_frac_d"] == 1.0

    # DARK_PIXEL_RATIO is what "a dark pixel" means, and dark_frac_d is the only thing standing between
    # the rule and a big spread cell with a crumb resting on it. A crumb at 0.30 of its background is
    # dark under any plausible threshold, so it cannot pin the value; an object at exactly half its
    # background can, because it is dark at 0.60 and not dark at 0.45.
    assert DARK_PIXEL_RATIO == 0.60
    dim = np.full((200, 200), 20000.0)
    dim[obj] = 20000.0 * 0.50
    assert object_features(dim, obj)["dark_frac_d"] == 1.0


def test_a_bright_neighbour_must_be_excluded_from_the_background():
    img = np.full((240, 240), 20000.0)
    obj = np.zeros((240, 240), bool)
    obj[100:130, 100:130] = True
    neighbour = np.zeros((240, 240), bool)
    neighbour[95:135, 136:166] = True
    img[neighbour] = 60000.0
    contaminated = object_features(img, obj)
    clean = object_features(img, obj, occupied=neighbour)
    assert clean["p05_d"] == pytest.approx(1.0, abs=0.01)
    assert contaminated["p05_d"] < DARK_P05
    assert classify([900.0], [contaminated["p05_d"]], [5000.0], [contaminated["dark_frac_d"]])[0] == "dark"
    assert classify([900.0], [clean["p05_d"]], [5000.0], [clean["dark_frac_d"]])[0] == "kept"


def test_the_background_ring_has_to_reach_past_a_touching_neighbour():
    """Why the ring is BACKGROUND_PAD_PX wide. The features themselves barely see this number: on the ramp
    scene above p05_d reads 0.90 for every pad from 3 to 80 px, so no measurement of a LONE object can pin
    it, and the equality below is the pin. What the width does decide is whether a CROWDED object gets
    measured at all. Detections in these wells touch, every other detection is excluded from the background
    (see the test above), so a ring narrower than the neighbour is entirely occupied and no surface can be
    fitted — and an unmeasured object is KEPT. A ring that cannot reach clear background therefore does not
    just lose precision, it silently readmits the debris the rule exists to remove. At the validated
    0.933 µm/px, 40 px is 37 µm, about one cell width, so the ring steps over one touching neighbour and
    lands on clear background; 30 px does not (on this scene the floor is 31 px)."""
    assert BACKGROUND_PAD_PX == 40
    img = np.full((260, 260), 20000.0)
    crumb = np.zeros((260, 260), bool)
    crumb[115:145, 115:145] = True
    neighbour = np.zeros((260, 260), bool)        # one cell width of neighbour, all the way round the crumb
    neighbour[85:175, 85:175] = True
    neighbour[crumb] = False
    img[neighbour] = 20000.0 * 0.85               # an ordinary cell, a little darker than its background
    img[crumb] = 20000.0 * 0.30                   # the crumb the darkness arm is supposed to catch
    assert object_features(img, crumb, occupied=neighbour, pad_px=30) is None
    feat = object_features(img, crumb, occupied=neighbour)
    assert feat is not None, "the shipped ring has to reach clear background past that neighbour"
    assert feat["dark_frac_d"] == 1.0
    assert classify([float(feat["area_px"])], [feat["p05_d"]], [5000.0], [feat["dark_frac_d"]])[0] == "dark"
    assert classify([900.0], [float("nan")], [5000.0], [float("nan")])[0] == "kept", (
        "what the narrow ring hands the rule instead: unmeasured, and therefore kept")


def test_object_features_is_deterministic_even_when_the_background_is_subsampled():
    rng = np.random.default_rng(2)
    img = np.full((400, 400), 20000.0) + rng.normal(0, 40, (400, 400))
    obj = np.zeros((400, 400), bool)
    obj[190:220, 190:220] = True
    first = object_features(img, obj)
    assert first["n_background"] == 4000, "this window must exceed the sub-sample cap"
    assert object_features(img, obj) == first


def test_object_features_returns_none_when_it_cannot_measure():
    img = np.full((60, 60), 20000.0)
    assert object_features(img, np.zeros((60, 60), bool)) is None      # no object
    assert object_features(img, np.ones((60, 60), bool)) is None       # no background left
    with pytest.raises(ValueError, match="does not match"):
        object_features(img, np.ones((30, 30), bool))

    # The floor itself, not only the zero case. The surface has six coefficients, so a handful of empty
    # pixels would still "fit" one and hand back a ratio that means nothing; 40 free pixels is plenty for
    # lstsq and far too few to be believed, so such an object must read as UNMEASURED and be kept.
    assert MIN_BACKGROUND_SAMPLES == 60
    barely = np.ones((60, 60), bool)
    barely[0, :40] = False
    assert int((~barely).sum()) == 40 < MIN_BACKGROUND_SAMPLES
    assert object_features(img, barely) is None
