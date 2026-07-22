"""END-TO-END proof that an acquired BLANK survives the whole pipeline.

This is the guard for the failure that already cost one bench session: blanks were
placed, named and exported, WITec measured them, and the app never saw a single one
(every archived ``band_results.npz`` holds ``point_kinds == {'cell': N}``, so
``mean_blank_spectrum()`` has always returned ``None``).

The test therefore refuses to assert on halves. It

1. builds the export with the REAL planner (:func:`plan_gated_targets`) and the REAL
   blank-target builder (:func:`build_blank_targets`), and writes it with the REAL
   WITec point-list writer, so the point NAMES are the ones the instrument is given;
2. reads those names back off disk and synthesises an instrument-shaped result file
   in the verified WITec spectra-export layout (``X-Axis`` + one
   ``{name}--Spectrum--NNN--Spec.Data 1`` column per point, an nm axis, a units row);
3. runs it through the REAL import path (``read_pointlist_result`` →
   ``merge_band_results``), and asserts the blanks arrive with the right KIND, the
   right COUNT, the right IDS and USABLE spectra;
4. derives the background from them with the real :func:`mean_blank_spectrum` and
   subtracts it, checking the numbers exactly;
5. round-trips the merged result through the session ``.npz`` and re-checks all of it.

Nothing here is mocked between the exporter's name and the background vector — that
join is the thing that was broken, so it is the thing under test.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from raman.core.blank_ids import blank_point_name
from raman.imaging.background import mean_blank_spectrum, subtract_background
from raman.imaging.registration import Similarity
from raman.session.pointlist_results import (
    merge_band_results, parse_point_name, read_merged_npz, write_merged_npz,
)
from raman.targeting.pointlist_export import write_point_list_csv
from raman.targeting.targeting import build_blank_targets
from raman.targeting.targeting_export import plan_gated_targets


# --------------------------------------------------------------------------- #
# instrument-shaped fixture: the verified WITec point-list ASCII export layout  #
# --------------------------------------------------------------------------- #

LASER_NM = 532.0


def _axis_nm(n_wn=48):
    """A wavelength axis in nm, as the instrument writes it (the app converts)."""
    return np.linspace(540.0, 620.0, n_wn)


def _write_witec_result(path, names, axis_nm, spectra_by_name):
    """Write the WITec spectra-export LAYOUT: row0 = column labels
    ``X-Axis,{name}--Spectrum--NNN--Spec.Data 1``, row1 = units, row2+ numeric with
    column 0 the X axis.

    The layout is faithful; the BYTES are not, and the earlier claim here that this is
    "exactly what comes off the instrument" was wrong. Checked against the archives, the two
    real exporters do not even agree with each other: the whole-population ``scan.csv`` (June
    2026) is CRLF, while the per-band export (``data/targeting/fixtures/band_09_result.csv``)
    is bare LF. Both write ``CCD cts`` in the units row, not ``cts``, and both write values as
    space-padded scientific notation (`` 6.927999878E+02``) rather than the plain ``%.6f``
    below.

    That is a documentation defect and not a proof defect: ``read_pointlist_result`` splits on
    ``rstrip("\\r\\n")`` and parses numerics with pandas, so line ending and float formatting
    are both invisible to it, and only the ``nm`` prefix of the units cell is read. A
    byte-faithful rebuild of this fixture (real CRLF/LF, ``CCD cts``, padded ``%.9E``) was run
    through the same assertions and imported identically, so the simpler form is kept for
    readability. The format that IS load-bearing — the column NAME grammar — is not synthesised
    here at all: it comes from the real exporter, via ``_exported_point_names``.
    """
    cols = [np.asarray(spectra_by_name[n], dtype=float) for n in names]
    with open(path, "w", newline="", encoding="latin-1") as f:
        f.write("X-Axis," + ",".join(
            f"{n}--Spectrum--{i + 1:03d}--Spec.Data 1" for i, n in enumerate(names)) + "\r\n")
        f.write("nm," + ",".join("cts" for _ in names) + "\r\n")
        for r, x in enumerate(axis_nm):
            f.write(",".join([f"{float(x):.6f}"] + [f"{float(c[r]):.6f}" for c in cols])
                    + "\r\n")


def _exported_point_names(tmp_path, *, n_cells=4, blank_ids=(7, 8, 9)):
    """Plan + WRITE a real export, then read the names back off the CSV.

    Returns ``(names, cell_names, blank_names)``. These are the strings WITec is
    handed and echoes back in its result columns, so every downstream assertion in
    this module is anchored to the exporter rather than to an assumed convention.
    """
    T = Similarity(a=complex(2.0, 0.0), b=complex(1000.0, 2000.0))
    cells = [{"id": 100 + i, "x": 20.0 + 10 * i, "y": 30.0 + 5 * i} for i in range(n_cells)]
    blanks, ids, seq = build_blank_targets(
        [(200.0 + 15 * k, 210.0) for k in range(len(blank_ids))],
        T, 1.0, list(blank_ids), max(blank_ids))
    assert ids == list(blank_ids) and seq == max(blank_ids)
    plan = plan_gated_targets(cells, None, {}, T, npts=1, tile_um=0.0, blanks=blanks)
    out = tmp_path / "point_list.csv"
    write_point_list_csv([t for f in plan.files for t in f.targets], out)
    names = [ln.split(",")[0] for ln in out.read_text().splitlines() if ln.strip()]
    cell_names = [n for n in names if not n.startswith("blank")]
    blank_names = [n for n in names if n.startswith("blank")]
    assert len(cell_names) == n_cells
    assert blank_names == [blank_point_name(b) for b in blank_ids]
    return names, cell_names, blank_names


# --------------------------------------------------------------------------- #
# 0. the round trip the whole thing hangs on: exporter name -> importer kind    #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("bid", [0, 1, 6, 40, 999, 1000, 12345])
def test_every_name_the_exporter_writes_for_a_blank_parses_back_as_a_blank(bid):
    """Round-trip, not two halves. ``blank_point_name`` is the ONE place a blank is
    named (export) and ``parse_point_name`` the ONE place it is classified (import);
    if they ever disagree the acquired background is silently reclassified."""
    p = parse_point_name(blank_point_name(bid))
    assert p.kind == "blank"
    assert p.cell_id == bid
    assert p.sub_point == 0


def test_the_witec_column_suffix_does_not_hide_a_blank(tmp_path):
    """WITec echoes the point name verbatim and appends its own suffix. Verified
    against the real June ``scan.csv``; pinned here so a reader change cannot lose it."""
    from raman.session.pointlist_results import read_pointlist_result
    names, _cells, blanks = _exported_point_names(tmp_path)
    ax = _axis_nm()
    _write_witec_result(tmp_path / "band_00.csv", names, ax,
                        {n: np.ones_like(ax) for n in names})
    got, _wn = read_pointlist_result(tmp_path / "band_00.csv", laser_nm=LASER_NM)
    assert list(got) == names
    assert [n for n in got if parse_point_name(n).kind == "blank"] == blanks


# --------------------------------------------------------------------------- #
# 1. THE DELIVERABLE: a synthetic acquisition, through the real import path     #
# --------------------------------------------------------------------------- #

def test_synthetic_acquisition_delivers_blanks_with_kind_count_ids_and_spectra(tmp_path):
    names, cell_names, blank_names = _exported_point_names(tmp_path)
    ax = _axis_nm()
    n_wn = ax.size
    # Distinct, checkable values (equal values would hide a wrong binding): each
    # blank is a flat spectrum at its own level, each cell at its own.
    blank_levels = {n: 100.0 + 10.0 * i for i, n in enumerate(blank_names)}
    cell_levels = {n: 500.0 + 7.0 * i for i, n in enumerate(cell_names)}
    specs = {n: np.full(n_wn, blank_levels.get(n, cell_levels.get(n))) for n in names}
    _write_witec_result(tmp_path / "band_00.csv", names, ax, specs)

    res = merge_band_results([tmp_path / "band_00.csv"], laser_nm=LASER_NM)

    # --- the blanks ARRIVED, classified as blanks ---------------------------- #
    blank_keys = sorted(k for k in res.point_spectra if k[0] == "blank")
    assert blank_keys == [("blank", parse_point_name(n).cell_id) for n in blank_names]
    assert res.n_blanks == len(blank_names)
    # --- with the right, usable spectra (the exact rows the instrument wrote) - #
    for n in blank_names:
        got = res.point_spectra[("blank", parse_point_name(n).cell_id)][0]
        assert got.shape == (n_wn,)
        assert np.all(np.isfinite(got))
        np.testing.assert_allclose(got, blank_levels[n])
    # --- and did NOT contaminate the cell dataset ---------------------------- #
    assert res.spectra.shape == (len(cell_names), n_wn)
    assert sorted(res.cell_ids.tolist()) == sorted(
        parse_point_name(n).cell_id for n in cell_names)

    # --- the background is derivable, and is the mean of THOSE blanks -------- #
    bg = mean_blank_spectrum(res.point_spectra)
    assert bg is not None, "acquired blanks did not reach mean_blank_spectrum"
    np.testing.assert_allclose(bg, np.full(n_wn, np.mean(list(blank_levels.values()))))

    # --- and subtracting it does the arithmetic it claims -------------------- #
    corrected = subtract_background(res.spectra, bg)
    np.testing.assert_allclose(corrected, res.spectra - bg[None, :])


def test_blanks_survive_the_session_npz_round_trip(tmp_path):
    """The acquired background must still be there after save/reopen — a reopened
    session that reports "no blanks collected" is the same lost acquisition."""
    names, cell_names, blank_names = _exported_point_names(tmp_path)
    ax = _axis_nm()
    specs = {n: np.full(ax.size, float(i + 1)) for i, n in enumerate(names)}
    _write_witec_result(tmp_path / "band_00.csv", names, ax, specs)
    res = merge_band_results([tmp_path / "band_00.csv"], laser_nm=LASER_NM)
    npz = tmp_path / "merged.npz"
    write_merged_npz(res, npz)
    back = read_merged_npz(npz)

    assert back.n_blanks == res.n_blanks == len(blank_names)
    assert (sorted(k for k in back.point_spectra if k[0] == "blank")
            == sorted(k for k in res.point_spectra if k[0] == "blank"))
    np.testing.assert_allclose(mean_blank_spectrum(back.point_spectra),
                               mean_blank_spectrum(res.point_spectra))


def test_a_band_file_with_no_blanks_yields_no_background_rather_than_a_wrong_one(tmp_path):
    """The honest negative: a band exported without blanks must produce ``None``,
    never a background invented from cells."""
    names, cell_names, _blank_names = _exported_point_names(tmp_path)
    ax = _axis_nm()
    _write_witec_result(tmp_path / "cells_only.csv", cell_names, ax,
                        {n: np.full(ax.size, 3.0) for n in cell_names})
    res = merge_band_results([tmp_path / "cells_only.csv"], laser_nm=LASER_NM)
    assert res.n_blanks == 0
    assert mean_blank_spectrum(res.point_spectra) is None
    # ...and the passthrough must not silently pretend a correction happened.
    np.testing.assert_allclose(subtract_background(res.spectra, None), res.spectra)


# --------------------------------------------------------------------------- #
# 2. an unclassifiable point is LOUD, never defaulted to 'cell'                 #
# --------------------------------------------------------------------------- #

def test_an_unparseable_point_name_raises_instead_of_becoming_a_cell():
    with pytest.raises(ValueError):
        parse_point_name("Spectrum 12")


@pytest.mark.parametrize("bad", ["blank", "blank_", "BLANK_00A", "background_3x",
                                 "bg_01_extra",
                                 # Abbreviations an operator types at the scope. `blk_006` and
                                 # `b_006` are what a hurried rename produces, and both used to
                                 # raise the GENERIC error — i.e. they read to the loader as an
                                 # ordinary junk column rather than as a lost background point.
                                 "blk_006", "BLK-2", "b_006"])
def test_a_point_that_looks_like_a_blank_but_does_not_parse_says_so(bad):
    """The exact failure that costs a session: a background point whose name the
    importer cannot classify must NOT fall through to 'cell' or be skipped in
    silence — the error has to name it as a probable background point."""
    with pytest.raises(ValueError) as ei:
        parse_point_name(bad)
    msg = str(ei.value)
    # Assert on wording that CANNOT come from echoing the name back (the generic
    # "unparseable point name: 'blank_'" already contains the word "blank"), so this
    # cannot pass on a message that failed to recognise it as a background point.
    assert "LOOKS LIKE A BACKGROUND" in msg, msg
    assert repr(bad) in msg


def test_merge_refuses_a_file_holding_an_unclassifiable_background_point(tmp_path):
    """Loud beats lossy: one unreadable background column aborts the merge with a
    message that names it, rather than importing 4 cells and quietly 0 blanks."""
    names, cell_names, _b = _exported_point_names(tmp_path)
    bad = list(cell_names) + ["blank_00X"]
    ax = _axis_nm()
    _write_witec_result(tmp_path / "band_bad.csv", bad, ax,
                        {n: np.ones(ax.size) for n in bad})
    with pytest.raises(ValueError) as ei:
        merge_band_results([tmp_path / "band_bad.csv"], laser_nm=LASER_NM)
    assert "blank_00X" in str(ei.value)


def test_classify_point_names_reports_the_unparseable_instead_of_dropping_them(tmp_path):
    """The loader-facing helper: it must hand back the bad names so the GUI can shout,
    which is what the per-band loader used to swallow at DEBUG level."""
    from raman.session.pointlist_results import classify_point_names
    kinds, bad = classify_point_names(["c1_p0", "blank_002", "X-Axis", "blank_00X"])
    assert kinds == {"c1_p0": "cell", "blank_002": "blank"}
    assert set(bad) == {"X-Axis", "blank_00X"}


def test_read_merged_npz_refuses_an_unknown_point_kind(tmp_path):
    """A stored kind outside {cell, blank} must fail loudly. Coercing it to 'cell'
    (or dropping it) would turn measured background into cell signal."""
    p = tmp_path / "weird.npz"
    np.savez_compressed(
        p, spectra=np.zeros((1, 3)), cell_ids=np.array([1]),
        wavenumbers=np.arange(3.0),
        point_cell_ids=np.array([1]), point_sub=np.array([0]),
        point_kinds=np.array(["blnk"]), point_spectra=np.zeros((1, 3)))
    with pytest.raises(ValueError) as ei:
        read_merged_npz(p)
    assert "blnk" in str(ei.value)


# --------------------------------------------------------------------------- #
# 3. a SECOND round's blanks are not thrown away by id reuse                    #
# --------------------------------------------------------------------------- #

def _one_point_file(tmp_path, fname, name_to_level, ax):
    names = list(name_to_level)
    _write_witec_result(tmp_path / fname, names, ax,
                        {n: np.full(ax.size, v) for n, v in name_to_level.items()})
    return tmp_path / fname


def test_a_second_rounds_blank_is_kept_even_when_it_reuses_a_blank_id(tmp_path):
    """Blanks legitimately recur every visit, and blank ids restart per placement, so
    a round-2 ``blank_012`` collides with round 1's. First-wins dedup used to DISCARD
    the new measurement: round 2 then had no background of its own, and §4.4 refuses
    to borrow round 1's — so round 2 silently lost background subtraction entirely."""
    ax = _axis_nm()
    r1 = merge_band_results(
        [_one_point_file(tmp_path, "r1.csv", {"c1_p0": 10.0, "blank_012": 1.0}, ax)],
        laser_nm=LASER_NM).with_round("s1")
    r2 = merge_band_results(
        [_one_point_file(tmp_path, "r2.csv", {"c2_p0": 20.0, "blank_012": 5.0}, ax)],
        laser_nm=LASER_NM, seed=r1).with_round("s2")

    assert r2.n_blanks == 2, "round 2's blank was dropped by id collision"
    assert r2.n_blank_remapped == 1
    # both rounds keep a background OF THEIR OWN, and they are the right ones
    np.testing.assert_allclose(
        mean_blank_spectrum(r2.point_spectra, r2.blank_round, "s1"), np.full(ax.size, 1.0))
    np.testing.assert_allclose(
        mean_blank_spectrum(r2.point_spectra, r2.blank_round, "s2"), np.full(ax.size, 5.0))
    # ...and the pooled mean is nobody's background, which is why the split matters
    np.testing.assert_allclose(mean_blank_spectrum(r2.point_spectra), np.full(ax.size, 3.0))


def test_within_one_round_a_repeated_blank_id_is_still_deduped(tmp_path):
    """The control for the test above. Re-reading the SAME band inside one round must
    stay first-wins — the remap is for a NEW round, not for a double load."""
    ax = _axis_nm()
    f = _one_point_file(tmp_path, "b0.csv", {"c1_p0": 10.0, "blank_012": 1.0}, ax)
    first = merge_band_results([f], laser_nm=LASER_NM)
    again = merge_band_results([f], laser_nm=LASER_NM, seed=first)
    assert again.n_blanks == 1
    assert again.n_blank_remapped == 0
    assert again.n_duplicates == 2          # the cell point and the blank point


def test_round_backgrounds_covers_both_rounds_after_a_collision(tmp_path):
    from raman.imaging.background import backgrounds_by_round
    ax = _axis_nm()
    r1 = merge_band_results(
        [_one_point_file(tmp_path, "a.csv", {"c1_p0": 10.0, "blank_003": 2.0}, ax)],
        laser_nm=LASER_NM).with_round("s1")
    r2 = merge_band_results(
        [_one_point_file(tmp_path, "b.csv", {"c2_p0": 20.0, "blank_003": 8.0}, ax)],
        laser_nm=LASER_NM, seed=r1).with_round("s2")
    bg = backgrounds_by_round(r2.point_spectra, r2.blank_round)
    assert set(bg) == {"s1", "s2"}
    np.testing.assert_allclose(bg["s1"], np.full(ax.size, 2.0))
    np.testing.assert_allclose(bg["s2"], np.full(ax.size, 8.0))


# --------------------------------------------------------------------------- #
# 4. the RETURN PATH says how many blanks came back — including zero            #
# --------------------------------------------------------------------------- #

def _loader_self(state):
    """A minimal stand-in for TargetingWindow, on the REAL AppState (the loader calls
    ``_state.analysis.invalidate`` and writes routed keys, which a plain dict would not
    reproduce). Everything that is not the blank accounting is a mock."""
    from unittest.mock import MagicMock
    from raman.targeting import targeting_window
    ns = MagicMock()
    ns._state = state
    ns._cfg = {"maps": [{"laser_nm": LASER_NM}]}
    ns._log = MagicMock()
    # The REAL band_results setter, so what the loader reports and what the analysis
    # actually holds are the same object rather than two independent claims.
    ns._set_band_results = lambda res: targeting_window.TargetingWindow._set_band_results(ns, res)
    return ns


def _run_loader(ns, path):
    from raman.targeting import targeting_window
    return targeting_window.TargetingWindow._load_band_result(ns, str(path))


def test_the_band_loader_reports_how_many_blanks_arrived(tmp_path):
    """He can load every band of a run and never learn whether one background spectrum came
    back: the message was "loaded N cells → band X COMPLETE" and never mentioned blanks. That
    silence, over 24 sessions, is why point_kinds is {'cell': N} everywhere."""
    from raman.core.app_state import AppState
    names, _c, blank_names = _exported_point_names(tmp_path)
    ax = _axis_nm()
    _write_witec_result(tmp_path / "band_00.csv", names, ax,
                        {n: np.full(ax.size, 1.0) for n in names})
    ns = _loader_self(AppState())
    msg = _run_loader(ns, tmp_path / "band_00.csv")
    assert f"{len(blank_names)} blanks" in msg, msg
    assert "blank spectra in the analysis" in msg, msg
    assert ns._state["band_results"].n_blanks == len(blank_names)


def test_the_band_loader_says_zero_blanks_out_loud(tmp_path):
    """The important half: a band with NO background must read differently from one with it."""
    from raman.core.app_state import AppState
    _n, cell_names, _b = _exported_point_names(tmp_path)
    ax = _axis_nm()
    _write_witec_result(tmp_path / "cells_only.csv", cell_names, ax,
                        {n: np.full(ax.size, 1.0) for n in cell_names})
    ns = _loader_self(AppState())
    msg = _run_loader(ns, tmp_path / "cells_only.csv")
    assert "0 blanks" in msg, msg


def test_the_band_loader_shouts_about_an_unclassifiable_background_column(tmp_path):
    """An unparseable column used to be skipped at DEBUG level. If it looks like a background
    point the operator must see it at the scope, in red, while the sample is still mounted."""
    from raman.core.app_state import AppState
    _n, cell_names, _b = _exported_point_names(tmp_path)
    bad = list(cell_names) + ["blank_00X"]
    ax = _axis_nm()
    _write_witec_result(tmp_path / "band_bad.csv", bad, ax,
                        {n: np.full(ax.size, 1.0) for n in bad})
    ns = _loader_self(AppState())
    _run_loader(ns, tmp_path / "band_bad.csv")
    logged = [(c.args[0], c.kwargs.get("color")) for c in ns._log.call_args_list]
    hit = [t for t, _col in logged if "blank_00X" in t]
    assert hit, logged
    assert any(col == "red" for t, col in logged if "blank_00X" in t), logged


# --------------------------------------------------------------------------- #
# 6. the REAL June 2026 acquisition, through the WHOLE-POPULATION load path     #
# --------------------------------------------------------------------------- #
#
# Everything above is planned, written and replayed by this repo's own code, which proves the
# two ends agree with each other but cannot prove they agree with the INSTRUMENT. This one
# does: it feeds the actual bytes WITec wrote in June 2026 — 459 `cell_*` and 10 `blank_*`
# columns, the only blanks ever acquired — through `_apply_scan_from_path`, together with that session's
# own point list and label image. That loader no longer has a button (2026-07-22: import is strictly one
# file per focal band) but it is still the SESSION-REOPEN path for exactly these archives, so this is a
# guard on live code, not on a museum piece.
#
# That loader is where those 10 blanks died. It read one header line into `scan_measured_cell_ids`,
# whose entire return type is a set of CELL ids, and never looked at anything else; the log line
# read "Loaded scan: scan.csv — 459/459 targets measured (100%)" and said nothing about a blank
# either way. The session was recorded as a success.
#
# The zip is real acquisition data and is NOT in the repo (source-only), so this skips where the
# archive is absent — including CI — and runs on Herb's machine, where the archive lives.

_REPO_ROOT = Path(__file__).resolve().parents[3]
_JUNE_ZIP = (_REPO_ROOT / "data" / "targeting" / "sessions" / "Old Save Sessions"
             / "Third Save Session with Covarage.zip")


@pytest.mark.skipif(not _JUNE_ZIP.exists(),
                    reason=f"real June acquisition archive not present at {_JUNE_ZIP}")
def test_the_real_june_blanks_arrive_through_the_whole_population_loader(tmp_path):
    """The 10 blanks WITec measured in June 2026 must reach `band_results`, with spectra."""
    import zipfile
    from unittest.mock import MagicMock
    from raman.targeting import targeting_window

    with zipfile.ZipFile(_JUNE_ZIP) as z:
        for entry in ("scan.csv", "point_list.csv", "labels.npz"):
            z.extract(entry, tmp_path)
    labels = np.load(tmp_path / "labels.npz")["labels"]

    ns = MagicMock()
    ns._state = {"labels": labels, "point_list_path": str(tmp_path / "point_list.csv"),
                 "band_results_gen": 0}
    ns._cfg = {"maps": [{"laser_nm": LASER_NM}]}
    ns._log = MagicMock()
    ns._feed_analysis_from_scan = (
        lambda p, c: targeting_window.TargetingWindow._feed_analysis_from_scan(ns, p, c))
    ns._set_band_results = lambda r: targeting_window.TargetingWindow._set_band_results(ns, r)

    ok = targeting_window.TargetingWindow._apply_scan_from_path(ns, str(tmp_path / "scan.csv"))
    assert ok is True

    br = ns._state.get("band_results")
    assert br is not None, "the real June scan left band_results unset"
    assert br.spectra.shape[0] == 459, f"expected the 459 real cells, got {br.spectra.shape[0]}"
    blanks = {int(k[1]): v for k, v in br.point_spectra.items() if k[0] == "blank"}
    assert len(blanks) == 10, f"the 10 real blanks did not arrive: {sorted(blanks)}"
    assert set(blanks) == set(range(1, 11)), sorted(blanks)   # blank_001 .. blank_010

    # Real measured background, not a placeholder: 1024 detector channels of finite CCD counts.
    for bid, subs in blanks.items():
        for _sub, vec in subs.items():
            assert vec.shape == (1024,), (bid, vec.shape)
            assert np.isfinite(vec).all() and vec.min() > 0, (bid, vec.min())

    # ...and the operator is TOLD, which is the half that was missing in June.
    logged = " | ".join(str(c.args[0]) for c in ns._log.call_args_list)
    assert "10 blank" in logged, logged

    # The payoff: a real background vector now derives from a real acquisition.
    bg = mean_blank_spectrum(br.point_spectra)
    assert bg is not None and bg.shape == (1024,) and np.isfinite(bg).all()
    assert bg.min() > 0, "a real measured background cannot be non-positive CCD counts"
