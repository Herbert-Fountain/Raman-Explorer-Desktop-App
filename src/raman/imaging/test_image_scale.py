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
