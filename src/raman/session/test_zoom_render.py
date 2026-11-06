"""Tests for zoom_render — the one pixel path, checked against pictures read back from their pixels.

The files hold their own coordinates (``zoom_eval.truth``), and what each test wants is worked out here from the design's
definitions through numpy, or by hand, never through ``to_file_rect`` or ``orient``: a test using the code's own table would
only say the code agrees with itself.
"""
import functools
import os
import subprocess
import sys

import numpy as np
import pytest
import tifffile

from raman.app.zoom_eval import truth
from raman.core.channel_merge import Merger
from raman.imaging import zoom_sources
from raman.session import zoom_caption, zoom_contrast as zc, zoom_geometry as zg, zoom_model as zm, zoom_render
from raman.session.zoom_model import MERGED, PlacedFile, PlacedGroup, figure_status, new_figure, panels, place_group, set_table
from raman.session.zoom_render import panel_rgb

FRAME = (310, 470)      # Rows by columns. Not square, so a swap of the two cannot pass.
PANEL_H = 48
# The fourth level is 16 file px, under which a gray has 3 levels to fit a plane to and a lone stain 6: that is as far as the
# harness can see, not the panel, and a Merged panel's stains still read to 0.07 file px there. So only those are held at it.
THREE_LEVELS = 3
ALL_16 = [(h, v, r) for h in (False, True) for v in (False, True) for r in (0, 90, 180, 270)]
GRAY_KEY = "Bright Field Or DIC:uint16"
RANGE = (0, 65535)
EVEN = np.ones(65536)


@functools.lru_cache(maxsize=None)
def _read_once(identity, plane, x, y, w, h, out_w, out_h, interp):
    return zoom_sources.read_window(identity, plane, x, y, w, h, out_w=out_w, out_h=out_h, interp=interp)


def reader(identity, plane, x, y, w, h, *, out_w, out_h, interp="bilinear"):
    """``read_window``, kept, since 16 orientations are 8 pictures and two tests ask for the same windows."""
    return _read_once(identity, plane, x, y, w, h, out_w, out_h, interp)


@pytest.fixture(scope="module")
def coord_fixture(tmp_path_factory):
    offsets = {truth.STAIN_X: (29, 23), truth.STAIN_Y: (29, 23)}
    return truth.coord_fixture(tmp_path_factory.mktemp("coordinates"), FRAME, offsets)


def _placed(path, sha, kind, plane, shape, *, name="", min_is_white=False, dtype="uint16"):
    st = os.stat(path)
    hists = [EVEN, EVEN, EVEN] if kind != "gray" else [EVEN]
    return PlacedFile(path=path, size=st.st_size, mtime_ns=st.st_mtime_ns, sha256=sha, kind=kind, plane=plane,
                      shape=tuple(shape), dtype=dtype, hists=hists, value_range=RANGE, name=name,
                      min_is_white=min_is_white)


def _ok(offset):
    return {"ok": True, "offset": list(offset), "inliers": 9, "tiles": 9, "precision_px": 0.5, "at_limit": False, "reason": ""}


def _levels(S, key, lo, hi, gamma=1):
    S["shared"][key].update(min=[lo], max=[hi], gamma=gamma)


def _boxes(S, orientation, n_panels=4):
    """The orientation on the well, and boxes seeded on the frame as it is on screen, since that is where boxes live."""
    flip_h, flip_v, rot = orientation
    well = S["wells"][0]
    well["orientation"] = {"flip_h": flip_h, "flip_v": flip_v, "rot": rot}
    H, W = well["channels"][0]["shape"]
    S["nPanels"] = n_panels
    well["chain"] = zg.seed_chain(*((H, W) if rot % 180 else (W, H)), n_panels, S["zoomAspect"], S["panel1Mode"])


def figure_on(fixture, orientation=(False, False, 0), offset=(29, 23), gray=truth.GRAY_X, panel_h=PANEL_H, n_panels=4):
    """The fixture's gray and two stains as one well, through the model's own placing, on the contrast the fixture says."""
    channels = fixture.channels
    dic, x, y = channels[gray], channels[truth.STAIN_X], channels[truth.STAIN_Y]
    files = (_placed(dic.path, "dic", "gray", 0, dic.shape, name="DIC"),
             _placed(x.path, "x", "stain", x.plane, x.shape, name="Stain X"),
             _placed(y.path, "y", "stain", y.plane, y.shape, name="Stain Y"))
    S = place_group(new_figure(), PlacedGroup(files, {("x", "dic"): _ok(offset), ("y", "dic"): _ok(offset)}))
    _boxes(S, orientation, n_panels)
    S["export"]["panelH"] = panel_h
    _levels(S, GRAY_KEY, 0, dic.hi)
    _levels(S, "stainx:stain:uint16", 0, x.hi)
    _levels(S, "stainy:stain:uint16", 0, y.hi)
    return S


def wanted_rect(S, p, offset=(29, 23)):
    """The rectangle of a stain's file ``p`` claims, from the design's definition. Coordinates go through flips and the
    clockwise turn as the picture does, the box is cut from them, and what it holds is the rectangle."""
    well = S["wells"][0]
    o = well["orientation"]
    H, W = well["channels"][0]["shape"]
    ys, xs = np.mgrid[:H, :W]
    for k, a in enumerate((xs, ys)):
        if o["flip_h"]:
            a = a[:, ::-1]
        if o["flip_v"]:
            a = a[::-1]
        a = np.rot90(a, k=-o["rot"] // 90)
        b = p["box"]
        cut = a[b["y"]:b["y"] + b["h"], b["x"]:b["x"] + b["w"]]
        if k == 0:
            x, w = int(cut.min()) - offset[0], int(cut.max() - cut.min()) + 1
        else:
            y, h = int(cut.min()) - offset[1], int(cut.max() - cut.min()) + 1
    return x, y, w, h


def source_px_per_panel_px(p):
    return max(p["box"]["w"] / p["img"]["w"], p["box"]["h"] / p["img"]["h"])


def close(got, wanted, tol_px):
    return all(abs(a - b) <= tol_px for a, b in zip(got, wanted))


def flip_offset_sign(S):
    S = zm._copy(S)
    for c in S["wells"][0]["channels"][1:]:
        c["offset"] = [-c["offset"][0], -c["offset"][1]]
    return S


def _deep(S):
    return panels(S)[-1]


def _picture_of(orientation):
    flip_h, flip_v, rot = orientation
    return (flip_h != flip_v, (rot + 180 * flip_v) % 360)


# --- the panel shows what its state claims -----------------------------------------------------------------

@pytest.mark.parametrize("flip_h, flip_v, rot", ALL_16)
def test_panel_shows_the_rectangle_it_claims(coord_fixture, flip_h, flip_v, rot):
    S = figure_on(coord_fixture, orientation=(flip_h, flip_v, rot), offset=(29, 23))
    for p in panels(S):
        got = truth.decode(panel_rgb(S, p, reader), coord_fixture)
        assert close(got["rect"], wanted_rect(S, p), tol_px=source_px_per_panel_px(p))
        assert (got["flip_h"], got["rot"]) == _picture_of((flip_h, flip_v, rot))
        assert got["channel"] == (truth.GRAY_X, truth.STAIN_X, truth.STAIN_Y)


def test_flipped_offset_is_caught(coord_fixture):
    S = figure_on(coord_fixture, offset=(29, 23))
    DEEP = _deep(S)
    got = truth.decode(panel_rgb(flip_offset_sign(S), DEEP, reader), coord_fixture)
    assert not close(got["rect"], wanted_rect(S, DEEP), tol_px=2)


@pytest.mark.parametrize("orientation", [(False, False, 0), (True, False, 90)])
def test_a_preview_from_the_pyramid_shows_the_same_rectangle(coord_fixture, orientation):
    """A drag frame comes from the pass's cells and an export from the file, by one path, so they must not part."""
    scans = {c.path: zoom_sources.scan(c.path) for c in coord_fixture.channels.values()}

    def from_the_pyramid(identity, plane, x, y, w, h, *, out_w, out_h, interp):
        return zoom_sources.pyramid_window(scans[identity.path], plane, x, y, w, h, out_w, out_h)

    S = figure_on(coord_fixture, orientation=orientation)
    for p in panels(S):
        got = truth.decode(panel_rgb(S, p, from_the_pyramid), coord_fixture)
        assert close(got["rect"], wanted_rect(S, p), tol_px=source_px_per_panel_px(p))


@pytest.mark.parametrize("flip_h, flip_v, rot", ALL_16)
@pytest.mark.parametrize("gray", [truth.GRAY_X, truth.GRAY_Y])
def test_the_record_states_the_rectangle_the_picture_shows(coord_fixture, gray, flip_h, flip_v, rot):
    """Task 13 left this: a record must not state a rectangle the picture does not show. Read from the pixels, on a frame
    that is not square. The gray beside the stains in one panel is the point: spec section 4's first failure is a merged
    panel with the stain beside the nuclei."""
    S = figure_on(coord_fixture, orientation=(flip_h, flip_v, rot), gray=gray, n_panels=THREE_LEVELS)
    filled = panels(S)
    rows = zoom_caption._panel_rows(S, filled)
    assert len(rows) == 3 * len(filled)
    for k, p in enumerate(filled):
        got = truth.decode(panel_rgb(S, p, reader), coord_fixture, gray=gray)["channels"]
        dic_row, x_row, y_row = rows[3 * k:3 * k + 3]
        assert [x_row["name"], y_row["name"]] == ["Stain X", "Stain Y"]
        tol = source_px_per_panel_px(p)
        assert got[truth.STAIN_X]["start"] == pytest.approx(x_row["rect_in_file"][0], abs=tol)
        assert got[truth.STAIN_X]["length"] == pytest.approx(x_row["rect_in_file"][2], abs=tol)
        assert got[truth.STAIN_Y]["start"] == pytest.approx(y_row["rect_in_file"][1], abs=tol)
        assert got[truth.STAIN_Y]["length"] == pytest.approx(y_row["rect_in_file"][3], abs=tol)
        along = 0 if gray == truth.GRAY_X else 1
        assert got[gray]["start"] == pytest.approx(dic_row["rect_in_file"][along], abs=tol)
        assert got[gray]["length"] == pytest.approx(dic_row["rect_in_file"][along + 2], abs=tol)
        # What the panel enlarges by runs as the panel does, so a turn must not take the file's other axis.
        assert [row["factor"] for row in (dic_row, x_row, y_row)] == pytest.approx([p["box"]["w"] / p["img"]["w"]] * 3)


@pytest.mark.parametrize("name, show", [(truth.STAIN_X, "stainx:stain:uint16"), (truth.STAIN_Y, "stainy:stain:uint16"),
                                        (truth.GRAY_X, zc.ROLE_GRAY)])
def test_a_single_view_draws_its_own_channel_and_no_other(coord_fixture, name, show):
    """On flip_h + 90, the one of Herb's saved orientations that a swap of rows and columns does not cancel out of."""
    S = figure_on(coord_fixture, orientation=(True, False, 90), n_panels=THREE_LEVELS)
    S = set_table(S, show={MERGED: False, show: True})
    for p in panels(S):
        got = truth.decode(panel_rgb(S, p, reader), coord_fixture)
        assert p["view"] == show and got["channel"] == (name,)
        read = got["channels"][name]
        x, y, w, h = wanted_rect(S, p, (0, 0) if name == truth.GRAY_X else (29, 23))
        start, length = (x, w) if read["axis"] == "x" else (y, h)
        assert read["start"] == pytest.approx(start, abs=source_px_per_panel_px(p))
        assert read["length"] == pytest.approx(length, abs=source_px_per_panel_px(p))


@pytest.mark.parametrize("stain_shape", [(155, 235), (207, 314)], ids=["half", "two thirds"])
def test_a_lower_resolution_stain_lands_where_the_aligner_measured_it(tmp_path, stain_shape):
    """The aligner resamples such a stain to the frame first, so its offset is in frame pixels. A window on its file is
    therefore in the file's own pixels, scaled, offset included, and the record says that same rectangle."""
    assert zoom_sources.canvas_fit(FRAME, stain_shape) == "resampled"
    fixture = truth.coord_fixture(tmp_path, FRAME, {}, stain_shape=stain_shape)
    S = figure_on(fixture, orientation=(True, False, 90), n_panels=THREE_LEVELS)
    sy, sx = stain_shape[0] / FRAME[0], stain_shape[1] / FRAME[1]
    filled = panels(S)
    rows = zoom_caption._panel_rows(S, filled)
    for k, p in enumerate(filled):
        got = truth.decode(panel_rgb(S, p, reader), fixture)
        x, y, w, h = wanted_rect(S, p)
        wanted = (x * sx, y * sy, w * sx, h * sy)
        assert close(got["rect"], wanted, tol_px=source_px_per_panel_px(p) * sx)
        assert rows[3 * k + 1]["rect_in_file"] == pytest.approx(wanted)
        # Turned, the panel's width runs along the file's rows, so it is the rows' scale that counts.
        assert rows[3 * k + 1]["factor"] == pytest.approx(p["box"]["w"] / p["img"]["w"] * sy)


def test_a_lower_resolution_stains_record_says_what_the_reader_does_to_it(tmp_path):
    """A window of half the file pixels is enlarged sooner, so the record's words and factor follow the file, not the box."""
    fixture = truth.coord_fixture(tmp_path, FRAME, {}, stain_shape=(155, 235))
    S = figure_on(fixture, panel_h=103)
    p = panels(S)[1]
    assert p["box"]["w"] == p["img"]["w"] == 103
    dic_row, stain_row, _ = zoom_caption._panel_rows(S, [p])
    assert dic_row["resampling"] == "area average" and dic_row["factor"] == pytest.approx(1)
    assert stain_row["resampling"] == "bilinear" and stain_row["factor"] == pytest.approx(0.5, abs=0.01)


@pytest.mark.parametrize("rot", [0, 90])
def test_the_records_words_run_as_the_panel_does_when_it_is_turned(coord_fixture, rot):
    """60 across on screen into 40 is reduced and 30 down into 40 enlarged, whichever way the file lies under them."""
    S = figure_on(coord_fixture, orientation=(False, False, rot))
    p = panels(S)[1]
    p = {**p, "box": {**p["box"], "w": 60, "h": 30}, "img": {**p["img"], "w": 40, "h": 40}}
    row = zoom_caption._panel_rows(S, [p])[1]
    assert row["rect_in_file"][2:] == ([60, 30] if rot == 0 else [30, 60])
    assert row["resampling"] == "area average across, bilinear down"
    assert row["factor"] == pytest.approx(1.5)


# --- no data is no data ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def short_stains(tmp_path_factory):
    """Stains on a canvas shorter than the frame, as sibling files are: P5 B1's is 47 rows and 29 columns short."""
    return truth.coord_fixture(tmp_path_factory.mktemp("short"), FRAME, {}, stain_shape=(306, 462))


def _one_to_one(fixture, offset, *views, orientation=(False, False, 0)):
    """The whole frame, a panel pixel to a file pixel, showing ``views``, or Merged."""
    S = figure_on(fixture, orientation=orientation, offset=offset, panel_h=FRAME[1 if orientation[2] % 180 else 0], n_panels=1)
    if views:
        S = set_table(S, show={MERGED: False, **{view: True for view in views}})
    return S


def _as_drawn(a, flip_h, flip_v, rot):
    """The design's definition, as numpy says it: flips, then the clockwise turn."""
    if flip_h:
        a = a[:, ::-1]
    if flip_v:
        a = a[::-1]
    return np.rot90(a, k=-rot // 90)


@pytest.mark.parametrize("offset, left, right, top, bottom", [
    # What each stain covers of the frame, by hand: columns from dx to dx + 462, rows from dy to dy + 306, within the frame.
    ((29, 23), 29, 470, 23, 310),
    ((-41, -40), 0, 421, 0, 266),
])
def test_outside_a_stains_canvas_is_no_data_at_both_ends(short_stains, offset, left, right, top, bottom):
    """Neither a smear nor a clamp. A coordinate file's edge holds its base, not zero, so a smear of it would show."""
    x, y = short_stains.channels[truth.STAIN_X], short_stains.channels[truth.STAIN_Y]
    S = _one_to_one(short_stains, offset, "stainx:stain:uint16")
    p = panels(S)[0]
    assert (p["img"]["w"], p["img"]["h"]) == (470, 310)
    green = panel_rgb(S, p, reader)[..., 1]
    assert (green[top:bottom, left:right] > 0).all()
    assert green[:top].max(initial=0) == green[bottom:].max(initial=0) == 0
    assert green[:, :left].max(initial=0) == green[:, right:].max(initial=0) == 0
    # The first and last covered columns hold the file's first and last, so nothing moved up to the edge.
    file_first, file_last = left - offset[0], right - 1 - offset[0]
    assert green[top, left] == np.rint(x.v(file_first) * truth.GREEN[1])
    assert green[top, right - 1] == np.rint(x.v(file_last) * truth.GREEN[1])
    S = _one_to_one(short_stains, offset, "stainy:stain:uint16")
    blue = panel_rgb(S, panels(S)[0], reader)[..., 2]
    assert blue[top, left] == np.rint(y.v(top - offset[1]) * truth.BLUE[2])
    assert blue[bottom - 1, left] == np.rint(y.v(bottom - 1 - offset[1]) * truth.BLUE[2])
    assert blue[:top].max(initial=0) == blue[bottom:].max(initial=0) == 0


@pytest.mark.parametrize("orientation", ALL_16)
@pytest.mark.parametrize("offset, left, right, top, bottom", [((29, 23), 29, 470, 23, 310), ((-41, -40), 0, 421, 0, 266)])
def test_no_data_turns_with_the_picture(short_stains, offset, left, right, top, bottom, orientation):
    """Values and coverage go through the same flips and turn. A coordinate file's rectangle cannot show this, since a
    plane fit reads past the part that is missing, so it is the covered part itself that is compared here."""
    S = _one_to_one(short_stains, offset, "stainx:stain:uint16", orientation=orientation)
    covered = np.zeros(FRAME, bool)
    covered[top:bottom, left:right] = True
    assert np.array_equal(panel_rgb(S, panels(S)[0], reader)[..., 1] > 0, _as_drawn(covered, *orientation))


@pytest.mark.parametrize("offset, left, right, top, bottom", [((29, 23), 29, 470, 23, 310), ((-41, -40), 0, 421, 0, 266)])
def test_a_merged_panel_is_its_gray_alone_where_the_stain_has_no_data(short_stains, offset, left, right, top, bottom):
    S = _one_to_one(short_stains, offset)
    merged = panel_rgb(S, panels(S)[0], reader)
    S = _one_to_one(short_stains, offset, zc.ROLE_GRAY)
    gray = panel_rgb(S, panels(S)[0], reader)
    outside = np.ones(FRAME, bool)
    outside[top:bottom, left:right] = False
    assert outside.any() and np.array_equal(merged[outside], gray[outside])
    assert (merged[top:bottom, left:right, 2] > gray[top:bottom, left:right, 2]).all()


def test_a_pixel_partly_over_a_file_is_its_value_times_the_share_it_covers(short_stains):
    """Spec 7.7: raw values average over covered pixels only, contrast applies, then coverage. At half size, offset 29: an
    output pixel covers frame columns 28 and 29, and the file starts at 29, so it holds file pixel 0 at half its value."""
    x = short_stains.channels[truth.STAIN_X]
    S = figure_on(short_stains, panel_h=155, n_panels=1)
    S = set_table(S, show={MERGED: False, "stainx:stain:uint16": True})
    p = panels(S)[0]
    assert (p["img"]["w"], p["img"]["h"]) == (235, 155)
    row = panel_rgb(S, p, reader)[100, :, 1]
    assert row[13] == 0
    assert row[14] == np.rint(x.v(0) * 0.5 * truth.GREEN[1])
    assert row[15] == np.rint(x.v(1.5) * truth.GREEN[1])


def test_no_data_stays_dark_on_an_inverted_channel(short_stains):
    """Inverted, a value of nothing is the top of the range, so only coverage keeps it from being drawn at full."""
    S = _one_to_one(short_stains, (29, 23), "stainx:stain:uint16")
    S["shared"]["stainx:stain:uint16"]["invert"] = True
    green = panel_rgb(S, panels(S)[0], reader)[..., 1]
    assert green[:23].max() == 0 and green[:, :29].max() == 0 and green[100, 100] > 0


def test_a_box_wholly_outside_a_stains_file_draws_the_gray_with_no_stain_and_no_error(coord_fixture):
    S = figure_on(coord_fixture, offset=(4000, 4000), n_panels=1)
    p = panels(S)[0]
    drawn = panel_rgb(S, p, reader)
    assert drawn[..., 0].tolist() == drawn[..., 1].tolist() == drawn[..., 2].tolist()


@pytest.mark.parametrize("bg, rgb", [("#ffffff", (255, 255, 255)), ("#102030", (16, 32, 48))])
def test_a_blank_cell_stays_blank_and_reads_nothing(coord_fixture, bg, rgb):
    S = figure_on(coord_fixture, n_panels=2)
    dic = coord_fixture.channels[truth.GRAY_X]
    S = place_group(S, PlacedGroup((_placed(dic.path, "dic2", "gray", 0, dic.shape, name="DIC"),)))
    S = set_table(S, show={"stainx:stain:uint16": True, MERGED: False})
    S["style"]["bg"] = bg
    blanks = [p for p in panels(S) if p["blank"]]
    assert blanks

    def must_not_read(*_a, **_k):
        raise AssertionError("A blank cell has nothing to read")

    for p in blanks:
        drawn = panel_rgb(S, p, must_not_read)
        assert drawn.shape == (p["img"]["h"], p["img"]["w"], 3) and drawn.dtype == np.uint8 and (drawn == rgb).all()


# --- contrast, colors and blends, against the design's formulas --------------------------------------------------

@pytest.fixture(scope="module")
def noisy_planes(tmp_path_factory):
    """A gray file and an RGB stain of varied values, for what the coordinate files cannot show."""
    folder = tmp_path_factory.mktemp("noisy & plain")
    rng = np.random.default_rng(16)
    dic = rng.integers(0, 65535, (61, 83)).astype(np.uint16)
    stain = np.zeros((61, 83, 3), np.uint16)
    stain[..., 2] = rng.integers(0, 65535, (61, 83))
    tifffile.imwrite(folder / "dic.tif", dic)
    tifffile.imwrite(folder / "stain.tif", stain, photometric="rgb")
    tifffile.imwrite(folder / "white.tif", dic, photometric="miniswhite")
    return folder, dic, stain[..., 2]


def _noisy_figure(noisy, orientation=(False, False, 0), *, blend="screen", gamma=1, color="Blue", gray_file="dic.tif",
                  min_is_white=False):
    folder, dic, _ = noisy
    files = (_placed(str(folder / gray_file), "dic", "gray", 0, dic.shape, name="DIC", min_is_white=min_is_white),
             _placed(str(folder / "stain.tif"), "s", "stain", 2, dic.shape, name="Hoechst"))
    S = place_group(new_figure(), PlacedGroup(files, {("s", "dic"): _ok((0, 0))}))
    S["wells"][0]["channels"][1]["color"] = color
    _boxes(S, orientation, n_panels=1)
    S["export"]["panelH"] = dic.shape[1] if orientation[2] % 180 else dic.shape[0]
    S["blend"] = blend
    gray_key = S["wells"][0]["channels"][0]["contrast_key"]
    _levels(S, gray_key, 1000, 50000, gamma)
    _levels(S, "hoechst:stain:uint16", 2000, 60000, gamma)
    S["shared"][gray_key]["invert"] = min_is_white
    return S


def _value(raw, lo, hi, gamma=1):
    return np.clip((raw.astype(np.float64) - lo) / (hi - lo), 0, 1) ** (1 / gamma)


def _within_one_level(drawn, wanted):
    return np.abs(drawn.astype(int) - np.rint(np.clip(wanted, 0, 1) * 255)).max() <= 1


BLUE = np.array([40, 90, 255]) / 255


@pytest.mark.parametrize("orientation", [(False, False, 90), (False, False, 270), (True, False, 90), (True, False, 270),
                                         (False, True, 90), (False, False, 180)])
def test_a_turned_panel_with_gamma_is_the_formula(noisy_planes, orientation):
    """A crash once lived here, in cv2.pow on a turned view, and the plan's own orientation test sets no gamma."""
    S = _noisy_figure(noisy_planes, orientation, gamma=2.2)
    _, dic, stain = noisy_planes
    g, v = _value(dic, 1000, 50000, 2.2), _value(stain, 2000, 60000, 2.2)
    wanted = np.dstack([1 - (1 - g) * (1 - v * c) for c in BLUE])
    assert _within_one_level(panel_rgb(S, panels(S)[0], reader), _as_drawn(wanted, *orientation))


@pytest.mark.parametrize("orientation", [(False, False, 0), (True, False, 90)])
def test_a_min_is_white_channel_is_drawn_inverted_from_raw_values(noisy_planes, orientation):
    S = _noisy_figure(noisy_planes, orientation, gray_file="white.tif", min_is_white=True)
    S = set_table(S, show={MERGED: False, zc.ROLE_GRAY: True})
    _, dic, _ = noisy_planes
    wanted = 1 - _value(dic, 1000, 50000)
    drawn = panel_rgb(S, panels(S)[0], reader)
    assert _within_one_level(drawn[..., 0], _as_drawn(wanted, *orientation))
    assert np.array_equal(drawn[..., 0], drawn[..., 1]) and np.array_equal(drawn[..., 0], drawn[..., 2])


@pytest.mark.parametrize("blend, step", [
    ("screen", lambda g, v, c: 1 - (1 - g) * (1 - v * c)),
    ("brightest", lambda g, v, c: np.maximum(g, v * c)),
    ("on_top", lambda g, v, c: g * (1 - v) + c * v),
])
def test_each_blend_named_in_the_state_is_its_formula(noisy_planes, blend, step):
    S = _noisy_figure(noisy_planes, blend=blend)
    _, dic, stain = noisy_planes
    g, v = _value(dic, 1000, 50000), _value(stain, 2000, 60000)
    assert _within_one_level(panel_rgb(S, panels(S)[0], reader), np.dstack([step(g, v, c) for c in BLUE]))


@pytest.mark.parametrize("swapped", [False, True], ids=["as placed", "swapped"])
def test_stain_on_top_lays_two_stains_in_channel_order(noisy_planes, tmp_path, swapped):
    """Which stain is on top is all the order changes, and spec 7.7 says channel order, so the channels' own order decides."""
    folder, dic, hoechst = noisy_planes
    actin = np.random.default_rng(17).integers(0, 65535, dic.shape).astype(np.uint16)
    tifffile.imwrite(tmp_path / "actin.tif", np.dstack([actin, 0 * actin, 0 * actin]), photometric="rgb")
    files = (_placed(str(folder / "dic.tif"), "dic", "gray", 0, dic.shape, name="DIC"),
             _placed(str(folder / "stain.tif"), "s", "stain", 2, dic.shape, name="Hoechst"),
             _placed(str(tmp_path / "actin.tif"), "a", "stain", 0, dic.shape, name="Actin"))
    S = place_group(new_figure(), PlacedGroup(files, {("s", "dic"): _ok((0, 0)), ("a", "dic"): _ok((0, 0))}))
    _boxes(S, (False, False, 0), n_panels=1)
    S["export"]["panelH"], S["blend"] = dic.shape[0], "on_top"
    channels = S["wells"][0]["channels"]
    channels[1]["color"], channels[2]["color"] = "Blue", "Red"
    if swapped:
        channels[1:] = channels[:0:-1]
    _levels(S, GRAY_KEY, 1000, 50000)
    _levels(S, "hoechst:stain:uint16", 2000, 60000)
    _levels(S, "actin:stain:uint16", 3000, 55000)
    g = _value(dic, 1000, 50000)
    blue, red = (_value(hoechst, 2000, 60000), BLUE), (_value(actin, 3000, 55000), np.array([255, 40, 40]) / 255)
    wanted = np.dstack([g, g, g])
    for v, c in (red, blue) if swapped else (blue, red):
        wanted = np.dstack([wanted[..., k] * (1 - v) + c[k] * v for k in range(3)])
    assert _within_one_level(panel_rgb(S, panels(S)[0], reader), wanted)


def test_a_panel_is_drawn_with_the_figures_interpolation(noisy_planes):
    """Enlarged 1:2, nearest is each file pixel twice over. The record says which was used, so the picture must be it."""
    S = set_table(_noisy_figure(noisy_planes), show={MERGED: False, zc.ROLE_GRAY: True})
    S["wells"][0]["chain"] = [{"x": 10, "y": 8, "w": 20, "h": 20}]
    p = panels(S, 40)[0]
    assert (p["img"]["w"], p["img"]["h"]) == (40, 40)
    _, dic, _ = noisy_planes
    wanted = _value(np.repeat(np.repeat(dic[8:28, 10:30], 2, axis=0), 2, axis=1), 1000, 50000)
    assert _within_one_level(panel_rgb({**S, "interp": "nearest"}, p, reader)[..., 0], wanted)
    assert not _within_one_level(panel_rgb({**S, "interp": "bilinear"}, p, reader)[..., 0], wanted)


@pytest.mark.parametrize("name, rgb", [("Blue", (40, 90, 255)), ("Green", (0, 220, 0)), ("Red", (255, 40, 40)),
                                       ("Magenta", (230, 0, 230)), ("Cyan", (0, 210, 210)), ("Yellow", (230, 230, 0)),
                                       ("White", (255, 255, 255))])
def test_every_color_on_the_list_is_drawn_in_that_color(noisy_planes, name, rgb):
    S = _noisy_figure(noisy_planes, color=name)
    S = set_table(S, show={MERGED: False, "hoechst:stain:uint16": True})
    _, _, stain = noisy_planes
    v = _value(stain, 2000, 60000)
    assert _within_one_level(panel_rgb(S, panels(S)[0], reader), np.dstack([v * c / 255 for c in rgb]))


def test_a_color_nobody_defined_is_an_error_and_not_a_blue_stain(noisy_planes):
    S = _noisy_figure(noisy_planes, color="Mauve")
    with pytest.raises(ValueError, match="Mauve"):
        panel_rgb(S, panels(S)[0], reader)


def test_a_finished_overlay_draws_its_three_planes_each_on_its_own_range(tmp_path):
    rng = np.random.default_rng(3)
    picture = rng.integers(0, 65535, (40, 56, 3)).astype(np.uint16)
    path = tmp_path / "overlay.tif"
    tifffile.imwrite(path, picture, photometric="rgb")
    S = place_group(new_figure(), PlacedGroup((_placed(str(path), "o", "overlay", None, (40, 56)),)))
    _boxes(S, (True, False, 90), n_panels=1)
    S["export"]["panelH"] = 56
    key = S["wells"][0]["channels"][0]["contrast_key"]
    S["shared"][key].update(min=[0, 1000, 2000], max=[60000, 50000, 40000], gamma=1, invert=False)
    S["blend"] = "on_top"       # Which would hide red and green if the planes went through it.
    wanted = np.dstack([_value(picture[..., k], lo, hi) for k, (lo, hi) in enumerate(((0, 60000), (1000, 50000), (2000, 40000)))])
    assert _within_one_level(panel_rgb(S, panels(S)[0], reader), _as_drawn(wanted, True, False, 90))


def test_a_dragged_merger_gives_a_fresh_mergers_bytes(noisy_planes):
    """An export composes once on a new Merger, and a preview has been dragged for a minute on the same one. The reader
    keeps its windows here, as the engine's will, so that the Merger's kept factors are really used."""
    S = _noisy_figure(noisy_planes, (True, False, 90), gamma=2.2)
    merger = Merger()
    p = panels(S)[0]
    for hi in (40000, 50000, 60000, 45000):
        S["shared"]["hoechst:stain:uint16"]["max"] = [hi]
        dragged = panel_rgb(S, p, reader, merger=merger)
    assert merger._channels["c2"]._factors, "the channel not being dragged must really have been kept"
    assert np.array_equal(dragged, panel_rgb(S, p, reader, merger=None))
    assert np.array_equal(dragged, panel_rgb(S, p, reader, merger=merger))


# --- the hidden stain -------------------------------------------------------------------------------------------

def screen_over(gray):
    """Blue at full value over ``gray``, by Screen, as a Merged panel would read."""
    return np.rint(np.dstack([1 - (1 - gray) * (1 - c) for c in BLUE]) * 255).astype(np.uint8)


def test_hidden_stain_share_sees_stain_on_white_not_on_black():
    v = np.ones((10, 10))
    assert zoom_render.hidden_stain_share(screen_over(np.ones((10, 10))), v) > 0.9
    assert zoom_render.hidden_stain_share(screen_over(np.zeros((10, 10))), v) == 0


def test_hidden_stain_share_counts_only_stain_at_a_quarter_or_more():
    rgb = screen_over(np.ones((1, 4)))
    assert zoom_render.hidden_stain_share(rgb, np.array([[0.24, 0.24, 0.25, 0.0]])) == 1
    assert zoom_render.hidden_stain_share(rgb, np.zeros((1, 4))) == 0
    # A reviewer's reading of nearly gray: (227, 234, 255) is 28 apart, and that is the number the design's shares used.
    assert zoom_render.hidden_stain_share(np.array([[[227, 234, 255], [200, 234, 255]]], np.uint8), np.ones((1, 2))) == 0.5


def _dic_under_hoechst(folder, dic, hoechst, offset=(0, 0)):
    """A well of these two planes, both on the range 0 to 60000 until a test says otherwise."""
    stain = np.zeros((*dic.shape, 3), np.uint16)
    stain[..., 2] = hoechst
    tifffile.imwrite(folder / "dic.tif", dic)
    tifffile.imwrite(folder / "stain.tif", stain, photometric="rgb")
    files = (_placed(str(folder / "dic.tif"), "dic", "gray", 0, dic.shape, name="DIC"),
             _placed(str(folder / "stain.tif"), "s", "stain", 2, dic.shape, name="Hoechst"))
    S = place_group(new_figure(), PlacedGroup(files, {("s", "dic"): _ok(offset)}))
    _levels(S, GRAY_KEY, 0, 60000)
    _levels(S, "hoechst:stain:uint16", 0, 60000)
    return S


@pytest.fixture(scope="module")
def bright_dic_figure(tmp_path_factory):
    """A DIC at the top of its range under a Hoechst at the top of its own: Screen shows white, and hides the stain."""
    hoechst = np.zeros((40, 60), np.uint16)
    hoechst[10:30, 10:50] = 60000
    S = _dic_under_hoechst(tmp_path_factory.mktemp("bright"), np.full((40, 60), 60000, np.uint16), hoechst)
    _boxes(S, (False, False, 0), n_panels=1)
    S["export"]["panelH"] = 40
    return S


def test_the_hidden_share_of_a_panel_reaches_the_export_check(bright_dic_figure):
    """The key a panel gives must be the one figure_status takes, or the line would never come."""
    S = bright_dic_figure
    shares = zoom_render.hidden_shares(S, panels(S), reader)
    assert shares == {("w1", "hoechst:stain:uint16"): pytest.approx(1)}
    status = figure_status(S, hidden=shares)
    line = "Well 1: Up To 100% Of Hoechst Reads As White In A Merged Panel"
    assert status.check_lines[2] == line and line in status.notes and status.hidden_wells == ["w1"]


@pytest.fixture(scope="module")
def three_stains_on_bright_dic(tmp_path_factory):
    """Three stains of one structure on a bright DIC, as LaminB1's Blue, Green and Red are, with values that Stain On Top
    paints to gray: Red whole, then Green at half over it, then Blue at a third over both."""
    folder = tmp_path_factory.mktemp("three")
    dic = np.full((40, 60), 60000, np.uint16)
    tifffile.imwrite(folder / "dic.tif", dic)
    files, results = [_placed(str(folder / "dic.tif"), "dic", "gray", 0, dic.shape, name="DIC")], {}
    for plane, (name, value) in enumerate((("Red", 60000), ("Green", 30000), ("Blue", 20000))):
        stain = np.zeros((40, 60, 3), np.uint16)
        stain[10:30, 10:50, plane] = value
        tifffile.imwrite(folder / f"{name}.tif", stain, photometric="rgb")
        files.append(_placed(str(folder / f"{name}.tif"), name, "stain", plane, dic.shape, name=name))
        results[(name, "dic")] = _ok((0, 0))
    S = place_group(new_figure(), PlacedGroup(tuple(files), results))
    _boxes(S, (False, False, 0), n_panels=1)
    S["export"]["panelH"] = 40
    _levels(S, GRAY_KEY, 0, 60000)
    for name in ("red", "green", "blue"):
        _levels(S, f"{name}:stain:uint16", 0, 60000)
    return S


def test_stain_on_top_hides_nothing_and_says_nothing(bright_dic_figure, three_stains_on_bright_dic):
    """Not even where stains cover each other. Real LaminB1's three co-located stains each read 0 alone under Stain On Top and
    78 to 82% nearly gray together (measured 2026-11-04 on the real files, against 96 to 100% under Screen): that is one stain
    painted over another, which no blend offered would change and which Reads As White would misname, so under this blend
    there is no share and no line, and the figure's In Merged ticks are what says which stain is seen."""
    for figure in (bright_dic_figure, three_stains_on_bright_dic):
        S = dict(figure, blend="on_top")
        shares = zoom_render.hidden_shares(S, panels(S), reader)
        assert shares == {} and figure_status(S, hidden=shares).hidden_wells == []
    under_screen = zoom_render.hidden_shares(three_stains_on_bright_dic, panels(three_stains_on_bright_dic), reader)
    assert len(under_screen) == 3 and min(under_screen.values()) > 0.9


def test_a_white_stain_reads_white_because_it_is_white_and_that_hides_nothing(bright_dic_figure):
    S = zm._copy(bright_dic_figure)
    S["wells"][0]["channels"][1]["color"] = "White"
    assert zoom_render.hidden_shares(S, panels(S), reader) == {}


def test_only_a_merged_panel_can_hide_a_stain(bright_dic_figure):
    S = set_table(bright_dic_figure, show={MERGED: False, "hoechst:stain:uint16": True})
    assert zoom_render.hidden_shares(S, panels(S), reader) == {}


@pytest.mark.parametrize("box_x, largest", [(30, 1), (0, 0.5)], ids=["box on the bright half", "box on the dark half"])
def test_hidden_shares_say_the_largest_of_a_wells_merged_panels(tmp_path, box_x, largest):
    """A DIC dark on its left half and bright on its right, under a stain across both. The whole image hides 400 of 800 stain
    pixels. A box on the bright half hides all 400 of its own and raises the number, and one on the dark half hides none and
    cannot take the number below the whole image's. In either order, so that no panel wins by coming last."""
    dic = np.zeros((40, 60), np.uint16)
    dic[:, 30:] = 60000
    hoechst = np.zeros((40, 60), np.uint16)
    hoechst[10:30, 10:50] = 60000
    S = _dic_under_hoechst(tmp_path, dic, hoechst)
    S["nPanels"] = 2
    S["wells"][0]["chain"] = [{"x": 0, "y": 0, "w": 60, "h": 40}, {"x": box_x, "y": 0, "w": 30, "h": 40}]
    both = panels(S, 40)
    assert [(p["img"]["w"], p["img"]["h"]) for p in both] == [(60, 40), (30, 40)]
    assert zoom_render.hidden_shares(S, both, reader) == {("w1", "hoechst:stain:uint16"): pytest.approx(largest)}
    assert zoom_render.hidden_shares(S, both[::-1], reader) == {("w1", "hoechst:stain:uint16"): pytest.approx(largest)}
    assert zoom_render.hidden_shares(S, both[:1], reader) == {("w1", "hoechst:stain:uint16"): pytest.approx(0.5)}


def test_a_box_clipping_a_sliver_of_stain_states_no_share(tmp_path):
    """400 stain pixels on a dark DIC and 25 on a bright one. A box on those 25 hides all it shows, and enlarged they are 900
    panel pixels, but they are still 25 of the frame's, so it is the whole image's 25 of 425 that is said."""
    dic = np.zeros((60, 80), np.uint16)
    dic[:, 40:] = 60000
    hoechst = np.zeros((60, 80), np.uint16)
    hoechst[10:30, 5:25] = 60000
    hoechst[20:25, 50:55] = 60000
    S = _dic_under_hoechst(tmp_path, dic, hoechst)
    S["nPanels"] = 2
    S["wells"][0]["chain"] = [{"x": 0, "y": 0, "w": 80, "h": 60}, {"x": 48, "y": 18, "w": 10, "h": 10}]
    both = panels(S, 60)
    assert [(p["img"]["w"], p["img"]["h"]) for p in both] == [(80, 60), (60, 60)]
    assert zoom_render.hidden_shares(S, both, reader) == {("w1", "hoechst:stain:uint16"): pytest.approx(25 / 425)}


@pytest.mark.parametrize("hi, gamma, invert, offset, counted", [
    pytest.param(2000, 1, False, 0, True, id="v 0.5 on a tight range"),
    pytest.param(6000, 1, False, 0, False, id="v 0.17 on a wide range"),
    pytest.param(10000, 2.2, False, 0, True, id="v 0.1 at gamma 2.2 is 0.35"),
    pytest.param(10000, 1, True, 0, True, id="v 0.1 inverted is 0.9"),
    pytest.param(2500, 1, False, 0, True, id="v 0.4 all covered"),
    pytest.param(2500, 1, False, 1, False, id="v 0.4 half covered is 0.2"),
])
def test_the_value_it_judges_is_after_contrast_gamma_invert_and_coverage(tmp_path, hi, gamma, invert, offset, counted):
    """A stain of raw 1000 everywhere on a frame of 40 x 60 drawn at half size, so that a panel column is two of the frame's.
    The DIC is at the top of its range under the first alone, which reads white whatever the stain, and black elsewhere, where
    a stain that counts does not read gray. So whether that column counts is all down to the value: 20 hidden of 600, or none.
    An offset of 1 leaves it half over the file, as ``test_a_pixel_partly_over_a_file_is_its_value_times_the_share_it_covers``
    works out by hand."""
    dic = np.zeros((40, 60), np.uint16)
    dic[:, :2] = 60000
    S = _dic_under_hoechst(tmp_path, dic, 1000, (offset, 0))
    _boxes(S, (False, False, 0), n_panels=1)
    _levels(S, "hoechst:stain:uint16", 0, hi, gamma)
    S["shared"]["hoechst:stain:uint16"]["invert"] = invert
    half = panels(S, 20)
    assert (half[0]["img"]["w"], half[0]["img"]["h"]) == (30, 20)
    wanted = 20 / 600 if counted else 0
    assert zoom_render.hidden_shares(S, half, reader) == {("w1", "hoechst:stain:uint16"): pytest.approx(wanted)}


# --- what it lets through, and what it leaves alone -----------------------------------------------------------------

def test_a_file_cut_short_is_an_error_and_not_a_blank_picture(tmp_path):
    """The engine (Task 17) catches this and says the file is unavailable. Here the directory survives and the pixels run
    out, so it is tifffile's own error. ``test_zoom_sources`` holds the case that names the file, which is a lost directory."""
    path = tmp_path / "cut & short.tif"
    tifffile.imwrite(path, np.full((64, 64), 40000, np.uint16), bigtiff=True, tile=(32, 32))
    S = place_group(new_figure(), PlacedGroup((_placed(str(path), "c", "gray", 0, (64, 64), name="DIC"),)))
    size = path.stat().st_size
    with open(path, "r+b") as fh:
        fh.truncate(size // 3)
    st = path.stat()
    S["wells"][0]["channels"][0]["file"].update(size=st.st_size, mtime_ns=st.st_mtime_ns)
    with pytest.raises((ValueError, tifffile.TiffFileError)):
        panel_rgb(S, panels(S, 32)[0], zoom_sources.read_window)


def test_a_file_changed_since_it_was_placed_is_let_through(tmp_path):
    path = tmp_path / "dic.tif"
    tifffile.imwrite(path, np.full((64, 64), 40000, np.uint16))
    S = place_group(new_figure(), PlacedGroup((_placed(str(path), "c", "gray", 0, (64, 64), name="DIC"),)))
    tifffile.imwrite(path, np.full((64, 64), 40000, np.uint16), description="another save")
    os.utime(path, ns=(1, 1))
    with pytest.raises(zoom_sources.FileChanged):
        panel_rgb(S, panels(S, 32)[0], zoom_sources.read_window)


def test_the_panel_leaves_the_state_as_it_found_it(coord_fixture):
    S = figure_on(coord_fixture, orientation=(True, False, 270))
    before = zm._text(S)
    panel_rgb(S, _deep(S), reader)
    assert zm._text(S) == before


def test_none_of_them_pulls_in_qt_or_napari(tmp_path):
    """Run in a fresh process, and each one really used, since all three import what they need late."""
    code = ("import sys, numpy as np\n"
            "from raman.session import zoom_model as zm, zoom_render\n"
            "from raman.app.zoom_eval import register, truth\n"
            "from raman.imaging.zoom_sources import identity, read_window\n"
            "fx = truth.coord_fixture(sys.argv[1], (64, 96), {})\n"
            "c = fx.channels[truth.GRAY_X]; i = identity(c.path)\n"
            "f = zm.PlacedFile(path=c.path, size=i.size, mtime_ns=i.mtime_ns, sha256='a', kind='gray', plane=0, shape=c.shape,\n"
            "                  dtype='uint16', hists=[np.ones(65536)], value_range=(0, 65535))\n"
            "S = zm.place_group(zm.new_figure(), zm.PlacedGroup((f,)))\n"
            "rgb = zoom_render.panel_rgb(S, zm.panels(S, 32)[0], read_window)\n"
            "truth.decode(rgb, fx); register.check(rgb[..., 0], rgb[..., 1])\n"
            "print([m for m in ('napari', 'qtpy', 'PySide6', 'pyqtgraph') if m in sys.modules])")
    src = os.path.abspath(os.path.join(os.path.dirname(zoom_render.__file__), "..", ".."))
    out = subprocess.run([sys.executable, "-B", "-c", code, str(tmp_path)], capture_output=True, text=True,
                         env=dict(os.environ, PYTHONPATH=src), check=True)
    assert out.stdout.strip() == "[]"


@pytest.mark.parametrize("rot", [0, 90])
def test_a_panels_reads_are_what_it_then_asks_for(coord_fixture, rot):
    """A refine reads these ahead of time and a preview caches by them, so a read that differed from the one the panel
    asks for would never be found, and the panel would stay on the pyramid for good."""
    S = figure_on(coord_fixture, (True, False, rot))
    asked = []

    def recording(identity, plane, x, y, w, h, *, out_w, out_h, interp="bilinear"):
        asked.append(zoom_render.PanelRead(identity, plane, x, y, w, h, out_w, out_h, interp))
        return reader(identity, plane, x, y, w, h, out_w=out_w, out_h=out_h, interp=interp)

    for panel in zm.panels(S, 64):
        asked.clear()
        panel_rgb(S, panel, recording)
        assert asked and asked == zoom_render.panel_reads(S, panel)
