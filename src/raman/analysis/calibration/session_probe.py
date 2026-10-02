"""session_probe.py — what the OPERATOR's real well actually contains, measured rather than assumed.

Two Phase-0 questions can only be answered against real data, and both change what a later phase is
allowed to plan:

* **The shared-row cost.** ``permutation_test`` and ``spearman_perm`` each drop non-finite rows
  INDEPENDENTLY per arm (``group_stats.py:320-323``, ``correlation.py:72-74``), so the co-primary
  RAW and preprocessed arms are only observed to sit on the same cells, never guaranteed to. Moving
  to a shared finite-row mask therefore changes a REPORTED SAMPLE SIZE on an already-published
  result, and how much it changes it is a fact about this well — not something to discover as a side
  effect while implementing the fix.
* **Whether a raw paired arm is constructible at all.** ``art["point_spectra_raw"]`` is the
  first-class per-point RAW layer (``analysis_ingest.py:364,393``). The nuclear-vs-cytoplasm test
  reads per-point spectra, so a raw co-primary arm for it exists only if that layer is populated in
  the session the operator actually has.

The probe rebuilds the art through the SAME choke-point the app uses
(``build_recipe.recipe_from_explore_state`` -> ``analysis_ingest.build_art_from_merged``) rather
than reading arrays out of the zip, so what it measures is what the app would compute. The session
file is opened READ-ONLY and nothing is written back to it.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import tempfile
import zipfile
from dataclasses import dataclass, field

import numpy as np

from raman.core.app_logging import get_logger

_logger = get_logger(__name__)


def shared_row_intersection(preprocessed, raw, ids):
    """What intersecting the two arms' finite-row masks costs, and on which cells.

    Returns per-arm finite counts, the intersection size, and — the number that matters — the ids
    each arm would have KEPT on its own and loses to the shared mask. A row that is non-finite in
    both arms is reported separately and NOT charged to the intersection: it was already absent from
    each arm, so counting it would overstate the price of the shared-row rule."""
    a = np.isfinite(np.asarray(preprocessed, dtype=float)).all(axis=1)
    b = np.isfinite(np.asarray(raw, dtype=float)).all(axis=1)
    ids = np.asarray(ids)
    lost_pre = [int(v) for v in ids[a & ~b]]        # finite in preprocessed, lost to raw's mask
    lost_raw = [int(v) for v in ids[b & ~a]]
    return {"n_rows": int(ids.size),
            "n_finite_preprocessed": int(a.sum()),
            "n_finite_raw": int(b.sum()),
            "n_intersect": int((a & b).sum()),
            "dropped_from_preprocessed_ids": lost_pre,
            "dropped_from_raw_ids": lost_raw,
            "n_dropped_by_intersection": len(lost_pre) + len(lost_raw),
            "non_finite_in_both_ids": [int(v) for v in ids[~a & ~b]]}


def raw_availability(built):
    """Whether the built art carries the first-class RAW layers, per-cell and per-point.

    ``has_point_spectra_raw`` is False for BOTH an absent key and a present-but-empty one: a legacy
    or rehydrated art carries the key with ``{}``, and "present but empty" means exactly as little
    as "missing" — no raw co-primary arm can be built from either."""
    psr = built.get("point_spectra_raw") or {}
    xr = built.get("spectra_raw")
    wnr = built.get("wn_raw")
    return {"has_point_spectra_raw": bool(psr),
            "n_cells_with_raw_points": int(len(psr)),
            "n_raw_points": int(sum(len(v or {}) for v in psr.values())),
            "has_spectra_raw": xr is not None,
            "n_wn_raw": int(np.asarray(wnr).size) if wnr is not None else 0}


@dataclass(frozen=True)
class RealWell:
    """The operator's well, reduced to the arrays Phase 0 measures against."""
    source: str                       # session zip basename
    sha256: str                       # of the zip — what makes "re-run this record" well defined
    ids: object
    wn: object
    preprocessed: object              # (n_cells, n_wn) the preprocessed co-primary arm
    raw: object                       # (n_cells, n_wn) the RAW co-primary arm, same crop
    deltas: object                    # (n_paired, n_wn) nuclear - cytoplasm per cell
    paired_ids: tuple = ()
    paired_counts: dict = field(default_factory=dict)
    fl: object = None                 # (n_cells,) per-cell fluorescence, the correlate variable
    availability: dict = field(default_factory=dict)
    build_audit: dict = field(default_factory=dict)


def sha256_of(path, chunk=1 << 22):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def _cells_from_csv(text):
    """mosaic_cells.csv -> the ``mosaic_cells`` state list, matching ``session_io``'s reader.

    The ``outline`` column is parsed deliberately: the per-point positions are reconstructed from it
    by the acquisition sampler, so dropping it silently collapses every cell to a single point and
    the nuclear/cytoplasm pairing comes back empty. So is ``nucleus`` (the cell's own nucleus,
    ``nucleus_link``): it decides which nucleus pixels count as nuclear for that cell's points."""
    from raman.imaging.nucleus_link import decode as _nucleus_decode
    out = []
    for i, r in enumerate(csv.DictReader(io.StringIO(text))):
        cell = {"id": int(r["id"]) if r.get("id") else i + 1,
                "x": float(r["x_px"]), "y": float(r["y_px"]),
                "area_px": int(float(r["area_px"])) if r.get("area_px") else 0}
        for key in ("outline", "fl"):
            if r.get(key):
                try:
                    cell[key] = json.loads(r[key])
                except (ValueError, TypeError):
                    _logger.debug("mosaic_cells row %d: unparsable %s", i, key)
        if str(r.get("excluded", "")).strip().lower() in ("true", "1", "yes"):
            cell["excluded"] = True
        nucleus = _nucleus_decode(r.get("nucleus"))
        if nucleus is not None:
            cell["nucleus"] = nucleus
        out.append(cell)
    return out


def _has_nucleus_column(text):
    """Does this cells table store the cell<->nucleus link (written since 2026-10-02)?"""
    return "nucleus" in (csv.DictReader(io.StringIO(text)).fieldnames or ())


def probe_point_positions(cells, point_spectra, sample_points, display, um_per_px):
    """``nucleus_points.PointReconstruction`` of a bundle's measured points, the way the app resolves them
    (review 2026-10-02 — this used to replay EVERY point with the old spread sampler from the surviving
    count, ignoring the positions the export recorded):

    * the cells an A–G export placed are stamped from the manifest's ``display.exported_point_layout``
      (``mosaic_cells.csv`` has no column for it), so they are REFUSED rather than replayed — the replay
      is a different sampling design, and on Well A1 it moved every A–G point (median 67 px) and
      relabelled 41 % of them;
    * the per-point XY the export recorded (``band.sample_points``) is used verbatim wherever it covers a
      cell's spectra — the only source with no assumption;
    * an unrecorded spread cell is replayed at the bundle's scale (``um_per_px``), as the app's own
      position resolver does. ``band_npts`` cannot be used here: tying a cell to its band needs the band
      plan, which is not saved (it is recomputed from the landmarks), so N stays the surviving count.

    ``cells`` is mutated (the stamp); ``point_spectra`` is ``{cid: {sub: spectrum}}``."""
    from raman.imaging import nucleus_points as _ncp
    _ncp.stamp_layouts(cells, (display or {}).get("exported_point_layout"))
    by_id = {int(c["id"]): c for c in cells if not c.get("excluded")}
    return _ncp.reconstruct_point_positions_detailed(by_id, point_spectra, sample_points=sample_points or None,
                                                     um_per_px=um_per_px)


def load_real_well(session_zip, config):
    """Rebuild the operator's well from a saved session, READ-ONLY, through the app's own path.

    ``config`` is the parsed ``configs/config.yaml`` mapping (it fixes the preprocessor, hence the
    crop and the despike threshold, so a measurement made here is a measurement of the shipped
    preprocessing). Returns a :class:`RealWell`."""
    from raman.analysis import analysis_ingest as _ai
    from raman.analysis import build_recipe as _br
    from raman.analysis import coprimary as _cp
    from raman.imaging import nucleus_points as _ncp
    from raman.session import pointlist_results as _plr

    with zipfile.ZipFile(session_zip) as z:
        manifest = json.loads(z.read("manifest.json"))
        labels = np.load(io.BytesIO(z.read("labels.npz")))["labels"]
        nucleus = np.load(io.BytesIO(z.read("nucleus_mask.npz")))["nucleus_mask"]
        _cells_text = z.read("mosaic_cells.csv").decode()
        cells = _cells_from_csv(_cells_text)
        if not _has_nucleus_column(_cells_text):
            # An older table: the link the app derives once on load, derived here the same way.
            from raman.imaging.nucleus_link import link_nuclei
            link_nuclei(cells, nucleus)
        with tempfile.TemporaryDirectory() as scratch:
            npz = os.path.join(scratch, "band_results.npz")
            with open(npz, "wb") as fh:
                fh.write(z.read("band_results.npz"))
            band = _plr.read_merged_npz(npz)

    display = manifest.get("display") or {}
    # The scale a MEASUREMENT taken from this bundle may use, asked of the one rule that answers it
    # (manifest_scale): the landmark fit the manifest records or its own paired landmarks re-derive,
    # then the image's own scale. NOT `manifest["pixel_size_um"]`, which this read until 2026-09-23 —
    # that key is the hidden pixel-size WIDGET on an ordinary session save, so on a real well it handed
    # back image_scale.PIXEL_SIZE_DEFAULT_UM = 0.363 and every area in every calibration-tier
    # measurement came out (0.363/1.5182)^2 = 17.5x too small (measured on Herb's well A5).
    from raman.session.manifest_scale import manifest_measurement_scale as _mms
    _probe_upp, _probe_src = _mms(manifest)
    state = {"band_results": band, "mosaic_cells": cells, "labels": labels,
             "um_per_px": _probe_upp, "um_per_px_source": _probe_src,
             "subtract_background": bool(display.get("subtract_background")),
             "acquisition_sessions": [], "round_view": None}
    built = _ai.build_art_from_merged(_br.recipe_from_explore_state(state, config))
    ids = np.asarray(built.get("ids"))
    wn = np.asarray(built.get("wn"), dtype=float)
    # The RAW arm exactly as the panels build it: the same background (this session's flag) and the
    # same window, so the two arms are comparable cell-for-cell.
    background = None
    if state["subtract_background"]:
        from raman.imaging import background as _bg
        background = _bg.mean_blank_spectrum(band.point_spectra)
    rawco = _cp.raw_coprimary_matrix(band, ids, wn, background)

    points = built.get("point_spectra") or {}
    # Where each point was measured: recorded XY first, never a replay of an A–G cell (probe_point_positions).
    positions = probe_point_positions(cells, points, getattr(band, "sample_points", None), display,
                                      _probe_upp)
    # Each cell's points against its OWN nucleus, judged against EVERY cell (an excluded neighbour still
    # owns the nucleus it holds most of) — nucleus_link.
    labelled = _ncp.label_points(positions.positions, nucleus, cells=cells)
    deltas, paired_ids, counts = _ncp.paired_cell_deltas(points, labelled)

    fl_by_channel = {ch: v for ch, v in (built.get("fl") or {}).items()} if built.get("fl") else {}
    fl = None
    if fl_by_channel:
        fl = np.asarray(next(iter(fl_by_channel.values())), dtype=float)
    elif any("fl" in c for c in cells):
        by_cell = {int(c["id"]): c.get("fl") or {} for c in cells}
        chans = sorted({k for v in by_cell.values() for k in v})
        if chans:
            fl = np.asarray([float(by_cell.get(int(i), {}).get(chans[0], np.nan)) for i in ids])

    audit = {k: built.get(k) for k in ("n_unmatched", "n_excluded", "n_spike_points_excluded",
                                       "n_spike_cells_lost", "n_spike_cells_reaveraged",
                                       "spike_policy")}
    audit["n_band_result_cells"] = int(np.asarray(band.cell_ids).size)
    audit["subtract_background"] = state["subtract_background"]
    # Where the paired positions came from, and the A–G cells whose points have no recorded position (refused,
    # not replayed: their points are unlabelled and drop out of the pairing).
    audit["point_position_sources"] = positions.source_counts()
    audit["n_cells_layout_refused"] = len(positions.refused_layout_ids)
    audit["n_point_count_mismatch"] = int(positions.n_count_mismatch)
    return RealWell(source=os.path.basename(session_zip), sha256=sha256_of(session_zip),
                    ids=ids, wn=wn,
                    preprocessed=np.asarray(built.get("spectra"), dtype=float),
                    raw=(None if rawco is None or rawco.X is None
                         else np.asarray(rawco.X, dtype=float)),
                    deltas=np.asarray(deltas, dtype=float), paired_ids=tuple(int(c)
                                                                            for c in paired_ids),
                    paired_counts=dict(counts), fl=fl,
                    availability=raw_availability(built), build_audit=audit)


def probe(session_zip, config):
    """The 0.4 + 0.5 report for one session, as a JSON-native dict."""
    well = load_real_well(session_zip, config)
    cost = shared_row_intersection(well.preprocessed, well.raw, well.ids)
    return {"source": well.source, "sha256": well.sha256,
            "n_cells": int(np.asarray(well.ids).size),
            "n_wn": int(np.asarray(well.wn).size),
            "n_paired_cells": len(well.paired_ids),
            "paired_counts": dict(well.paired_counts),
            "build_audit": dict(well.build_audit),
            "shared_row_intersection": cost,
            "raw_availability": dict(well.availability)}


if __name__ == "__main__":                                   # pragma: no cover - CLI
    import argparse

    import yaml

    ap = argparse.ArgumentParser(description="Phase 0.4/0.5 probe of a saved session (read-only).")
    ap.add_argument("session")
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    with open(args.config, encoding="utf-8") as _fh:
        _cfg = yaml.safe_load(_fh)
    _report = probe(args.session, _cfg)
    _text = json.dumps(_report, indent=2, sort_keys=True)
    print(_text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as _fh:
            _fh.write(_text + "\n")
