"""Tests for image_scale — deriving real µm/pixel from embedded metadata (BioTek Gen5) or the objective.

The numbers are the operator's actual Cytation-7 files: a 20× tile is 695 µm / 1992 px = 0.349 µm/px,
and the same field stitched + exported at half resolution reads 13302 µm / 19063 px = 0.698 µm/px — the
division against each image's OWN pixel count is what makes the result downsample-proof."""
import pytest

from raman.imaging import image_scale as isc

_BIOTEK = ('<?xml version="1.0"?><BTIImageMetaData Version="30">'
           '<DisplayedObjectiveSize>20x</DisplayedObjectiveSize>'
           '<NumericalAperture>0.45</NumericalAperture><Binning>None</Binning>'
           '<PixelWidth>1992</PixelWidth><PixelHeight>1992</PixelHeight>'
           '<ImageWidthMicrons>695</ImageWidthMicrons>'
           '<ImageHeightMicrons>695</ImageHeightMicrons></BTIImageMetaData>')


def test_scale_from_biotek_tile():
    r = isc.scale_from_biotek(_BIOTEK, 1992, 1992)
    assert abs(r["um_per_px"] - 695.0 / 1992.0) < 1e-9        # 0.3489 µm/px
    assert r["objective"] == "20x" and r["na"] == 0.45 and r["source"] == "biotek_metadata"


def test_scale_from_biotek_is_downsample_proof():
    # SAME physical field, but the loaded image has half the pixels (a downsampled export) → 2× µm/px.
    r = isc.scale_from_biotek(_BIOTEK, 996, 996)
    assert abs(r["um_per_px"] - 695.0 / 996.0) < 1e-9


def test_scale_from_biotek_matches_the_real_stitched_montage():
    xml = ("<BTIImageMetaData><ImageWidthMicrons>13302</ImageWidthMicrons>"
           "<ImageHeightMicrons>13285</ImageHeightMicrons></BTIImageMetaData>")
    r = isc.scale_from_biotek(xml, 19063, 19039)
    assert abs(r["um_per_px"] - 0.69779) < 1e-4


def test_scale_from_biotek_rejects_non_biotek_or_missing_field():
    assert isc.scale_from_biotek("<Foo><ImageWidthMicrons>695</ImageWidthMicrons></Foo>", 1992) is None
    assert isc.scale_from_biotek(None, 1992) is None
    assert isc.scale_from_biotek(_BIOTEK, 0) is None          # no usable pixel width


def test_keyence_table_and_modifiers():
    assert abs(isc.keyence_um_per_px(20) - 0.37744) < 1e-4
    assert abs(isc.keyence_um_per_px(4) - 1.88721) < 1e-4
    assert abs(isc.keyence_um_per_px(10) - 0.75488) < 1e-4
    assert abs(isc.keyence_um_per_px(40) - 0.18872) < 1e-4
    assert abs(isc.keyence_um_per_px(20, binning=3) - 1.13232) < 1e-4   # 20× at 3×3 binning
    assert abs(isc.keyence_um_per_px(20, downsample=4.51) - 0.37744 * 4.51) < 1e-3
    with pytest.raises(ValueError):
        isc.keyence_um_per_px(0)


# --- measurement_scale: which µm/px a MEASUREMENT may use, and where it came from -------------------
#
# The split these pin: `um_per_px` is the REGISTRATION scale (paired landmarks) and four export
# interlocks read it as "is this mount registered"; `image_um_per_px` is the image's OWN scale (file
# metadata or the objective pick), which a re-mount does not invalidate because unmounting a slide does
# not change how big a pixel is. measurement_scale is the only thing that may merge them, and only for
# quantities that need a scale rather than a stage position.

def test_measurement_scale_is_absent_when_nothing_supplied_one():
    # (None, None) is what makes a cell area report honest px² instead of µm² at a guessed scale.
    assert isc.measurement_scale({}) == (None, None)
    assert isc.measurement_scale({"um_per_px": None, "image_um_per_px": None}) == (None, None)
    assert isc.measurement_scale(None) == (None, None)


def test_measurement_scale_uses_the_images_own_metadata_without_any_landmarks():
    # The whole point of the change: a file that knows its own micron scale can measure a cell area
    # even though nothing has been registered to the stage.
    v, src = isc.measurement_scale({"image_um_per_px": 0.5109,
                                    "image_um_per_px_source": isc.SCALE_SOURCE_METADATA})
    assert v == pytest.approx(0.5109) and src == "image_metadata"


def test_measurement_scale_uses_the_objective_pick():
    v, src = isc.measurement_scale({"image_um_per_px": isc.keyence_um_per_px(20),
                                    "image_um_per_px_source": isc.SCALE_SOURCE_OBJECTIVE})
    assert v == pytest.approx(0.37744, abs=1e-4) and src == "objective"


def test_the_landmark_fit_wins_over_the_images_own_scale():
    # Not because a fit is the more accurate scale (it may not be) but because it is the operator's
    # in-place measurement, and silently overriding it would substitute this code's assumption.
    v, src = isc.measurement_scale({"um_per_px": 0.62, "image_um_per_px": 0.5109,
                                    "image_um_per_px_source": isc.SCALE_SOURCE_METADATA})
    assert v == pytest.approx(0.62) and src == "landmark_fit"


def test_measurement_scale_refuses_a_non_positive_or_unparseable_scale():
    # A zero/negative/NaN/infinite scale must read as ABSENT, not propagate into an area (÷0, or a NaN
    # or infinite µm² column that silently poisons every downstream statistic). Infinity is here
    # because it passes "> 0": this is the ONE preference rule, asked by the live app and by
    # well_gate's stored records alike, so a scale it lets through reaches a published area.
    for bad in (0.0, -1.0, float("nan"), float("inf"), float("-inf"), "twenty", None, object()):
        assert isc.measurement_scale({"image_um_per_px": bad}) == (None, None), bad
    # A junk FIT does not mask a good image scale — falling through is better than reporting px².
    assert isc.measurement_scale({"um_per_px": 0.0, "image_um_per_px": 0.5})[0] == pytest.approx(0.5)
    assert isc.measurement_scale({"um_per_px": float("inf"),
                                  "image_um_per_px": 0.5})[0] == pytest.approx(0.5)


def test_an_unrecorded_provenance_is_reported_as_unknown_not_invented():
    # Naming an unrecorded origin "image_metadata" because that is the usual one would manufacture
    # exactly the provenance this split exists to protect. A value with source None is still
    # unambiguous: (None, None) is the only "no scale" answer.
    assert isc.measurement_scale({"image_um_per_px": 0.5}) == (0.5, None)


def test_the_shipped_default_is_not_a_source():
    # 0.363 is a placeholder (a scale bar drawn from it was withdrawn on 2026-07-29). It must never
    # appear as a provenance tag, or a measurement could claim it as evidence.
    assert isc.PIXEL_SIZE_DEFAULT_UM not in (
        isc.SCALE_SOURCE_FIT, isc.SCALE_SOURCE_METADATA, isc.SCALE_SOURCE_OBJECTIVE)
    assert isc.measurement_scale({}) == (None, None)   # never falls back to the default


# ---- what a size in µm may be converted at ---------------------------------------------------------

@pytest.mark.parametrize("source", [isc.SCALE_SOURCE_METADATA, isc.SCALE_SOURCE_OBJECTIVE,
                                    isc.SCALE_SOURCE_WELL_GEOMETRY])
def test_named_scale_takes_an_image_scale_that_names_its_origin(source):
    state = {"image_um_per_px": 0.7, "image_um_per_px_source": source}
    assert isc.named_scale(state) == pytest.approx(0.7)
    assert isc.no_named_scale_reason(state) is None


@pytest.mark.parametrize("state", [{"um_per_px": 1.37}, {"fit_um_per_px": 1.37},
                                   {isc.CAPTURE_FIT_KEY: 1.37}])
def test_named_scale_takes_any_landmark_fit(state):
    assert isc.named_scale(state) == pytest.approx(1.37)
    assert isc.no_named_scale_reason(state) is None


@pytest.mark.parametrize("state", [None, {}, {"image_um_per_px": None}, {"image_um_per_px": 0.0}])
def test_named_scale_is_none_with_no_scale_and_says_so(state):
    assert isc.named_scale(state) is None
    assert "no pixel size" in isc.no_named_scale_reason(state)


@pytest.mark.parametrize("source", [None, "", "a source nobody defined"])
def test_named_scale_refuses_a_number_whose_origin_is_unknown(source):
    state = {"image_um_per_px": 0.7, "image_um_per_px_source": source}
    assert isc.named_scale(state) is None
    said = isc.no_named_scale_reason(state)
    assert "0.7000" in said and "where it came from" in said, said


# ---- a fourth source: the wells on the slide are a RULER -----------------------------------------

def test_a_moulded_well_diameter_over_its_measured_one_is_a_scale():
    """Both real well slides carry no scale at all, and the objective formula is WRONG on them (0.755
    µm/px where the wells imply ~0.93 — measured, see the notebook). What the slide does carry is
    eighteen 6 mm wells, fitted to ~1.6%, so the moulded size over the measured diameter IS a scale."""
    # 6.00 mm moulded over the real 18-well slide's mean fitted diameter, which is 6,557.0 px — the
    # measurement is recorded once, in the 2026-09-20 detector entry, and cited here rather than
    # restated. (6,560 px is one well's row label from an older entry, not the mean.)
    assert isc.well_geometry_um_per_px(6.0, 6557.0) == pytest.approx(0.915053, abs=1e-6)
    # Exactly inverse in the diameter: the second real slide's wells are about half as many pixels
    # across, so its pixels are about twice the size (culture_array_9_20 — no scale tag either).
    assert isc.well_geometry_um_per_px(6.0, 3072.0) == pytest.approx(1.953125, abs=1e-9)


def test_a_well_scale_refuses_an_impossible_well_or_an_impossible_fit():
    """Refused, not returned as inf or 0: this number multiplies every cell area on the slide, so a
    typo in the well size has to stop here rather than scale a published area."""
    for mm, px in ((0.0, 6560.0), (-6.0, 6560.0), (6.0, 0.0), (6.0, -10.0),
                   (6.0, float("nan")), (float("inf"), 6560.0), ("six", 6560.0)):
        with pytest.raises(ValueError, match="well"):
            isc.well_geometry_um_per_px(mm, px)


def test_a_derived_well_scale_is_a_MEASUREMENT_scale_and_never_the_registration():
    """It goes in ``image_um_per_px`` under its own provenance. Written into ``um_per_px`` it would
    satisfy the four export interlocks that read that field as "is this mount registered" — a
    registration claimed from a well size typed into a spin box."""
    v, src = isc.measurement_scale({"image_um_per_px": 0.914634,
                                    "image_um_per_px_source": isc.SCALE_SOURCE_WELL_GEOMETRY})
    assert v == pytest.approx(0.914634) and src == "well_geometry"
    # The landmark fit still wins, because it is the operator's own in-place measurement: the wells
    # give a scale, not a registration, and this codebase keeps the two apart.
    assert isc.measurement_scale({"um_per_px": 0.933, "image_um_per_px": 0.914634,
                                  "image_um_per_px_source": isc.SCALE_SOURCE_WELL_GEOMETRY}) \
        == (0.933, isc.SCALE_SOURCE_FIT)


def test_every_scale_source_tag_is_distinct():
    """Four sources, four names. Two tags that collided would report one origin for the other's
    number, which is the whole content of the 2026-07-29 withdrawal."""
    tags = (isc.SCALE_SOURCE_FIT, isc.SCALE_SOURCE_METADATA, isc.SCALE_SOURCE_OBJECTIVE,
            isc.SCALE_SOURCE_WELL_GEOMETRY)
    assert len(set(tags)) == len(tags)
    assert isc.PIXEL_SIZE_DEFAULT_UM not in tags      # the placeholder is never a provenance


@pytest.mark.parametrize("source", [isc.SCALE_SOURCE_METADATA, isc.SCALE_SOURCE_OBJECTIVE,
                                    isc.SCALE_SOURCE_WELL_GEOMETRY])
def test_scale_bar_refusal_lets_a_named_image_scale_draw(source):
    assert isc.scale_bar_refusal({"image_um_per_px": 0.7, "image_um_per_px_source": source}) is None


@pytest.mark.parametrize("state", [{"um_per_px": 1.37}, {"fit_um_per_px": 1.37},
                                   {isc.CAPTURE_FIT_KEY: 1.37}])
def test_scale_bar_refusal_lets_any_landmark_fit_draw(state):
    assert isc.scale_bar_refusal(state) is None


@pytest.mark.parametrize("state", [
    None, {},
    {"image_um_per_px": None, "image_um_per_px_source": None},
    {"image_um_per_px": float("nan"), "image_um_per_px_source": isc.SCALE_SOURCE_OBJECTIVE},
    {"image_um_per_px": 0.0, "image_um_per_px_source": isc.SCALE_SOURCE_OBJECTIVE},
    {"pixel_size_um": 0.363},                      # the manifest's copy of the hidden widget is no scale
])
def test_scale_bar_refusal_says_so_when_there_is_no_scale(state):
    assert "no pixel size" in isc.scale_bar_refusal(state)


@pytest.mark.parametrize("source", [None, "", "a_source_nobody_defined"])
def test_scale_bar_refusal_names_the_number_when_its_origin_is_unknown(source):
    said = isc.scale_bar_refusal({"image_um_per_px": 0.7, "image_um_per_px_source": source})
    assert "0.7000" in said and "no pixel size" not in said


def test_every_scale_source_can_be_named_so_a_bar_never_refuses_a_real_one():
    """A new source tag added without its words would make a legitimate scale refuse as one with no origin."""
    tags = [v for k, v in vars(isc).items() if k.startswith("SCALE_SOURCE_") and k != "SCALE_SOURCE_WORDS"]
    assert len(tags) >= 5, f"control: found the tags themselves: {tags}"
    assert [t for t in tags if t not in isc.SCALE_SOURCE_WORDS] == []
