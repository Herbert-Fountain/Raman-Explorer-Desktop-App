"""
raman_io.py — Ingestion of WITEC "Exported ASCII-File" Raman maps.

Adapted from the sibling Mouse Ovary project. The WITEC export format is
identical; only the per-pixel metadata schema is slightly different here
(cell-line / single-cell context rather than tissue).

Responsibilities:
  * Parse the WITEC ASCII export (a [Header] block followed by a [Data] block).
  * Return a standard in-memory container (RamanMap) with the data laid out as
    pixels x wavenumbers, an aligned (x, y) index array, the shared wavenumber
    axis, and the raw header.
  * Build a per-pixel metadata table for downstream stages.
  * Serialize / deserialize interim outputs so later stages re-run independently.

Design notes:
  * Every pixel stays traceable to its source map (map_id) and spatial position
    (x, y index + physical micrometres).
  * Nothing here drops or alters spectra — QC and preprocessing are separate
    stages. Ingestion only parses, records, and reports.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

_INT_KEYS = {"SizeX", "SizeY", "SizeGraph"}
_FLOAT_KEYS = {
    "ScanWidth", "ScanHeight",
    "ScanOriginX", "ScanOriginY", "ScanOriginZ",
}
_PIXEL_RE = re.compile(r"\((\d+)\s*/\s*(\d+)\)")


@dataclass
class RamanMap:
    """Standard container for one parsed Raman map (raw, un-QC'd, un-preprocessed)."""
    map_id: str
    spectra: np.ndarray          # (n_pixels, n_wavenumbers)  intensities, CCD cts
    wavenumbers: np.ndarray      # (n_wavenumbers,)           Raman shift, rel. 1/cm
    xy: np.ndarray               # (n_pixels, 2) int          [x_index, y_index]
    header: dict                 # parsed [Header] key/value pairs
    meta: dict = field(default_factory=dict)  # map-level metadata (from config)

    @property
    def n_pixels(self) -> int:
        return self.spectra.shape[0]

    @property
    def n_wavenumbers(self) -> int:
        return self.spectra.shape[1]

    @property
    def size_x(self) -> int:
        return int(self.header.get("SizeX", self.xy[:, 0].max() + 1))

    @property
    def size_y(self) -> int:
        return int(self.header.get("SizeY", self.xy[:, 1].max() + 1))


def _coerce_header(raw: dict) -> dict:
    out = dict(raw)
    for k in _INT_KEYS:
        if k in out:
            try:
                out[k] = int(out[k])
            except ValueError:
                pass
    for k in _FLOAT_KEYS:
        if k in out:
            try:
                out[k] = float(out[k])
            except ValueError:
                pass
    return out


def parse_witec_ascii(
    path,
    *,
    data_marker: str = "[Data]",
    delimiter: str = ",",
    intensity_dtype=np.float32,
):
    """Parse a WITEC ASCII map file.

    Returns
    -------
    spectra      : (n_pixels, n_wavenumbers) intensities (intensity_dtype)
    wavenumbers  : (n_wavenumbers,) float64 Raman-shift axis
    xy           : (n_pixels, 2) int32  [x_index, y_index] aligned to spectra rows
    header       : dict of parsed [Header] fields (numeric where applicable)
    """
    path = Path(path)
    header_raw: dict = {}
    col_label_line = None
    data_start = None

    # latin-1 avoids the micro-sign (0xB5) decode error in 'ScanUnit = um';
    # numeric data is plain ASCII so the choice doesn't affect the numbers.
    with path.open("r", encoding="latin-1") as f:
        for i, line in enumerate(f):
            s = line.rstrip("\n")
            if s.strip() == data_marker:
                col_label_line = next(f).rstrip("\n")    # "X-Axis,Name(0/0),..."
                _unit_line = next(f).rstrip("\n")         # "rel. 1/cm,CCD cts,..."
                data_start = i + 3                        # rows to skip before numbers
                break
            if "=" in s:
                k, v = s.split("=", 1)
                header_raw[k.strip()] = v.strip()

    if data_start is None or col_label_line is None:
        raise ValueError(f"'{data_marker}' marker not found in {path.name}")

    header = _coerce_header(header_raw)

    tokens = col_label_line.split(delimiter)[1:]
    xy = np.empty((len(tokens), 2), dtype=np.int32)
    for j, tok in enumerate(tokens):
        m = _PIXEL_RE.search(tok)
        if m is None:
            raise ValueError(f"Could not parse pixel index from column label: {tok!r}")
        xy[j, 0], xy[j, 1] = int(m.group(1)), int(m.group(2))

    df = pd.read_csv(
        path,
        skiprows=data_start,
        header=None,
        sep=delimiter,
        skipinitialspace=True,
        dtype=np.float64,
        encoding="latin-1",
    )
    arr = df.to_numpy()
    wavenumbers = arr[:, 0].astype(np.float64)
    spectra = np.ascontiguousarray(arr[:, 1:].T.astype(intensity_dtype))  # (pixels, wn)

    if spectra.shape[0] != xy.shape[0]:
        raise ValueError(
            f"Pixel count mismatch: {spectra.shape[0]} data columns vs "
            f"{xy.shape[0]} column labels in {path.name}"
        )
    return spectra, wavenumbers, xy, header


def load_witec_map(
    path,
    map_id: str,
    *,
    meta: Optional[dict] = None,
    data_marker: str = "[Data]",
    delimiter: str = ",",
    intensity_dtype=np.float32,
) -> RamanMap:
    """Parse one WITEC map file into a RamanMap container."""
    spectra, wavenumbers, xy, header = parse_witec_ascii(
        path,
        data_marker=data_marker,
        delimiter=delimiter,
        intensity_dtype=intensity_dtype,
    )
    return RamanMap(
        map_id=map_id,
        spectra=spectra,
        wavenumbers=wavenumbers,
        xy=xy,
        header=header,
        meta=dict(meta or {}),
    )


def build_pixel_metadata(rmap: RamanMap, *, um_spacing_convention: str = "extent_over_size") -> pd.DataFrame:
    """One row per pixel, traceable to source map + spatial position.

    Physical micrometre coordinates are DERIVED from the WITEC header
    (ScanWidth/SizeX, ScanHeight/SizeY). Integer (x, y) indices remain the
    authoritative spatial key for any downstream join.
    """
    h = rmap.header
    x_idx = rmap.xy[:, 0].astype(np.int32)
    y_idx = rmap.xy[:, 1].astype(np.int32)

    x_um = np.full(rmap.n_pixels, np.nan)
    y_um = np.full(rmap.n_pixels, np.nan)
    if um_spacing_convention == "extent_over_size":
        sx, sy = h.get("SizeX"), h.get("SizeY")
        sw, sh = h.get("ScanWidth"), h.get("ScanHeight")
        ox = h.get("ScanOriginX", 0.0)
        oy = h.get("ScanOriginY", 0.0)
        if all(isinstance(v, (int, float)) for v in (sx, sy, sw, sh)) and sx and sy:
            dx = sw / sx
            dy = sh / sy
            x_um = ox + x_idx * dx
            y_um = oy + y_idx * dy

    return pd.DataFrame(
        {
            "pixel_id": np.arange(rmap.n_pixels, dtype=np.int32),
            "map_id": rmap.map_id,
            "x": x_idx,
            "y": y_idx,
            "x_um": x_um,
            "y_um": y_um,
            "sample_type": rmap.meta.get("sample_type"),
            "cell_line": rmap.meta.get("cell_line"),
            "session_date": rmap.meta.get("session_date"),
            "qc_pass": True,            # placeholder; populated by the QC stage
        }
    )


def save_interim(rmap: RamanMap, interim_dir, meta_df: Optional[pd.DataFrame] = None) -> Path:
    """Persist arrays (.npz) + per-pixel metadata (.parquet) under <interim>/<map_id>/."""
    out = Path(interim_dir) / rmap.map_id
    out.mkdir(parents=True, exist_ok=True)
    np.savez(
        out / "spectra.npz",
        spectra=rmap.spectra,
        wavenumbers=rmap.wavenumbers,
        xy=rmap.xy,
    )
    if meta_df is None:
        meta_df = build_pixel_metadata(rmap)
    meta_df.to_parquet(out / "pixel_metadata.parquet", index=False)
    return out


def load_interim(interim_dir, map_id: str):
    """Reload a previously ingested map (arrays + metadata)."""
    d = Path(interim_dir) / map_id
    z = np.load(d / "spectra.npz")
    meta_df = pd.read_parquet(d / "pixel_metadata.parquet")
    rmap = RamanMap(
        map_id=map_id,
        spectra=z["spectra"],
        wavenumbers=z["wavenumbers"],
        xy=z["xy"],
        header={},
        meta={},
    )
    return rmap, meta_df


def to_grid(values: np.ndarray, xy: np.ndarray, size_x: int, size_y: int, fill=np.nan) -> np.ndarray:
    """Scatter a per-pixel vector back onto the (size_y, size_x) spatial grid."""
    grid = np.full((size_y, size_x), fill, dtype=float)
    grid[xy[:, 1], xy[:, 0]] = values
    return grid
