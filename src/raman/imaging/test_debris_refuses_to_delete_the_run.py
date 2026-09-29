"""The debris rule refuses a verdict set that would remove most of the run, instead of applying it.

OPERATOR REPORT 2026-09-28 (Herb): "the debris detector seems to perform worse now."

MEASURED, and it is a regression this project introduced. ``MIN_AREA_UM2 = 450`` is a PHYSICAL floor
converted at the image's scale by :func:`~raman.imaging.debris_filter.thresholds_for_scale`. That change
was made so a later scale change could not silently re-label anything, and at the validated 10x slide's
0.933 µm/px the conversion returns the shipped ``MIN_AREA_PX = 517`` exactly — so nothing about the
validated slide moved, and the regression was invisible there. On Herb's 40x well B5 (0.188721 µm/px) the
same 450 µm² is **12,635 px²**, against a median detection of 6,949.5 px²: it would remove **1,199 of
1,340 objects (89.5%)**, including **16 of his 17 adjudicated real cells**. Under the old fixed pixel
floor it removed 40 (3.0%) and none of the 17.

THE DESIGN ERROR, stated plainly because the fix is deliberately NOT a re-tune. "State the cutoff in µm²
so it is scale-invariant" assumes the size distribution of what the SEGMENTER returns is scale-invariant
too. It is not: the 10x validated run's median detection is 2,717 µm² (58.8 µm equivalent diameter) and
B5's is 248 µm² (17.8 µm) — an 11x physical-area gap for the same cell type and the same segmenter.
**Why** is not measured, and until it is, any new floor would be fitted to a symptom. A run-relative floor
WAS proposed and was refuted twice under review (anchored on a median no code path computes; a 1.31%
safety margin at 40x). So this ships a guard, not a number: the rule keeps its cutoffs and gains the
ability to say "this would delete most of your run" instead of doing it.

THE THRESHOLD IS MEASURED, AND ITS MARGIN IS FOUR POINTS WIDE. Removed fraction under the shipped rule:

    18-well slide 10x, in-well, floor 517 px²        177 / 9547   0.0185   good
    A5 10x at its measured 1.5182 µm/px, floor 196     7 / 1059   0.0066   good
    A5 10x at the objective's 0.754884, floor 790    230 / 1059   0.2172   the 2026-09-23 defect
    B5 40x at 0.188721, floor 12,635                1199 / 1340   0.8948   the 2026-09-28 defect

Any threshold in (0.0185, 0.2172) separates the two defects from the two good runs. 0.10 is near the
geometric middle — 5.4x above the worst good run, 2.2x below the A5 defect. That is a margin over four
real runs, not over the space of images, and :data:`~raman.imaging.debris_filter.MAX_REMOVED_FRACTION`
says so where a reader will meet it.

WHY A FRACTION AND NOT A COUNT. The failure is proportional: the same wrong floor removes 177 objects on
a 9,547-object slide and 1,199 on a 1,340-object well. A count that caught the second would refuse the
first, which is a good run.
"""
import pytest

from raman.imaging import debris_filter as df


# The four real runs the threshold was set from. Kept as data, so a future change to
# MAX_REMOVED_FRACTION is checked against the evidence rather than against itself.
_MEASURED_RUNS = [
    ("18-well slide 10x, in-well, floor 517 px2", 177, 9547, False),
    ("A5 10x at its measured 1.5182 um/px, floor 196 px2", 7, 1059, False),
    ("A5 10x at the objective 0.754884, floor 790 px2 (2026-09-23 defect)", 230, 1059, True),
    ("B5 40x at 0.188721, floor 12635 px2 (2026-09-28 defect)", 1199, 1340, True),
]


@pytest.mark.parametrize("name,removed,judged,is_defect", _MEASURED_RUNS,
                         ids=[r[0].split(",")[0] for r in _MEASURED_RUNS])
def test_the_guard_separates_the_two_defects_from_the_two_good_runs(name, removed, judged, is_defect):
    """The whole evidential basis, run as four cases. Both defects refuse; neither good run does."""
    said = df.removal_refusal(removed, judged)
    assert (said is not None) is is_defect, f"{name}: {removed}/{judged} -> {said!r}"


def test_the_refusal_names_both_numbers_and_the_share():
    """The operator has to be able to tell this from "the rule found nothing". It names what it would
    have removed, out of how many, and as a percentage — the percentage because that is the quantity
    the threshold is stated in, so the sentence and the rule agree."""
    said = df.removal_refusal(1199, 1340)
    assert said is not None
    assert "1,199" in said or "1199" in said, said
    assert "1,340" in said or "1340" in said, said
    assert "89" in said, said


def test_a_run_too_small_to_judge_by_proportion_is_never_refused():
    """The floor, and the reason the four measured runs cannot speak to it: they hold 1,059-9,547
    objects. One debris crumb in a sparse eight-cell well is 12.5% and means nothing, and a run small
    enough to read off the screen defends itself — the harm this guards against is precisely that
    nobody can eyeball which 1,199 of 1,340 objects went. Driven at the boundary, because the two 2-
    object fixtures in ``test_debris_gating`` are real runs of the real handler and a guard that
    refused them would be refusing a correct answer."""
    assert df.removal_refusal(1, 2) is None, "a 2-object fixture is not evidence of a broken rule"
    assert df.removal_refusal(4, 8) is None
    n = df.MIN_JUDGED_FOR_FRACTION
    assert df.removal_refusal(n, n - 1) is None, "one below the floor: still not judged by proportion"
    assert df.removal_refusal(n, n) is not None, "at the floor the proportion is judged"


def test_the_floor_is_small_enough_to_catch_every_measured_defect():
    """A guard on the guard. The floor must not grow past the smallest run the threshold was set from,
    or the two defects it exists to catch would slip under it."""
    assert df.MIN_JUDGED_FOR_FRACTION < 1059, df.MIN_JUDGED_FOR_FRACTION


def test_a_run_exactly_at_the_threshold_is_applied_not_refused():
    """The boundary is inclusive on the SAFE side. 0.10 is a round number chosen from a wide measured
    gap, not a cliff anything was fitted to, so the tie goes to doing the work the operator asked for."""
    assert df.removal_refusal(10, 100) is None                      # exactly 0.10
    assert df.removal_refusal(11, 100) is not None                  # 0.11


def test_removing_nothing_and_removing_everything_are_both_handled():
    assert df.removal_refusal(0, 1340) is None, "a clean run must not be refused"
    assert df.removal_refusal(1340, 1340) is not None, "removing the whole run must be refused"


def test_an_empty_run_is_not_refused_and_does_not_divide_by_zero():
    """No objects to judge is not a defect of the rule — the emptiness is reported elsewhere, and a
    ZeroDivisionError here would strand the progress bar the 2026-09-28 fix exists to lower."""
    assert df.removal_refusal(0, 0) is None


def test_the_threshold_still_sits_inside_the_measured_window():
    """A guard on the constant itself. If someone retunes MAX_REMOVED_FRACTION out of (0.0185, 0.2172)
    it no longer separates the four runs it was set from, and this says so at the constant rather than
    at four parametrised cases whose failure would read as a logic bug."""
    assert 0.0185 < df.MAX_REMOVED_FRACTION < 0.2172, df.MAX_REMOVED_FRACTION
