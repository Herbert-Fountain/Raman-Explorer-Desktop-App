"""Unit tests for the nuclear-vs-cytoplasm confound diagnostic.

Every threshold is checked from BOTH sides (a value that must pass and a value that
must block), because a guard that only ever sees the failing case cannot tell you
whether it would ever let anything through. The end-to-end tests build a synthetic
well with the SAME pathology as the real one — nuclear label == sampler point 0,
plus a thickness-driven amount difference — and a clean well that must pass.
"""
import numpy as np
import pytest

from raman.imaging import nucleus_confound as nc
from raman.imaging import nucleus_points as ncp


# --- net_band_area ---------------------------------------------------------------
def test_net_band_area_removes_a_sloped_pedestal():
    """The point of the local-linear baseline: a raw Raman spectrum sits on a huge
    fluorescence pedestal, and integrating it raw measures the pedestal."""
    wn = np.linspace(2600.0, 3200.0, 601)
    pedestal = 700.0 + 0.5 * (wn - 2600.0)
    band = 100.0 * np.exp(-0.5 * ((wn - 2900.0) / 40.0) ** 2)
    a = nc.net_band_area(pedestal + band, wn, 2800.0, 3020.0)[0]
    b = nc.net_band_area(pedestal, wn, 2800.0, 3020.0)[0]
    assert abs(b) < 1e-6 * abs(a), "a pure pedestal must integrate to ~zero net area"
    assert a == pytest.approx(np.trapezoid(band[(wn >= 2800) & (wn <= 3020)],
                                           wn[(wn >= 2800) & (wn <= 3020)]), rel=0.02)


def test_net_band_area_is_nan_when_a_flank_is_off_the_axis():
    wn = np.linspace(2850.0, 3000.0, 60)
    assert np.isnan(nc.net_band_area(np.ones(60), wn, 2800.0, 3020.0)[0])


def test_net_band_area_scales_with_amount():
    wn = np.linspace(2600.0, 3200.0, 601)
    band = 100.0 * np.exp(-0.5 * ((wn - 2900.0) / 40.0) ** 2)
    a = nc.net_band_area(np.vstack([700.0 + band, 700.0 + 3.0 * band]), wn, 2800.0, 3020.0)
    assert a[1] / a[0] == pytest.approx(3.0, rel=0.01)


# --- mask_adequacy ---------------------------------------------------------------
def _two_cells(nucleus_radius):
    """Two 40x40 px square cells with a centred circular 'nucleus' of the given radius."""
    lab = np.zeros((80, 120), dtype=np.int32)
    mask = np.zeros((80, 120), dtype=bool)
    yy, xx = np.mgrid[0:80, 0:120]
    for cid, (cx, cy) in enumerate(((30, 40), (90, 40)), start=1):
        lab[cy - 20:cy + 20, cx - 20:cx + 20] = cid
        mask |= ((xx - cx) ** 2 + (yy - cy) ** 2) <= nucleus_radius ** 2
    return mask, lab


def test_mask_adequacy_area_fraction_and_zero_counts():
    mask, lab = _two_cells(11)                      # pi*121 / 1600 = 23.8%
    m = nc.mask_adequacy(mask, lab, [1, 2])
    assert m["median_nucleus_area_fraction"] == pytest.approx(0.238, abs=0.02)
    assert m["n_cells"] == 2 and m["n_cells_zero_nucleus"] == 0
    assert m["mask_outside_cells_fraction"] == pytest.approx(0.0, abs=1e-9)


def test_mask_adequacy_counts_cells_with_no_nucleus_and_pixels_outside_cells():
    mask, lab = _two_cells(11)
    mask[:, 60:] = False                            # cell 2 loses its nucleus
    mask[0:6, 0:6] = True                           # 36 px of mask in the background
    m = nc.mask_adequacy(mask, lab, [1, 2])
    assert m["n_cells_zero_nucleus"] == 1
    assert m["zero_nucleus_fraction"] == pytest.approx(0.5)
    assert 0.0 < m["mask_outside_cells_fraction"] < 0.2


def test_mask_adequacy_reports_none_rather_than_a_pass_when_inputs_are_missing():
    mask, lab = _two_cells(11)
    for m in (nc.mask_adequacy(None, lab, [1]), nc.mask_adequacy(mask, None, [1]),
              nc.mask_adequacy(mask, np.zeros((5, 5), int), [1])):
        assert m["median_nucleus_area_fraction"] is None
        assert m["mask_outside_cells_fraction"] is None


# --- geometric control + correlations --------------------------------------------
def test_geometric_control_labels_are_point_zero_versus_the_rest():
    psp = {1: {0: None, 1: None, 3: None}, 2: {0: None}}
    lab = nc.geometric_control_labels(psp)
    assert lab[(1, 0)] == "nuclear" and lab[(1, 1)] == "cytoplasm"
    assert lab[(1, 3)] == "cytoplasm" and lab[(2, 0)] == "nuclear"
    assert set(nc.geometric_control_labels(psp, [2])) == {(2, 0)}


def test_closure_correlation_is_negative_for_pure_amount_differences():
    """Build cells that differ ONLY in how much cell was under the laser: a fixed
    substrate spectrum plus a variable amount of a fixed cell spectrum, L2-normalised.
    No chemistry changes at all, yet the paired deltas anticorrelate across windows."""
    wn = np.linspace(400.0, 3100.0, 400)
    substrate = np.exp(-0.5 * ((wn - 1097.0) / 25.0) ** 2)
    cell = np.exp(-0.5 * ((wn - 2930.0) / 60.0) ** 2) + 0.4 * np.exp(-0.5 * ((wn - 1660.0) / 30.0) ** 2)
    rng = np.random.default_rng(3)
    rows = []
    for _ in range(40):
        t_nuc, t_cyt = rng.uniform(1.5, 4.0), 1.0
        a = substrate + t_nuc * cell
        b = substrate + t_cyt * cell
        rows.append(a / np.linalg.norm(a) - b / np.linalg.norm(b))
    r = nc.closure_correlation(np.asarray(rows), wn)
    assert r is not None and r <= nc.CLOSURE_R_REPORT_ONLY, \
        f"closure signature not detected (r={r})"


def test_closure_correlation_ALSO_fires_on_a_real_composition_change():
    """WHY the fingerprint-vs-CH anticorrelation is reported and not gated on.

    Same total amount in both regions, one band genuinely up in region A, magnitude
    varying cell to cell. L2 normalisation propagates that one real band into an
    opposite CH change, so the statistic that first exposed the confound also fires
    on real biology. Gating on it would refuse true results; this test is the proof
    and it must go RED if anyone promotes CLOSURE_R_REPORT_ONLY to a blocker."""
    wn = np.linspace(400.0, 3100.0, 400)
    base = np.exp(-0.5 * ((wn - 2930.0) / 60.0) ** 2) + np.exp(-0.5 * ((wn - 1097.0) / 25.0) ** 2)
    rng = np.random.default_rng(4)
    rows = []
    for _ in range(40):
        a = base + rng.uniform(0.1, 0.4) * np.exp(-0.5 * ((wn - 785.0) / 20.0) ** 2)
        b = base.copy()
        rows.append(a / np.linalg.norm(a) - b / np.linalg.norm(b))
    r = nc.closure_correlation(np.asarray(rows), wn)
    assert r is not None and r <= nc.CLOSURE_R_REPORT_ONLY, (
        "the fingerprint-vs-CH anticorrelation is not specific to the amount confound")
    assert nc.assess({**_CLEAN, "closure_r": r}).verdict == "ok", (
        "closure_r must not block on its own — it fires on real biology too")


def test_closure_correlation_is_none_when_a_window_is_outside_the_axis():
    wn = np.linspace(900.0, 1500.0, 60)             # no CH stretch recorded
    assert nc.closure_correlation(np.random.default_rng(0).normal(size=(10, 60)), wn) is None


def test_delta_correlation_rejects_degenerate_input():
    assert nc.delta_correlation([1.0, 2.0], [1.0, 2.0]) is None       # too short
    assert nc.delta_correlation(np.ones(10), np.arange(10.0)) is None  # zero variance


# --- amount_ratio ----------------------------------------------------------------
def _amount_fixture(nuclear_scale):
    wn = np.linspace(2600.0, 3200.0, 601)
    band = 100.0 * np.exp(-0.5 * ((wn - 2900.0) / 40.0) ** 2)
    raw, labels = {}, {}
    for cid in range(1, 9):
        raw[cid] = {0: 700.0 + nuclear_scale * band, 1: 700.0 + band}
        labels[(cid, 0)] = "nuclear"
        labels[(cid, 1)] = "cytoplasm"
    return raw, wn, labels


def test_amount_ratio_measures_the_un_normalised_thickness_difference():
    raw, wn, labels = _amount_fixture(2.6)
    m = nc.amount_ratio(raw, wn, labels)
    assert m["ch_amount_ratio"] == pytest.approx(2.6, rel=0.02)
    assert m["n_amount_nuclear"] == 8 and m["n_amount_cytoplasm"] == 8


def test_amount_ratio_uses_the_median_so_one_cosmic_spike_cannot_set_it():
    raw, wn, labels = _amount_fixture(1.0)
    raw[1][0] = raw[1][0] + 60000.0 * (np.abs(wn - 2900.0) < 3)     # one huge spike
    assert nc.amount_ratio(raw, wn, labels)["ch_amount_ratio"] == pytest.approx(1.0, rel=0.05)


def test_amount_ratio_is_none_without_raw_spectra():
    assert nc.amount_ratio(None, None, {})["ch_amount_ratio"] is None


# --- amount_coupling: the criterion the block actually rests on ------------------
def _coupling_fixture(*, thickness_varies, real_band, n=40, seed=8):
    """Per-cell paired raw + L2-normalised spectra. ``thickness_varies`` scales how
    much CELL (as opposed to constant substrate) the nuclear point sees;
    ``real_band`` adds a genuine, cell-varying nuclear band at matched amount."""
    wn_raw = np.linspace(200.0, 3400.0, 500)
    wn = np.linspace(400.0, 3100.0, 300)
    substrate = np.exp(-0.5 * ((wn_raw - 1097.0) / 25.0) ** 2)
    cellsp = np.exp(-0.5 * ((wn_raw - 2930.0) / 60.0) ** 2)
    rng = np.random.default_rng(seed)
    raw, labels, rows, ids = {}, {}, [], []
    for cid in range(1, n + 1):
        t = rng.uniform(1.5, 4.0) if thickness_varies else 1.0
        extra = (rng.uniform(0.1, 0.5) * np.exp(-0.5 * ((wn_raw - 785.0) / 15.0) ** 2)
                 if real_band else 0.0)
        a = 700.0 + substrate + t * cellsp + extra
        b = 700.0 + substrate + cellsp
        raw[cid] = {0: a, 1: b}
        labels[(cid, 0)], labels[(cid, 1)] = "nuclear", "cytoplasm"
        pa = np.interp(wn, wn_raw, a - 700.0); pb = np.interp(wn, wn_raw, b - 700.0)
        rows.append(pa / np.linalg.norm(pa) - pb / np.linalg.norm(pb))
        ids.append(cid)
    return raw, wn_raw, labels, np.asarray(rows), ids, wn


def test_amount_coupling_fires_when_thickness_drives_the_difference():
    raw, wn_raw, labels, deltas, ids, wn = _coupling_fixture(
        thickness_varies=True, real_band=False)
    r, n_used = nc.amount_coupling(raw, wn_raw, labels, deltas, ids, wn)
    assert n_used == 40
    assert r is not None and abs(r) >= nc.AMOUNT_COUPLING_R_MAX, r


def test_amount_coupling_stays_quiet_for_a_real_band_at_matched_amount():
    """The discrimination that closure_r could not make: a genuine, cell-varying
    nuclear band with the SAME total signal in both regions must not trip the gate."""
    raw, wn_raw, labels, deltas, ids, wn = _coupling_fixture(
        thickness_varies=False, real_band=True)
    r, _n = nc.amount_coupling(raw, wn_raw, labels, deltas, ids, wn)
    assert r is None or abs(r) < nc.AMOUNT_COUPLING_R_MAX, f"false closure block (r={r})"


def test_amount_coupling_is_none_without_raw_spectra():
    _raw, wn_raw, labels, deltas, ids, wn = _coupling_fixture(
        thickness_varies=True, real_band=False)
    assert nc.amount_coupling(None, wn_raw, labels, deltas, ids, wn) == (None, 0)


# --- sub0_share ------------------------------------------------------------------
def test_sub0_share_counts_only_the_nuclear_points_of_the_listed_cells():
    labels = {(1, 0): "nuclear", (1, 1): "cytoplasm", (2, 2): "nuclear",
              (3, 0): "nuclear"}
    s = nc.sub0_share(labels, [1, 2])
    assert s["n_nuclear_points_used"] == 2 and s["n_nuclear_points_sub0"] == 1
    assert s["sub0_share_of_nuclear"] == pytest.approx(0.5)
    assert s["n_cells_with_nuclear_point"] == 2


# --- assess: every threshold from both sides -------------------------------------
_CLEAN = {"geometric_control_r": 0.20, "closure_r": 0.05, "ch_amount_ratio": 1.05,
          "amount_coupling_r": 0.10, "n_amount_coupling_cells": 60,
          "amount_coupling_p": 0.45,
          "median_nucleus_area_fraction": 0.22, "mask_outside_cells_fraction": 0.05,
          "zero_nucleus_fraction": 0.03, "n_paired_cells": 60,
          "unrecorded_npts_fraction": 0.0}


def test_assess_passes_a_clean_well():
    rep = nc.assess(_CLEAN)
    assert rep.verdict == "ok" and not rep.blockers and not rep.warnings
    assert not rep.not_evaluated


_SIG = {"amount_coupling_p": 1e-6}       # "and not chance", for the coupling criterion


@pytest.mark.parametrize("key,bad,good,phrase,extra", [
    ("geometric_control_r", nc.GEOMETRIC_CONTROL_R_MAX, nc.GEOMETRIC_CONTROL_R_MAX - 0.01,
     "not what produced this difference", {}),
    ("amount_coupling_r", nc.AMOUNT_COUPLING_R_MAX, nc.AMOUNT_COUPLING_R_MAX - 0.01,
     "closure", _SIG),
    ("amount_coupling_r", -nc.AMOUNT_COUPLING_R_MAX, -nc.AMOUNT_COUPLING_R_MAX + 0.01,
     "closure", _SIG),
    ("ch_amount_ratio", nc.CH_AMOUNT_RATIO_MAX, nc.CH_AMOUNT_RATIO_MAX - 0.01,
     "thickness-matched", {}),
    ("median_nucleus_area_fraction", nc.MIN_NUCLEUS_AREA_FRACTION - 1e-6,
     nc.MIN_NUCLEUS_AREA_FRACTION, "not finding nuclei", {}),
    ("mask_outside_cells_fraction", nc.MAX_MASK_OUTSIDE_CELLS,
     nc.MAX_MASK_OUTSIDE_CELLS - 0.01, "outside every segmented cell", {}),
])
def test_each_hard_threshold_blocks_at_the_line_and_passes_just_inside_it(key, bad, good, phrase, extra):
    blocked = nc.assess({**_CLEAN, **extra, key: bad})
    assert blocked.verdict == "blocked", f"{key}={bad} must block"
    assert any(phrase in b for b in blocked.blockers), blocked.blockers
    assert nc.assess({**_CLEAN, **extra, key: good}).verdict == "ok", f"{key}={good} must pass"


def test_a_large_coupling_that_is_ordinary_at_its_sample_size_does_not_block():
    """A small, clean well must not be refused for a correlation that eight cells
    produce by chance: the criterion is large AND not chance."""
    r = 0.62
    m = {**_CLEAN, "amount_coupling_r": r, "n_amount_coupling_cells": 8,
         "amount_coupling_p": nc.correlation_p(r, 8)}
    assert m["amount_coupling_p"] > nc.AMOUNT_COUPLING_P_MAX
    assert nc.assess(m).verdict == "ok"
    big = {**m, "n_amount_coupling_cells": 270, "amount_coupling_p": nc.correlation_p(r, 270)}
    assert nc.assess(big).verdict == "blocked", "the same r over 270 cells is not chance"


def test_an_inverted_amount_ratio_blocks_too():
    """2.5x more signal in the cytoplasm points is the same defect mirrored."""
    assert nc.assess({**_CLEAN, "ch_amount_ratio": 1.0 / 2.5}).verdict == "blocked"


@pytest.mark.parametrize("key,bad,good", [
    ("zero_nucleus_fraction", nc.WARN_ZERO_NUCLEUS_FRACTION, nc.WARN_ZERO_NUCLEUS_FRACTION - 0.01),
    ("n_paired_cells", nc.WARN_MIN_PAIRED_CELLS - 1, nc.WARN_MIN_PAIRED_CELLS),
    ("unrecorded_npts_fraction", nc.WARN_UNRECORDED_NPTS_FRACTION,
     nc.WARN_UNRECORDED_NPTS_FRACTION - 0.01),
])
def test_each_soft_threshold_warns_without_blocking(key, bad, good):
    warned = nc.assess({**_CLEAN, key: bad, "n_cells": 100, "n_cells_zero_nucleus": 20})
    assert warned.verdict == "warn" and warned.warnings and not warned.blockers
    assert nc.assess({**_CLEAN, key: good}).verdict == "ok"


def test_a_missing_metric_is_reported_as_not_evaluated_never_as_a_pass():
    """An unmeasurable criterion must not read as a clean result.

    This used to assert ``verdict == "ok"``, which is the bug its own name forbids: an art
    carrying ``point_spectra_raw = {}`` -- a legacy or rehydrated session, the exact case
    ``session_probe.raw_availability`` exists to detect -- printed "Confound check passed" with
    the two closure criteria never measured. Those two are the ones that catch a thickness
    artifact. A missing metric still must not BLOCK (we cannot refuse on evidence we do not
    have), so the honest verdict is "warn": the run proceeds, labelled.
    """
    for key in ("geometric_control_r", "amount_coupling_r", "ch_amount_ratio",
                "median_nucleus_area_fraction"):
        rep = nc.assess({**_CLEAN, key: None})
        assert rep.verdict == "warn", (
            f"{key}=None gave verdict {rep.verdict!r}: an absent metric must not block, but it "
            "must not read as a pass either")
        assert "Confound check passed" not in "\n".join(nc.report_lines(rep)), (
            f"{key}=None still printed a pass headline")
        assert rep.not_evaluated, f"{key}=None must be disclosed"
        assert "not evaluated" in " ".join(rep.not_evaluated).lower()
        # ...and the disclosure has to REACH the reader, not merely exist on the object.
        assert "Not evaluated (absence is not a pass)" in "\n".join(nc.report_lines(rep))


def test_report_lines_state_the_measured_value_the_threshold_and_the_deeper_point():
    rep = nc.assess({**_CLEAN, "geometric_control_r": 0.9996, "ch_amount_ratio": 2.93,
                     "sub0_share_of_nuclear": 0.71, "n_nuclear_points_used": 285,
                     "n_nuclear_points_sub0": 203})
    text = "\n".join(nc.report_lines(rep))
    assert nc.BLOCK_HEADLINE in text
    assert "+0.9996" in text and "+0.90" in text, "value AND threshold must both be printed"
    assert "2.93x" in text
    assert nc.DEEPER_POINT in text
    assert "would NOT fix" in text, "a reader must not conclude that re-segmenting is the fix"


def test_a_passing_report_still_prints_the_numbers():
    text = "\n".join(nc.report_lines(nc.assess(_CLEAN)))
    assert "Confound check passed" in text and "+0.200" in text


def test_report_dict_is_json_native():
    import json
    d = nc.assess({**_CLEAN, "geometric_control_r": 0.9996}).to_dict()
    json.loads(json.dumps(d))
    assert d["verdict"] == "blocked" and d["metrics"]["geometric_control_r"] == 0.9996


# --- end to end on a synthetic well ----------------------------------------------
def _well(*, offset_nuclei, thickness_ratio, n_cells=24, seed=11):
    """A synthetic well. ``offset_nuclei`` puts each nucleus on a different sampler
    point instead of always the centre; ``thickness_ratio`` is how much more total
    signal the nuclear point collects."""
    wn = np.linspace(400.0, 3100.0, 300)
    wn_raw = np.linspace(200.0, 3400.0, 400)
    substrate = np.exp(-0.5 * ((wn_raw - 1097.0) / 25.0) ** 2)
    cellsp = (np.exp(-0.5 * ((wn_raw - 2930.0) / 60.0) ** 2)
              + 0.5 * np.exp(-0.5 * ((wn_raw - 1660.0) / 30.0) ** 2))
    rng = np.random.default_rng(seed)
    H = W = 60 * ((n_cells + 5) // 6)
    lab = np.zeros((H, W), dtype=np.int32)
    mask = np.zeros((H, W), dtype=bool)
    yy, xx = np.mgrid[0:H, 0:W]
    cells, psp, psp_raw = [], {}, {}
    half = 24
    for cid in range(1, n_cells + 1):
        cx = 30 + 60 * ((cid - 1) % 6)
        cy = 30 + 60 * ((cid - 1) // 6)
        cells.append({"id": cid, "x": float(cx), "y": float(cy),
                      "outline": [(cx - half, cy - half), (cx + half, cy - half),
                                  (cx + half, cy + half), (cx - half, cy + half)]})
        lab[cy - half:cy + half, cx - half:cx + half] = cid
        pts = _sampler(cells[-1], 5)
        anchor = pts[(cid % len(pts)) if offset_nuclei else 0]
        nx, ny = anchor
        mask |= ((xx - nx) ** 2 + (yy - ny) ** 2) <= 13 ** 2     # ~23% of the cell
        subs, subs_raw = {}, {}
        for s, (px, py) in enumerate(pts):
            nuclear = (px - nx) ** 2 + (py - ny) ** 2 <= 13 ** 2
            t = thickness_ratio if nuclear else 1.0
            raw = 700.0 + substrate + t * cellsp + rng.normal(0.0, 0.002, wn_raw.size)
            subs_raw[s] = raw
            proc = np.interp(wn, wn_raw, raw - 700.0 - substrate * 0.0)
            proc = proc - proc.min()
            if nuclear:                                          # a REAL nuclear band
                proc = proc + 0.35 * np.exp(-0.5 * ((wn - 785.0) / 15.0) ** 2)
            subs[s] = proc / np.linalg.norm(proc)
        psp[cid], psp_raw[cid] = subs, subs_raw
    return dict(wn=wn, wn_raw=wn_raw, cells=cells, psp=psp, psp_raw=psp_raw,
                mask=mask, lab=lab)


def _sampler(cell, n):
    from raman.imaging import cell_sampling
    return cell_sampling.points_for_outline(cell["outline"], (cell["x"], cell["y"]), n)


def _run(well):
    by = {int(c["id"]): c for c in well["cells"]}
    pos = ncp.reconstruct_point_positions(by, well["psp"], default_npts=5)
    labels = ncp.label_points(pos, well["mask"])
    deltas, cell_ids, _c = ncp.paired_cell_deltas(well["psp"], labels)
    return nc.region_confound_report(
        deltas=deltas, cell_ids=cell_ids, point_spectra=well["psp"], labels=labels,
        wn=well["wn"], nucleus_mask=well["mask"], cell_labels=well["lab"],
        all_cell_ids=sorted(by), point_spectra_raw=well["psp_raw"],
        wn_raw=well["wn_raw"], unrecorded_npts_fraction=0.0)


def test_end_to_end_blocks_a_well_with_the_real_pathology():
    """Nucleus always on sampler point 0 and 2.5x more signal there — the shipped
    session's two defects. Both the geometric control and the closure/amount checks
    must fire."""
    rep = _run(_well(offset_nuclei=False, thickness_ratio=2.5))
    assert rep.verdict == "blocked"
    joined = " ".join(rep.blockers)
    assert "not what produced this difference" in joined
    assert "thickness-matched" in joined


def test_end_to_end_passes_a_well_whose_mask_moves_the_label_off_the_centre():
    """The control: the same machinery, the same sampler, an adequate mask that is
    NOT the cell centre and thickness-matched points. If this blocked, the guard
    would be refusing every possible dataset and would be worthless."""
    rep = _run(_well(offset_nuclei=True, thickness_ratio=1.0))
    assert rep.verdict != "blocked", rep.blockers


def test_the_geometric_control_alone_separates_the_two_wells():
    bad = _run(_well(offset_nuclei=False, thickness_ratio=1.0))
    good = _run(_well(offset_nuclei=True, thickness_ratio=1.0))
    assert bad.metrics["geometric_control_r"] >= nc.GEOMETRIC_CONTROL_R_MAX
    assert good.metrics["geometric_control_r"] < nc.GEOMETRIC_CONTROL_R_MAX


def test_metrics_are_measured_on_the_paired_cells_not_the_whole_session():
    """The diagnostic must describe the points a run is about to compare. Adding a
    cell that contributes no pair must not move the geometric control."""
    well = _well(offset_nuclei=True, thickness_ratio=1.0)
    a = _run(well)
    well["psp"][1] = {0: well["psp"][1][0]}          # cell 1 now has a single point
    b = _run(well)
    assert b.metrics["n_paired_cells"] == a.metrics["n_paired_cells"] - 1
    assert b.metrics["n_geometric_control_cells"] == b.metrics["n_paired_cells"]


def test_a_systematic_amount_offset_cannot_pass_the_gate():
    """The across-cell coupling is blind to a thickness offset that is the same in every cell.

    ``amount_coupling_r`` is a Pearson r ACROSS cells, so a constant 1.40x thickness difference
    produces an unremarkable correlation and slips through. The only net for that case is
    ``CH_AMOUNT_RATIO_MAX``, and at its original value of 1.50 a 1.40x offset passed every
    criterion while inducing a spurious normalised difference of max|delta| = 0.036 -- about 3x
    LARGER than a genuine 10% band change at matched amount (~0.015). A gate whose pass condition
    does not bound the artifact it exists to stop is decorative, so the threshold is now set from
    the artifact it admits rather than from what feels close to matched.
    """
    rep = nc.assess({**_CLEAN, "ch_amount_ratio": 1.40, "amount_coupling_r": 0.41,
                     "amount_coupling_p": 3e-6})
    assert rep.verdict == "blocked", (
        f"a constant 1.40x amount offset gave verdict {rep.verdict!r} -- the systematic case has "
        "no other net, so this threshold is the one that has to catch it")
    assert any("amount" in b.lower() for b in rep.blockers), rep.blockers
