"""pointfl_colocalization_experiment.py -- does per-point FL co-localization beat the
whole-cell-mean FL label for predicting the Live/Dead stain from Raman?

Pre-registered design: docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md
Plan:                  docs/superpowers/plans/2026-07-14-per-point-fl-colocalization.md

THE QUESTION -------------------------------------------------------------------
The platform predicts a fluorescent stain from single-cell Raman; FL is the ML
*target label*. Today every Raman point in a cell inherits ONE whole-cell-mean FL
value (label noise for a spatially heterogeneous stain). Hypothesis: attaching the
FL measured over each point's laser-spot FOOTPRINT (co-located with the Raman
measurement) is a cleaner label and predicts the stain better.

THE DESIGN (decoupled training-label vs. fixed evaluation-target) ---------------
Six TRAINING-LABEL schemes = {raw, flat-field-corrected} x {global (whole-cell
mean), local-flat (spot mean), local-weighted (Airy-weighted spot mean)}. Each
attaches an FL value to every Raman POINT.

Two FIXED EVALUATION TARGETS (yardsticks every model is scored against, so only the
label varies): T_local = the local-flat footprint FL per point (primary); T_cell =
the whole-cell-mean FL per cell (confirmatory). Each reported raw + corrected.

Primary test: at a FIXED target (T_local), does a point-model trained on LOCAL
labels predict it better than one trained on GLOBAL labels (paired-bootstrap Delta
over cells)? Comparing rho's at a fixed target dissolves the "different y-vectors"
confound. Weighting test: local-weighted vs local-flat at fixed target.

RESOLVED FACTS FOR THIS SESSION (audited, not re-derived) -----------------------
  * fluorescence.tif is stored (H, W, 3) RGB-layout; collapsed to one "Live&Dead"
    plane by a per-pixel MAX projection (app parity: fl_channels.collapse_single_stain
    / estimate_flatfield's img.max(axis=2)).
  * FL, brightfield and labels share ONE (13294, 14375) mosaic grid. Raman point
    (x, y) index the FL image DIRECTLY -- NO registration warp (the Similarity path
    in registration.py is a different pipeline; unused here).
  * um_per_px = 0.363 (manifest pixel_size_um). NA is NOT persisted in the session
    -> supplied as a CLI arg defaulting to 0.55 (Zeiss LD EC Epiplan-Neofluar
    50x/0.55, the acq objective); a note is printed so the default is explicit.

METHODOLOGICAL DECISIONS (call-outs that affect the quantitative result) --------
  * Whole-cell-mean FL ("global") is computed HERE from the raw FL plane over each
    cell's LABEL mask (scipy.ndimage.mean) -- the canonical regionprops definition --
    not read from the stored per-cell scalar (which is an outline-polygon mean). The
    stored scalar is cross-checked (Spearman) as a sanity print only.
  * Flat-field: re-estimated from the RAW FL (cell_mask = labels>0, method="local"),
    NEVER trusting any stored correction state. Correction is applied per-point by
    dividing the raw spot/cell value by the normalized divisor at the spot/cell
    CENTER (fl_channels.flatfield_divisor). This is numerically identical to
    "divide the whole image by the divisor field, then sample" to within the field's
    own smoothness: the field is Gaussian-smoothed at sigma~320 full px, so it varies
    <<0.1% across a ~3 px spot (and <~0.5% across a cell) -- exactly the design's stated
    "smooth, ~constant within a cell" model, and the same math the shipped app uses
    for its per-cell corrected readout (fl_channels.correct_readouts). It avoids
    materializing a 0.75 GB corrected plane. The consequence -- that raw->corrected is a
    per-location rescale that shifts BETWEEN-cell ranking but barely moves WITHIN-cell
    locality contrasts -- is the design's own honest expectation (spec sec.4.2).
  * Excluded cells (mosaic_cells.csv `excluded`) are dropped from the whole analysis
    (data-integrity choke-point parity). Cells without a valid FL readout are dropped.
  * Preprocessing = exact app parity via preprocessor_from_config(config.yaml)
    (despike ON). fit() learns ONLY the crop indices from the wavenumber axis (no
    cross-cell/data-dependent parameters), so fitting once on all points leaks nothing
    -- the same leakage-safe argument the cell-level harness relies on.
  * Point-level regression, grouped-by-cell OOF CV (a point from a test cell never
    trains). Shared folds/seed across all schemes -> paired comparison. Reuses the
    cell-level harness's strat_bins / boot_ci / SEED / N_SPLITS / N_REPEATS verbatim.

Usage:
  PYTHONPATH=src python experiments/pointfl_colocalization_experiment.py --audit
  PYTHONPATH=src python experiments/pointfl_colocalization_experiment.py --subset 200
  PYTHONPATH=src python experiments/pointfl_colocalization_experiment.py            # full
Optional: [session.zip] positional, --na 0.55, --rf-trees N, --n-repeats N, --quick.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
import zipfile
from collections import defaultdict

import numpy as np

_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
sys.path.insert(0, _SRC)

# Reuse the cell-level harness's exact helpers WITHOUT editing it. It does a stale bare
# `import preprocess` (the module moved to raman.imaging.preprocess in the package
# migration); alias it so the harness imports cleanly and we inherit the SAME
# strat_bins / boot_ci / SEED / N_SPLITS / N_REPEATS (one pipeline, one knob).
import raman.imaging.preprocess as _pp  # noqa: E402
sys.modules.setdefault("preprocess", _pp)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import livedead_ml_experiment as _harness  # noqa: E402

from scipy import ndimage as _ndi  # noqa: E402
from scipy.stats import spearmanr, pearsonr  # noqa: E402
from sklearn.model_selection import StratifiedKFold  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.cross_decomposition import PLSRegression  # noqa: E402
from sklearn.linear_model import Ridge  # noqa: E402
from sklearn.ensemble import RandomForestRegressor  # noqa: E402
from sklearn.metrics import roc_auc_score, average_precision_score  # noqa: E402

from raman.core.app_config import load_config  # noqa: E402
from raman.imaging.preprocess import preprocessor_from_config  # noqa: E402
from raman.imaging import cell_geometry as _cg  # noqa: E402
from raman.imaging import fl_channels as _fl  # noqa: E402
from raman.analysis.point_provenance import provenance_from_cells  # noqa: E402

SEED = _harness.SEED               # 1234  -- inherited for exact fold parity
N_SPLITS = _harness.N_SPLITS       # 5
N_REPEATS = _harness.N_REPEATS     # 3
FL_CHANNEL = _harness.FL_CHANNEL   # "Live/Dead"  (gate/readout key; display name is "Live&Dead")
strat_bins = _harness.strat_bins
boot_ci = _harness.boot_ci

LASER_NM = 532.0                   # Herb only ever uses 532 nm excitation
DEFAULT_NA = 0.55                  # Zeiss LD EC Epiplan-Neofluar 50x/0.55; NOT persisted in session
DEFAULT_SESSION = "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip"
CONFIG_PATH = "configs/config.yaml"
DEAD_KS = (0.05, 0.10)

# The six training-label schemes and the labels' natural (source, locality) axes.
SCHEMES = ["global_raw", "local_flat_raw", "local_weighted_raw",
           "global_corr", "local_flat_corr", "local_weighted_corr"]


def spot_radius_px(na, laser_nm, um_per_px):
    """Airy-disk RADIUS in image px: (1.22*lambda/NA / 2) / um_per_px = 0.61*lambda/(NA*um_per_px)."""
    return (1.22 * (laser_nm / 1000.0) / float(na) / 2.0) / float(um_per_px)


# --------------------------------------------------------------------------- I/O
def _read_mosaic_cells(z):
    """Parse mosaic_cells.csv -> (cells list[dict id/x/y/outline], excluded set,
    fl_by_id stored scalar, area_by_id). CSV columns are x_px/y_px (mapped to x/y for
    provenance_from_cells) and `outline` is a JSON polygon string."""
    cells, excluded, fl_by_id, area_by_id = [], set(), {}, {}
    rd = csv.DictReader(io.StringIO(z.read("mosaic_cells.csv").decode()))
    for r in rd:
        try:
            cid = int(r["id"])
        except (TypeError, ValueError, KeyError):
            continue
        outline = None
        if r.get("outline"):
            try:
                outline = json.loads(r["outline"])
            except (json.JSONDecodeError, TypeError):
                outline = None
        x = float(r["x_px"]) if r.get("x_px") not in (None, "") else None
        y = float(r["y_px"]) if r.get("y_px") not in (None, "") else None
        cells.append({"id": cid, "x": x, "y": y, "outline": outline})
        if str(r.get("excluded")).strip().lower() in ("1", "true", "yes"):
            excluded.add(cid)
        if r.get("fl"):
            try:
                v = json.loads(r["fl"]).get(FL_CHANNEL)
                if v is not None and float(v) == float(v):
                    fl_by_id[cid] = float(v)
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
        if r.get("area_px"):
            try:
                area_by_id[cid] = float(r["area_px"])
            except (TypeError, ValueError):
                pass
    return cells, excluded, fl_by_id, area_by_id


def load_raw(path):
    """Load everything the experiment needs from a session .zip, in the mosaic frame.
    Returns a dict of raw arrays/structures (no FL sampling / preprocessing yet)."""
    z = zipfile.ZipFile(path)
    with z.open("band_results.npz") as f:
        d = np.load(io.BytesIO(f.read()), allow_pickle=True)
        cell_ids = d["cell_ids"].astype(int)
        wn = d["wavenumbers"].astype(float)
        pt_spec = d["point_spectra"].astype(np.float64)      # (P, n_wn) raw CCD cts
        pt_cid = d["point_cell_ids"].astype(int)
        pt_sub = d["point_sub"].astype(int)
    with z.open("labels.npz") as f:
        labels = np.load(io.BytesIO(f.read()))["labels"]
    # FL: (H, W, 3) RGB-layout -> single "Live&Dead" plane via app-parity MAX collapse.
    import tifffile
    with z.open("fluorescence.tif") as f:
        fl_arr = tifffile.imread(io.BytesIO(f.read()))
    stack = _fl.as_channel_stack(fl_arr, labels.shape)        # -> (C, H, W)
    fl2d = _fl.collapse_single_stain(stack)[0]                # -> (H, W), dtype preserved
    del fl_arr, stack
    cells, excluded, fl_stored, area_by_id = _read_mosaic_cells(z)
    manifest = json.loads(z.read("manifest.json"))
    um_per_px = float(manifest.get("pixel_size_um"))
    thr = float(json.loads(z.read("fl_gates.json"))[FL_CHANNEL]["thresholds"][0])
    return dict(cell_ids=cell_ids, wn=wn, pt_spec=pt_spec, pt_cid=pt_cid, pt_sub=pt_sub,
                labels=labels, fl2d=fl2d, cells=cells, excluded=excluded,
                fl_stored=fl_stored, area_by_id=area_by_id, um_per_px=um_per_px,
                thr=thr, manifest=manifest)


# ------------------------------------------------------------------------- audit
def audit(R, na):
    print("=" * 78)
    print("SESSION AUDIT")
    print("=" * 78)
    H, W = R["labels"].shape
    ncells_seg = int(len(np.unique(R["labels"])) - 1)
    n_meas = len(np.unique(R["pt_cid"]))
    print(f"  mosaic grid (labels/FL/BF) : {H} x {W}")
    print(f"  fluorescence plane         : {R['fl2d'].shape} {R['fl2d'].dtype} "
          f"(min {int(R['fl2d'].min())}, max {int(R['fl2d'].max())})  [MAX-collapsed from RGB]")
    print(f"  segmented cells (labels)   : {ncells_seg}")
    print(f"  measured cells (Raman)     : {n_meas}")
    print(f"  measured points            : {len(R['pt_spec'])}  "
          f"({len(R['pt_spec'])/max(n_meas,1):.2f}/cell)")
    print(f"  excluded cells (dropped)   : {len(R['excluded'])}")
    print(f"  wavenumbers                : {len(R['wn'])}  "
          f"({R['wn'].min():.0f}-{R['wn'].max():.0f} cm-1)")
    print(f"  um_per_px (manifest)       : {R['um_per_px']:.4f}")
    print()
    print("  --- laser-spot headroom check (spec sec.7) ---")
    print(f"  NA (CLI arg; NOT stored in session, default used) : {na}")
    r_px = spot_radius_px(na, LASER_NM, R["um_per_px"])
    diam_um = 1.22 * (LASER_NM / 1000.0) / na
    print(f"  Airy spot diameter  = 1.22*{LASER_NM:.0f}nm/NA        : {diam_um:.3f} um")
    print(f"  spot RADIUS in FL px = (diam/2)/um_per_px         : {r_px:.3f} px")
    print(f"  spot DIAMETER in FL px                            : {2*r_px:.3f} px")
    if 2 * r_px < 3.0:
        print("  NOTE: spot < ~3 px across -> flat~weighted and local~global by")
        print("        construction; the locality effect has little room to move.")
    print("=" * 78)
    return r_px


# ----------------------------------------------------------------- build dataset
def build_dataset(R, na, subset=None, min_points=1, verbose=True):
    """Join measured cells with a valid FL readout and not excluded; recover per-point
    positions; sample the six FL label schemes + the fixed targets; preprocess spectra
    once. Returns everything the harness runs need, aligned to a single point/cell order.

    ``min_points`` keeps only cells with >= that many measured points (a robustness knob:
    with min_points>=5 the analysis excludes single/sparse-point cells entirely, so the
    result cannot be an artifact of the point-count structure)."""
    t0 = time.perf_counter()
    # ---- analysis cells: measured AND has FL AND not excluded AND >= min_points --
    measured = set(int(c) for c in np.unique(R["pt_cid"]))
    _uc, _cc = np.unique(R["pt_cid"], return_counts=True)
    pt_count = {int(c): int(n) for c, n in zip(_uc, _cc)}   # measured points per cell
    # whole-cell-mean over the LABEL mask requires the cell to have a valid FL; we
    # compute the mask-mean for ALL measured cells, then drop cells whose FL is NaN.
    analysis_ids = sorted(c for c in measured
                          if c not in R["excluded"] and c in R["fl_stored"]
                          and pt_count.get(c, 0) >= int(min_points))
    if verbose and int(min_points) > 1:
        print(f"  min_points={min_points}: kept {len(analysis_ids)} cells with "
              f">= {min_points} measured points")
    if subset is not None:
        analysis_ids = analysis_ids[:int(subset)]
    idset = set(analysis_ids)
    cell_row = {c: i for i, c in enumerate(analysis_ids)}
    Nc = len(analysis_ids)

    # ---- whole-cell-mean RAW FL over the label mask (canonical "global") --------
    ids_arr = np.array(analysis_ids, dtype=np.int64)
    means_raw = _ndi.mean(R["fl2d"], R["labels"], index=ids_arr)   # per-cell mask mean
    global_by_cell = {c: float(m) for c, m in zip(analysis_ids, means_raw)}

    # ---- flat-field model, re-estimated from the RAW FL plane -------------------
    ff_model = _fl.estimate_flatfield(R["fl2d"], cell_mask=(R["labels"] > 0), method="local")
    shape = R["fl2d"].shape

    def divisor(x, y):
        return _fl.flatfield_divisor(ff_model, x, y, shape)

    # cell centroid divisor (for global_corr + T_cell_corr), keyed by cell
    cell_xy = {c["id"]: (c["x"], c["y"]) for c in R["cells"]}
    div_cell = {}
    for c in analysis_ids:
        x, y = cell_xy.get(c, (None, None))
        div_cell[c] = divisor(x, y) if (x is not None and y is not None) else 1.0
    T_cell_raw = np.array([global_by_cell[c] for c in analysis_ids], dtype=float)
    T_cell_corr = np.array([global_by_cell[c] / div_cell[c] for c in analysis_ids], dtype=float)
    area = np.array([R["area_by_id"].get(c, np.nan) for c in analysis_ids], dtype=float)

    # ---- recover per-point (x, y) via provenance (deterministic outline placement) --
    pspec_dict = defaultdict(dict)
    prow = {}
    for i, (cid, sub) in enumerate(zip(R["pt_cid"], R["pt_sub"])):
        cid = int(cid)
        if cid in idset:
            pspec_dict[cid][int(sub)] = R["pt_spec"][i]
            prow[(cid, int(sub))] = i
    cells_sub = [c for c in R["cells"] if c["id"] in idset]
    prov = provenance_from_cells(dict(pspec_dict), cells_sub, R["labels"])
    if verbose:
        print(f"  provenance_complete = {prov['provenance_complete']}")

    r_px = spot_radius_px(na, LASER_NM, R["um_per_px"])
    fl_img = {FL_CHANNEL: R["fl2d"]}

    # ---- per-point: spectrum + 6 label schemes + fixed targets ------------------
    rows_spec, pt_cellrow = [], []
    lab = {s: [] for s in SCHEMES}
    T_local_raw_l, T_local_corr_l = [], []
    n_drop_xy = 0
    for pt in prov["points"]:
        cid, sub, xy = pt["cell_id"], pt["sub_idx"], pt["xy"]
        if xy is None:
            n_drop_xy += 1
            continue
        i = prow.get((cid, sub))
        if i is None:
            continue
        rows_spec.append(R["pt_spec"][i])
        pt_cellrow.append(cell_row[cid])
        d = divisor(xy[0], xy[1])
        flat = _cg.fl_over_spot(xy, fl_img, r_px, weight="flat")[FL_CHANNEL]
        airy = _cg.fl_over_spot(xy, fl_img, r_px, weight="airy")[FL_CHANNEL]
        g = global_by_cell[cid]
        lab["global_raw"].append(g)
        lab["global_corr"].append(g / div_cell[cid])
        lab["local_flat_raw"].append(flat)
        lab["local_flat_corr"].append(flat / d)
        lab["local_weighted_raw"].append(airy)
        lab["local_weighted_corr"].append(airy / d)
        T_local_raw_l.append(flat)          # T_local == local-flat footprint FL
        T_local_corr_l.append(flat / d)

    Xpt_raw = np.asarray(rows_spec, dtype=np.float64)
    pt_cellrow = np.asarray(pt_cellrow, dtype=int)
    labels_arr = {s: np.asarray(v, dtype=float) for s, v in lab.items()}
    T_local_raw = np.asarray(T_local_raw_l, dtype=float)
    T_local_corr = np.asarray(T_local_corr_l, dtype=float)

    # ---- preprocess ONCE (app parity; fit reads only wn -> leakage-free) --------
    cfg = load_config(CONFIG_PATH)
    pre = preprocessor_from_config(cfg)
    pre.fit(Xpt_raw, R["wn"])
    tpre = time.perf_counter()
    Xpt = np.asarray(pre.transform(Xpt_raw), dtype=np.float64)
    if verbose:
        print(f"  preprocessed {Xpt.shape[0]} points x {Xpt.shape[1]} wn "
              f"in {time.perf_counter()-tpre:.1f}s (despike={pre.despike_enabled}, "
              f"baseline={pre.baseline_method})")

    # stored-scalar sanity: our label-mask global vs the stored outline-polygon scalar
    stored = np.array([R["fl_stored"][c] for c in analysis_ids], dtype=float)
    rho_sanity = spearmanr(T_cell_raw, stored).statistic

    # flat-field magnitude (divisor spread across the analysis cells)
    dvals = np.array([div_cell[c] for c in analysis_ids], dtype=float)

    if verbose:
        print(f"  built dataset in {time.perf_counter()-t0:.1f}s  "
              f"(Nc={Nc}, P={len(Xpt)}, dropped-no-xy={n_drop_xy})")
        print(f"  sanity: rho(label-mask global FL, stored per-cell FL scalar) = {rho_sanity:.4f}")
        if rho_sanity < 0.8:
            print("  *** NOTE: the stored per-cell FL readout disagrees with a plain regionprops")
            print("      mean of the saved fluorescence.tif (labels/outlines/FL are mutually")
            print("      consistent, so this is a stored-readout PROCESSING difference, not a")
            print("      frame/ID mismatch). This experiment uses the image-derived FL (the spec's")
            print("      regionprops definition) throughout, so it is internally consistent; but the")
            print("      shipped readout (Explore gate / published baseline) computes FL differently.")
        print(f"  flat-field divisor across cells: median={np.median(dvals):.3f} "
              f"[{np.percentile(dvals,5):.3f}, {np.percentile(dvals,95):.3f}] "
              f"(1.0 = no correction; spread => between-cell rescale)")

    return dict(
        analysis_ids=analysis_ids, Nc=Nc, cell_row=cell_row, pt_cellrow=pt_cellrow,
        Xpt=Xpt, Xpt_raw=Xpt_raw, wn=pre.wavenumbers_, labels=labels_arr,
        T_local_raw=T_local_raw, T_local_corr=T_local_corr,
        T_cell_raw=T_cell_raw, T_cell_corr=T_cell_corr,
        area=area, thr=R["thr"], pre=pre, ff_divisor_spread=dvals,
        rho_sanity=rho_sanity, n_drop_xy=n_drop_xy, na=na,
        r_px=r_px, um_per_px=R["um_per_px"])


# ------------------------------------------------------------------- estimators
class _MeanReg:
    """Predict the training-label mean (the null 'no-Raman' baseline)."""
    def fit(self, X, y):
        self.m_ = float(np.mean(y)); return self
    def predict(self, X):
        return np.full(X.shape[0], self.m_)


def estimator_factories(rf_trees):
    return {
        "null": lambda: _MeanReg(),
        "ridge": lambda: make_pipeline(StandardScaler(), Ridge(alpha=10.0)),
        "pls": lambda: make_pipeline(StandardScaler(), PLSRegression(n_components=15)),
        "rf": lambda: RandomForestRegressor(n_estimators=int(rf_trees), n_jobs=-1,
                                            random_state=SEED),
    }


# ---------------------------------------------------------- point-level OOF CV
def oof_point_preds(make_est, Xpt, y_label, pt_cellrow, cell_strat,
                    n_splits=N_SPLITS, n_repeats=N_REPEATS, seed=SEED):
    """Per-point OOF predictions from a point model trained on `y_label`, with folds
    grouped BY CELL (a test cell's points never train). Mirrors the harness's
    make_allpts grouping + repeated StratifiedKFold, but returns per-point predictions
    (averaged over repeats) so they can be scored against a per-point target OR
    mean-pooled to a per-cell score. cell_strat stratifies the CELL split."""
    Nc = len(cell_strat)
    P = len(y_label)
    acc = np.zeros(P); cnt = np.zeros(P)
    ok = np.isfinite(y_label)
    for rep in range(n_repeats):
        skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=seed + rep)
        for tr_cells, te_cells in skf.split(np.zeros(Nc), cell_strat):
            tr_set, te_set = set(tr_cells.tolist()), set(te_cells.tolist())
            trm = np.array([r in tr_set for r in pt_cellrow]) & ok
            tem = np.array([r in te_set for r in pt_cellrow])
            if trm.sum() == 0 or tem.sum() == 0:
                continue
            est = make_est()
            est.fit(Xpt[trm], y_label[trm])
            acc[tem] += np.asarray(est.predict(Xpt[tem])).ravel()
            cnt[tem] += 1
    return acc / np.maximum(cnt, 1)


def pool_to_cell(point_pred, pt_cellrow, Nc):
    """Mean-pool per-point predictions to a per-cell score (aligned to cell rows)."""
    s = np.zeros(Nc); n = np.zeros(Nc)
    np.add.at(s, pt_cellrow, point_pred)
    np.add.at(n, pt_cellrow, 1.0)
    return s / np.maximum(n, 1)


# ------------------------------------------------------------------- metrics
def _rho(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 3:
        return float("nan")
    return spearmanr(a[m], b[m]).statistic


def _cell_gather(pt_cellrow, Nc):
    """Return a VECTORIZED ragged gather: gather(bc) -> the point indices belonging to the
    resampled cell rows `bc`, with no Python-level per-cell loop (the naive
    concatenate-2044-arrays-per-bootstrap was the full-N bottleneck)."""
    order = np.argsort(pt_cellrow, kind="stable")       # point idx grouped by cell
    counts = np.bincount(pt_cellrow, minlength=Nc)
    starts = np.zeros(Nc, dtype=np.int64)
    starts[1:] = np.cumsum(counts)[:-1]

    def gather(bc):
        lengths = counts[bc]
        total = int(lengths.sum())
        if total == 0:
            return np.empty(0, dtype=np.int64)
        seg_off = np.repeat(np.cumsum(lengths) - lengths, lengths)   # output start of each seg
        within = np.arange(total) - seg_off                          # 0..len-1 within each seg
        flat_start = np.repeat(starts[bc], lengths)
        return order[flat_start + within]
    return gather


def boot_ci_cells(metric_fn, pt_cellrow, Nc, n_boot=1000, seed=SEED):
    """Bootstrap CI of a point-level metric, resampling CELLS (respecting within-cell
    dependence). metric_fn(point_index_array) -> scalar."""
    rng = np.random.default_rng(seed)
    gather = _cell_gather(pt_cellrow, Nc)
    vals = []
    for _ in range(n_boot):
        idx = gather(rng.integers(0, Nc, Nc))
        try:
            v = metric_fn(idx)
            if v == v:
                vals.append(v)
        except Exception:
            pass
    if not vals:
        return float("nan"), float("nan")
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def _pearson(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 3 or np.std(a[m]) == 0 or np.std(b[m]) == 0:
        return float("nan")
    return float(pearsonr(a[m], b[m])[0])


def _r2(target, pred):
    """R^2 of `pred` as an estimate of `target` (NOT scale-invariant). Meaningful only
    where pred is on the target's scale (label basis == target basis); across mismatched
    label/target scales it reflects that mismatch, so read rho/Pearson instead there."""
    m = np.isfinite(target) & np.isfinite(pred)
    if m.sum() < 3:
        return float("nan")
    t, p = target[m], pred[m]
    ss_tot = np.sum((t - t.mean()) ** 2)
    return float(1 - np.sum((t - p) ** 2) / ss_tot) if ss_tot > 0 else float("nan")


def continuous_detail(point_pred, cellp, D, est, n_boot):
    """Spec sec.5.1 detail: rho [bootstrap CI/cells] + Pearson + R^2 for every label
    scheme, at the two PRIMARY yardsticks (T_local_raw = point-level; T_cell_raw =
    cell-level), for one estimator."""
    Nc, pcr = D["Nc"], D["pt_cellrow"]
    print(f"\n--- detail (estimator: {est}); rho [95% CI over cells] / Pearson / R^2 ---")
    # T_local_raw (point-level)
    tv = D["T_local_raw"]
    print(f"  target = T_local_raw  (point-level; PRIMARY)")
    print(f"    {'label scheme':22s} {'rho':>7s} {'[95% CI]':>16s} {'Pearson':>8s} {'R^2':>8s}")
    for scheme in SCHEMES:
        pp = point_pred[(scheme, est)]
        rho = _rho(pp, tv)
        lo, hi = boot_ci_cells(lambda idx, _p=pp: _rho(_p[idx], tv[idx]), pcr, Nc, n_boot=n_boot)
        print(f"    {scheme:22s} {rho:7.3f} [{lo:+.3f},{hi:+.3f}] {_pearson(pp,tv):8.3f} {_r2(tv,pp):8.3f}")
    # T_cell_raw (cell-level)
    tvc = D["T_cell_raw"]
    print(f"  target = T_cell_raw   (cell-level; confirmatory, ties to published rho~0.42)")
    print(f"    {'label scheme':22s} {'rho':>7s} {'[95% CI]':>16s} {'Pearson':>8s} {'R^2':>8s}")
    for scheme in SCHEMES:
        cp = cellp[(scheme, est)]
        rho = _rho(cp, tvc)
        lo, hi = boot_ci(lambda a, b: _rho(a, b), tvc, cp, n_boot=max(500, n_boot))
        print(f"    {scheme:22s} {rho:7.3f} [{lo:+.3f},{hi:+.3f}] {_pearson(cp,tvc):8.3f} {_r2(tvc,cp):8.3f}")


def within_between_decomp(point_pred, D, est, pt_cellrow, Nc, n_boot):
    """Decompose the local-vs-global advantage at T_local_raw into a BETWEEN-cell
    component (cell-mean prediction vs cell-mean target) and a WITHIN-cell component
    (point residuals about the cell mean). This reconciles the paired-Delta with the
    synthetic positive control: if the gain is mostly BETWEEN-cell, it is a
    measurement-basis effect (a spot-trained model predicts a spot-sampled target's
    between-cell ranking better), NOT the subcellular within-cell locality the
    hypothesis is about. The within-cell component is the honest test of subcellular
    co-localization — and is thin here (~2.6 points/cell)."""
    tv = D["T_local_raw"]
    tcell = pool_to_cell(tv, pt_cellrow, Nc)
    tv_within = tv - tcell[pt_cellrow]
    # cells with >=2 points carry within-cell signal; restrict the within metric to them
    npts = np.bincount(pt_cellrow, minlength=Nc)
    multi = npts[pt_cellrow] >= 2
    print(f"  (within-cell metric uses the {int(multi.sum())} points in "
          f"{int((npts>=2).sum())} cells that have >=2 points)")
    comp = {}
    for scheme in ["global_raw", "local_flat_raw", "local_weighted_raw"]:
        pp = point_pred[(scheme, est)]
        pcell = pool_to_cell(pp, pt_cellrow, Nc)
        pp_within = pp - pcell[pt_cellrow]
        rb = _rho(pcell, tcell)
        rw = _rho(pp_within[multi], tv_within[multi])
        comp[scheme] = (rb, rw)
        print(f"    {scheme:20s}  between-cell rho={rb:+.3f}   within-cell rho={rw:+.3f}")
    # paired within-cell Delta (local_flat - global), bootstrap over cells (multi-pt only)
    pl = point_pred[("local_flat_raw", est)]
    pg = point_pred[("global_raw", est)]
    plc = pool_to_cell(pl, pt_cellrow, Nc); pgc = pool_to_cell(pg, pt_cellrow, Nc)
    pl_w = (pl - plc[pt_cellrow]); pg_w = (pg - pgc[pt_cellrow])
    obs_b = comp["local_flat_raw"][0] - comp["global_raw"][0]
    obs_w = comp["local_flat_raw"][1] - comp["global_raw"][1]
    rng = np.random.default_rng(SEED)
    gather = _cell_gather(pt_cellrow, Nc)
    db, dw = [], []
    for _ in range(n_boot):
        bc = rng.integers(0, Nc, Nc)
        idx = gather(bc)
        # between: recompute cell-means on resampled cells
        db.append(_rho(plc[bc], tcell[bc]) - _rho(pgc[bc], tcell[bc]))
        mw = multi[idx]
        dw.append(_rho(pl_w[idx][mw], tv_within[idx][mw]) - _rho(pg_w[idx][mw], tv_within[idx][mw]))
    db = np.array([v for v in db if v == v]); dw = np.array([v for v in dw if v == v])
    print(f"  Delta BETWEEN-cell (local-global) = {obs_b:+.3f} "
          f"[{np.percentile(db,2.5):+.3f}, {np.percentile(db,97.5):+.3f}]")
    print(f"  Delta WITHIN-cell  (local-global) = {obs_w:+.3f} "
          f"[{np.percentile(dw,2.5):+.3f}, {np.percentile(dw,97.5):+.3f}]   "
          f"<- the true subcellular-locality test")


def paired_delta_point(pred_a, pred_b, target, pt_cellrow, Nc, n_boot=1000, seed=SEED):
    """Paired Delta = rho(pred_a, target) - rho(pred_b, target) at a fixed per-point
    target, with a paired-bootstrap CI over cells (same resample for both)."""
    obs = _rho(pred_a, target) - _rho(pred_b, target)
    rng = np.random.default_rng(seed)
    gather = _cell_gather(pt_cellrow, Nc)
    d = []
    for _ in range(n_boot):
        idx = gather(rng.integers(0, Nc, Nc))
        d.append(_rho(pred_a[idx], target[idx]) - _rho(pred_b[idx], target[idx]))
    d = np.array([v for v in d if v == v])
    return obs, float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))


# -------------------------------------------------------- dead-cell detection
def dead_detection(cell_pred, T_cell_truth, area, k):
    """R-precision (=Precision@k=Recall@k), enrichment, PR-AUC, ROC-AUC of ranking
    cells by cell_pred against 'dead = top-k% of T_cell_truth'."""
    Nc = len(T_cell_truth)
    npos = max(1, int(round(k * Nc)))
    true_top = set(np.argsort(T_cell_truth)[::-1][:npos].tolist())
    ybin = np.array([1 if i in true_top else 0 for i in range(Nc)])
    pred_top = set(np.argsort(cell_pred)[::-1][:npos].tolist())
    rprec = len(pred_top & true_top) / npos
    out = dict(npos=npos, rprec=rprec, enrich=rprec / k,
               pr_auc=average_precision_score(ybin, cell_pred),
               roc_auc=roc_auc_score(ybin, cell_pred))
    return out, ybin, npos


def dead_set_jaccard(raw_vals, corr_vals, k):
    Nc = len(raw_vals)
    npos = max(1, int(round(k * Nc)))
    A = set(np.argsort(raw_vals)[::-1][:npos].tolist())
    B = set(np.argsort(corr_vals)[::-1][:npos].tolist())
    return len(A & B) / len(A | B), npos


# ------------------------------------------------------------------- run
def run_experiment(D, args):
    Nc, pt_cellrow = D["Nc"], D["pt_cellrow"]
    Xpt = D["Xpt"]
    facs = estimator_factories(args.rf_trees)
    est_names = args.estimators
    n_boot = args.n_boot

    # cell stratification for the CELL split (by binned whole-cell-mean FL) -- shared
    cell_strat = strat_bins(D["T_cell_raw"], min(10, max(2, Nc // 20)))

    targets = {"T_local_raw": ("point", D["T_local_raw"]),
               "T_local_corr": ("point", D["T_local_corr"]),
               "T_cell_raw": ("cell", D["T_cell_raw"]),
               "T_cell_corr": ("cell", D["T_cell_corr"])}

    # ---- compute per-point OOF predictions once per (label scheme x estimator) ---
    print("\ncomputing OOF point predictions (grouped-by-cell CV) ...")
    point_pred = {}   # (scheme, est) -> per-point preds
    cellp = {}        # (scheme, est) -> per-cell mean-pooled preds
    for est in est_names:
        for scheme in SCHEMES:
            t0 = time.perf_counter()
            pp = oof_point_preds(facs[est], Xpt, D["labels"][scheme], pt_cellrow,
                                 cell_strat, n_repeats=args.n_repeats)
            point_pred[(scheme, est)] = pp
            cellp[(scheme, est)] = pool_to_cell(pp, pt_cellrow, Nc)
            if args.verbose_folds:
                print(f"    {est:6s} <- {scheme:20s} {time.perf_counter()-t0:5.1f}s")
    # morphology-only cell baseline (area), and null-cell (mean) -- for dead detection
    print("done.\n")
    primary_est = est_names[-1] if est_names[-1] != "null" else est_names[0]

    # =====================================================================
    # 1) CONTINUOUS GRID  (rho of each label scheme, vs each fixed target)
    # =====================================================================
    print("#" * 78)
    print("# CONTINUOUS GRID -- Spearman rho(model prediction, FIXED evaluation target)")
    print("#   rows = training-label scheme; compare labels only WITHIN a target column.")
    print("#" * 78)
    for est in est_names:
        print(f"\n--- estimator: {est} ---")
        hdr = f"{'label scheme':20s}"
        for tn in targets:
            hdr += f" {tn:>14s}"
        print(hdr)
        for scheme in SCHEMES:
            line = f"{scheme:20s}"
            for tn, (level, tv) in targets.items():
                if level == "point":
                    rho = _rho(point_pred[(scheme, est)], tv)
                else:
                    rho = _rho(cellp[(scheme, est)], tv)
                line += f" {rho:14.3f}"
            print(line)
    # detailed rho[CI]/Pearson/R^2 at the two primary yardsticks (spec sec.5.1)
    continuous_detail(point_pred, cellp, D, primary_est, n_boot)

    # =====================================================================
    # 2) PRIMARY PAIRED TESTS  (at a fixed target, only the label varies)
    # =====================================================================
    print("\n" + "#" * 78)
    print("# PRIMARY PAIRED TESTS -- Delta rho at a FIXED target (paired-bootstrap CI/cells)")
    print("#" * 78)
    for est in est_names:
        if est == "null":
            continue
        print(f"\n--- estimator: {est} ---")
        for tn, src, corr in [("T_local_raw", "raw", False), ("T_local_corr", "corr", True)]:
            tv = targets[tn][1]
            g = f"global_{'corr' if corr else 'raw'}"
            lf = f"local_flat_{'corr' if corr else 'raw'}"
            lw = f"local_weighted_{'corr' if corr else 'raw'}"
            # locality: local-flat vs global
            obs, lo, hi = paired_delta_point(point_pred[(lf, est)], point_pred[(g, est)],
                                             tv, pt_cellrow, Nc, n_boot=n_boot)
            verdict = "LOCAL WINS" if lo > 0 else ("GLOBAL WINS" if hi < 0 else "no effect (CI spans 0)")
            print(f"  [{tn}] locality  Delta(local_flat - global) = {obs:+.3f} "
                  f"[{lo:+.3f}, {hi:+.3f}]   -> {verdict}")
            # weighting: local-weighted vs local-flat
            obs2, lo2, hi2 = paired_delta_point(point_pred[(lw, est)], point_pred[(lf, est)],
                                                tv, pt_cellrow, Nc, n_boot=n_boot)
            verdict2 = "WEIGHTED WINS" if lo2 > 0 else ("FLAT WINS" if hi2 < 0 else "no effect (CI spans 0)")
            print(f"  [{tn}] weighting Delta(weighted - flat)     = {obs2:+.3f} "
                  f"[{lo2:+.3f}, {hi2:+.3f}]   -> {verdict2}")

    # =====================================================================
    # 1b) WITHIN- vs BETWEEN-CELL DECOMPOSITION of the local advantage
    # =====================================================================
    print("\n" + "#" * 78)
    print("# WITHIN- vs BETWEEN-CELL DECOMPOSITION (T_local_raw, estimator: "
          f"{primary_est})")
    print("#   Splits the local-vs-global gain: BETWEEN-cell = measurement-basis effect")
    print("#   (spot-trained predicts a spot-sampled target better); WITHIN-cell = the")
    print("#   genuine subcellular co-localization the hypothesis is about.")
    print("#" * 78)
    within_between_decomp(point_pred, D, primary_est, pt_cellrow, Nc, n_boot)

    # =====================================================================
    # 3) NEGATIVE CONTROL (label permutation must collapse rho ~ 0)
    # =====================================================================
    print("\n" + "#" * 78)
    print("# NEGATIVE CONTROL -- permuted labels (must collapse to rho ~ 0)")
    print("#" * 78)
    rng = np.random.default_rng(SEED)
    est = primary_est
    perm = rng.permutation(len(D["labels"]["local_flat_raw"]))
    pp = oof_point_preds(facs[est], Xpt, D["labels"]["local_flat_raw"][perm], pt_cellrow,
                         cell_strat, n_repeats=1)
    print(f"  {est} trained on SHUFFLED local_flat_raw, scored vs T_local_raw: "
          f"rho = {_rho(pp, D['T_local_raw']):.3f}   (must be ~0)")

    # =====================================================================
    # 4) DEAD-CELL DETECTION  (cell-level; dead = top-k% of whole-cell-mean FL)
    # =====================================================================
    print("\n" + "#" * 78)
    print("# DEAD-CELL DETECTION -- dead = top-k% of whole-cell-mean FL (T_cell_raw)")
    print("#   R-precision = Precision@k = Recall@k ; enrichment = R-prec / k")
    print("#   ROC-AUC is optimistic under 5-10% positives (read PR-AUC).")
    print("#" * 78)
    # degenerate baselines
    area_pred = _cell_area_oof(D, cell_strat, args)
    for k in DEAD_KS:
        print(f"\n--- k = {k:.0%} ---")
        _, ybin, npos = dead_detection(np.zeros(Nc), D["T_cell_raw"], D["area"], k)
        prev = ybin.mean()
        print(f"  {'model':28s} {'R-prec':>7s} {'enrich':>7s} {'PR-AUC':>7s} {'ROC-AUC':>8s}   (N_pos={npos})")
        print(f"  {'random (=k)':28s} {k:7.3f} {1.0:7.2f} {prev:7.3f} {0.5:8.3f}")
        print(f"  {'call-all-dead':28s} {prev:7.3f} {1.0:7.2f} {prev:7.3f} {0.5:8.3f}   (recall=1.0)")
        # models: mean-pooled predictions from local_flat_raw and global_raw (+ others)
        for scheme in ["global_raw", "local_flat_raw", "local_weighted_raw",
                       "global_corr", "local_flat_corr"]:
            for est in est_names:
                if est == "null":
                    continue
                cp = cellp[(scheme, est)]
                res, _, _ = dead_detection(cp, D["T_cell_raw"], D["area"], k)
                lo, hi = _boot_rprec(cp, D["T_cell_raw"], k, Nc, n_boot=n_boot)
                print(f"  {scheme+'->'+est:28s} {res['rprec']:7.3f} {res['enrich']:7.2f} "
                      f"{res['pr_auc']:7.3f} {res['roc_auc']:8.3f}   Rprec95%[{lo:.2f},{hi:.2f}]")
        # morphology-only + null
        res, _, _ = dead_detection(area_pred, D["T_cell_raw"], D["area"], k)
        print(f"  {'morphology-only (area)':28s} {res['rprec']:7.3f} {res['enrich']:7.2f} "
              f"{res['pr_auc']:7.3f} {res['roc_auc']:8.3f}")

    # =====================================================================
    # 5) JACCARD of raw vs corrected top-k dead sets
    # =====================================================================
    print("\n" + "#" * 78)
    print("# JACCARD -- does flat-field correction change WHICH cells are 'dead'?")
    print("#   J = |A  AND  B| / |A  OR  B| of top-k(T_cell_raw) vs top-k(T_cell_corr)")
    print("#" * 78)
    for k in DEAD_KS:
        j, npos = dead_set_jaccard(D["T_cell_raw"], D["T_cell_corr"], k)
        print(f"  k={k:.0%} (N_pos={npos}): Jaccard = {j:.3f}")

    # =====================================================================
    # 6) SYNTHETIC POSITIVE (sensitivity) CONTROL
    # =====================================================================
    positive_control(D, facs, primary_est, cell_strat, args)

    # =====================================================================
    # 7) CARDS
    # =====================================================================
    print_cards(D, args, est_names)


def _cell_area_oof(D, cell_strat, args):
    """Cell-level morphology-only baseline: OOF ridge on (area, log1p area) -> cell score."""
    Nc = D["Nc"]
    area = D["area"].reshape(-1, 1)
    feat = np.hstack([area, np.log1p(np.where(np.isfinite(area), area, 0.0))])
    feat = np.nan_to_num(feat)
    y = D["T_cell_raw"]
    acc = np.zeros(Nc); cnt = np.zeros(Nc)
    for rep in range(args.n_repeats):
        skf = StratifiedKFold(N_SPLITS, shuffle=True, random_state=SEED + rep)
        for tr, te in skf.split(np.zeros(Nc), cell_strat):
            m = make_pipeline(StandardScaler(), Ridge(alpha=1.0))
            m.fit(feat[tr], y[tr]); acc[te] += m.predict(feat[te]); cnt[te] += 1
    return acc / np.maximum(cnt, 1)


def _boot_rprec(cell_pred, truth, k, Nc, n_boot=1000, seed=SEED):
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n_boot):
        b = rng.integers(0, Nc, Nc)
        cp, tv = cell_pred[b], truth[b]
        npos = max(1, int(round(k * len(tv))))
        tt = set(np.argsort(tv)[::-1][:npos].tolist())
        pt = set(np.argsort(cp)[::-1][:npos].tolist())
        vals.append(len(pt & tt) / npos)
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def positive_control(D, facs, est, cell_strat, args):
    """Synthetic-injection sensitivity control (spec sec.6.8). Build a synthetic per-point
    FL that is a deterministic function of a real preprocessed Raman band (CH-stretch
    ~2900) plus noise, with a GUARANTEED, amplified WITHIN-cell component:

        f = z(CH-band per point);  f_between = cell-mean(f);  f_within = f - f_between
        S_local = f_between + K * f_within + noise      (K amplifies within-cell signal
                                                         to ~between-cell magnitude)
        S_global = cell-mean(S_local)   (~= f_between; the within part averages out)

    Because S_local's within-cell part is a real spectral quantity (K*f_within), a model
    trained on S_local (LOCAL labels) can recover it, while one trained on the cell-mean
    S_global (GLOBAL labels) structurally cannot. If the LOCAL-trained model does NOT beat
    the GLOBAL-trained one against the synthetic T_local (paired-Delta CI excludes 0), the
    pipeline is underpowered for within-cell locality and a real null would be
    'underpowered', not 'no locality'."""
    print("\n" + "#" * 78)
    print("# POSITIVE (sensitivity) CONTROL -- synthetic within-cell FL from a Raman band")
    print("#" * 78)
    wn = D["wn"]
    band = (wn >= 2850) & (wn <= 2960)          # CH-stretch: strong + point-variable
    if band.sum() < 3:
        band = (wn >= 1400) & (wn <= 1480)      # fallback: lipid CH2
    Nc, pcr = D["Nc"], D["pt_cellrow"]
    f = D["Xpt"][:, band].mean(axis=1)
    f = (f - f.mean()) / (f.std() or 1.0)
    f_between = pool_to_cell(f, pcr, Nc)[pcr]
    f_within = f - f_between
    sb = f_between.std() or 1.0
    sw = f_within.std() or 1e-9
    K = float(sb / sw)                          # amplify within to ~ between magnitude
    rng = np.random.default_rng(SEED)
    signal = f_between + K * f_within
    noise = rng.normal(0, 0.5 * (signal.std() or 1.0), size=len(f))
    S_local = signal + noise
    S_global = pool_to_cell(S_local, pcr, Nc)[pcr]     # cell-mean; within part averages out
    within = float(np.var(K * f_within))
    between = float(np.var(f_between))
    pp_local = oof_point_preds(facs[est], D["Xpt"], S_local, pcr, cell_strat, n_repeats=1)
    pp_global = oof_point_preds(facs[est], D["Xpt"], S_global, pcr, cell_strat, n_repeats=1)
    rho_local = _rho(pp_local, S_local)
    rho_global = _rho(pp_global, S_local)
    obs, lo, hi = paired_delta_point(pp_local, pp_global, S_local, pcr, Nc, n_boot=args.n_boot)
    print(f"  band = {int(wn[band][0])}-{int(wn[band][-1])} cm-1; within-cell amplify K={K:.2f}, "
          f"noise=0.5*sd(signal)")
    print(f"  injected within-cell var={within:.3f}  between-cell var={between:.3f} "
          f"(comparable => a strong within-cell effect is present to detect)")
    print(f"  {est}: rho(LOCAL-trained  vs synthetic T_local) = {rho_local:.3f}")
    print(f"  {est}: rho(GLOBAL-trained vs synthetic T_local) = {rho_global:.3f}")
    print(f"  synthetic within-cell locality Delta(local-global) = {obs:+.3f} [{lo:+.3f}, {hi:+.3f}]")
    detectable = lo > 0
    if detectable:
        print(f"  => POSITIVE CONTROL PASSED: with a known within-cell effect injected, the")
        print(f"     LOCAL-trained model beats the GLOBAL-trained one (Delta CI excludes 0)")
        print(f"     -- the pipeline CAN detect within-cell locality; a null would be real.")
    else:
        print(f"  => POSITIVE CONTROL FAILED -- a null WITHIN-cell result would be UNDERPOWERED,")
        print(f"     not 'no locality' (Delta CI includes 0).")
    return detectable


def print_cards(D, args, est_names):
    print("\n" + "#" * 78)
    print("# MODEL CARD + DATASET CARD")
    print("#" * 78)
    print("  MODEL CARD")
    print("    input representation : per-point Raman spectrum (point -> mean-pooled to cell)")
    print(f"    preprocessing        : crop[370,3100]/despike(WH,z>7)/arPLS(1e6)/SG(9,3)/L2 "
          f"(app parity, fit once)")
    print(f"    features (wn kept)   : {len(D['wn'])} ({D['wn'][0]:.0f}-{D['wn'][-1]:.0f} cm-1)")
    print(f"    estimators           : {', '.join(est_names)} "
          f"(ridge alpha=10; PLS n=15; RF n_estimators={args.rf_trees})")
    print(f"    prediction unit      : point; pooled to cell by mean for cell-level scores")
    print(f"    CV                   : {N_SPLITS}-fold x {args.n_repeats} repeats, "
          f"GROUPED by cell, seed={SEED}")
    print("  DATASET CARD")
    print(f"    N cells (spectrum+FL, not excluded) : {D['Nc']}")
    print(f"    N points (with recovered xy)        : {len(D['Xpt'])} "
          f"({len(D['Xpt'])/max(D['Nc'],1):.2f}/cell; dropped-no-xy={D['n_drop_xy']})")
    for k in DEAD_KS:
        npos = max(1, int(round(k * D["Nc"])))
        print(f"    N positives @ k={k:.0%}                  : {npos}")
    print(f"    laser-spot radius (FL px)           : {D['r_px']:.3f}  "
          f"(NA={D['na']}, 532nm, um_per_px={D['um_per_px']:.3f})")
    print(f"    per-fold train/test (cells)         : ~{int(0.8*D['Nc'])} / ~{int(0.2*D['Nc'])}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", nargs="?", default=DEFAULT_SESSION)
    ap.add_argument("--audit", action="store_true", help="print the session audit + spot radius and exit")
    ap.add_argument("--na", type=float, default=DEFAULT_NA, help="objective NA (NOT stored in session)")
    ap.add_argument("--subset", type=int, default=None, help="use only the first N measured cells (fast smoke)")
    ap.add_argument("--min-points", type=int, default=1,
                    help="keep only cells with >= this many measured points (robustness: "
                         "restrict to well-sampled cells so single-point cells can't drive the result)")
    ap.add_argument("--estimators", nargs="+", default=["null", "ridge", "pls", "rf"])
    ap.add_argument("--rf-trees", type=int, default=200)
    ap.add_argument("--n-repeats", type=int, default=N_REPEATS)
    ap.add_argument("--n-boot", type=int, default=1000)
    ap.add_argument("--quick", action="store_true", help="ridge+pls only, 1 repeat, 300 boot")
    ap.add_argument("--verbose-folds", action="store_true")
    args = ap.parse_args()
    if args.quick:
        args.estimators = ["null", "ridge", "pls"]
        args.n_repeats = 1
        args.n_boot = 300

    print(f"session   : {args.session}")
    print(f"seed={SEED}  {N_SPLITS}-fold x {args.n_repeats} repeats  "
          f"estimators={args.estimators}  NA={args.na}")
    print("NOTE: NA is not persisted in the session; using the CLI/default value above.\n")

    t0 = time.perf_counter()
    R = load_raw(args.session)
    print(f"[loaded session in {time.perf_counter()-t0:.1f}s]\n")
    audit(R, args.na)
    if args.audit:
        return
    D = build_dataset(R, args.na, subset=args.subset, min_points=args.min_points)
    run_experiment(D, args)
    print(f"\n[total runtime {time.perf_counter()-t0:.1f}s]")


if __name__ == "__main__":
    main()
