"""Tests for round_filter.py — viewing one acquisition round or all combined (Qt-free)."""
import numpy as np

from raman.analysis import round_filter as rf


def _art(n_r1=2, n_r2=3):
    n = n_r1 + n_r2
    ids = np.arange(1, n + 1)
    return {
        "ids": ids,
        "wn": np.linspace(400.0, 1800.0, 4),                 # SHARED axis: never filtered
        "spectra": np.arange(n * 4, dtype=float).reshape(n, 4),
        "xs": np.arange(n, dtype=float),
        "ys": np.arange(n, dtype=float),
        "area": np.arange(n, dtype=float),
        "area_label": "Area (px²)",                          # a label, not per-cell
        "round_id": np.array(["r1"] * n_r1 + ["r2"] * n_r2, dtype=object),
        "gate_group": {int(i): "live" for i in ids},         # keyed BY CELL ID
        "point_spectra": {int(i): {0: np.zeros(4)} for i in ids},
        "fl": {"Live&Dead": np.arange(n, dtype=float)},      # per-channel, per-cell
    }


def test_rounds_in_lists_the_rounds_in_order():
    assert rf.rounds_in(_art()) == ["r1", "r2"]
    assert rf.rounds_in({"ids": np.arange(3)}) == []          # legacy well: no round column


def test_all_rounds_is_the_default_and_returns_the_art_untouched():
    # The default must be every round COMBINED, and must cost nothing: a filter that quietly showed
    # one round would answer a different question than the one asked.
    a = _art()
    assert rf.filter_art(a, rf.ALL_ROUNDS) is a               # same object, not a copy
    assert rf.round_mask(a, rf.ALL_ROUNDS).all()


def test_filtering_to_one_round_subsets_every_per_cell_array():
    a = _art(n_r1=2, n_r2=3)
    out = rf.filter_art(a, "r2")
    assert list(out["ids"]) == [3, 4, 5]                      # only r2's cells
    assert out["spectra"].shape == (3, 4)
    assert list(out["xs"]) == [2.0, 3.0, 4.0]
    assert list(out["area"]) == [2.0, 3.0, 4.0]
    assert list(out["round_id"]) == ["r2", "r2", "r2"]


def test_the_shared_wavenumber_axis_is_never_filtered():
    # wn is the spectral axis, not a per-cell array. Masking it would silently corrupt every spectrum.
    a = _art()
    out = rf.filter_art(a, "r1")
    assert np.array_equal(out["wn"], a["wn"])
    assert out["spectra"].shape[1] == len(out["wn"])          # spectra stay aligned to the axis
    assert out["area_label"] == "Area (px²)"                  # a label passes through


def test_wn_raw_is_a_shared_axis_even_when_its_length_equals_the_cell_count():
    # wn_raw is the native/uncropped spectral axis, NOT per-cell. It must pass through a round filter
    # untouched even in the degenerate case where #wavenumbers == #cells — which would otherwise trip the
    # generic ndarray-masking branch that keys off the first dimension and silently corrupt the axis.
    n_r1, n_r2 = 2, 3
    n = n_r1 + n_r2                                            # 5 cells
    wn_raw = np.linspace(300.0, 3100.0, n)                    # length 5 == n_cells: the collision case
    a = {
        "ids": np.arange(1, n + 1),
        "wn": np.linspace(400.0, 1800.0, 3),
        "spectra": np.zeros((n, 3), dtype=float),
        "wn_raw": wn_raw,
        "round_id": np.array(["r1"] * n_r1 + ["r2"] * n_r2, dtype=object),
    }
    out = rf.filter_art(a, "r2")
    assert list(out["ids"]) == [3, 4, 5]                      # cells subset...
    assert np.array_equal(out["wn_raw"], wn_raw)              # ...but wn_raw (shared axis) is untouched
    assert len(out["wn_raw"]) == n                            # NOT masked down to n_kept


def test_per_cell_dicts_are_filtered_by_CELL_ID_not_by_position():
    # point_spectra / gate_group are keyed by cell id, so a positional mask would keep the WRONG cells.
    a = _art(n_r1=2, n_r2=3)
    out = rf.filter_art(a, "r2")
    assert sorted(out["gate_group"]) == [3, 4, 5]
    assert sorted(out["point_spectra"]) == [3, 4, 5]


def test_fl_channels_are_filtered_per_channel():
    a = _art(n_r1=2, n_r2=3)
    out = rf.filter_art(a, "r2")
    assert list(out["fl"]["Live&Dead"]) == [2.0, 3.0, 4.0]


def _spine_art(n_r1=2, n_r2=3):
    """`_art` plus the plate/experiment spine keys a re-acquired well now carries: a per-cell
    `sample_meta` column (POSITIONAL, {col: (N,) array}), the RAW spectra, and the cid-keyed point
    layers (`point_spectra_raw` + the reserved `point_xy`/`point_region`/`point_fl`). Distinct
    per-cell values so a positional mislabel is caught, not hidden by equal values."""
    n = n_r1 + n_r2
    a = _art(n_r1, n_r2)
    ids = a["ids"]
    a["batch_id"] = np.array(["b1"] * n_r1 + ["b2"] * n_r2, dtype=object)   # ndarray -> generic branch
    a["spectra_raw"] = np.arange(n * 4, dtype=float).reshape(n, 4) + 0.5    # ndarray -> generic branch
    a["sample_meta"] = {"cell_type": np.array([f"type{int(i)}" for i in ids], dtype=object)}
    a["point_spectra_raw"] = {int(i): {0: np.ones(4)} for i in ids}
    a["point_xy"] = {int(i): {0: (float(i), float(i))} for i in ids}
    a["point_region"] = {int(i): {0: "nuclear"} for i in ids}
    a["point_fl"] = {int(i): {0: 0.5} for i in ids}
    a["fl_cid"] = {"Live&Dead": "0"}                                        # keep fl/fl_cid keysets equal
    return a


def test_sample_meta_columns_are_masked_positionally_like_the_per_cell_arrays():
    # sample_meta is {col: (N,) POSITIONAL array}; a round view must mask each column with the same
    # keep mask as ids, or a filtered view leaves the column full-length while ids is subset -> silent
    # mislabel. Distinct per-cell values prove the surviving column ALIGNS to the kept ids.
    a = _spine_art(n_r1=2, n_r2=3)
    out = rf.filter_art(a, "r2")
    col = out["sample_meta"]["cell_type"]
    assert len(col) == len(out["ids"])                       # column masked to the kept-cell count
    assert list(col) == [f"type{int(i)}" for i in out["ids"]]  # and aligned to the kept ids


def test_cid_keyed_point_layers_are_filtered_by_cell_id():
    # point_spectra_raw + the reserved point_xy/point_region/point_fl are cid-keyed dicts, filtered to
    # the kept ids exactly like point_spectra (never left carrying dropped-round cells).
    a = _spine_art(n_r1=2, n_r2=3)
    out = rf.filter_art(a, "r2")
    keep = set(int(i) for i in out["ids"])
    for k in ("point_spectra_raw", "point_xy", "point_region", "point_fl"):
        assert set(out[k]) <= keep and set(out[k]) == keep, k


def test_fl_cid_channel_metadata_passes_through_a_round_filter_unchanged():
    # fl_cid is {channel_name: cid} — channel-level metadata, NOT a per-cell array or a cid-keyed
    # layer. A round view must pass it through untouched; treating it as cid-keyed (int(channel_name))
    # crashed on any art with a populated fl_cid.
    a = _spine_art(n_r1=2, n_r2=3)
    out = rf.filter_art(a, "r2")
    assert out["fl_cid"] == {"Live&Dead": "0"}


def test_batch_id_and_spectra_raw_ndarrays_are_masked_by_the_generic_branch():
    # batch_id + spectra_raw are plain per-cell ndarrays already covered by the generic per-cell branch;
    # verify they mask (no double-handling needed) so the filtered art stays row-aligned.
    a = _spine_art(n_r1=2, n_r2=3)
    out = rf.filter_art(a, "r2")
    assert list(out["batch_id"]) == ["b2", "b2", "b2"]
    assert out["spectra_raw"].shape == (3, 4)


def test_filtered_spine_art_still_validates_with_no_length_problems():
    # The end-to-end contract: a single-round view of the full spine art must pass the data-model
    # integrity check (every per-cell column masked to the same length, no stray point-layer cells).
    from raman.session.raman_dataset import RamanDataset
    a = _spine_art(n_r1=2, n_r2=3)
    out = rf.filter_art(a, "r2")
    ok, problems = RamanDataset.from_art(out).validate()
    assert ok, problems


def test_several_rounds_can_be_combined():
    a = _art()
    out = rf.filter_art(a, ["r1", "r2"])
    assert len(out["ids"]) == 5                               # selecting all of them == everything


def test_a_legacy_well_has_nothing_to_filter():
    # No round column -> one implicit round -> filtering is meaningless, not empty. Returning an empty
    # view here would blank the plots of every pre-re-acquisition session.
    a = {"ids": np.arange(3), "spectra": np.zeros((3, 4)), "wn": np.zeros(4)}
    assert rf.round_mask(a, "r1").all()
    assert rf.filter_art(a, "r1") is a


def test_filtering_does_not_mutate_the_source_art():
    # The live art is shared by identity with the Explore window; a filtered VIEW must not touch it.
    a = _art()
    before_ids = list(a["ids"])
    out = rf.filter_art(a, "r1")
    assert list(a["ids"]) == before_ids
    assert len(out["ids"]) == 2 and a is not out


def test_describe_names_the_combined_count_so_it_is_not_mistaken_for_one_visit():
    a = _art()
    sess = [{"session_id": "r2", "acq_date": "2026-01-11"}]
    assert rf.describe(a, rf.ALL_ROUNDS) == "All rounds (2)"
    assert rf.describe(a, "r2", sess) == "Round 2 (2026-01-11)"
    assert rf.describe(a, "r2") == "Round 2"                 # no session list -> no invented date


# --- the Results choke-point: ONE filter, every tab inherits it ---

def test_apply_round_view_filters_the_art_every_results_tab_reads():
    # results_window builds ONE ctx.get_data() from ONE art, and Ask / Clustering / Heatmap / Group
    # Stats all read through it. Filtering there gives every Results feature the round selector with no
    # per-tab wiring -- and makes it impossible for one tab to disagree with another about which cells
    # it is showing.
    from raman.analysis.round_filter import apply_round_view
    a = _art(n_r1=2, n_r2=3)
    assert apply_round_view(a, rf.ALL_ROUNDS) is a          # default: combined, zero cost
    v = apply_round_view(a, "r2")
    assert list(v["ids"]) == [3, 4, 5]
    assert v["spectra"].shape == (3, 4)


# --- the acquisition-rounds table: one summary row per round ---

def test_round_table_summarises_each_round_with_its_date_cells_and_spectra():
    # The Targeting-Setup table: how many cells and how many TOTAL point spectra each round measured,
    # joined to its collect date. Counts come from the art (the aligned truth), spectra from the
    # per-cell point_spectra dict.
    a = _art(n_r1=2, n_r2=3)
    a["point_spectra"] = {1: {0: 0, 1: 0}, 2: {0: 0},                 # r1: 2 cells, 3 spectra
                          3: {0: 0}, 4: {0: 0, 1: 0}, 5: {0: 0, 1: 0, 2: 0}}   # r2: 3 cells, 6 spectra
    sess = [{"session_id": "r1", "acq_date": "2026-01-01"},
            {"session_id": "r2", "acq_date": "2026-01-11"}]
    rows = rf.round_table(a, sess)
    assert [r["round_id"] for r in rows] == ["r1", "r2"]              # round (first-appearance) order
    assert rows[0] == {"round_id": "r1", "label": "Round 1", "date": "2026-01-01",
                       "n_cells": 2, "n_spectra": 3}
    assert rows[1] == {"round_id": "r2", "label": "Round 2", "date": "2026-01-11",
                       "n_cells": 3, "n_spectra": 6}


def test_round_table_is_empty_for_a_legacy_well_and_tolerates_a_missing_date():
    assert rf.round_table({"ids": np.arange(3)}, []) == []           # no round column -> no rows
    # A round present in the art but absent from the session list (a draft / session0) still lists,
    # with a blank date rather than an invented one.
    a = {"ids": np.array([1, 2]), "round_id": np.array(["session0", "session0"], dtype=object),
         "point_spectra": {1: {0: 0}, 2: {0: 0}}}
    rows = rf.round_table(a, [])
    assert rows == [{"round_id": "session0", "label": "Session 0", "date": "",
                     "n_cells": 2, "n_spectra": 2}]


def test_describe_and_banner_summarise_a_set_of_included_rounds():
    # The "Show" checkboxes can include a strict SUBSET of rounds -> round_view is a set. The labels
    # must summarise it, and a set covering every round must read as combined (never "2 of 2").
    a = _art()   # rounds r1, r2
    sess = [{"session_id": "r1", "acq_date": "2026-01-01"},
            {"session_id": "r2", "acq_date": "2026-01-11"}]
    a3 = {"ids": np.arange(3), "round_id": np.array(["r1", "r2", "r3"], dtype=object)}
    assert rf.describe(a3, frozenset({"r1", "r2"})) == "round 1 + round 2 (2 of 3)"
    assert rf.describe(a, frozenset({"r2"}), sess) == "Round 2 (2026-01-11)"   # 1-set == single round
    assert rf.describe(a, frozenset({"r1", "r2"})) == "All rounds (2)"         # every round == combined
    from raman.analysis.round_filter import view_banner
    assert view_banner(a3, frozenset({"r1", "r2"})) == "Showing: round 1 + round 2 (2 of 3) only"
    assert view_banner(a, frozenset({"r1", "r2"}), sess) == "Showing: all rounds combined (r1, r2)"


def test_view_banner_states_what_is_on_screen():
    # Herb: each input-taker gets "a small message ... that notes the data is in aggregate of session
    # 1-3 for example or just Session N". A figure or a stats result read off the wrong subset is a
    # silent error, so the window must SAY which cells it is showing.
    from raman.analysis.round_filter import view_banner
    a = _art()
    sess = [{"session_id": "r1", "acq_date": "2026-01-01"},
            {"session_id": "r2", "acq_date": "2026-01-11"}]
    assert view_banner(a, rf.ALL_ROUNDS, sess) == "Showing: all rounds combined (r1, r2)"
    assert view_banner(a, "r2", sess) == "Showing: Round 2 (2026-01-11) only"


def test_view_banner_is_silent_on_a_single_round_well():
    # Nothing to disambiguate -> no banner. A message on every legacy session would be noise.
    from raman.analysis.round_filter import view_banner
    assert view_banner({"ids": np.arange(3)}, rf.ALL_ROUNDS, []) == ""
    single = {"ids": np.arange(2), "round_id": np.array(["r1", "r1"], dtype=object)}
    assert view_banner(single, rf.ALL_ROUNDS, []) == ""


def test_locked_calibration_note_tells_the_user_what_is_locked_and_why():
    # Herb: "somewhere it should be documented in a window to the user that these are set by the first
    # acquisition and locked." A value silently inherited is indistinguishable from one freshly fit --
    # the operator must be able to SEE that the scale on screen is day-0's, not this visit's.
    from raman.analysis.round_filter import locked_calibration_note
    n = locked_calibration_note(0.4512, "r1", "2026-07-07")
    assert "0.4512" in n and "r1" in n and "2026-07-07" in n
    assert "lock" in n.lower()


def test_locked_calibration_note_is_silent_when_nothing_is_locked():
    # A first acquisition IS the calibration; there is nothing inherited to disclose, and a note on
    # every ordinary session would be noise.
    from raman.analysis.round_filter import locked_calibration_note
    assert locked_calibration_note(None, None, None) == ""
    assert locked_calibration_note(0.45, None, None) == ""


def test_a_legacy_wells_round_reads_as_session_0_not_session0():
    # What Herb sees on a single-visit well. The label is prettified; the id under it is untouched --
    # it is the round_id obs value and the round_backgrounds key.
    import numpy as np
    from raman.analysis import round_filter as rf
    a = {"ids": np.array([1, 2]), "round_id": np.array(["session0", "r2"], dtype=object)}
    assert rf.describe(a, "session0") == "Session 0"
    assert rf.describe(a, "r2") == "Round 2"
    # The stored id under the pretty label is untouched -> it still keys the filter.
    assert list(rf.filter_art(a, "session0")["ids"]) == [1]
