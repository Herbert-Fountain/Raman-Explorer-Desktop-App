"""The Merged blends: the float formula is the definition, and the route every panel is drawn through is held to it.

The panels here are shaped like the real files rather than taken from them, because a test may not need E:. What
they keep is what breaks a fast route: a stain that is nearly all exact zero with the rest up to saturation, a DIC
with stitching padding and a clipped rim, area-averaged values that are not whole numbers, and windows narrow enough
that rounding a raw value to a whole count would move the picture.
"""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from raman.core import channel_merge as cm
from raman.imaging.zoom_sources import orient

BLUE, GREEN, RED = (40 / 255, 90 / 255, 1.0), (0.0, 220 / 255, 0.0), (1.0, 40 / 255, 40 / 255)
SHAPE = (240, 320)
#: flip_h, flip_v, clockwise. After a plain quarter turn, every turn a saved well has (design section 6).
TURNS = {"rot 90": (False, False, 90), "flip_h + 270": (True, False, 270), "flip_v + 90": (False, True, 90),
         "flip_h + 90": (True, False, 90)}


def _dic(rng, shape):
    y, x = np.indices(shape, dtype=np.float64)
    a = 36000 + 5000 * np.sin(x / 17) * np.cos(y / 23) + rng.normal(0, 2500, shape)
    a[:, :6] = 0                     # stitching padding
    a[:12, -40:] = 65535             # a clipped rim
    return np.clip(a, 0, 65535)


def _nuclei(rng, shape, count, radius):
    """Exact zero but for a few spots, whose values run from low counts up past saturation."""
    a = np.zeros(shape)
    reach = int(2.5 * radius)
    for cy, cx in zip(rng.integers(0, shape[0], count), rng.integers(0, shape[1], count)):
        y, x = np.ogrid[max(cy - reach, 0):min(cy + reach, shape[0]), max(cx - reach, 0):min(cx + reach, shape[1])]
        spot = 90000 * np.exp(-((y - cy) ** 2 + (x - cx) ** 2) / (2 * radius ** 2))
        window = a[y.min():y.max() + 1, x.min():x.max() + 1]
        np.maximum(window, np.where(spot < 3, 0, spot), out=window)
    return np.clip(a, 0, 65535)


def _channel(raw, lo, hi, color=None, gamma=1.0, coverage=None, invert=False):
    return {"raw": raw, "lo": lo, "hi": hi, "gamma": gamma, "color": color, "coverage": coverage, "invert": invert}


def _panels(kind):
    """``(channels, gray_key, stain_keys)`` for one way the real data arrives."""
    rng = np.random.default_rng(7)
    # Float32 area averages: read at twice the size and reduced, as a reader does, so values are not whole counts.
    big = (SHAPE[0] * 2, SHAPE[1] * 2)
    full_size = _dic(rng, big), _nuclei(rng, big, 99, 9), _nuclei(rng, big, 195, 7), _nuclei(rng, big, 51, 5)
    d, a, b, c = ((p[::2, ::2] + p[1::2, ::2] + p[::2, 1::2] + p[1::2, 1::2]).astype(np.float32) / 4 for p in full_size)
    keys = ["a", "b", "c"]
    if kind == "uint16 files":
        d, a, b, c = (p.astype(np.uint16) for p in (d, a, b, c))
        return {"g": _channel(d, 14254, 53304), "a": _channel(a, 6, 65535, BLUE),
                "b": _channel(b, 1, 40000, GREEN), "c": _channel(c, 100, 30000, RED)}, "g", keys
    if kind == "float32 averages with gamma":
        return {"g": _channel(d, 14254.5, 53304, gamma=1.3), "a": _channel(a, 6, 65535, BLUE, gamma=1.7),
                "b": _channel(b, 1, 40000, GREEN, gamma=1.7), "c": _channel(c, 100, 30000, RED, gamma=0.8)}, "g", keys
    if kind == "float32 in a narrow window":
        return {"g": _channel(d, 36000, 36020, gamma=2.2), "a": _channel(a, 30, 50, BLUE, gamma=5.0),
                "b": _channel(b, 3.25, 3.75, GREEN), "c": _channel(c, 500, 510, RED, gamma=0.1)}, "g", keys
    if kind == "uint8 beside uint16":
        return {"g": _channel((d / 257).astype(np.uint8), 20, 230), "a": _channel(a.astype(np.uint16), 6, 65535, BLUE),
                "b": _channel((b / 257).astype(np.uint8), 1, 200, GREEN),
                "c": _channel(c.astype(np.uint16), 100, 30000, RED)}, "g", keys
    if kind == "inverted gray hanging off its file":
        off = np.ones(SHAPE, np.float32)
        off[:, :30] = 0
        off[:, 30] = 0.25
        partly = np.ones(SHAPE, np.float32)
        partly[-20:] = 0.5
        return {"g": _channel(d, 14254, 53304, gamma=1.7, coverage=off, invert=True),
                "a": _channel(a, 6, 65535, BLUE, coverage=off), "b": _channel(b, 1, 40000, GREEN, coverage=partly),
                "c": _channel(c, 100, 30000, RED)}, "g", keys
    if kind == "finished overlay, one pure color per plane, gray off":
        return {"a": _channel(a, 6, 65535, (1.0, 0.0, 0.0)), "b": _channel(b, 1, 40000, (0.0, 1.0, 0.0)),
                "c": _channel(d, 14254, 53304, (0.0, 0.0, 1.0))}, None, keys
    raise AssertionError(kind)


KINDS = ["uint16 files", "float32 averages with gamma", "float32 in a narrow window", "uint8 beside uint16",
         "inverted gray hanging off its file", "finished overlay, one pure color per plane, gray off"]
#: Every kind under Screen. The other blends share its contrast, so they need only the kinds where their steps differ.
CASES = [(k, "screen") for k in KINDS] + [(k, b) for b in ("brightest", "on_top") for k in (
    "float32 averages with gamma", "inverted gray hanging off its file",
    "finished overlay, one pure color per plane, gray off")]


def _set_all(merger, channels):
    for key, ch in channels.items():
        merger.set_channel(key, ch["raw"], ch["lo"], ch["hi"], ch["gamma"], ch["color"], ch["coverage"],
                           invert=ch["invert"])
    return merger


def _value(ch):
    """A channel's ``v`` by contract section 14, written out here so the fast route is not checked against itself."""
    t = np.clip((ch["raw"].astype(np.float64) - ch["lo"]) / max(1e-30, ch["hi"] - ch["lo"]), 0, 1) ** (1 / ch["gamma"])
    t = 1 - t if ch["invert"] else t
    return t if ch["coverage"] is None else t * ch["coverage"]


def m_fast(p):
    return _set_all(cm.Merger(), p.channels).compose(p.blend, p.gray_key, p.stain_keys)


def m_float(p):
    gray = None if p.gray_key is None else _value(p.channels[p.gray_key])
    return cm.merge_float(gray, [(_value(p.channels[k]), p.channels[k]["color"]) for k in p.stain_keys], p.blend)


@pytest.fixture(params=CASES, ids=lambda kb: f"{kb[0]}-{kb[1]}")
def real_like_panels(request):
    kind, blend = request.param
    channels, gray_key, stain_keys = _panels(kind)
    return SimpleNamespace(channels=channels, gray_key=gray_key, stain_keys=stain_keys, blend=blend)


@pytest.fixture
def two_stains():
    rng = np.random.default_rng(3)
    return [(rng.random((64, 64)), BLUE), (rng.random((64, 64)), RED)]


@pytest.fixture(scope="module")
def overlapping_megapixel():
    """Large and dense on purpose: two orders of a float32 product round differently only where three or more channels
    overlap, and then on a few samples in a million."""
    rng = np.random.default_rng(11)
    d, a, b, c = (rng.random((1000, 1000), dtype=np.float32) * 60000 for _ in range(4))
    return {"g": _channel(d, 5000, 56000), "a": _channel(a, 100, 40000, BLUE, gamma=1.5),
            "b": _channel(b, 100, 50000, GREEN), "c": _channel(c, 100, 30000, RED)}, "g", ["a", "b", "c"]


def test_screen_reproduces_keyence_formula_exactly():
    g = np.array([[0.5]]); v = np.array([[0.5]])
    out = cm.merge_float(g, [(v, (0, 0, 1))], "screen")
    assert out[0, 0].tolist() == pytest.approx([0.5, 0.5, 0.75])


@pytest.mark.parametrize("blend", ["screen", "brightest"])
def test_screen_and_brightest_do_not_depend_on_stain_order(two_stains, blend):
    a = cm.merge_float(None, two_stains, blend)
    b = cm.merge_float(None, two_stains[::-1], blend)
    assert np.array_equal(a, b)


def test_on_top_order_is_channel_order(two_stains):
    assert not np.array_equal(cm.merge_float(None, two_stains, "on_top"),
                              cm.merge_float(None, two_stains[::-1], "on_top"))


def test_brightest_and_on_top_follow_their_formulas():
    g, v = np.array([[0.5]]), np.array([[0.75]])
    assert cm.merge_float(g, [(v, (1, 0, 0.5))], "brightest")[0, 0].tolist() == [0.75, 0.5, 0.5]
    assert cm.merge_float(g, [(v, (1, 0, 0.5))], "on_top")[0, 0].tolist() == [0.875, 0.125, 0.5]


@pytest.mark.parametrize("blend", cm.BLENDS)
def test_zero_coverage_contributes_nothing(blend):
    rng = np.random.default_rng(5)
    gray = rng.random((40, 60), dtype=np.float32) * 0.8
    stain = rng.random((40, 60), dtype=np.float32)
    m = cm.Merger(); m.set_channel("g", gray, 0, 1, 1, None, None)
    m.set_channel("s", stain, 0, 1, 1, (0, 0, 1), np.zeros_like(stain))
    assert np.array_equal(m.compose(blend, "g", ["s"]), m.compose(blend, "g", []))
    # The same stain covered is seen, so the line above is not passing on a stain that was never there.
    m.set_channel("s", stain, 0, 1, 1, (0, 0, 1), None)
    assert not np.array_equal(m.compose(blend, "g", ["s"]), m.compose(blend, "g", []))


def test_fast_route_is_within_one_level_of_float(real_like_panels):
    assert np.abs(m_fast(real_like_panels).astype(int) - np.rint(m_float(real_like_panels) * 255)).max() <= 1


@pytest.mark.parametrize("keys", [["c", "a", "b"], ["c", "b", "a"]])
def test_stain_on_top_stacks_in_the_order_asked(keys):
    """Asked out of key order: Screen's sort must not reach this blend, or a figure's stacking follows key names."""
    channels, gray_key, _ = _panels("float32 averages with gamma")
    p = SimpleNamespace(channels=channels, gray_key=gray_key, stain_keys=keys, blend="on_top")
    assert np.abs(m_fast(p).astype(int) - np.rint(m_float(p) * 255)).max() <= 1


@pytest.mark.parametrize("blend", cm.BLENDS)
def test_a_used_merger_gives_the_bytes_of_a_fresh_one(blend):
    """Whatever a Merger kept for a drag, what it draws is what an export's new Merger draws from the same inputs."""
    channels, gray_key, keys = _panels("float32 averages with gamma")
    merger = _set_all(cm.Merger(), channels)

    def check():
        for _ in range(3):
            fresh = _set_all(cm.Merger(), channels).compose(blend, gray_key, keys)
            assert np.array_equal(_set_all(merger, channels).compose(blend, gray_key, keys), fresh)

    check()
    for key, change in (("a", {"hi": 30000}), ("a", {"hi": 20000}), ("b", {"lo": 500}), ("g", {"hi": 40000}),
                        ("c", {"gamma": 1.0}), ("g", {"invert": True}), ("a", {"color": GREEN}),
                        ("b", {"raw": channels["b"]["raw"][::-1].copy()}),
                        ("c", {"coverage": np.full(SHAPE, 0.5, np.float32)}), ("c", {"coverage": None})):
        channels[key].update(change)
        check()
    keys = ["a", "c"]
    check()
    gray_key = None
    check()


def test_a_contrast_tick_gives_the_bytes_of_a_fresh_compose(overlapping_megapixel):
    """A drag cannot leave a preview one level off an export. A cached product of the other channels does that, on a
    handful of pixels, and the preview and export are later compared with a limit of 0."""
    channels, gray_key, keys = overlapping_megapixel
    merger = _set_all(cm.Merger(), channels)
    merger.compose("screen", gray_key, keys)
    merger.compose("screen", gray_key, keys)
    ticked = {k: dict(ch) for k, ch in channels.items()}
    ticked["b"]["hi"] = 25000
    _set_all(merger, ticked)
    assert np.array_equal(merger.compose("screen", gray_key, keys),
                          _set_all(cm.Merger(), ticked).compose("screen", gray_key, keys))


@pytest.mark.parametrize("blend", ["screen", "brightest"])
def test_the_fast_route_does_not_depend_on_stain_order_either(overlapping_megapixel, blend):
    channels, gray_key, keys = overlapping_megapixel
    merger = _set_all(cm.Merger(), channels)
    assert np.array_equal(merger.compose(blend, gray_key, keys), merger.compose(blend, gray_key, keys[::-1]))


@pytest.mark.parametrize("blend", cm.BLENDS)
@pytest.mark.parametrize("supply", [lambda a: a, lambda a: orient(a, False, False, 0),
                                    lambda a: orient(a, True, False, 270)],
                         ids=["the same array", "a new view each tick", "a new turned view each tick"])
def test_a_tick_computes_only_the_channel_that_changed(monkeypatch, supply, blend):
    """``orient`` makes a new view on every call, turned or not. Taken for new pixels, every channel is computed again
    on every tick of a drag: the bytes stay right, so nothing else notices that the drag got slow."""
    channels, gray_key, keys = _panels("inverted gray hanging off its file")
    merger = cm.Merger()

    def tick(hi):
        channels["a"]["hi"] = hi
        _set_all(merger, {k: {**ch, "raw": supply(ch["raw"]),
                              "coverage": None if ch["coverage"] is None else supply(ch["coverage"])}
                          for k, ch in channels.items()})
        merger.compose(blend, gray_key, keys)

    tick(65535)
    tick(65535)                  # a compose that finds a channel unchanged is the one that keeps it
    contrasts, weighted = [], []
    contrast, add_weighted = cm._contrast, cv2.addWeighted
    monkeypatch.setattr(cm, "_contrast",
                        lambda raw, lo, hi, *rest: contrasts.append(hi) or contrast(raw, lo, hi, *rest))
    monkeypatch.setattr(cv2, "addWeighted", lambda *args: weighted.append(1) or add_weighted(*args))
    tick(30000)
    assert contrasts == [30000.0]
    if blend == "screen":        # the other channels' factors are kept too, so only BLUE's values are made
        assert len(weighted) == len(set(BLUE))


@pytest.mark.parametrize("blend", cm.BLENDS)
def test_a_kept_channel_is_computed_once_for_the_rows_of_a_panel(monkeypatch, blend):
    """One channel drawn in two rows of a panel, as a stain's own row and Merged are. ``keep`` must save the second
    computation and change no byte."""
    channels, gray_key, keys = _panels("float32 averages with gamma")
    merger = cm.Merger()
    for key, ch in channels.items():
        merger.set_channel(key, ch["raw"], ch["lo"], ch["hi"], ch["gamma"], ch["color"], ch["coverage"],
                           invert=ch["invert"], keep=True)
    contrasts = []
    contrast = cm._contrast
    monkeypatch.setattr(cm, "_contrast", lambda raw, lo, hi, *rest: contrasts.append(hi) or contrast(raw, lo, hi, *rest))
    alone = merger.compose(blend, None, keys[:1])
    merged = merger.compose(blend, gray_key, keys)
    assert len(contrasts) == len(keys) + 1
    monkeypatch.setattr(cm, "_contrast", contrast)
    assert np.array_equal(alone, _set_all(cm.Merger(), channels).compose(blend, None, keys[:1]))
    assert np.array_equal(merged, _set_all(cm.Merger(), channels).compose(blend, gray_key, keys))


@pytest.mark.parametrize("blend", cm.BLENDS)
@pytest.mark.parametrize("gamma", [0.1, 1.5, 5])
def test_gamma_over_exact_zero_adds_nothing(blend, gamma):
    """Hoechst is 99% exact zero, and those pixels go through cv2.pow lifted off zero because it is 7 times as fast. They
    still have to read as nothing, at every gamma the tool allows and over every gray level."""
    gray = np.repeat(np.arange(256, dtype=np.float32)[None] / 255, 40, axis=0)
    m = cm.Merger()
    m.set_channel("g", gray, 0, 1, 1, None, None)
    m.set_channel("s", np.zeros_like(gray), 0, 1, gamma, (1.0, 1.0, 1.0), None)
    assert np.array_equal(m.compose(blend, "g", ["s"]), m.compose(blend, "g", []))


@pytest.mark.parametrize("other_view", [np.transpose, lambda a: a[:20]],
                         ids=["turned in place", "cropped at its corner"])
def test_another_view_of_the_same_buffer_is_a_change(other_view):
    """What was kept is found by buffer, so a view starting at the same pixel must not be taken for the same picture."""
    raw = np.random.default_rng(4).random((30, 30), dtype=np.float32)

    def set_on(merger, plane):
        merger.set_channel("g", plane, 0, 1, 1, None, None)
        return merger.compose("screen", "g", [])

    used = cm.Merger()
    set_on(used, raw)
    set_on(used, raw)
    assert np.array_equal(set_on(used, other_view(raw)), set_on(cm.Merger(), other_view(raw)))


@pytest.mark.parametrize("blend", cm.BLENDS)
def test_8_bit_output_rounds_rather_than_truncates(blend):
    """Within 1 level would let a truncating cast through, and that darkens half of all pixels (contract section 11)."""
    m = cm.Merger(); m.set_channel("g", np.array([[0.6, 1.6, 253.6]], np.float32), 0, 255, 1, None, None)
    assert m.compose(blend, "g", [])[0, :, 0].tolist() == [1, 2, 254]


@pytest.mark.parametrize("blend", cm.BLENDS)
def test_nan_in_a_float_file_contributes_nothing(blend):
    gray = np.full((2, 8), 0.4, np.float32)         # fewer rows than threads, too: gamma is done by rows
    stain = np.full((2, 8), np.nan, np.float32)
    m = cm.Merger(); m.set_channel("g", gray, 0, 1, 1, None, None)
    m.set_channel("s", stain, 0, 1, 1.5, (0, 0, 1), None)
    assert np.array_equal(m.compose(blend, "g", ["s"]), m.compose(blend, "g", []))


@pytest.mark.parametrize("blend", cm.BLENDS)
@pytest.mark.parametrize("turn", TURNS.values(), ids=TURNS.keys())
def test_a_turned_view_with_gamma_draws_what_its_copy_draws(turn, blend):
    """A quarter turn is a view transposed in memory, and cv2.pow cannot write into that layout. Values and coverage are
    turned before blending (design section 7.5), so a turned well with gamma would raise, in preview and export."""
    g, s, c = (np.random.default_rng(seed).random((30, 40), dtype=np.float32) for seed in (2, 3, 4))

    def draw(view):
        m = cm.Merger()
        m.set_channel("g", view(g), 0.02, 0.8, 1.5, None, None)
        m.set_channel("s", view(s), 0.02, 0.7, 1.5, BLUE, view(c))
        return m.compose(blend, "g", ["s"])

    assert np.array_equal(draw(lambda a: orient(a, *turn)), draw(lambda a: orient(a, *turn).copy(order="C")))


@pytest.mark.parametrize("lo, hi", [(10, 10), (10, 9)])
def test_a_collapsed_range_is_a_step_as_in_the_tool(lo, hi):
    """Contract section 14 divides by ``max(1e-30, hi - lo)``: not a NaN, and not a stain gone."""
    m = cm.Merger(); m.set_channel("g", np.array([[9, 10, 11]], np.uint16), lo, hi, 1, None, None)
    assert m.compose("screen", "g", [])[0, :, 0].tolist() == [0, 0, 255]


def test_nothing_ticked_is_black_at_the_channels_size():
    m = cm.Merger(); m.set_channel("g", np.ones((4, 6), np.uint16), 0, 1, 1, None, None)
    out = m.compose("screen", None, [])
    assert out.dtype == np.uint8 and out.shape == (4, 6, 3) and out.max() == 0


@pytest.mark.parametrize("blend", cm.BLENDS)
def test_a_stain_with_no_color_shows_in_every_plane(blend):
    """A gray channel ticked as a stain is white, so it stays visible: this module is never why a stain vanishes."""
    m = cm.Merger(); m.set_channel("s", np.full((4, 4), 0.5, np.float32), 0, 1, 1, None, None)
    assert m.compose(blend, None, ["s"]).min() >= 127


def _merger_with_gray():
    m = cm.Merger(); m.set_channel("g", np.ones((4, 4), np.float32), 0, 1, 1, None, None)
    return m


@pytest.mark.parametrize("error, act", [
    (KeyError, lambda: _merger_with_gray().compose("screen", "g", ["never set"])),
    (KeyError, lambda: _merger_with_gray().compose("screen", "never set", [])),
    (ValueError, lambda: _merger_with_gray().compose("multiply", "g", [])),
    (ValueError, lambda: cm.merge_float(np.ones((1, 1)), [], "multiply")),
    (ValueError, lambda: cm.merge_float(None, [], "screen")),
    (ValueError, lambda: cm.Merger().compose("screen", None, [])),
    # The app's FL_COLORS are 0 to 255: taken as they are, Screen comes out garbage rather than failing.
    (ValueError, lambda: _merger_with_gray().set_channel("s", np.ones((4, 4)), 0, 1, 1, (40, 90, 255), None)),
    (ValueError, lambda: _merger_with_gray().set_channel("s", np.ones((4, 4)), 0, 1, 0, (0, 0, 1), None)),
    (ValueError, lambda: _merger_with_gray().set_channel("s", np.ones((4, 4, 3)), 0, 1, 1, (0, 0, 1), None)),
], ids=["unknown stain", "unknown gray", "unknown blend", "unknown blend in the definition", "no shape in the definition",
        "no shape", "color on 0 to 255", "gamma of 0", "three-plane raw"])
def test_what_would_lose_a_stain_quietly_is_refused(error, act):
    with pytest.raises(error):
        act()
