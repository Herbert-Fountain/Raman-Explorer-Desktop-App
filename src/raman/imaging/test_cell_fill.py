from raman.imaging.cell_fill import cell_status, STATUS_COLORS


def test_precedence_measured_over_target_over_present():
    # measured beats target beats present
    assert cell_status(7, False, None, {7}, {7}, {7}) == 1        # measured
    assert cell_status(7, False, None, set(), {7}, {7}) == 2      # remaining (targeted)
    assert cell_status(7, False, None, set(), set(), {7}) == 3    # segmented, not targeted
    assert cell_status(7, False, None, set(), set(), set()) == 0  # unknown -> hidden


def test_excluded_overrides_everything():
    # a manually-excluded cell is purple (4) even if measured/targeted
    assert cell_status(3, True, "manual", {3}, {3}, {3}) == 4
    # any other exclusion reason (region / include / out-of-bounds / auto) = grey (5)
    assert cell_status(3, True, "region", {3}, {3}, {3}) == 5
    assert cell_status(3, True, None, set(), set(), {3}) == 5
    assert cell_status(3, True, "no_nucleus", set(), set(), {3}) == 5


def test_status_colors_cover_every_nonzero_status():
    # every status a cell can carry (1..5) has an RGBA fill; 0 is never drawn
    for s in (1, 2, 3, 4, 5):
        assert s in STATUS_COLORS and len(STATUS_COLORS[s]) == 4
    assert 0 not in STATUS_COLORS
