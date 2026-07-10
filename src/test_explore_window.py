"""Headless smoke test for explore_window.ExploreWindow (E13 stage C).

The extraction is a *null transform*: the ~2000-line body was moved verbatim (a separate byte-for-byte
check against git HEAD confirmed this), and symtable proved the 8 injected captures are exactly the
function's free variables. So this test targets the WIRING the byte-diff can't: that the capture-binding
preamble binds the instance's `_explore_windows` singleton (the #1 risk), that construction stores all 8
captures, and that `open()` actually builds the shell offscreen and reuses it as a singleton.

The heavy data build is deferred to the "Build" button (`btn_build.clicked.connect(_build)`), so `open()`
builds only the Qt/pyqtgraph shell — pure offscreen (conftest sets QT_QPA_PLATFORM=offscreen); the one
napari touch (a dialog parent) is on the export path, never hit here.
"""
import types
from unittest.mock import MagicMock

import pytest

from qtpy.QtWidgets import QApplication, QWidget

import explore_window


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _Bridge:
    def __init__(self, state):
        self._state = state
    @property
    def state(self):
        return self._state
    def export_targets(self):
        return "ok"


def _mk(state=None):
    """Construct an ExploreWindow over minimal mocks; returns (ew, explore_ops, shared)."""
    explore_ops = {}
    shared = {}
    ew = explore_window.ExploreWindow(
        cfg={},
        viewer=MagicMock(),
        cluster_palette=[(0.1, 0.2, 0.3, 1.0), (0.4, 0.5, 0.6, 1.0), (0.7, 0.8, 0.9, 1.0)],
        explore_ops=explore_ops,
        precompute_embeddings=MagicMock(),
        targeting_bridge=_Bridge({} if state is None else state),
        targeting_shared=shared,
    )
    return ew, explore_ops, shared


def test_construction_stores_all_captures(_app):
    ew, explore_ops, shared = _mk()
    assert ew._cfg == {}
    assert ew._explore_ops is explore_ops
    assert ew._targeting_shared is shared
    assert ew._explore_windows == []          # instance-owned singleton registry
    assert len(ew._cluster_palette) == 3
    assert callable(ew._precompute_embeddings)


def test_singleton_guard_binds_instance_list(_app):
    """The preamble must bind `_explore_windows = self._explore_windows`. Pre-seeding the instance list
    and asserting open() returns the seed WITHOUT building proves that binding + the guard, with no
    dependence on the heavy shell build."""
    ew, _, _ = _mk()
    sentinel = object()
    ew._explore_windows.append(sentinel)
    assert ew.open() is sentinel


def test_open_builds_shell_and_reuses_singleton(_app):
    ew, explore_ops, shared = _mk()
    central = ew.open()
    assert isinstance(central, QWidget)
    # open() registered the widget in the instance singleton and wired the explore_ops bridge in place.
    assert ew._explore_windows == [central]
    assert "set_selection" in explore_ops       # _explore_ops mutated in place during build
    assert "get_art" in explore_ops
    # reapply_explore_orient published for main()'s _switch_to_explore reveal.
    assert "reapply_explore_orient" in shared
    again = ew.open()
    assert again is central                       # singleton reuse (guard hit)


# --- P0 integrity choke-points (2026-07-10) -------------------------------------------------------
#
# `art` is where a Raman row and a fluorescence value are married. The FL gate thresholds on that
# value and decides which cells are acquired; the group statistics compare those cells. A misaligned
# `art` produces confidently-wrong significant wavenumbers with no error and no log — the single
# highest-consequence silent-correctness path in the audit.
#
# `analysis_ingest` already validates the art it builds. explore_window builds art at TWO more sites —
# the BF+FL cell build and the Raman+FL join — and validated neither. These tests pin the enforcement
# so it cannot be quietly removed; the GUI golden proves it actually runs (a session load builds art,
# and a mis-sized FL array makes the load fail loudly instead of scattering wrong points).

def _explore_source():
    import inspect
    import explore_window
    return inspect.getsource(explore_window)


def test_bf_fl_cell_build_validates_the_art_it_produced():
    src = _explore_source()
    assert 'art.validate_or_raise("explore_window: BF+FL cell build")' in src, \
        "the BF+FL build must validate before anything reads art['fl']"


def test_raman_fl_join_validates_the_art_it_produced():
    src = _explore_source()
    assert 'art.validate_or_raise("explore_window: Raman + FL join")' in src, \
        "the Raman+FL join is where a spectrum and an FL value are married; it must validate"


def test_validate_catches_a_truncated_fl_channel():
    """What the choke-point actually enforces: FL row count must equal the cell count."""
    import numpy as np
    import raman_dataset as rds
    art = rds.RamanDataset()
    art["ids"] = np.array([1, 2, 3])
    art["fl"] = {"ch0": np.array([1.0, 2.0])}          # 2 values for 3 cells
    art["fl_cid"] = {"ch0": 0}
    with pytest.raises(rds.DataModelError, match=r"fl\['ch0'\] length 2 != n_obs 3"):
        art.validate_or_raise("probe")


def test_validate_catches_an_fl_cid_key_mismatch():
    import numpy as np
    import raman_dataset as rds
    art = rds.RamanDataset()
    art["ids"] = np.array([1, 2])
    art["fl"] = {"ch0": np.array([1.0, 2.0])}
    art["fl_cid"] = {"other": 0}                       # display name and cid map disagree
    with pytest.raises(rds.DataModelError, match="fl keys"):
        art.validate_or_raise("probe")


def test_validate_does_NOT_catch_a_reordered_fl_channel():
    """The honest boundary, pinned so nobody mistakes the choke-point for more than it is.

    A permutation of an FL column has the right length and the right keys, so `validate()` accepts it.
    Both build sites are aligned *by construction* — the BF+FL path iterates one `cells` list for both
    ids and FL, and the Raman path joins by cell id into the spectra row order — so a reordering cannot
    arise today. Detecting one would require FL stored per cell id rather than per row, which is the
    AnnData/`obs` migration (P2), not this choke-point.
    """
    import numpy as np
    import raman_dataset as rds
    art = rds.RamanDataset()
    art["ids"] = np.array([1, 2, 3])
    art["fl"] = {"ch0": np.array([3.0, 2.0, 1.0])}     # reversed: every value on the wrong cell
    art["fl_cid"] = {"ch0": 0}
    ok, problems = art.validate()
    assert ok and not problems, "if this ever starts failing, the model became id-keyed — update the docs"
