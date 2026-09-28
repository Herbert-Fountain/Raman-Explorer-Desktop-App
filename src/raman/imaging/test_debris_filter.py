"""Tests for debris_filter — the validated debris rule and the background surface it rests on.

The fixture ``testdata/debris_labelled_366.csv`` is the feature table of the 366 objects that were blind
double-labelled on 2026-09-17 (see its README for how it was made). It is a table of numbers, not images:
one row per object with its label and the four features the rule reads. Reproducing the published outcome
from it is what stops a "harmless" threshold or unit change from quietly moving the science.
"""
import csv
import hashlib
import os

import numpy as np
import pytest

from raman.imaging import debris_filter as dbf
from raman.imaging.debris_filter import (
    BACKGROUND_FLOOR_FRAC, BACKGROUND_PAD_PX, BACKGROUND_SAMPLE_SEED, DARK_P05, DARK_PIXEL_RATIO,
    DARK_WALL_MARGIN_PX, LARGE_AREA_PX, LARGE_DARK_FRAC, MAX_BACKGROUND_SAMPLES, MIN_AREA_PX,
    MIN_BACKGROUND_SAMPLES, RULE_ID, VALIDATED_UM_PER_PX, area_um2, classify, classify_settings,
    is_debris, object_features, object_features_settings, policy, wall_distance_px,
)

FIXTURE = os.path.join(os.path.dirname(__file__), "testdata", "debris_labelled_366.csv")
JUNK_LABELS = {"debris", "wall_or_pdms", "fiber_or_scratch"}
CELL_LABELS = {"cell", "rounded_cell"}

#: The Cellpose run the fixture's 366 objects were detected in: the DEFAULT pass over all 18 wells of the
#: real slide, where Cellpose estimated the diameter itself (2026-09-17). Recomputed from that run's own
#: outputs rather than taken from the write-up: all 366 rows match its per-object ``area_px``, ``d_wall``
#: and ``p05_d``, and none matches the diameter-90 run's. The diameter-90 run carries a SEPARATE and much
#: smaller check — the adjudication of the 29 objects the rule flagged there (design spec 1.1).
FIXTURE_SOURCE_RUN = "cellpose_default_auto_diameter_2026-09-17"

#: sha256 over the fixture's object identities — ``"well,cell_id,area_px"`` per row, sorted, joined with
#: LF — so the pin does not move between a Windows and a Linux checkout the way the file's own digest
#: does. Derived from the DEFAULT run's ``features.csv``, and equal to the shipped table's, which is the
#: whole point: it is what a ``source_run`` label alone cannot prove.
FIXTURE_OBJECT_DIGEST = "128991d1f5e0adf3472f1d6c77a56c4ea624da8e1b9c8f4b9317faefb7e77001"


def _fixture_rows():
    with open(FIXTURE, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="module")
def labelled():
    rows = _fixture_rows()
    assert len(rows) == 366, f"the validation set is 366 objects, the fixture has {len(rows)}"
    return {"label": np.array([r["label"] for r in rows]),
            "area_px": np.array([int(r["area_px"]) for r in rows], dtype=float),
            "d_wall_px": np.array([float(r["d_wall_px"]) for r in rows]),
            "p05_d": np.array([float(r["p05_d"]) for r in rows]),
            "dark_frac_d": np.array([float(r["dark_frac_d"]) for r in rows])}


def _labels(labelled, **kw):
    """The rule as ``debris/1`` shipped it: the size and darkness arms, the BRIGHT arm off.

    Every count in this file is one of that rule's published numbers, so they are reproduced under the
    rule that produced them — which is this module's own discipline about not merging two checks into
    one sentence. The bright arm's own cost and catch, including what it adds to the 101 of 145 below,
    live in ``test_debris_bright.py``; ``test_turning_the_bright_arm_off_leaves_the_rule_exactly_as_it
    _shipped`` there ties the two together by re-deriving three of these counts with the arm off."""
    return classify(labelled["area_px"], labelled["p05_d"], labelled["d_wall_px"],
                    labelled["dark_frac_d"], **{"remove_bright": False, **kw})


# ------------------------------------------------- which detections the published counts describe

def _record_for(img, **overrides):
    """The record ``classify_cells`` must leave for a run over ``img``: :func:`policy` plus the two facts
    only the driver can know -- WHICH FRAME it read the clip level from, and how much of that frame sat
    on it. The frame is named because the level is a property of the array handed in and not of any
    object, so a well crop and its parent capture judge the same object differently; see
    ``debris_filter.policy``. Spelled out here rather than re-derived, so these tests PIN the driver's
    measurement instead of restating its arithmetic."""
    from raman.imaging.debris_filter import saturation_level
    import numpy as _np
    clip = saturation_level(img)
    return policy(saturation_level=clip, saturation_frame_px=int(img.size),
                  saturation_clipped_frac=(None if clip is None
                                           else float(_np.count_nonzero(img == clip)) / img.size),
                  **overrides)

def test_every_row_of_the_fixture_names_the_cellpose_run_it_was_detected_in():
    """The counts below are a property of ONE population of detections, so the table has to say which.
    All 366 objects come from the run where Cellpose estimated the diameter itself; the app now starts a
    well slide's segmentation at 90 px (``segment_mosaic.WELL_SLIDE_DIAMETER_PX``), which finds fewer and
    larger objects. Those two runs were once merged into one sentence in the module docstring and in the
    fixture's README, so the run now travels in the table itself where a regeneration cannot drop it."""
    rows = _fixture_rows()
    assert len(rows) == 366
    named = {r.get("source_run") for r in rows}
    assert named == {FIXTURE_SOURCE_RUN}, (
        f"every row must name the run it was detected in ({FIXTURE_SOURCE_RUN}); this table says "
        f"{sorted(named, key=str)}. If it really was regenerated from another run, re-derive the counts "
        "below on that run, say which run in testdata/README.md, and then change this test.")


def test_the_fixture_still_holds_the_objects_that_run_detected():
    """``source_run`` is a label a regeneration could write while pointing at another run's objects; this
    is the check it cannot lie past. The identities are pinned, not the features, because a re-measurement
    of the same objects by the shipped ``object_features`` is expected to move ``p05_d`` slightly (see the
    README). Measured for this guard: 41 of these 366 (well, cell_id) pairs do not exist in the
    diameter-90 run at all, and of the 325 that do, NOT ONE has the same ``area_px``."""
    ids = sorted(f"{r['well']},{r['cell_id']},{r['area_px']}" for r in _fixture_rows())
    digest = hashlib.sha256("\n".join(ids).encode("ascii")).hexdigest()
    assert digest == FIXTURE_OBJECT_DIGEST, (
        "this table no longer holds the objects the default auto-diameter run detected, so the 101/145 "
        "and 0/88 counts below are no longer about that run. Recompute this digest from the run the new "
        "table came from, correct testdata/README.md's Provenance paragraph, and re-derive the counts.")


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
    """Spec §5.2's 200 px, pinned by value because nothing here can pin it by behaviour: the scene below
    brackets it only at 150-5000 px, and the fixture's nearest dark-by-p05 objects sit 160.3 and 288.7 px
    from the wall, so any margin from 160.4 to 288.6 px reproduces every count. That includes 186.6 — what
    200 px IS in µm at 0.933 µm/px, pasted back in as a pixel count, the slip the two area tests above
    guard against. As there, the equality is the pin, and policy() must quote the same number."""
    assert DARK_WALL_MARGIN_PX == 200.0
    assert policy()["dark_wall_margin_px"] == 200.0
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
    """object_features returns None when it cannot fit a background; the caller passes NaN for the two
    darkness features, and absence of evidence must never remove a cell by darkness."""
    assert classify([900.0], [float("nan")], [5000.0], [float("nan")])[0] == "kept"


def test_an_unmeasured_object_still_answers_to_the_size_arm():
    """Unmeasured means the DARKNESS could not be measured, not the object. object_features returns None
    when it has no background to fit — too few empty pixels, or a surface through the floor — which is
    likeliest for crowded objects and objects at the wall, where the crumbs are. The area never came from
    that fit: it is the mask's pixel count. So the caller passes the real area and NaN for p05_d and
    dark_frac only, and a crumb below MIN_AREA_PX is still removed by the validated size arm. A NaN area
    would keep it, because NaN compares False against the cutoff too."""
    assert classify([300.0], [float("nan")], [5000.0], [float("nan")])[0] == "small"


def test_classify_refuses_arrays_of_different_lengths():
    with pytest.raises(ValueError, match="same shape"):
        classify([1.0, 2.0], [0.1], [1.0], [0.5])


def test_wall_distance_is_positive_inside_and_negative_outside():
    d = wall_distance_px([100.0, 100.0], [100.0, 900.0], cx=100.0, cy=100.0, r=300.0)
    assert d[0] == pytest.approx(300.0) and d[1] == pytest.approx(-500.0)


def test_policy_records_the_thresholds_and_both_scales():
    rec = policy(um_per_px=1.11)
    assert rec["rule"] == RULE_ID == "debris/2"
    assert rec["min_area_px"] == 517 and rec["dark_p05"] == 0.70
    assert rec["validated_um_per_px"] == 0.933 and rec["um_per_px"] == 1.11
    # The bright arm's own record: test_debris_bright.py pins what the three mean.
    assert rec["bright_p05"] == dbf.BRIGHT_P05 and rec["sat_frac"] == dbf.SAT_FRAC
    assert rec["remove_bright"] is True and rec["saturation_level"] is None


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


# ------------------------------------------ classify_settings: the record read BACK into the rule's inputs
#: Non-default and mutually distinct values for every threshold the rule takes — no two alike, so a
#: mapping that crosses two of them (the wall margin read as the minimum area, say) cannot round-trip by
#: coincidence the way a settings set full of repeated numbers can.
_DISTINCT = {"min_area_px": 431, "dark_p05": 0.58, "wall_margin_px": 137.0,
             "large_area_px": 1747, "large_dark_frac": 0.31}

#: One detection per threshold — ``(area_px, p05_d, d_wall_px, dark_frac_d)`` — chosen so that THAT
#: threshold alone decides its verdict: each row is labelled differently under ``_DISTINCT`` than under
#: the module defaults (asserted as the control below). A threshold that goes missing on the way back out
#: of the record therefore shows up as a changed verdict, instead of passing because the override and the
#: default happened to agree on every object in the set.
_PROBES = {"min_area_px": (480.0, 0.95, 5000.0, 0.00),
           "dark_p05": (1000.0, 0.65, 5000.0, 0.00),
           "wall_margin_px": (1000.0, 0.40, 150.0, 0.00),
           "large_area_px": (2000.0, 0.40, 5000.0, 0.10),
           "large_dark_frac": (3000.0, 0.40, 5000.0, 0.25)}


def _probe_labels(**kw):
    cols = list(zip(*_PROBES.values()))
    return list(classify(cols[0], cols[1], cols[2], cols[3], **kw))


@pytest.mark.parametrize("remove_dark", [True, False])
def test_classify_settings_round_trips_every_threshold_through_the_record(remove_dark):
    """A stored decision is only re-derivable if the record can be read BACK into the rule's own inputs,
    and the two name spaces differ: the record calls the wall margin ``dark_wall_margin_px`` and classify
    calls it ``wall_margin_px``. Filtering the record by classify's signature drops the margin silently
    and re-derives the verdict at the module default instead of the override that produced it — the exact
    silent re-label the record exists to prevent. So the round trip is pinned on a probe per threshold,
    with a distinct non-default value for each, and with the darkness arm both on and off."""
    settings = dict(_DISTINCT, remove_dark=remove_dark)
    direct = _probe_labels(**settings)
    if remove_dark:
        defaults = _probe_labels()
        assert all(a != b for a, b in zip(direct, defaults)), (
            f"control: each probe must be decided by its own threshold, got {direct} vs {defaults}")
    else:
        assert direct == ["kept"] * len(_PROBES), "control: with the darkness arm off nothing is dark"
        assert _probe_labels(**dict(_DISTINCT, remove_dark=True)) != direct, (
            "control: and the arm being off is what makes the difference here")
    assert direct == _probe_labels(**classify_settings(policy(**settings)))


def test_classify_settings_asks_for_every_threshold_classify_takes():
    """Completeness, not just correctness: a threshold added to classify later and not added to the
    mapping would be dropped on the way out of the record, and every verdict re-derived after that would
    silently use this module's default for it. Compared against classify's own signature so that adding
    one without a stored name fails here rather than in the field."""
    import inspect
    # ``sat_frac`` is a fifth MEASUREMENT classify takes, not a threshold it is configured with: it
    # is per-object data like the four positional ones, it is stored on the cell rather than in the
    # policy, and its cutoff is ``sat_frac_cut``, which IS in the mapping below.
    thresholds = set(inspect.signature(classify).parameters) - {"area_px", "p05_d", "d_wall_px",
                                                               "dark_frac", "sat_frac"}
    assert thresholds, "control: the scan really sees classify's keyword thresholds"
    assert set(classify_settings(policy())) == thresholds


def test_object_features_settings_maps_the_background_ring_back():
    """The ring is recorded under a different name too (``background_pad_px`` for ``pad_px``), and it
    decides whether a crowded object is measured at all, so re-measuring one has the same inverse."""
    assert object_features_settings(policy(pad_px=17)) == {"pad_px": 17}


@pytest.mark.parametrize("lost", ["min_area_px", "dark_p05", "dark_wall_margin_px", "large_area_px",
                                  "large_dark_frac", "remove_dark", "background_pad_px"])
def test_the_settings_helpers_refuse_a_record_that_lost_a_threshold(lost):
    """Never filled in from this module: a record that quotes a default the verdict did not use is a
    false record, and re-deriving from it re-labels. The refusal names the missing field, so the operator
    reads which one is gone instead of a KeyError."""
    rec = policy()
    reader = object_features_settings if lost == "background_pad_px" else classify_settings
    assert reader(rec), "control: the intact record reads back"
    rec.pop(lost)
    with pytest.raises(ValueError, match=lost):
        reader(rec)


def test_the_settings_helpers_refuse_a_record_of_a_rule_this_build_does_not_know():
    """Reading another build's record through this one's thresholds would re-derive a verdict under a
    rule that never judged it. ``debris/1`` is the one exception and it is not an exception to this:
    this build knows exactly what that rule was and reproduces it (``test_debris_bright.py``'s
    ``test_a_record_of_the_rule_BEFORE_the_bright_arm_re_derives_with_it_OFF``)."""
    rec = dict(policy(), rule="debris/9")
    for reader in (classify_settings, object_features_settings):
        with pytest.raises(ValueError, match="debris/9"):
            reader(rec)
    assert classify_settings(dict(policy(), rule="debris/1"))["remove_bright"] is False


@pytest.mark.parametrize("field,stored", [("min_area_px", "min_area_px"),
                                          ("large_area_px", "large_area_px"),
                                          ("pad_px", "background_pad_px"),
                                          ("max_window_px", "max_window_px"),
                                          ("max_object_px", "max_object_px")])
def test_policy_refuses_a_pixel_count_that_is_not_a_whole_number(field, stored):
    """Stored through ``int()`` the record was LOSSY: ``policy(min_area_px=450.5)`` recorded 450, and an
    object of exactly 450 px² is "small" under the threshold that judged it and "kept" under the recorded
    one — a verdict that re-derives to the opposite answer. Refused instead, naming the value and the
    whole number that selects the same objects, because an area is a pixel COUNT: ``area < 450.5`` and
    ``area < 451`` remove the same detections, so nothing a fractional cutoff can say is lost."""
    assert policy(**{field: 451})[stored] == 451, "control: the whole number is recorded as given"
    assert policy(**{field: 451.0})[stored] == 451, "and a float that is already whole is not fractional"
    with pytest.raises(ValueError, match=r"450\.5"):
        policy(**{field: 450.5})
    with pytest.raises(ValueError, match="nan"):
        policy(**{field: float("nan")})     # an empty or unparsed field, refused by name too


def test_a_fractional_area_cutoff_really_would_have_changed_a_verdict():
    """The premise of the refusal above, measured rather than asserted: at 450.5 the 450 px² object is
    removed, at the 450 that ``int()`` used to store it is kept. Without this the guard could be argued
    away as pedantry about a digit nothing reads."""
    assert classify([450.0], [0.95], [5000.0], [0.00], min_area_px=450.5)[0] == "small"
    assert classify([450.0], [0.95], [5000.0], [0.00], min_area_px=450)[0] == "kept"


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


def _crumb_ringed_by_a_touching_neighbour():
    """A black crumb with one cell width of an ordinary neighbour touching it all the way round — the
    crowded case the background ring's width decides."""
    img = np.full((260, 260), 20000.0)
    crumb = np.zeros((260, 260), bool)
    crumb[115:145, 115:145] = True
    neighbour = np.zeros((260, 260), bool)        # one cell width of neighbour, all the way round the crumb
    neighbour[85:175, 85:175] = True
    neighbour[crumb] = False
    img[neighbour] = 20000.0 * 0.85               # an ordinary cell, a little darker than its background
    img[crumb] = 20000.0 * 0.30                   # the crumb the darkness arm is supposed to catch
    return img, crumb, neighbour


def test_the_background_ring_has_to_reach_past_a_touching_neighbour():
    """Why the ring is BACKGROUND_PAD_PX wide. The features themselves barely see this number: on the ramp
    scene above p05_d reads 0.90 for every pad from 3 to 80 px, so no measurement of a LONE object can pin
    it, and the equality below is the pin. What the width does decide is whether a CROWDED object gets
    measured at all. Detections in these wells touch, every other detection is excluded from the background
    (see the test above), so a ring narrower than the neighbour is entirely occupied and no surface can be
    fitted — and an unmeasured object above the size cutoff is KEPT. A ring that cannot reach clear
    background therefore does not just lose precision, it silently readmits the debris only the darkness
    arm can remove. At the validated 0.933 µm/px, 40 px is 37 µm, about one cell width, so the ring steps
    over one touching neighbour and lands on clear background; 30 px does not (on this scene the floor is
    31 px)."""
    assert BACKGROUND_PAD_PX == 40
    img, crumb, neighbour = _crumb_ringed_by_a_touching_neighbour()
    assert object_features(img, crumb, occupied=neighbour, pad_px=30) is None
    feat = object_features(img, crumb, occupied=neighbour)
    assert feat is not None, "the shipped ring has to reach clear background past that neighbour"
    assert feat["dark_frac_d"] == 1.0
    assert classify([float(feat["area_px"])], [feat["p05_d"]], [5000.0], [feat["dark_frac_d"]])[0] == "dark"
    assert classify([900.0], [float("nan")], [5000.0], [float("nan")])[0] == "kept", (
        "what the narrow ring hands the rule instead: unmeasured, and therefore kept")


def test_policy_records_the_background_ring_the_features_were_measured_with():
    """The ring's width is the one setting object_features takes as an override, and the test above shows
    what it decides: on that scene a 30 px ring leaves the crumb UNMEASURED, so it is kept, while the
    shipped 40 px measures it and it is removed as dark. Two decisions that different must not leave the
    same record, so policy() takes pad_px as well — the caller hands it whatever object_features was given
    — and quotes it. The other numbers object_features reads that decide WHETHER an object is measured and
    against WHICH empty pixels are module constants, and are quoted from the module: the minimum number of
    empty pixels, the cap on the sub-sample, and the seed that draws it (a different draw moves p05_d; see
    the fixture's README). Their values are distinct, so a record that quotes the wrong one goes red."""
    img, crumb, neighbour = _crumb_ringed_by_a_touching_neighbour()
    narrow = 30
    assert object_features(img, crumb, occupied=neighbour, pad_px=narrow) is None, (
        "the control: this crumb is unmeasured through a 30 px ring")
    assert object_features(img, crumb, occupied=neighbour, pad_px=BACKGROUND_PAD_PX) is not None
    assert policy(pad_px=narrow)["background_pad_px"] == narrow
    rec = policy()
    assert rec["background_pad_px"] == BACKGROUND_PAD_PX
    assert rec["min_background_samples"] == MIN_BACKGROUND_SAMPLES
    assert rec["max_background_samples"] == MAX_BACKGROUND_SAMPLES
    assert rec["background_sample_seed"] == BACKGROUND_SAMPLE_SEED


def _same_features(a, b):
    """Feature dicts compared NaN-aware. ``sat_frac`` is NaN whenever the caller passed no clip level,
    and ``nan != nan``, so a plain ``==`` would report two identical measurements as different."""
    if a is None or b is None:
        return a is b
    if set(a) != set(b):
        return False
    return all(v == b[k] or (isinstance(v, float) and np.isnan(v) and np.isnan(b[k]))
               for k, v in a.items())


def test_object_features_is_deterministic_even_when_the_background_is_subsampled():
    rng = np.random.default_rng(2)
    img = np.full((400, 400), 20000.0) + rng.normal(0, 40, (400, 400))
    obj = np.zeros((400, 400), bool)
    obj[190:220, 190:220] = True
    first = object_features(img, obj)
    assert first["n_background"] == 4000, "this window must exceed the sub-sample cap"
    assert _same_features(object_features(img, obj), first)


def test_object_features_returns_none_when_it_cannot_measure():
    img = np.full((60, 60), 20000.0)
    assert object_features(img, np.zeros((60, 60), bool)) is None      # no object
    assert object_features(img, np.ones((60, 60), bool)) is None       # no background left
    with pytest.raises(ValueError, match="does not match"):
        object_features(img, np.ones((30, 30), bool))

    # The floor itself, not only the zero case. The surface has six coefficients, so a handful of empty
    # pixels would still "fit" one and hand back a ratio that means nothing; 40 free pixels is plenty for
    # lstsq and far too few to be believed, so such an object must read as UNMEASURED, never as dark.
    assert MIN_BACKGROUND_SAMPLES == 60
    barely = np.ones((60, 60), bool)
    barely[0, :40] = False
    assert int((~barely).sum()) == 40 < MIN_BACKGROUND_SAMPLES
    assert object_features(img, barely) is None


# ----------------------------------------------- a surface too low to divide by: UNMEASURED, not a guess
def _cell_straddling_a_step_beside_a_neighbour(low=1000.0, high=40000.0):
    """An ordinary cell at 0.92 of its OWN background everywhere, straddling a background step at column
    150, with a touching neighbour filling the left third of its ring. Excluding that neighbour — which
    object_features must do, see test_a_bright_neighbour_must_be_excluded_from_the_background — leaves a
    ONE-SIDED ring, and the quadratic fitted to it has to extrapolate across the cell to reach the dark
    side of the step."""
    h = w = 260
    bg = np.full((h, w), low)
    bg[:, 150:] = high
    img = bg.copy()
    cell = np.zeros((h, w), bool)
    cell[130:170, 120:160] = True
    img[cell] = 0.92 * bg[cell]
    neighbour = np.zeros((h, w), bool)
    neighbour[90:210, 80:120] = True
    return img, cell, neighbour


def test_a_surface_extrapolated_through_the_floor_leaves_the_object_unmeasured():
    """Measured on this scene: the surface fitted to the one-sided ring is at or below zero under 360 of
    the cell's 1,600 pixels (down to -13,663) and below 5% of the background median under 440. The code
    used to clamp it there and carry on, which read this cell at p05 0.04 with 75% of it "dark", and
    classify removed it. The clamp was a guess, made in the removal direction. The honest answer is that
    this fit cannot measure this object — and an unmeasured cell this size is kept."""
    img, cell, neighbour = _cell_straddling_a_step_beside_a_neighbour()
    assert object_features(img, cell, occupied=neighbour) is None
    assert classify([float(cell.sum())], [float("nan")], [5000.0], [float("nan")])[0] == "kept"


def _crumb_at_the_foot_of_a_steep_ramp():
    """A crumb at 0.30 of its own background, sitting at the dark foot of a steep ramp that is EXACTLY
    quadratic, so the fitted surface is the true background and the crumb's ratio is exactly 0.30. Under
    the crumb that background is 600 grey levels, 7.6% of the ring's median."""
    h = w = 260
    _, xx = np.mgrid[0:h, 0:w]
    bg = 600.0 + 40000.0 * ((xx - 115) / 70.0) ** 2
    img = bg.copy()
    crumb = np.zeros((h, w), bool)
    crumb[115:145, 115:145] = True
    img[crumb] = 0.30 * bg[crumb]
    return img, crumb


def test_the_background_floor_sits_between_an_extrapolated_surface_and_a_steep_real_one():
    """BACKGROUND_FLOOR_FRAC is where a fitted surface stops being believed: at or below this fraction of
    the background median anywhere under the object, the object is UNMEASURED. The 0.05 came with the
    validation run (the script that measured the 366 objects floored its surface at the same 5%, though it
    clamped rather than refusing). These two scenes do not derive it; they bracket it at 2.0-7.6% and say
    what moving it costs, and the equality is the pin inside that bracket."""
    assert BACKGROUND_FLOOR_FRAC == 0.05
    assert policy()["background_floor_frac"] == BACKGROUND_FLOOR_FRAC, (
        "a feature-shaping threshold the decision record does not quote cannot be re-derived from it")

    # Too low a floor. The same step, shallower: the one-sided fit now extrapolates to +2.0% of the median
    # under the cell (1.8-4.2% over 40 sub-sample seeds, so this does not hang on the seed) — positive, so a
    # floor at zero lets it through, and the cell (0.92 of its own background) is read at p05 0.39 and
    # removed as dark.
    img, cell, neighbour = _cell_straddling_a_step_beside_a_neighbour(low=11500.0)
    assert object_features(img, cell, occupied=neighbour) is None

    # Too high a floor. Here the surface under the crumb is honestly 7.6% of the median — the fit is exact
    # — so this is a measurement, and refusing it would hand the rule UNMEASURED and readmit the crumb.
    img, crumb = _crumb_at_the_foot_of_a_steep_ramp()
    feat = object_features(img, crumb)
    assert feat is not None, "a steep but well-fitted background must still be measured"
    assert feat["p05_d"] == pytest.approx(0.30, abs=0.01)
    assert classify([float(feat["area_px"])], [feat["p05_d"]], [5000.0], [feat["dark_frac_d"]])[0] == "dark"


# ------------------------------------------------------ the caller's window, and what the function costs
def test_a_window_around_the_object_gives_bit_identical_features_to_the_whole_crop():
    """object_features is meant to be handed a window of bbox +- pad_px, not the whole well crop (see its
    docstring for why). That is only safe if the window changes nothing, so this pins that it changes
    nothing — every key, compared exactly, on a ramp and on a crowded scene."""
    h = w = 320
    yy, xx = np.mgrid[0:h, 0:w]
    bg = 3000.0 + 33000.0 * (xx / (w - 1)) ** 2                  # the shadow ramp, clear of every edge
    img = (bg + np.random.default_rng(3).normal(0, 50, bg.shape)).astype(np.uint16)
    obj = ((yy - 160) ** 2 + (xx - 150) ** 2) <= 30 ** 2
    img[obj] = (bg[obj] * 0.92).astype(np.uint16)
    neighbour = np.zeros((h, w), bool)
    neighbour[100:140, 120:190] = True                              # touching it from above
    for occupied in (None, neighbour):
        whole = object_features(img, obj, occupied=occupied)
        rr, cc = np.nonzero(obj)
        r0, r1 = rr.min() - BACKGROUND_PAD_PX, rr.max() + BACKGROUND_PAD_PX + 1
        c0, c1 = cc.min() - BACKGROUND_PAD_PX, cc.max() + BACKGROUND_PAD_PX + 1
        assert r0 >= 0 and c0 >= 0, "the object must sit clear of the edge, or the whole crop clips its ring"
        window = (slice(r0, r1), slice(c0, c1))
        windowed = object_features(img[window], obj[window],
                                   occupied=None if occupied is None else occupied[window])
        assert whole is not None and _same_features(windowed, whole)


def test_object_features_allocates_its_window_not_the_whole_crop():
    """Measured on this slide's geometry (a 6600 x 6600 uint16 well crop, one 30 x 30 object): handed the
    whole crop, object_features used to allocate 218 MB and take ~123 ms per object, for features identical
    to a window's, because it converted the whole image to float32 and OR-ed full-size masks. Both are now
    done on the window only (0.65 MB, ~62 ms). np.nonzero on the full mask is the one whole-array pass
    left — that ~62 ms — and only the caller can remove it, by passing a window."""
    from raman.core.mem_probe import traced_peak
    n = 3000
    img = np.full((n, n), 20000, dtype=np.uint16)
    obj = np.zeros((n, n), bool)
    obj[1500:1530, 1500:1530] = True
    neighbour = np.zeros((n, n), bool)
    neighbour[1460:1495, 1500:1530] = True
    object_features(img, obj, occupied=neighbour)      # a first call pays ~2 MB of one-off lazy set-up
    # tracemalloc's peak is per PROCESS, not per caller, and `start()` is a no-op while it is already
    # tracing. Read straight from `get_traced_memory()` after a bare `start()`, this measured whatever the
    # rest of the suite had allocated if anything earlier had left tracing on, and then blamed
    # object_features for it: measured 108.0 MB "allocated for one 30 x 30 object" on a call that allocates
    # 0.65 MB. `traced_peak` is that recipe — peak above a baseline reset here, and tracing stopped only
    # when this block is what started it — kept in one place for the four tests that need it.
    with traced_peak() as probe:
        feat = object_features(img, obj, occupied=neighbour)
    peak = probe.peak
    assert feat is not None
    # Measured 0.65 MB, whatever the crop size. The bound is a quarter of ONE full-size boolean mask, so a
    # whole-crop float32 copy (4 bytes a pixel) or a whole-crop OR (1 byte a pixel) cannot fit under it.
    assert peak < obj.nbytes // 4, (
        f"{peak / 1e6:.1f} MB allocated for one 30 x 30 object — something is converting the whole crop")


def test_object_features_refuses_an_occupied_mask_of_another_shape():
    """The function slices `occupied` with the object's box, and slicing a larger array does not complain,
    so an occupied mask from the wrong crop would silently exclude the wrong pixels. It is refused."""
    img = np.full((200, 200), 20000.0)
    obj = np.zeros((200, 200), bool)
    obj[90:120, 90:120] = True
    with pytest.raises(ValueError, match="does not match"):
        object_features(img, obj, occupied=np.zeros((260, 260), bool))


# ------------------------------------------- is_debris: re-deriving ONE stored verdict from its own record
def _record(labelled, i):
    return {k: float(labelled[k][i]) for k in ("area_px", "p05_d", "d_wall_px", "dark_frac_d")}


def test_is_debris_agrees_with_classify_on_every_labelled_object(labelled):
    """is_debris is how a stored verdict is re-derived (debris_exclusion.redecide calls it from the gate
    recompute). It must be the validated rule and nothing else, so it is checked against classify on all
    366 labelled objects — not on a hand-picked few, where a transposed feature can agree by luck."""
    expected = _labels(labelled) != "kept"
    # The record has to quote the rule the verdicts were made under — here ``_labels``', with the
    # bright arm off, which is precisely the point this test is making about records.
    rec = policy(um_per_px=VALIDATED_UM_PER_PX, remove_bright=False)
    got = np.array([is_debris(_record(labelled, i), rec) for i in range(len(expected))])
    assert int(expected.sum()) > 0 and int((~expected).sum()) > 0, "control: both answers occur"
    assert (got == expected).all(), f"{int((got != expected).sum())} verdicts differ from classify"


def test_is_debris_judges_by_the_policy_STORED_with_the_verdict_not_the_module_defaults():
    """The record exists so a verdict is re-derived by what judged it. The same object is kept at the
    shipped thresholds and dark under an override; only the stored policy may decide which."""
    metrics = {"area_px": 900.0, "p05_d": 0.30, "d_wall_px": 50.0, "dark_frac_d": 0.10}
    assert is_debris(metrics, policy()) is False, "control: inside the shipped wall margin, so kept"
    assert is_debris(metrics, policy(wall_margin_px=10.0)) is True


def test_is_debris_holds_an_unmeasured_object_to_the_size_arm():
    """NaN darkness is a measurement ("could not be measured"), not a missing metric: the size arm still
    applies to it, exactly as classify does."""
    nan = float("nan")
    assert is_debris({"area_px": 300.0, "p05_d": nan, "d_wall_px": 5000.0, "dark_frac_d": nan},
                     policy()) is True
    assert is_debris({"area_px": 900.0, "p05_d": nan, "d_wall_px": 5000.0, "dark_frac_d": nan},
                     policy()) is False


@pytest.mark.parametrize("broken", [
    {"drop_metric": "area_px"}, {"drop_metric": "p05_d"}, {"drop_metric": "d_wall_px"},
    {"drop_metric": "dark_frac_d"}, {"none_metric": "p05_d"}, {"nan_area": True},
    {"drop_policy": "min_area_px"}, {"drop_policy": "dark_p05"}, {"drop_policy": "dark_wall_margin_px"},
    {"drop_policy": "large_area_px"}, {"drop_policy": "large_dark_frac"}, {"drop_policy": "remove_dark"},
    {"rule": "debris/9"}, {"rule": None},
])
def test_is_debris_is_None_when_the_record_cannot_re_derive_the_verdict(broken):
    """None, never False: the caller (debris_exclusion.redecide) keeps a verdict it cannot recompute and
    says so. False would free the cell and put debris back in every statistic. A missing threshold is not
    filled from the module, because a record that quotes a default the verdict did not use is a false
    record; a rule id this build does not implement is not re-derived by the one it does; and a NaN area
    switches the validated size arm off, so it is not a record the rule can be re-run on."""
    metrics = {"area_px": 300.0, "p05_d": 0.93, "d_wall_px": 640.0, "dark_frac_d": 0.02}
    rec = policy()
    assert is_debris(metrics, rec) is True, "control: the intact record is re-derivable (small)"
    if "drop_metric" in broken:
        metrics.pop(broken["drop_metric"])
    if "none_metric" in broken:
        metrics[broken["none_metric"]] = None
    if "nan_area" in broken:
        metrics["area_px"] = float("nan")
    if "drop_policy" in broken:
        rec.pop(broken["drop_policy"])
    if "rule" in broken:
        rec["rule"] = broken["rule"]
    assert is_debris(metrics, rec) is None


# --------------------------------------- classify_cells: the driver that judges every detection of a slide
def _square(cid, x0, y0, side, *, area=None):
    """A detection covering pixels x0..x0+side-1 by y0..y0+side-1, outlined the way segmentation outlines
    one: a contour at the 0.5 level, so its vertices sit on half-pixels and no pixel centre is on an edge.
    ``area`` is the segmentation's own pixel count, which can differ from the outline's."""
    return _band(cid, x0, y0, side, side, area=area)


def _band(cid, x0, y0, w, h, *, area=None):
    """A rectangular detection x0..x0+w-1 by y0..y0+h-1, outlined on half-pixels like :func:`_square`."""
    lo_x, lo_y, hi_x, hi_y = x0 - 0.5, y0 - 0.5, x0 + w - 0.5, y0 + h - 0.5
    return {"id": cid, "x": x0 + (w - 1) / 2.0, "y": y0 + (h - 1) / 2.0,
            "area_px": w * h if area is None else area,
            "outline": [[lo_x, lo_y], [hi_x, lo_y], [hi_x, hi_y], [lo_x, hi_y]]}


def _mask(cell, shape):
    """The pixels ``cell``'s outline covers, built independently of the driver: the outlines here are
    axis-aligned rectangles on half-pixels, so their pixels are exact."""
    o = np.asarray(cell["outline"])
    m = np.zeros(shape, bool)
    m[int(o[:, 1].min() + 0.5):int(o[:, 1].max() + 0.5),
      int(o[:, 0].min() + 0.5):int(o[:, 0].max() + 0.5)] = True
    return m


def _paint(img, cell, frac, bg=20000.0):
    img[_mask(cell, img.shape)] = bg * frac


def _circle(cx, cy, r):
    return {"kind": "circle", "cx": float(cx), "cy": float(cy), "r": float(r)}


def _well_scene():
    """One circular well, centre (450, 450) and radius 440, on a flat background: an ordinary cell, a small
    black crumb, a 900 px black object 315 px inside the wall, and the same object 85 px from the wall."""
    img = np.full((900, 900), 20000.0, dtype=np.float32)
    cells = [_square(1, 430, 430, 40), _square(2, 300, 440, 16), _square(3, 560, 440, 30),
             _square(4, 790, 440, 30)]
    for cell, frac in zip(cells, (0.95, 0.30, 0.30, 0.30)):
        _paint(img, cell, frac)
    return img, cells, {"A1": _circle(450, 450, 440)}


def test_classify_cells_judges_every_detection_by_the_validated_rule():
    """The driver the Remove Debris button runs. It returns ``{cell_id: metrics}`` for the detections the
    rule calls debris, with the four metrics a stored verdict is re-derived from, and the policy() record
    that judged them — so every verdict it hands out re-derives to True through is_debris, the rule the
    gate recompute re-runs on the stored record."""
    img, cells, shapes = _well_scene()
    res = dbf.classify_cells(cells, img, shapes=shapes)
    assert res["policy"] == _record_for(img)
    assert set(res["verdicts"]) == {2, 3}, (
        "the crumb is small, the black object far from the wall is dark; the ordinary cell and the black "
        "object inside the wall margin are kept")
    for cid, metrics in res["verdicts"].items():
        assert set(metrics) == set(dbf.VERDICT_METRICS) | set(dbf.OPTIONAL_METRICS) | {"label"}, (
            f"cell {cid}: {sorted(metrics)}")
        assert metrics["label"] in dbf.LABELS and metrics["label"] != "kept", (
            f"cell {cid} was removed without naming the arm that removed it: {metrics['label']!r}")
        assert is_debris(metrics, res["policy"]) is True, f"cell {cid}'s stored verdict does not re-derive"
    small, dark = res["verdicts"][2], res["verdicts"][3]
    assert small["area_px"] == 256.0
    assert dark["area_px"] == 900.0 and dark["p05_d"] == pytest.approx(0.30, abs=1e-4)
    assert dark["d_wall_px"] == pytest.approx(440.0 - np.hypot(124.5, 4.5)), "centre (574.5, 454.5)"


def test_classify_cells_measures_the_wall_from_the_circle_the_detection_is_in():
    """Darkness is only trusted at least DARK_WALL_MARGIN_PX inside the wall, so the wall distance decides
    whether the darkness arm may act. It is measured from the circle the detection is IN, not from the
    first circle listed: here the black object sits at the centre of the second well, 460 px OUTSIDE the
    first. A detection outside every circle gets a negative distance, so darkness never removes it, and
    the size arm still does. With no circle recorded there is no wall to measure from: the distance is
    NaN, the darkness arm (validated only inside fitted wells, behind its wall margin) cannot act, and the
    size arm still does."""
    img = np.full((900, 1800), 20000.0, dtype=np.float32)
    dark = _square(1, 1335, 435, 30)                 # centre (1349.5, 449.5): the middle of well A2
    crumb = _square(2, 892, 20, 16)                  # between the two wells, outside both
    for cell in (dark, crumb):
        _paint(img, cell, 0.30)
    shapes = {"A1": _circle(450, 450, 440), "A2": _circle(1350, 450, 440)}
    res = dbf.classify_cells([dark, crumb], img, shapes=shapes)
    assert set(res["verdicts"]) == {1, 2}
    assert res["verdicts"][1]["d_wall_px"] == pytest.approx(440.0 - np.hypot(0.5, 0.5))
    assert res["verdicts"][2]["d_wall_px"] < 0, "outside every well: never far from the wall"

    unwalled = dbf.classify_cells([dark, crumb], img, shapes=None)
    assert set(unwalled["verdicts"]) == {2}, "without a wall only the size arm may act"
    assert np.isnan(unwalled["verdicts"][2]["d_wall_px"])


def test_classify_cells_hands_object_features_a_window_and_the_neighbours_to_leave_out(monkeypatch):
    """Two measured requirements on the caller of object_features (its docstring; the plan's Task 10).

    A WINDOW of bbox +- pad, never the whole image: finding the object's pixels is a pass over every pixel
    it is handed, ~62 ms per detection on a 6600 x 6600 well crop against ~0.8 ms for its window, minutes
    per slide for features that are bit-identical either way. So every call here must be handed a window
    no bigger than the object's box and its ring, and its features must equal the whole image's EXACTLY.

    Every OTHER detection in that window as ``occupied``: a bright neighbour left in the background tilts
    the surface up and an ordinary object reads dark (test_a_bright_neighbour_must_be_excluded_from_the_
    background). The ordinary object here is removed as dark if the driver forgets its neighbour."""
    n = 3000
    img = np.full((n, n), 20000.0, dtype=np.float32)
    obj = _square(1, 1500, 1500, 30)                 # ordinary: exactly its background's brightness
    neighbour = _band(2, 1536, 1495, 30, 40)         # bright, touching it inside its ring
    _paint(img, neighbour, 3.0)
    calls = []
    real = dbf.object_features

    def _spy(image, object_mask, *, occupied=None, pad_px=BACKGROUND_PAD_PX, **kw):
        out = real(image, object_mask, occupied=occupied, pad_px=pad_px, **kw)
        calls.append((np.shape(image), None if occupied is None else np.shape(occupied), pad_px,
                      int(np.sum(object_mask)), out))
        return out
    monkeypatch.setattr(dbf, "object_features", _spy)
    res = dbf.classify_cells([obj, neighbour], img, shapes={"A1": _circle(1500, 1500, 1400)})

    assert len(calls) == 2
    most = 40 + 2 * BACKGROUND_PAD_PX + 2            # the larger box, its ring, and a pixel of rounding
    for image_shape, occupied_shape, pad, _, _ in calls:
        assert max(image_shape) <= most, f"object_features was handed {image_shape} of {n} x {n}"
        assert occupied_shape == image_shape, "the other detections must be handed over, cut the same way"
        assert pad == BACKGROUND_PAD_PX
    # …with the clip level the driver read off this same image, or the reference measurement would
    # differ from the driver's in `sat_frac` alone and say the window had changed something.
    whole = real(img, _mask(obj, img.shape), occupied=_mask(neighbour, img.shape),
                 saturation_level=dbf.saturation_level(img))
    windowed = [out for *_, n_px, out in calls if n_px == 900]
    assert len(windowed) == 1 and _same_features(windowed[0], whole), (
        "the window must change nothing: bit-identical to the whole image")
    assert 1 not in res["verdicts"], (
        "the ordinary object was read dark: its bright neighbour was not left out")
    # The neighbour itself IS 3x its own background and every pixel of it is the image's own maximum,
    # so the bright arm removes it. That is the arm working, not this test's subject; what this test
    # asserts is that object 1 survived it.
    assert set(res["verdicts"]) == {2}


def test_an_unmeasured_detection_is_judged_on_its_real_area_with_NaN_darkness():
    """object_features returns None when it cannot fit a background (here: a crumb whose whole ring is
    other detections). That leaves the DARKNESS unmeasured, not the object: the driver must hand classify
    the detection's REAL area — the segmentation's own pixel count, whether or not a background could be
    fitted — with NaN for p05_d and dark_frac only. The size arm then still removes a small crumb, and the
    darkness arm never removes anything unmeasured. A NaN area would switch the size arm off for exactly
    the crowded and wall-side crumbs that come back None. The same holds for a detection with no outline
    at all: its darkness cannot be measured, its area is still known."""
    img = np.full((600, 600), 20000.0, dtype=np.float32)
    crumb = _square(1, 300, 300, 16, area=250)       # the segmentation counted 250; its outline covers 256
    ring = [_band(10, 260, 260, 96, 40), _band(11, 260, 316, 96, 40),      # above and below
            _band(12, 260, 300, 40, 16), _band(13, 316, 300, 40, 16)]      # left and right
    for cell in ring:
        _paint(img, cell, 0.95)
    _paint(img, crumb, 0.30)
    occupied = np.zeros(img.shape, bool)
    for cell in ring:
        occupied |= _mask(cell, img.shape)
    assert object_features(img, _mask(crumb, img.shape), occupied=occupied) is None, (
        "control: the crumb's ring is all neighbour, so its darkness cannot be measured")
    no_outline_small = {"id": 2, "x": 100.0, "y": 100.0, "area_px": 300, "outline": None}
    no_outline_large = {"id": 3, "x": 150.0, "y": 100.0, "area_px": 900, "outline": None}
    res = dbf.classify_cells([crumb, *ring, no_outline_small, no_outline_large], img,
                             shapes={"A1": _circle(300, 300, 290)})
    assert set(res["verdicts"]) == {1, 2}, "the two small unmeasured objects go, the large one stays"
    got = res["verdicts"][1]
    assert got["area_px"] == 250.0, "the segmentation's own count, not the outline's and never NaN"
    assert np.isnan(got["p05_d"]) and np.isnan(got["dark_frac_d"])
    assert np.isfinite(got["d_wall_px"])
    assert is_debris(got, res["policy"]) is True


def test_classify_cells_records_the_ring_it_measured_with():
    """policy() quotes the ring (``background_pad_px``) because the ring decides whether a crowded object
    is measured at all (test_the_background_ring_has_to_reach_past_a_touching_neighbour). The driver takes
    ONE pad_px and hands the same number to object_features and to policy(), so the record cannot quote a
    ring the features were not measured with. Through a 30 px ring this crumb is unmeasured and kept;
    through the shipped 40 px it is measured and removed as dark — and each record says which."""
    img = np.full((260, 260), 20000.0, dtype=np.float32)
    crumb = _square(1, 115, 115, 30)
    ring = [_band(10, 85, 85, 90, 30), _band(11, 85, 145, 90, 30),
            _band(12, 85, 115, 30, 30), _band(13, 145, 115, 30, 30)]
    for cell in ring:
        _paint(img, cell, 0.85)
    _paint(img, crumb, 0.30)
    shapes = {"A1": _circle(130, 130, 5000)}         # a wall far away: only the ring decides
    shipped = dbf.classify_cells([crumb, *ring], img, shapes=shapes)
    narrow = dbf.classify_cells([crumb, *ring], img, shapes=shapes, pad_px=30)
    assert shipped["policy"] == _record_for(img) and narrow["policy"] == _record_for(img, pad_px=30)
    assert set(shipped["verdicts"]) == {1}, "through the shipped ring the crumb is measured and dark"
    assert set(narrow["verdicts"]) == set(), "through a 30 px ring it is unmeasured and, at 900 px, kept"


def test_classify_cells_refuses_a_detection_too_large_to_measure_and_names_it(monkeypatch):
    """A ceiling on what one detection may cost, because ``_outline_box``'s clip bounds the window in
    PIXELS and the measurement's cost is in BYTES. ``object_features`` allocates two int64 index arrays
    over the window's background (``np.nonzero(~taken)``) and a 6-column float64 design matrix over
    every pixel of the object: measured with tracemalloc on the app's float32 bright field,
    **17.0 B per window pixel** (a thin ring: 16.3 MB at 1.0 Mpx, 64.9 at 4.0, 145.9 at 9.0) plus
    **128 B per object pixel** (a solid detection: 95.4 MB at 0.78 Mpx, 382.3 at 3.13, 860.9 at 7.05).
    One Cellpose detection that follows a scratch or a wall mark across a well is a 6600 x 6600 box on
    the real slide, so ~0.7-4 GB for one object — on top of a bright field that is already ~5 GB there.
    ``MAX_BACKGROUND_SAMPLES`` caps the FIT, not either allocation.

    Refused is not measured-and-kept: the detection goes down the path the driver already has for an
    unmeasurable one — NaN ``p05_d``/``dark_frac_d`` and its REAL area — so the darkness arm cannot act
    on it and the size arm still can, and it is NAMED in the returned record so the handler can report
    it instead of silently judging fewer objects than it was given.
    """
    img = np.full((2400, 2400), 20000.0, dtype=np.float32)
    ordinary = _square(1, 60, 60, 30)                        # the control: measured, and kept
    sprawl = _band(2, 200, 200, 2100, 2100, area=900)        # window 4.75 Mpx, area above the cutoff
    crumb = _band(3, 250, 250, 2000, 2000, area=250)         # window 4.33 Mpx, a real 250 px crumb
    shapes = {"A1": _circle(1200, 1200, 1190)}
    calls = []
    real = dbf.object_features
    monkeypatch.setattr(dbf, "object_features",
                        lambda image, mask, **kw: (calls.append(np.shape(image)),
                                                   real(image, mask, **kw))[1])
    res = dbf.classify_cells([ordinary, sprawl, crumb], img, shapes=shapes)

    assert calls and max(int(np.prod(s)) for s in calls) <= dbf.MAX_WINDOW_PX, \
        f"object_features was handed {calls}: the refusal must come BEFORE the allocation"
    assert len(calls) == 1, "only the ordinary detection may be measured"
    assert [r["id"] for r in res["refused"]] == [2, 3], res["refused"]
    assert all(r["window_px"] > dbf.MAX_WINDOW_PX for r in res["refused"])
    assert set(res["verdicts"]) == {3}, "the refused crumb is still small; the refused sprawl is kept"
    assert res["verdicts"][3]["area_px"] == 250.0, "its REAL area, so the size arm still works"
    assert np.isnan(res["verdicts"][3]["p05_d"]) and np.isnan(res["verdicts"][3]["dark_frac_d"])
    assert is_debris(res["verdicts"][3], res["policy"]) is True
    assert res["policy"]["max_window_px"] == dbf.MAX_WINDOW_PX, "the ceiling is part of the record"
    assert res["policy"]["max_object_px"] == dbf.MAX_OBJECT_PX

    loose = dbf.classify_cells([ordinary], img, shapes=shapes,
                               max_window_px=10 ** 9, max_object_px=10 ** 9)
    assert loose["refused"] == [], "control: nothing is refused when the ceilings are lifted"
    assert loose["policy"] == _record_for(img, max_window_px=10 ** 9, max_object_px=10 ** 9)
    tight = dbf.classify_cells([ordinary], img, shapes=shapes, max_object_px=100)
    assert [r["id"] for r in tight["refused"]] == [1], "the object-pixel ceiling refuses too"
    assert tight["refused"][0]["object_px"] == 900, "counted from its own mask, not from area_px"

    # The refusal must not cost the detection its area: with no usable count from segmentation the area
    # still comes from the mask, so the size arm judges a refused crumb exactly as it judges an
    # unmeasurable one. (A NaN area would switch that arm off and keep the crumb.)
    nameless = _square(4, 60, 60, 16, area=0)
    counted = dbf.classify_cells([nameless], img, shapes=shapes, max_object_px=100)
    assert [r["object_px"] for r in counted["refused"]] == [256]
    assert counted["verdicts"][4]["area_px"] == 256.0, "its mask's own count, measured before refusing"


def test_the_measurement_ceilings_leave_every_real_cell_measured():
    """The ceilings must refuse only the pathological. The largest object in the 366-object validation
    set is 10,999 px, and a detection that size has a box of a few hundred pixels a side — so the
    shipped ceilings sit more than an order of magnitude above anything the rule was validated on,
    while a 2000 x 2000 window (~65 MB of window-proportional transients) and a 707 x 707 solid object
    (~61 MB) are already far past any cell at the validated 0.933 µm/px: 1866 µm and 660 µm across."""
    with open(FIXTURE, newline="", encoding="utf-8") as fh:
        biggest = max(float(r["area_px"]) for r in csv.DictReader(fh))
    assert biggest == 10999.0, "the validation set's largest object moved; re-check the ceilings"
    assert dbf.MAX_OBJECT_PX >= 20 * biggest
    # A box that holds that many pixels, plus the background ring, against the window ceiling.
    side = np.sqrt(biggest) + 2 * BACKGROUND_PAD_PX
    assert dbf.MAX_WINDOW_PX >= 20 * side ** 2


def test_the_refusal_is_what_bounds_the_bytes_one_detection_can_cost():
    """The claim is about BYTES, so it is measured in bytes. One scratch-shaped detection — a thin
    diagonal strip whose bounding box is the whole image, the shape a Cellpose detection that follows a
    scratch or a wall mark actually has — through the same driver with the ceiling lifted and with it in
    force. Lifted, this one object costs 118.2 MB of transients for its 5.76 Mpx window (measured here);
    capped, 0.0 MB — the driver never allocates the window at all.

    And capped as a NEIGHBOUR, which is the harder half and was not bounded at all. A refused detection
    is still real pixels that have to be kept out of an ordinary cell's background fit, so it is pasted
    into that cell's window — and pasting it used to rasterize its whole clipped box first, 5.5 MB here
    and ~243 MB on the real slide's 27583 x 9248, cached for as long as the sweep ran because the
    eviction only drops a box whose BOTTOM is above the current window. Measured before the fix: 0.01 MB
    for the refused detection alone (one detection has no neighbours, which is why the scene above
    missed it), 0.61 MB for the ordinary cell alone, and 6.07 MB for the two together."""
    from raman.core.mem_probe import traced_peak
    n = 2400
    img = np.full((n, n), 20000.0, dtype=np.float32)
    mark = {"id": 1, "x": n / 2.0, "y": n / 2.0, "area_px": 48000,
            "outline": [[20.5, 20.5], [n - 20.5, n - 40.5], [n - 20.5, n - 20.5], [20.5, 40.5]]}
    neighbour = _square(2, 1185, 1185, 30)           # an ordinary cell the scratch's box runs through
    shapes = {"A1": _circle(n / 2.0, n / 2.0, n / 2.0)}

    def peak_mb(cells, **kw):
        # `traced_peak` stops tracing in a `finally`, which matters here specifically: this helper had
        # the baseline and the ours-guard right and no try/finally, so a classify_cells that RAISED —
        # the ordinary way this test goes red while the driver is being changed — left tracemalloc
        # running for the rest of the process. raman/imaging sorts before raman/session, so that one
        # red became two: measured at ba8edfd with classify_cells patched to raise for this test only,
        # 2 failed / 114 passed, the extra failure accusing labels_sha256 of allocating 42 MB to hash
        # a 40 MB mask. The tighter bright-field bound in raman/targeting escaped only because the
        # session test's own unguarded stop() switched tracing off first. This helper was the only
        # in-repo trigger for the leak. At HEAD the same patch gives 1 failed / 115 passed.
        with traced_peak() as probe:
            dbf.classify_cells(cells, img, shapes=shapes, **kw)
        return probe.peak_mb

    lifted = peak_mb([mark], max_window_px=10 ** 9, max_object_px=10 ** 9)
    assert lifted > 50, f"control: unbounded, this one detection cost {lifted:.1f} MB"
    capped = peak_mb([mark])
    assert capped < 0.2 * lifted, f"the ceiling saved nothing: {capped:.1f} MB against {lifted:.1f} MB"

    alone = peak_mb([neighbour])
    assert alone < 0.2 * lifted, f"control: the ordinary cell on its own cost {alone:.1f} MB"
    together = peak_mb([mark, neighbour])
    assert together < alone + 1.0, (
        f"the refused detection cost {together - alone:.1f} MB as a neighbour ({together:.1f} MB for "
        f"the pair against {alone:.1f} MB for the cell alone): its whole box was rasterized after all")


def test_a_neighbour_is_rasterized_over_the_WINDOW_only_and_its_pixels_are_unchanged():
    """A neighbour's box is clipped to the IMAGE, never to the window that reads it, so rasterizing it
    whole allocates its whole box: 5.5 MB for the scratch below, ~243 MB on the real slide's
    27583 x 9248, and allocated even for a detection the driver REFUSED to measure
    (test_the_refusal_is_what_bounds_the_bytes_one_detection_can_cost measures that). Only the part of a
    neighbour that lies inside the window is ever read, so only that part is rasterized.

    The pixels must be exactly the ones a whole-box raster would give, sliced — skimage.draw.polygon
    tests each pixel centre against the shifted polygon independently and the shift is by whole pixels,
    but that is the assumption this whole change rests on, so it is measured here against an independent
    whole-image raster rather than argued.
    """
    from skimage.draw import polygon as raster
    n = 2400
    img = np.full((n, n), 20000.0, dtype=np.float32)
    cell = _square(1, 1185, 1185, 30)
    scratch = {"id": 2, "x": n / 2.0, "y": n / 2.0, "area_px": 48000,
               "outline": [[20.5, 20.5], [n - 20.5, n - 40.5], [n - 20.5, n - 20.5], [20.5, 40.5]]}
    shapes = {"A1": _circle(n / 2.0, n / 2.0, n / 2.0)}
    seen = []
    real = dbf.object_features

    def _spy(image, mask, *, occupied=None, **kw):
        seen.append((np.shape(image), np.array(occupied)))
        return real(image, mask, occupied=occupied, **kw)

    import unittest.mock as _mock
    with _mock.patch.object(dbf, "object_features", _spy):
        res = dbf.classify_cells([cell, scratch], img, shapes=shapes)
    assert [r["id"] for r in res["refused"]] == [2], "control: the scratch is refused, not measured"
    assert len(seen) == 1, f"only the ordinary cell may be measured: {len(seen)} calls"

    whole = np.zeros((n, n), bool)
    poly = np.asarray(scratch["outline"])
    rr, cc = raster(poly[:, 1], poly[:, 0], (n, n))
    whole[rr, cc] = True
    y0, y1, x0, x1 = dbf._outline_box(cell["outline"], n, n)[1]
    win = (y0 - BACKGROUND_PAD_PX, y1 + BACKGROUND_PAD_PX + 1,
           x0 - BACKGROUND_PAD_PX, x1 + BACKGROUND_PAD_PX + 1)
    shape, occupied = seen[0]
    assert shape == (win[1] - win[0], win[3] - win[2]), "control: the window is the box plus the ring"
    expected = whole[win[0]:win[1], win[2]:win[3]]
    assert expected.any(), "control: the scratch really does run through this cell's window"
    assert np.array_equal(occupied, expected), (
        f"the clipped raster is not the whole raster's pixels: {int(occupied.sum())} against "
        f"{int(expected.sum())}")


def test_classify_cells_counts_the_detections_it_could_not_judge_on_DARKNESS():
    """The darkness arm is silently inert wherever there is nothing to measure it from, and the caller has
    no other way to know. `_wall_distances` is all-NaN with no circle recorded, every `d_wall >= margin`
    is then False, and the rule degrades to a pure minimum-area filter — on an ordinary coverslip well
    with no `slide_region_wells` that is EVERY detection, while the record still carries dark_p05 and the
    result line quoted it. So the count comes back with the verdicts:

      * a fitted well and measurable objects: nothing unjudged, the control;
      * no circle at all: all of them;
      * a detection outside every circle: negative wall distance, so that one;
      * a detection with no usable outline: never measured, never even named in `refused`;
      * a detection refused as too large: already in `refused`, and counted here too, because "unjudged on
        darkness" is what the operator has to know and the two counts overlap on purpose.
    """
    img, cells, shapes = _well_scene()
    walled = dbf.classify_cells(cells, img, shapes=shapes)
    assert walled["unjudged_dark"] == 0, "control: a fitted well and four measurable objects"

    unwalled = dbf.classify_cells(cells, img, shapes=None)
    assert unwalled["unjudged_dark"] == len(cells), (
        "with no circle there is no wall to measure from, so the darkness arm judged nothing at all")
    assert set(unwalled["verdicts"]) == {2}, "control: only the size arm acted"

    outside = _square(9, 20, 20, 30)                 # beyond the well: a negative wall distance
    _paint(img, outside, 0.30)
    assert dbf.classify_cells(cells + [outside], img, shapes=shapes)["unjudged_dark"] == 1

    no_outline = {"id": 10, "x": 450.0, "y": 450.0, "area_px": 300, "outline": None}
    blind = dbf.classify_cells(cells + [no_outline], img, shapes=shapes)
    assert blind["unjudged_dark"] == 1, "a detection with no outline is measured for nothing"
    assert blind["refused"] == [], "and it is not a refusal either, which is why it needs this count"
    assert set(blind["verdicts"]) == {2, 3, 10}, "the size arm still removes it on its recorded area"

    tight = dbf.classify_cells(cells, img, shapes=shapes, max_object_px=100)
    assert [r["id"] for r in tight["refused"]] == [1, 2, 3, 4], "control: every one of them is refused"
    assert tight["unjudged_dark"] == len(cells), "a refused detection is unjudged on darkness too"


def test_classify_cells_passes_every_threshold_it_is_given_to_the_rule_and_the_record():
    """One settings set, handed to classify and quoted by policy(): a record that quotes a default the
    verdict did not use is a false record, and re-deriving from it re-labels."""
    img, cells, shapes = _well_scene()
    res = dbf.classify_cells(cells, img, shapes=shapes, min_area_px=200, dark_p05=0.20,
                             um_per_px=0.933)
    assert res["policy"] == _record_for(img, min_area_px=200, dark_p05=0.20, um_per_px=0.933)
    assert set(res["verdicts"]) == set(), "256 px is above a 200 px cutoff and 0.30 is not below 0.20"


def test_classify_cells_reports_progress_as_a_fraction_that_ends_at_one():
    """qt_worker's Task.report takes one value, and the precedent (the shape-clustering panel) reports a
    fraction. Throttled: a slide has ~9,000 detections, and one signal each would flood the event loop."""
    img, cells, shapes = _well_scene()
    many = [_square(100 + i, 20 + 12 * (i % 60), 20 + 12 * (i // 60), 4) for i in range(600)]
    seen = []
    dbf.classify_cells(cells + many, img, shapes=shapes, progress=seen.append)
    assert seen and seen[-1] == 1.0
    assert all(0.0 <= a <= b <= 1.0 for a, b in zip(seen, seen[1:])), "monotonic fractions"
    assert len(seen) <= 102, f"{len(seen)} progress reports for 604 detections"


def test_classify_cells_stops_when_it_is_told_the_run_was_superseded(monkeypatch):
    """A run that has been superseded must be able to STOP. ``run_task(group=)`` cancels the previous
    task in its group, but ``Task.cancel()` only sets a flag and leaves the daemon thread running, so
    unless the work looks at that flag a second Remove Debris press means two whole-slide runs (73 s
    each, measured) competing for the CPU, each holding its own snapshot, mask cache and per-object
    transients, and the survivor can be starved for as long as the loser takes.

    Cancelled is not "finished with nothing to do": the verdicts of a partial pass are withheld, because
    excluding the objects of the half of the image that was reached and none of the other half is a
    dataset nobody can interpret, and the record says it was cancelled so the caller can say so too."""
    img = np.full((600, 600), 20000.0, dtype=np.float32)
    cells = [_square(i, 40 + 60 * (i % 8), 40 + 60 * (i // 8), 16) for i in range(16)]
    for cell in cells:
        _paint(img, cell, 0.30)                      # every one of them is debris, if it is reached
    shapes = {"A1": _circle(300, 300, 290)}
    calls = []
    real = dbf.object_features
    monkeypatch.setattr(dbf, "object_features",
                        lambda image, mask, **kw: (calls.append(1), real(image, mask, **kw))[1])

    whole = dbf.classify_cells(cells, img, shapes=shapes)
    assert len(calls) == 16 and whole["cancelled"] is False, "control: the whole pass, uncancelled"
    assert len(whole["verdicts"]) == 16

    calls.clear()
    seen = []
    res = dbf.classify_cells(cells, img, shapes=shapes, progress=seen.append,
                             cancelled=lambda: len(calls) >= 3)
    assert len(calls) == 3, f"the loop ran on after it was cancelled: {len(calls)} detections measured"
    assert res["cancelled"] is True
    assert res["verdicts"] == {}, "a partial pass must not exclude a partial set of objects"
    assert 1.0 not in seen, "a cancelled run must not report itself complete"


# --------------------------------- the rule's areas on a slide whose pixels are a different size

def test_the_rules_areas_become_the_shipped_pixel_counts_at_the_scale_it_was_VALIDATED_at():
    """The conversion is not a new rule, it is the SAME rule stated in the units it was validated in.
    At 0.933 µm/px it must return the two shipped integers exactly, so the 18-well slide — the slide the
    366 labelled objects came from — is judged by the very numbers it was judged by before."""
    assert dbf.thresholds_for_scale(VALIDATED_UM_PER_PX) == {"min_area_px": MIN_AREA_PX,
                                                            "large_area_px": LARGE_AREA_PX}
    assert (dbf.MIN_AREA_UM2, dbf.LARGE_AREA_UM2) == (450.0, 2000.0)


def test_a_coarser_slide_spends_FEWER_pixels_on_the_same_physical_area():
    """Why this exists at all: the 2026-09-20 culture array samples at roughly half the density, so its
    pixels cover ~4x the area and 517 px² there is ~4x the debris cutoff the rule was validated with.
    Holding the µm² fixed and converting is what makes one rule apply to both slides."""
    coarse = dbf.thresholds_for_scale(2.0 * VALIDATED_UM_PER_PX)
    assert coarse == {"min_area_px": 130, "large_area_px": 575}      # ceil(450/1.866²), ceil(2000/…)
    # A whole number every time, because the record stores these exactly (``_whole_px`` refuses a
    # fraction) and ``area < 129.24`` and ``area < 130`` select the same pixel-counted objects.
    for upp in (0.4048, 0.755, 0.933, 1.87):
        got = dbf.thresholds_for_scale(upp)
        assert all(isinstance(v, int) for v in got.values()), (upp, got)
        assert policy(**got)["min_area_px"] == got["min_area_px"], upp


def test_no_pixel_size_is_REFUSED_and_the_refusal_names_the_control_to_use():
    """The rule's cutoffs are 450 µm² and 2,000 µm². With no scale they cannot be turned into pixels at
    all, and the alternative — quietly using the numbers validated on ANOTHER slide's pixels — is a
    cutoff nobody chose. So it refuses, and names where the operator sets a pixel size."""
    for absent in (None, 0.0, -1.0, float("nan"), float("inf"), "coarse"):
        with pytest.raises(ValueError, match="well diameter") as got:
            dbf.thresholds_for_scale(absent)
        assert "450" in str(got.value) and "millimetre" in str(got.value), str(got.value)


def test_the_record_names_WHERE_the_scale_behind_its_thresholds_came_from():
    """A derived scale is a fact about the slide's geometry, not a measurement of the optics, and a
    reader of a stored verdict has to be able to tell the two apart: the same 517 px² means one physical
    area under a landmark fit and another under a well-diameter entry. The verdict re-derives from the
    pixel thresholds either way, so this field is provenance and nothing else depends on it — which is
    exactly why it would go missing unnoticed."""
    derived = dbf.thresholds_for_scale(0.914634)
    rec = policy(**derived, um_per_px=0.914634, um_per_px_source="well_geometry")
    assert rec["um_per_px_source"] == "well_geometry"
    assert rec["um_per_px"] == pytest.approx(0.914634)
    assert rec["validated_um_per_px"] == 0.933, "the scale the RULE was validated at never moves"
    # ...and the thresholds that scale produced round-trip, so a re-derived verdict matches.
    assert classify_settings(rec)["min_area_px"] == derived["min_area_px"] == 538
    assert classify_settings(rec)["large_area_px"] == derived["large_area_px"] == 2391
    # An unrecorded origin stays None rather than being named the usual one (image_scale's rule).
    assert policy(um_per_px=0.914634)["um_per_px_source"] is None


def test_the_debris_rule_never_imports_matplotlib():
    """classify_cells runs on a Qt worker thread, and numpy + matplotlib.path on a worker thread has
    segfaulted this app with no catchable error (_on_compute_readouts says so). The outlines are
    rasterized with skimage.draw.polygon, the rasterizer the validation script used; this pins that
    nothing here reaches for matplotlib instead."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(dbf))
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    names += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert any(m.startswith("skimage") for m in names), "control: the scan sees the module's imports"
    assert not [m for m in names if m.startswith("matplotlib")], names
