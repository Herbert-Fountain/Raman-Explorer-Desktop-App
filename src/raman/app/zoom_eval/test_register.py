"""Tests for register — does the stain sit on the nuclei, by a second opinion on the aligner.

Each pair is drawn here: small round nuclei, of radius 4 to 8, each a disc in the stain and a bright disc with a dark rim in
the DIC. Wider ones read 1 or 2 px off (Task 15 measured it): a ring against a disc wider than its blur has a flat-topped peak.
"""
import ast
from pathlib import Path

import cv2
import numpy as np
import pytest

from raman.app.zoom_eval import register

SHAPE = (720, 840)


def _planes(seed, shape=SHAPE, nuclei=170, inside=190, unstained=0):
    """``inside`` is the DIC within a nucleus, and at 90 it is no brighter than around it: only its dark rim shows. The
    ``unstained`` are in the DIC alone."""
    rng = np.random.default_rng(seed)
    h, w = shape
    stain = np.zeros(shape, np.uint8)
    dic = np.full(shape, 90, np.uint8)
    for k in range(nuclei + unstained):
        x, y, r = int(rng.integers(12, w - 12)), int(rng.integers(12, h - 12)), int(rng.integers(4, 9))
        cv2.circle(dic, (x, y), r + 3, 40, -1)
        cv2.circle(dic, (x, y), r, inside, -1)
        if k < nuclei:
            cv2.circle(stain, (x, y), r, 255, -1)
    dic = dic.astype(np.float32) + rng.normal(0, 3, shape).astype(np.float32)
    return dic, stain.astype(np.float32) * 200


@pytest.fixture(scope="module")
def nuclei_planes():
    return _planes(1)


@pytest.fixture(scope="module")
def other_planes():
    return _planes(2)


def shifted(planes, dx, dy):
    """A pair whose stain still wants the offset ``(dx, dy)``: its pixel ``(x, y)`` belongs on DIC pixel ``(x + dx, y + dy)``,
    so its picture sits that far back."""
    dic, stain = planes
    return dic, np.roll(stain, (-dy, -dx), axis=(0, 1))


def test_register_tracks_a_seeded_shift(nuclei_planes):
    assert register.check(*shifted(nuclei_planes, 5, 0))["residual"] == pytest.approx((5, 0), abs=1)


def test_register_cannot_tell_on_a_wrong_well(nuclei_planes, other_planes):
    assert register.check(nuclei_planes[0], other_planes[1])["verdict"] == "CANNOT TELL"


@pytest.mark.parametrize("dx, dy", [(0, 0), (2, -3)])
def test_a_pair_within_the_tiles_own_scatter_is_aligned(nuclei_planes, dx, dy):
    got = register.check(*shifted(nuclei_planes, dx, dy))
    assert got["verdict"] == "ALIGNED"
    assert got["residual"] == pytest.approx((dx, dy), abs=1) and got["peak"] > 0.4


@pytest.mark.parametrize("dx, dy", [(29, 23), (-41, -40), (5, 0), (0, -5)])
def test_a_seeded_shift_is_misaligned_by_that_much_whichever_way(nuclei_planes, dx, dy):
    got = register.check(*shifted(nuclei_planes, dx, dy))
    assert got["verdict"] == "MISALIGNED"
    assert got["residual"] == pytest.approx((dx, dy), abs=1)


def test_a_nucleus_is_found_by_its_edge_and_not_by_being_bright():
    """With only the rim to go on, a blur of the DIC would have nothing where the stain is: this is why it takes a gradient."""
    got = register.check(*shifted(_planes(1, inside=90), 5, 0))
    assert got["verdict"] == "MISALIGNED" and got["residual"] == pytest.approx((5, 0), abs=1)


def test_a_true_shift_past_the_search_cannot_tell_and_names_no_number(nuclei_planes):
    """(68, 31) is P4 A1's real offset, and past the search. Everything's best fit is then on the search's limit, at (64, 31):
    a high score, and a wrong number."""
    got = register.check(*shifted(nuclei_planes, 68, 31))
    assert got["verdict"] == "CANNOT TELL" and got["residual"] is None


@pytest.mark.parametrize("kept, verdict", [(2, "CANNOT TELL"), (3, "ALIGNED")])
def test_a_stain_in_too_few_crops_is_not_the_frames_answer(nuclei_planes, kept, verdict):
    dic, whole = nuclei_planes
    stain = np.zeros(SHAPE, np.float32)
    for x, y, side in register._grid(*SHAPE)[:kept]:
        stain[y:y + side, x:x + side] = whole[y:y + side, x:x + side]
    assert register.check(dic, stain)["verdict"] == verdict


def test_crops_with_nothing_to_vote_with_do_not_outvote_those_that_agree(nuclei_planes, other_planes):
    """Four crops of the nine hold another well's stain. Their chance fits are under the floor for a vote, so the five that
    fit still answer, as finely as votes do. Counted, they would send this to the surface, which cannot see 5 px."""
    dic, whole = shifted(nuclei_planes, 5, 0)
    stain = other_planes[1].copy()
    for x, y, side in register._grid(*SHAPE)[:5]:
        stain[y:y + side, x:x + side] = whole[y:y + side, x:x + side]
    got = register.check(dic, stain)
    assert got["judged_on"] == "votes" and got["verdict"] == "MISALIGNED"
    assert got["residual"] == pytest.approx((5, 0), abs=1)


@pytest.fixture(scope="module")
def faint_planes():
    """As the P4 and P9 wells are: few of the nuclei are stained, so a crop's best fit is often a chance one and the votes
    scatter, but the right shift is the only one that all the crops share."""
    return _planes(6, nuclei=20, unstained=150)


@pytest.mark.parametrize("dx, dy, verdict", [(0, 0, "ALIGNED"), (15, -20, "MISALIGNED"), (-30, 12, "MISALIGNED"),
                                             (5, 0, "ALIGNED"), (8, 0, "MISALIGNED")])
def test_where_the_votes_scatter_it_judges_on_the_mean_surface(faint_planes, dx, dy, verdict):
    """What the surface cannot place finely it does not call off: 5 px is within what right wells read, and it still says 5."""
    got = register.check(*shifted(faint_planes, dx, dy))
    assert sum(c["voted"] for c in got["crops"]) >= 3
    assert got["judged_on"] == "surface" and got["verdict"] == verdict
    assert got["residual"] == pytest.approx((dx, dy), abs=1)


def test_a_wrong_well_cannot_tell_on_the_surface_either(faint_planes):
    got = register.check(faint_planes[0], _planes(56, nuclei=20, unstained=150)[1])
    assert got["verdict"] == "CANNOT TELL" and got["residual"] is None and got["judged_on"] is None


@pytest.mark.parametrize("height, speaks", [(0.09, False), (0.11, True)])
def test_a_surface_peaking_under_the_floor_has_found_nothing(height, speaks):
    """By hand, since a wrong well's surface usually has a rival too. Measured, 5 of 17 wrong wells have none at half its peak,
    and peak at 0.02 at most, so it is the floor alone that keeps them from a verdict."""
    maps = [np.zeros((2 * register._SEARCH + 1, 2 * register._SEARCH + 1), np.float32) for _ in range(3)]
    for scores in maps:
        scores[register._SEARCH + 20, register._SEARCH + 30] = height
        scores[register._SEARCH, register._SEARCH] = 0.02
    surface = register._read_surface(maps)
    assert (surface["rx"], surface["ry"]) == (30, 20) and surface["speaks"] is speaks
    assert surface["peak"] == pytest.approx(height) and surface["at_zero"] == surface["rival"] == pytest.approx(0.02)


def test_every_crop_has_a_row_saying_where_it_is_and_what_it_found(nuclei_planes):
    crops = register.check(*shifted(nuclei_planes, 5, 0))["crops"]
    assert len(crops) >= 4
    for crop in crops:
        assert {"x", "y", "size", "rx", "ry", "peak", "at_zero", "voted"} <= set(crop)
    voted = [c for c in crops if c["voted"]]
    assert voted and all(c["rx"] == pytest.approx(5, abs=1) for c in voted)
    assert max(c["peak"] for c in voted) > max(c["at_zero"] for c in voted)


def test_it_judges_on_where_the_crops_agree_not_on_how_high_their_peaks_are(nuclei_planes):
    """Half the frame fits at one shift and half at another, so every peak is high and there is no one answer."""
    dic, stain = nuclei_planes
    split = np.roll(stain, 30, axis=1)
    split[:, :stain.shape[1] // 2] = np.roll(stain, -30, axis=1)[:, :stain.shape[1] // 2]
    got = register.check(dic, split)
    assert got["verdict"] == "CANNOT TELL" and got["residual"] is None
    assert got["peak"] > 0.3


@pytest.mark.parametrize("stain", [np.zeros(SHAPE, np.float32), np.full(SHAPE, 500, np.float32)], ids=["empty", "flat"])
def test_a_stain_with_nothing_in_it_cannot_tell(nuclei_planes, stain):
    got = register.check(nuclei_planes[0], stain)
    assert got["verdict"] == "CANNOT TELL" and got["residual"] is None and got["peak"] is None


def test_a_flat_dic_cannot_tell(nuclei_planes):
    assert register.check(np.full(SHAPE, 90, np.float32), nuclei_planes[1])["verdict"] == "CANNOT TELL"


def test_a_frame_too_small_to_search_cannot_tell():
    assert register.check(np.ones((64, 64), np.float32), np.ones((64, 64), np.float32))["crops"] == []


def test_planes_of_two_shapes_are_a_bug_in_the_caller():
    with pytest.raises(ValueError, match="same frame"):
        register.check(np.ones((64, 64)), np.ones((64, 65)))


def test_it_takes_either_data_type_and_leaves_them_alone(nuclei_planes):
    dic, stain = nuclei_planes[0].astype(np.uint16), (nuclei_planes[1] / 4).astype(np.uint16)
    before = dic.copy()
    assert register.check(dic, stain)["verdict"] == "ALIGNED"
    assert np.array_equal(dic, before)


def test_it_stays_a_second_opinion_and_imports_nothing_of_the_app():
    tree = ast.parse(Path(register.__file__).read_text(encoding="utf-8"))
    names = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert names <= {"__future__", "numpy", "cv2"}
