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
    ns._opacity_vals = {"bf": 100, "fl0": 25, "fl1": 55, "fl2": 85}
    ns._opacity_pct = lambda which: ns._opacity_vals[which]
    return ns


def test_restore_display_settings_puts_each_colors_toggle_and_contrast_back(_app):
    ns = _window(present=("0", "2"))
    ns._tgl_fl_channels = {"0": _Toggle(True, False), "1": _Toggle(False, False),
                           "2": _Toggle(True, True)}
    ns._bc_vals = {"bf": [0, 0], "fl0": [99, 99], "fl1": [88, 88], "fl2": [77, 77]}   # previous session
    fl_display = {"fl_channels": {"0": {"visible": True, "bc": [12, -3], "opacity": 60},
                                  "2": {"visible": False, "bc": [4, 9]}},
                  "fl_opacity": 35}
    SessionMixin._restore_display_settings(ns, {"bc": {"bf": [5, 6]}}, fl_display)
    assert ns._bc_vals == {"bf": [5, 6], "fl0": [12, -3], "fl1": [0, 0], "fl2": [4, 9]}
    assert ns._tgl_fl_channels["0"].isChecked() is True
    assert ns._tgl_fl_channels["2"].isChecked() is False
    assert ns._tgl_fl_channels["1"].isChecked() is False            # disabled (not loaded): untouched
    # Opacity is per color since 2026-09-22: a color's own value, else the old shared "fl_opacity"; the
    # bright field (no "bf_opacity" here) goes back to 100.
    assert ns._opacity_vals == {"bf": 100, "fl0": 60, "fl1": 35, "fl2": 35}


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
    # Changed 2026-09-22: each color saves its own opacity; the single shared "fl_opacity" is no longer written.
    assert out == {"fl_channels": {"0": {"visible": True, "bc": [10, 20], "opacity": 25},
                                   "2": {"visible": False, "bc": [-5, 7], "opacity": 85}}}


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


# ---- a REAL schema-v3 session, end to end ----------------------------------------------------------

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
_PLATE_A1 = os.path.join(_REPO, "data", "targeting", "sessions", "Plate_A_Well_A1.zip")


@pytest.mark.skipif(not os.path.exists(_PLATE_A1), reason="untracked real v3 session not on this machine")
def test_the_real_plate_a_well_a1_v3_session_opens_into_the_blue_row_with_its_readouts_and_gate(
        _app, tmp_path, monkeypatch):
    """Plate_A_Well_A1.zip (probed read-only 2026-09-14): schema 3, ONE fluorescence.tif (3468×3612 RGB,
    SA-β-Gal in the B plane), channel_names ['SA-B-Gal'], display fl_color 'blue', 4100 cells all with
    fl/fl_raw keyed '0', one gate on '0' at 5001.842498775801, readout_flatfield {'0': not applied}.
    The manifest filename is the scratch temp name the old save recorded (defect 9) — kept as found."""
    from raman.session import session_io
    from raman.session.session_incremental import file_sha256
    monkeypatch.setattr(session_io, "_scratch_root", lambda: str(tmp_path / "scratchroot"))
    monkeypatch.setattr(session_io, "_scratch_dir", None)
    monkeypatch.setattr(session_io, "_stale_scratch", [])
    monkeypatch.setattr(session_io, "_atexit_registered", False)
    monkeypatch.setattr(session_io, "_atexit", types.SimpleNamespace(register=lambda f: None))
    with zipfile.ZipFile(_PLATE_A1) as z:
        man = json.loads(z.read("manifest.json"))
    legacy_calls, plane_calls = [], []

    def _legacy(path, bf_hw, rot):
        legacy_calls.append((file_sha256(path), tuple(bf_hw), rot))
        return {"path": path, "plane": np.zeros((3468, 3612), np.uint16), "collapse": "max"}

    bundle = session_io.read_session(
        _PLATE_A1, read_bf_arrays=lambda p: {"img": np.zeros((3468, 3612), np.float32)},
        read_fl_arrays=_legacy, read_fl_channel=lambda *a: plane_calls.append(a),
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz")
    # Decoded by the legacy max-merge, at the manifest's size and rotation, from the exact bytes saved.
    assert legacy_calls == [(man["fluorescence"]["sha256"], (3468, 3612), 0)] and plane_calls == []
    (item,) = bundle["fl_channels"]
    assert item["meta"] == {"cid": "0", "slot": "blue", "filename": "tmp6t4to4x3.tif",
                            "stored_as": "fluorescence.tif", "sha256": man["fluorescence"]["sha256"],
                            "rot": 0, "offset": [0, 0], "name": "SA-B-Gal", "mode": "intensity",
                            "collapse": "max", "shape": [3468, 3612],
                            # + the saved alignment its readouts correspond to (migration rule 4)
                            "readout_flatfield": {"applied": False, "method": None, "rot": 0,
                                                  "offset": [0, 0]}}
    assert bundle["fl_gate_channel"] == "0" and bundle["warnings"] == []

    # ...then through the REAL restore steps, in the pinned order's FL-relevant part.
    ns = MagicMock()
    ns._state = AppState()
    ns._state["fl"] = FLState.new_state_dict()
    for _m in ("_restore_cells", "_restore_gates_and_overlays", "_restore_fl", "_restore_fl_channel"):
        setattr(ns, _m, types.MethodType(getattr(SessionMixin, _m), ns))
    ns._restore_cells(bundle, man, bundle["names"], _PLATE_A1)
    ns._restore_gates_and_overlays(bundle, man, bundle["names"], _PLATE_A1)
    ns._restore_fl(bundle, man, bundle["names"], _PLATE_A1)
    cells = ns._state["mosaic_cells"]
    assert len(cells) == 4100
    assert all(set(c["fl"]) == {"0"} and set(c["fl_raw"]) == {"0"} for c in cells)
    assert cells[0]["id"] == 1 and cells[0]["fl"]["0"] == 7714.19801980198
    fl = ns._state["fl"]
    assert list(fl["gates"]) == ["0"] and fl["gates"]["0"]["thresholds"] == [5001.842498775801]
    assert fl["gates"]["0"]["groups"][0]["limit"] == 10                  # the top-N cap survived
    assert fl["gate_channel"] == "0"
    assert fl["readout_flatfield"] == {"0": {"applied": False, "method": None, "rot": 0, "offset": [0, 0]}}
    blue = fl_slots.channel(fl, "0")
    assert (blue["name"], blue["collapse"], blue["orig_name"]) == ("SA-B-Gal", "max", "tmp6t4to4x3.tif")
    assert fl_slots.present_cids(fl) == ["0"]
    (call,) = ns._apply_fl_channel_loaded.call_args_list
    assert call.args[1] == "0" and call.kwargs == {"restoring": True, "orig_name": "tmp6t4to4x3.tif"}
