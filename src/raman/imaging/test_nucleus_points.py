import numpy as np

from raman.imaging import cell_sampling
from raman.imaging.nucleus_points import (reconstruct_point_positions,
                            reconstruct_point_positions_detailed, label_points,
                            paired_cell_deltas, pooled_region_means)


def _square_cell(cid, cx, cy, half=20):
    """A cell dict like mosaic_cells entries: id, centroid, square outline."""
    outline = [(cx - half, cy - half), (cx + half, cy - half),
               (cx + half, cy + half), (cx - half, cy + half)]
    return {"id": cid, "x": float(cx), "y": float(cy), "outline": outline}


# ---- reconstruct_point_positions ----
def test_reconstruct_matches_sampler():
    cell = _square_cell(1, 100, 100)
    cells_by_id = {1: cell}
    # 3 acquired sub-points for cell 1
    point_spectra = {1: {0: np.zeros(5), 1: np.zeros(5), 2: np.zeros(5)}}
    got = reconstruct_point_positions(cells_by_id, point_spectra)
    expect = cell_sampling.points_for_outline(cell["outline"],
                                              (cell["x"], cell["y"]), 3)
    assert set(got.keys()) == {(1, 0), (1, 1), (1, 2)}
    for k in range(3):
        assert np.allclose(got[(1, k)], expect[k])


# ---- point-count provenance (the N a position is reproduced at) ----
def _spread_cell(cid=1, cx=100.0, cy=100.0, half=24):
    return _square_cell(cid, cx, cy, half=half)


def test_reconstruct_takes_N_from_the_recorded_band_npts_not_the_surviving_spectra():
    """The sampler returns FEWER than N points on a small cell and a point can be lost after
    acquisition, so counting the spectra in hand under-estimates N. Because the radial spoke
    angles are 2*pi*i/(N-1), the wrong N moves every point except point 0 — this is the guard
    for that, and it uses DISTINCT positions rather than equal ones so a wrong binding cannot
    hide behind a matching value."""
    cell = _spread_cell()
    # Acquired at N=5 but only points 0..2 came back.
    psp = {1: {0: np.zeros(3), 1: np.zeros(3), 2: np.zeros(3)}}
    at5 = cell_sampling.points_for_outline(cell["outline"], (cell["x"], cell["y"]), 5)
    at3 = cell_sampling.points_for_outline(cell["outline"], (cell["x"], cell["y"]), 3)
    # Spoke k sits at 2*pi*k/(N-1) from the principal axis, so index 1 coincides for any N and
    # index 2 is the first that moves: pin the guard on a point that actually differs.
    assert not np.allclose(at5[2], at3[2]), "fixture must actually distinguish the two N"
    got = reconstruct_point_positions_detailed(
        {1: cell}, psp, band_npts={7: 5}, cell_band={1: 7})
    assert got.npts_by_cell[1] == (5, "band_npts")
    assert np.allclose(got.positions[(1, 2)], at5[2])
    # ...and the old behaviour, for contrast: no recorded count -> the guess, a different point.
    naive = reconstruct_point_positions_detailed({1: cell}, psp)
    assert naive.npts_by_cell[1] == (3, "observed")
    assert np.allclose(naive.positions[(1, 2)], at3[2])
    assert got.n_count_mismatch == 0, (
        "two points were lost after acquisition — N=5 still COVERS sub-indices 0..2, so there is "
        "nothing unreproducible here. n_count_mismatch counts an N that cannot supply a position "
        "for every spectrum in hand, not an N larger than the survivors: since 2026-09-25 the "
        "sampler places N rather than silently fewer, so a count difference is the ordinary "
        "signature of a lost point and flagging it would light up nearly every cell.")


def test_recorded_per_point_xy_wins_over_any_reconstruction():
    """MergedResult.sample_points is the only source that needs no assumption at all."""
    cell = _spread_cell()
    psp = {1: {0: np.zeros(3), 1: np.zeros(3)}}
    got = reconstruct_point_positions_detailed(
        {1: cell}, psp, sample_points={1: {0: (11.0, 12.0), 1: (13.0, 14.0)}},
        band_npts={7: 5}, cell_band={1: 7})
    assert got.positions[(1, 0)] == (11.0, 12.0)
    assert got.positions[(1, 1)] == (13.0, 14.0)
    assert got.npts_by_cell[1] == (2, "recorded")
    assert got.unrecorded_npts_fraction == 0.0


def test_a_band_count_that_cannot_have_produced_these_spectra_is_rejected():
    """A stale cell->band assignment (the band index is z0-fragile) must not silently relocate a
    cell's points: the sampler never returns more than N, so N below the number of spectra in
    hand is provably wrong."""
    cell = _spread_cell()
    psp = {1: {0: np.zeros(3), 1: np.zeros(3), 2: np.zeros(3), 3: np.zeros(3),
               4: np.zeros(3)}}
    got = reconstruct_point_positions_detailed(
        {1: cell}, psp, band_npts={7: 3}, cell_band={1: 7}, default_npts=5)
    assert got.npts_by_cell[1] == (5, "default"), got.npts_by_cell


def test_the_session_default_is_used_when_it_covers_the_spectra_in_hand():
    """The session default used to be accepted only when it placed EXACTLY the number of spectra
    in hand. That test worked only because the sampler silently returned fewer than N; now that it
    keeps its promise, ``place(9)`` always returns 9 and the equality could never hold for a cell
    that lost a point, so every such cell would be re-placed at ``place(n_observed)`` — a
    different pattern, measured at a median 13.7 µm and up to 240.6 µm away on well A5's 392
    shortened cells. The count therefore carries no information about N beyond ``N >=
    n_observed``, and that is what is tested. It stays labelled ``"default"`` — a guess, counted
    by ``unrecorded_npts_fraction`` — because the only thing that removes the guess is the
    per-point XY the export has recorded since 2026-09-23."""
    cell = _spread_cell()
    at9 = cell_sampling.points_for_outline(cell["outline"], (cell["x"], cell["y"]), 9)
    assert len(at9) == 9, "fixture must be large enough to place all 9"
    psp3 = {1: {0: np.zeros(3), 1: np.zeros(3), 2: np.zeros(3)}}
    got3 = reconstruct_point_positions_detailed({1: cell}, psp3, default_npts=9)
    assert got3.npts_by_cell[1] == (9, "default")
    # ...and the positions it hands back are the FIRST THREE of the nine, index for index.
    for si in range(3):
        assert np.allclose(got3.positions[(1, si)], at9[si])
    psp9 = {1: {s: np.zeros(3) for s in range(9)}}
    assert reconstruct_point_positions_detailed(
        {1: cell}, psp9, default_npts=9).npts_by_cell[1] == (9, "default")
    # A default BELOW the spectra in hand is still provably wrong and still rejected.
    assert reconstruct_point_positions_detailed(
        {1: cell}, psp9, default_npts=4).npts_by_cell[1] == (9, "observed")


def test_unrecorded_fraction_reports_how_much_of_the_analysis_is_a_guess():
    cells = {1: _spread_cell(1, 100, 100), 2: _spread_cell(2, 300, 300)}
    psp = {1: {0: np.zeros(2), 1: np.zeros(2)}, 2: {0: np.zeros(2), 1: np.zeros(2)}}
    got = reconstruct_point_positions_detailed(cells, psp, band_npts={7: 5},
                                               cell_band={1: 7})
    assert got.source_counts()["band_npts"] == 1
    assert got.source_counts()["observed"] == 1
    assert got.unrecorded_npts_fraction == 0.5


def test_reconstruct_skips_unknown_or_outlineless():
    cells_by_id = {1: _square_cell(1, 100, 100),
                   2: {"id": 2, "x": 5.0, "y": 5.0, "outline": None}}
    point_spectra = {1: {0: np.zeros(4)},
                     2: {0: np.zeros(4)},        # no outline -> centroid fallback
                     9: {0: np.zeros(4)}}        # cell 9 not in cells_by_id -> skip
    got = reconstruct_point_positions(cells_by_id, point_spectra)
    assert (1, 0) in got
    assert (2, 0) in got and np.allclose(got[(2, 0)], (5.0, 5.0))
    assert (9, 0) not in got


# ---- label_points ----
def test_label_points_inside_outside_oob():
    mask = np.zeros((200, 200), dtype=bool)
    mask[90:110, 90:110] = True          # a nucleus blob around (100,100)
    positions = {(1, 0): (100, 100),     # inside -> nuclear
                 (1, 1): (10, 10),       # outside -> cytoplasm
                 (2, 0): (-5, 100)}      # out of bounds -> cytoplasm
    lab = label_points(positions, mask)
    assert lab[(1, 0)] == "nuclear"
    assert lab[(1, 1)] == "cytoplasm"
    assert lab[(2, 0)] == "cytoplasm"


# ---- paired_cell_deltas ----
def test_paired_deltas_uses_only_both_region_cells():
    # cell 1: 1 nuclear (all ones) + 1 cytoplasm (all zeros) -> delta = +1
    # cell 2: 2 nuclear only -> excluded (no pair)
    point_spectra = {
        1: {0: np.ones(4), 1: np.zeros(4)},
        2: {0: np.ones(4), 1: np.ones(4)},
    }
    labels = {(1, 0): "nuclear", (1, 1): "cytoplasm",
              (2, 0): "nuclear", (2, 1): "nuclear"}
    deltas, cell_ids, counts = paired_cell_deltas(point_spectra, labels)
    assert cell_ids == [1]
    assert deltas.shape == (1, 4)
    assert np.allclose(deltas[0], np.ones(4))          # mean(nuc)-mean(cyt) = 1-0
    assert counts["n_paired_cells"] == 1
    assert counts["n_excluded_cells"] == 1
    assert counts["n_nuclear_points"] == 3             # 1 (cell1) + 2 (cell2)
    assert counts["n_cytoplasm_points"] == 1


# ---- pooled_region_means ----
def test_pooled_region_means():
    point_spectra = {1: {0: np.array([2.0, 4.0]), 1: np.array([0.0, 0.0])}}
    labels = {(1, 0): "nuclear", (1, 1): "cytoplasm"}
    nm, ns_, cm, cs = pooled_region_means(point_spectra, labels)
    assert np.allclose(nm, [2.0, 4.0])
    assert np.allclose(cm, [0.0, 0.0])
    assert ns_.shape == (2,) and cs.shape == (2,)


def test_a_session_exported_before_the_fix_still_reproduces_its_own_points():
    """THE reopen guarantee, and the reason the sampler's refill may only APPEND.

    A session exported before 2026-09-25 has cells whose plan was silently cut short —
    on well A5, 392 of 715, holding 2632 of 5862 points. Reopening it re-runs the
    sampler (no per-point XY was persisted then), which now returns the full N. The
    positions for the sub-indices actually acquired must be the SAME POINTS, not a
    re-derived pattern: the old result has to be a prefix of the new one, index for
    index, and ``_resolve_points`` has to accept an N that merely covers the observed
    indices. Measured on A5: 0.00 µm over all 5862 previously-planned points, against a
    median 13.7 µm / max 240.6 µm if either half is missing.

    Reproduced here on a shape that really WAS truncated by the old filter: the same
    forked filament the sampler's own tests use, whose pattern yields 8 of 10 at the
    preferred spacing.
    """
    from raman.imaging import cell_sampling as cs
    from skimage import measure
    from raman.imaging.test_cell_sampling import _forked_spindly, _cell_relative, _pattern_survivors

    m = _forked_spindly()
    edge, pref = _cell_relative(m)
    truncated, n_cand = _pattern_survivors(m, 10, edge, pref)
    assert n_cand == 10 and len(truncated) == 8, "fixture must reproduce the old shortfall"

    contour = measure.find_contours(m.astype(float), 0.5)[0]
    cell = {"id": 1, "x": 100.0, "y": 100.0,
            "outline": [(float(c), float(r)) for r, c in contour]}
    # What that cell's export ACTUALLY wrote: the pattern's 8 survivors, in the outline frame.
    was_planned = cs.points_for_outline(cell["outline"], (cell["x"], cell["y"]), 10)[:8]

    # ...and every one of them came back, so the session holds sub-indices 0..7 while the
    # session default says 10. This is exactly A5's situation.
    psp = {1: {s: np.zeros(3) for s in range(8)}}
    got = reconstruct_point_positions_detailed({1: cell}, psp, default_npts=10)
    assert got.npts_by_cell[1] == (10, "default")
    assert got.n_count_mismatch == 0
    for si in range(8):
        assert np.allclose(got.positions[(1, si)], was_planned[si]), (
            f"sub-index {si} moved on reopen: {got.positions[(1, si)]} != {was_planned[si]}")
def _round_cell(cid=1, cx=50.0, cy=50.0, r=12.0):
    """A small round cell -- the regime where the EXPORT's scale reaches the placement: at
    0.363 um/px the edge margin takes one laser-spot diameter (4.0 px) as its floor, which
    overtakes the 2 px rule, and the 3.0 um separation floor is 8.3 px."""
    t = np.linspace(0.0, 2.0 * np.pi, 64)
    return {"id": cid, "x": cx, "y": cy,
            "outline": [(cx + r * np.cos(a), cy + r * np.sin(a)) for a in t]}


def test_the_replay_places_with_the_SCALE_the_export_used():
    """The reopen guarantee is scale-conditional, and one well could not show it.

    ``_resolve_points`` called ``points_for_outline`` with no um/px while the export placed
    WITH it, so the replay eroded the cell's interior differently and the positions it handed
    the analysis were not the positions the laser went to. It is a no-op at well A5's own
    1.5182 um/px (the spot is 0.95 px, the 2 px rule dominates, and 0 of 1059 cells move) and
    bites below ~0.65 um/px: re-expressed at 0.363 um/px, 20 of those same cells moved 144
    points, median 0.76 um and up to 66 um."""
    cell = _round_cell()
    psp = {1: {s: np.zeros(3) for s in range(5)}}
    fine = reconstruct_point_positions_detailed({1: cell}, psp, default_npts=10,
                                                um_per_px=0.363)
    planned = cell_sampling.points_for_outline(cell["outline"], (cell["x"], cell["y"]), 10,
                                              um_per_px=0.363)
    for si in range(5):
        assert np.allclose(fine.positions[(1, si)], planned[si]), (
            "sub-index %d does not match what the export placed" % si)
    # The premise: without the scale this cell really is placed somewhere else, so the
    # assertion above is not vacuous.
    blind = reconstruct_point_positions_detailed({1: cell}, psp, default_npts=10)
    assert any(not np.allclose(blind.positions[(1, si)], fine.positions[(1, si)])
               for si in range(5))


def test_a_single_point_replays_as_the_CENTROID_the_old_export_wrote():
    """The planner stopped returning the raw centroid for ``n == 1`` on 2026-09-27 (3 of A5's
    715 centroids fall outside their own mask). A replay must NOT follow it: every session
    exported before that put its single point at the centroid, and reproducing a badly-placed
    point is still reproducing where the laser actually went. A session exported after carries
    its own recorded per-point XY, which both callers prefer over any replay."""
    C = ([(40.0 + 30 * np.cos(t), 60.0 + 30 * np.sin(t)) for t in np.linspace(0.6, 5.7, 40)]
         + [(40.0 + 18 * np.cos(t), 60.0 + 18 * np.sin(t)) for t in np.linspace(5.7, 0.6, 40)])
    cell = {"id": 1, "x": 33.0, "y": 61.0, "outline": C}      # a centroid in the C's gap
    got = reconstruct_point_positions_detailed({1: cell}, {1: {0: np.zeros(3)}}, default_npts=1)
    assert np.allclose(got.positions[(1, 0)], (33.0, 61.0))
    # ...and that is deliberately NOT what the planner would place today.
    assert not np.allclose(cell_sampling.points_for_outline(C, (33.0, 61.0), 1)[0], (33.0, 61.0))
