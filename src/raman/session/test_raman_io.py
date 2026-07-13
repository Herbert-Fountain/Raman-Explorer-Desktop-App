"""Characterization tests for raman_io.

These lock the CURRENT behavior of the WITEC ASCII ingestion module so a future
refactor cannot change it silently. They assert real, verified behavior (shapes,
dtypes, round-trips, analytic coordinate math, error paths) rather than guessed
golden values. Every exact number below was produced by actually running the
module on the synthetic inputs constructed here.

Run from src/ (the suite has a conftest putting src on the path):
    pytest test_raman_io.py
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from raman.session.raman_io import (
    RamanMap,
    parse_witec_ascii,
    load_witec_map,
    build_pixel_metadata,
    save_interim,
    load_interim,
    to_grid,
)


# A tiny, well-formed WITEC "Exported ASCII-File": a 2x2 map (4 pixels) with a
# 3-point wavenumber axis. Column labels carry the (x/y) pixel index; the two
# lines after [Data] are the column-label line and the unit line, then numbers.
# Layout is intensity = pixel_col_value * 10**wn_row so every value is unique.
WITEC_TEXT = (
    "SizeX = 2\n"
    "SizeY = 2\n"
    "SizeGraph = 3\n"
    "ScanWidth = 10.0\n"
    "ScanHeight = 20.0\n"
    "ScanOriginX = 100.0\n"
    "ScanOriginY = 200.0\n"
    "ScanUnit = um\n"
    "[Data]\n"
    "X-Axis,Spec(0/0),Spec(1/0),Spec(0/1),Spec(1/1)\n"
    "rel. 1/cm,CCD cts,CCD cts,CCD cts,CCD cts\n"
    "500.0,1.0,2.0,3.0,4.0\n"
    "501.5,10.0,20.0,30.0,40.0\n"
    "503.0,100.0,200.0,300.0,400.0\n"
)


@pytest.fixture
def witec_file(tmp_path):
    """Write the synthetic WITEC map and return its path."""
    p = tmp_path / "map.txt"
    # latin-1 to match how the parser opens the file (micro-sign tolerant).
    p.write_text(WITEC_TEXT, encoding="latin-1")
    return p


# --------------------------------------------------------------------------- #
# parse_witec_ascii
# --------------------------------------------------------------------------- #
def test_parse_shapes_dtypes_and_values(witec_file):
    spectra, wavenumbers, xy, header = parse_witec_ascii(witec_file)

    # spectra is (n_pixels, n_wavenumbers) in float32 by default.
    assert spectra.shape == (4, 3)
    assert spectra.dtype == np.float32

    # wavenumbers is the shared axis: (n_wavenumbers,) float64, taken from col 0.
    assert wavenumbers.shape == (3,)
    assert wavenumbers.dtype == np.float64
    assert np.allclose(wavenumbers, [500.0, 501.5, 503.0])

    # xy is (n_pixels, 2) int32, parsed from the (x/y) tokens in the label line,
    # aligned row-for-row with spectra.
    assert xy.shape == (4, 2)
    assert xy.dtype == np.int32
    assert xy.tolist() == [[0, 0], [1, 0], [0, 1], [1, 1]]

    # Each spectrum row corresponds to one data column, transposed to pixels x wn.
    expected = np.array(
        [
            [1.0, 10.0, 100.0],
            [2.0, 20.0, 200.0],
            [3.0, 30.0, 300.0],
            [4.0, 40.0, 400.0],
        ],
        dtype=np.float32,
    )
    assert np.array_equal(spectra, expected)


def test_parse_header_coercion(witec_file):
    _, _, _, header = parse_witec_ascii(witec_file)

    # Integer keys coerced to int, float keys to float, others kept as strings.
    assert header["SizeX"] == 2 and isinstance(header["SizeX"], int)
    assert header["SizeY"] == 2 and isinstance(header["SizeY"], int)
    assert header["SizeGraph"] == 3 and isinstance(header["SizeGraph"], int)
    assert header["ScanWidth"] == 10.0 and isinstance(header["ScanWidth"], float)
    assert header["ScanOriginX"] == 100.0 and isinstance(header["ScanOriginX"], float)
    # A non-listed key stays a raw string; a bad-value int key is left untouched.
    assert header["ScanUnit"] == "um"


def test_parse_missing_marker_raises(tmp_path):
    p = tmp_path / "bad.txt"
    p.write_text("SizeX = 1\nno data marker here\n", encoding="latin-1")
    with pytest.raises(ValueError, match=r"\[Data\] .*marker not found|marker not found"):
        parse_witec_ascii(p)


def test_parse_pixel_count_mismatch_raises(tmp_path):
    # 2 column labels but 3 numeric data columns -> mismatch is caught.
    text = (
        "SizeX = 2\n"
        "[Data]\n"
        "X-Axis,Spec(0/0),Spec(1/0)\n"
        "rel. 1/cm,CCD cts,CCD cts\n"
        "500.0,1.0,2.0,3.0\n"
        "501.0,4.0,5.0,6.0\n"
    )
    p = tmp_path / "mm.txt"
    p.write_text(text, encoding="latin-1")
    with pytest.raises(ValueError, match="Pixel count mismatch"):
        parse_witec_ascii(p)


# --------------------------------------------------------------------------- #
# load_witec_map / RamanMap properties
# --------------------------------------------------------------------------- #
def test_load_witec_map_container_and_properties(witec_file):
    rmap = load_witec_map(witec_file, "MAP1", meta={"sample_type": "live"})

    assert isinstance(rmap, RamanMap)
    assert rmap.map_id == "MAP1"
    assert rmap.n_pixels == 4
    assert rmap.n_wavenumbers == 3
    # size_x/size_y read straight from the header when present.
    assert rmap.size_x == 2
    assert rmap.size_y == 2
    assert rmap.meta == {"sample_type": "live"}


def test_ramanmap_size_falls_back_to_max_index_plus_one():
    # With no SizeX/SizeY in the header, size is derived from max index + 1.
    rmap = RamanMap(
        map_id="F",
        spectra=np.zeros((3, 2), dtype=np.float32),
        wavenumbers=np.array([0.0, 1.0]),
        xy=np.array([[0, 0], [2, 0], [1, 1]], dtype=np.int32),
        header={},
    )
    assert rmap.size_x == 3  # max x index (2) + 1
    assert rmap.size_y == 2  # max y index (1) + 1


# --------------------------------------------------------------------------- #
# build_pixel_metadata
# --------------------------------------------------------------------------- #
def test_build_pixel_metadata_coordinates_and_columns(witec_file):
    rmap = load_witec_map(
        witec_file,
        "MAP1",
        meta={"sample_type": "live", "cell_line": "HeLa", "session_date": "2026-01-01"},
    )
    mdf = build_pixel_metadata(rmap)

    # Stable schema, one row per pixel.
    assert list(mdf.columns) == [
        "pixel_id", "map_id", "x", "y", "x_um", "y_um",
        "sample_type", "cell_line", "session_date", "qc_pass",
    ]
    assert len(mdf) == 4
    assert mdf["pixel_id"].tolist() == [0, 1, 2, 3]
    assert mdf["map_id"].tolist() == ["MAP1"] * 4
    assert mdf["qc_pass"].all()

    # Physical um = origin + index * (extent / size).
    #   dx = ScanWidth/SizeX = 10/2 = 5;  dy = ScanHeight/SizeY = 20/2 = 10.
    #   ox = 100, oy = 200.
    assert np.allclose(mdf["x_um"].to_numpy(), [100.0, 105.0, 100.0, 105.0])
    assert np.allclose(mdf["y_um"].to_numpy(), [200.0, 200.0, 210.0, 210.0])
    # Meta values propagate into their columns.
    assert mdf["cell_line"].tolist() == ["HeLa"] * 4


def test_build_pixel_metadata_um_nan_when_header_incomplete():
    # No scan extent/size in the header -> um coords stay NaN, meta keys None.
    rmap = RamanMap(
        map_id="N",
        spectra=np.zeros((2, 2), dtype=np.float32),
        wavenumbers=np.array([0.0, 1.0]),
        xy=np.array([[0, 0], [1, 0]], dtype=np.int32),
        header={},
        meta={},
    )
    mdf = build_pixel_metadata(rmap)
    assert np.all(np.isnan(mdf["x_um"].to_numpy()))
    assert np.all(np.isnan(mdf["y_um"].to_numpy()))
    assert mdf["sample_type"].tolist() == [None, None]


# --------------------------------------------------------------------------- #
# to_grid
# --------------------------------------------------------------------------- #
def test_to_grid_places_points_and_fills(witec_file):
    rmap = load_witec_map(witec_file, "MAP1")
    # Scatter the first-wavenumber intensity of each pixel back to the grid.
    values = rmap.spectra[:, 0]  # [1, 2, 3, 4] for pixels (0/0),(1/0),(0/1),(1/1)
    grid = to_grid(values, rmap.xy, rmap.size_x, rmap.size_y)

    # Grid is (size_y, size_x) float; indexed grid[y, x].
    assert grid.shape == (2, 2)
    assert grid.dtype == np.dtype(float)
    assert np.array_equal(grid, np.array([[1.0, 2.0], [3.0, 4.0]]))

    # Unfilled cells take the default fill (NaN).
    sparse = to_grid(np.array([9.0]), np.array([[0, 0]]), 2, 2)
    assert sparse[0, 0] == 9.0
    assert np.isnan(sparse[0, 1])
    assert np.isnan(sparse[1, 0])
    assert np.isnan(sparse[1, 1])

    # A custom fill value is honored.
    filled = to_grid(np.array([9.0]), np.array([[0, 0]]), 2, 2, fill=-1.0)
    assert filled[1, 1] == -1.0


# --------------------------------------------------------------------------- #
# save_interim / load_interim round-trip
# --------------------------------------------------------------------------- #
def test_interim_roundtrip_preserves_arrays(tmp_path):
    rmap = RamanMap(
        map_id="RT",
        spectra=np.array([[1, 2, 3], [4, 5, 6]], dtype=np.float32),
        wavenumbers=np.array([500.0, 501.0, 502.0]),
        xy=np.array([[0, 0], [1, 0]], dtype=np.int32),
        header={"SizeX": 2, "SizeY": 1},
        meta={"sample_type": "x"},
    )
    out = save_interim(rmap, tmp_path)
    assert out.name == "RT"
    assert (out / "spectra.npz").exists()
    assert (out / "pixel_metadata.parquet").exists()

    rmap2, mdf2 = load_interim(tmp_path, "RT")

    # Arrays round-trip exactly, preserving dtype.
    assert np.array_equal(rmap2.spectra, rmap.spectra)
    assert rmap2.spectra.dtype == np.float32
    assert np.array_equal(rmap2.wavenumbers, rmap.wavenumbers)
    assert np.array_equal(rmap2.xy, rmap.xy)
    assert rmap2.xy.dtype == np.int32
    assert rmap2.map_id == "RT"

    # NOTE: load_interim intentionally does NOT restore header or meta — both come
    # back empty. This is characterized current behavior, not a claim it is ideal.
    assert rmap2.header == {}
    assert rmap2.meta == {}

    # The metadata frame keeps the same schema on reload.
    assert list(mdf2.columns) == [
        "pixel_id", "map_id", "x", "y", "x_um", "y_um",
        "sample_type", "cell_line", "session_date", "qc_pass",
    ]
    assert isinstance(mdf2, pd.DataFrame)