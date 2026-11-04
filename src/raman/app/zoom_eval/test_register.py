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


def _planes(seed, shape=SHAPE, nuclei=170):
    rng = np.random.default_rng(seed)
    h, w = shape
    stain = np.zeros(shape, np.uint8)
    dic = np.full(shape, 90, np.uint8)
    for _ in range(nuclei):
        x, y, r = int(rng.integers(12, w - 12)), int(rng.integers(12, h - 12)), int(rng.integers(4, 9))
        cv2.circle(dic, (x, y), r + 3, 40, -1)
        cv2.circle(dic, (x, y), r, 190, -1)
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
