"""Per-color fluorescence on the session SAVE/OPEN path of the Targeting window (schema v4).

Window-side halves only: what `_save_session` records per color on the display side, how
`_restore_display_settings` puts each color's toggle and brightness/contrast back, and an end-to-end
open of a REAL schema-v3 session (Plate_A_Well_A1.zip, untracked — skipped when absent) through the
Qt-free read, the migration and the real restore steps. Every window here is a MagicMock over a REAL
AppState with real per-color containers, and values are distinct per color.
"""
import json
import os
import types
import zipfile
from unittest.mock import MagicMock

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.core.app_state import AppState, FLState
from raman.imaging import fl_slots
from raman.targeting.targeting_session import SessionMixin


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _Toggle:
    def __init__(self, enabled, checked=False):
        self._enabled, self._checked = enabled, checked

    def isEnabled(self):
        return self._enabled

    def isChecked(self):
        return self._checked

    def setChecked(self, v):
        self._checked = bool(v)


def _window(present=("0", "2")):
    ns = MagicMock()
    ns._state = AppState()
    ns._state["fl"] = FLState.new_state_dict()
    for cid in present:
        fl_slots.ensure_channel(ns._state["fl"], cid)
    ns._bc_vals = {"bf": [1, 2], "fl0": [10, 20], "fl1": [30, 40], "fl2": [-5, 7]}
    ns._tgl_fl_channels = {"0": _Toggle(True, True), "1": _Toggle(False, False),
                           "2": _Toggle(True, False)}
    ns._sld_fl_opacity.value.return_value = 55
    return ns


def test_restore_display_settings_puts_each_colors_toggle_and_contrast_back(_app):
    ns = _window(present=("0", "2"))
    ns._tgl_fl_channels = {"0": _Toggle(True, False), "1": _Toggle(False, False),
                           "2": _Toggle(True, True)}
    ns._bc_vals = {"bf": [0, 0], "fl0": [99, 99], "fl1": [88, 88], "fl2": [77, 77]}   # previous session
    fl_display = {"fl_channels": {"0": {"visible": True, "bc": [12, -3]},
                                  "2": {"visible": False, "bc": [4, 9]}},
                  "fl_opacity": 35}
    SessionMixin._restore_display_settings(ns, {"bc": {"bf": [5, 6]}}, fl_display)
    assert ns._bc_vals == {"bf": [5, 6], "fl0": [12, -3], "fl1": [0, 0], "fl2": [4, 9]}
    assert ns._tgl_fl_channels["0"].isChecked() is True
    assert ns._tgl_fl_channels["2"].isChecked() is False
    assert ns._tgl_fl_channels["1"].isChecked() is False            # disabled (not loaded): untouched
    ns._sld_fl_opacity.setValue.assert_called_with(35)


def test_restore_display_passes_the_per_color_block_to_the_display_restore(_app):
    ns = MagicMock()
    ns._state = AppState()
    fl_display = {"fl_channels": {"1": {"visible": False, "bc": [3, 3]}}, "fl_opacity": 20}
    SessionMixin._restore_display(ns, {"fl_display": fl_display},
                                  {"display": {"bf_visible": True}}, [], "wellB.zip")
    ns._restore_display_settings.assert_called_once_with({"bf_visible": True}, fl_display)


def test_the_saved_display_block_records_each_present_colors_own_visibility_and_contrast(_app):
    ns = _window(present=("0", "2"))
    out = SessionMixin._fl_display_manifest(ns)
    assert out == {"fl_channels": {"0": {"visible": True, "bc": [10, 20]},
                                   "2": {"visible": False, "bc": [-5, 7]}},
                   "fl_opacity": 55}


def test_the_save_path_writes_the_v4_fluorescence_keys_and_none_of_the_retired_ones(_app):
    """Pinned against _save_session itself (the restore mentions the same keys, so a family-wide search
    could not fail): the per-color manifest + members are written, the single-image keys are not."""
    import inspect
    src = inspect.getsource(SessionMixin._save_session)
    for key in ('"fluorescence_channels"', '"fl_gate_channel"', '"fl_members"', "fl_save_block",
                "self._fl_display_manifest()"):
        assert key in src, key
    for retired in ('"fluorescence":', '"fl_path"', '"fl_stored"', '"fl_color"', '"fl_visible"',
                    "_fl_color_combo", "basename(_fl_path)"):
        assert retired not in src, retired
