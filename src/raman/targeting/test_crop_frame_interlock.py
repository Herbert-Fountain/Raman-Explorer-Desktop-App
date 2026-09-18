"""The export interlock on the landmark FRAME, and the state that feeds it.

A landmark's pixel and a cell's centroid have to be measured in the same frame. A constant offset
between them is absorbed by the pixel->stage fit's TRANSLATION rather than appearing as residual, so
the fit RMS, the leave-one-out gate and the hull clip all stay perfectly green while every exported
stage coordinate is shifted by that offset. Measured through the app's own planner on the real
18-well slide: 0.95 mm for the first well, 43.7 mm for the last, at fit RMS 0.000 um.

Nothing in the export gate looked at where a landmark IS. This is that check, plus the two pieces of
state it reads: the crop origin a bundle records, and its clearing when a new image is loaded (a
stale origin would silently switch the check off for the next image).

Both writers of a WITec coordinate file are covered, because there are two: the gated export through
``_export_block``, and the Optimal Sensor Placement grid export, which builds its own pixel->stage fit
from the same landmarks and so had to be made to ask the same question. Both now ask it through one
owner, ``_landmark_frame_block``, and a third writer cannot be added without tripping the registry
below.

The refusal's operator-visible surface is covered too. A block whose reason lives only in a disabled
button's tooltip, beside a preview still rendering a healthy-looking plan, is a guard the operator
cannot act on.
"""
import pytest
from qtpy.QtWidgets import QApplication, QLabel, QPushButton

from raman.targeting.targeting_export import LANDMARK_FRAME_TOL_PX, landmark_frame_block_reason


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _lms(*pixels):
    return [{"label": f"L{i + 1}", "pixel": [float(px), float(py)],
             "stage": [2.0 * px + 1000.0, 2.0 * py + 2000.0], "z": None}
            for i, (px, py) in enumerate(pixels)]


def _preview_window(out_path):
    """A ``_StubWindow`` carrying the three real export-panel widgets ``_refresh_export_preview``
    writes, so what the operator would READ can be asserted rather than only what the gate returns.

    The two collaborators the refresh calls before it renders are stubbed to no-ops: the per-colour
    gate combo and the orange gate-warning text belong to the fluorescence panel, and neither can
    change whether the frame reason reaches the label.
    """
    from raman.targeting.test_export_unification import _StubWindow, _state

    class _PreviewWindow(_StubWindow):
        def __init__(self):
            super().__init__(_state(), out_path)
            self._export_preview_lbl = QLabel()
            self._export_btn = QPushButton()
            self._export_gate_warning_lbl = QLabel()

        def _refresh_gate_channel_combo(self):
            pass

        def _gate_warning_text(self):
            return ""

    return _PreviewWindow()


def test_landmarks_on_the_image_are_not_refused():
    """The control: a normally placed set, including one on the very last row and column, passes."""
    assert landmark_frame_block_reason(_lms((0, 0), (255.4, 191.4), (10, 10)), (192, 256)) is None


def test_a_landmark_off_the_image_refuses_the_export_and_says_by_how_much():
    reason = landmark_frame_block_reason(_lms((10, 10), (7388.0, 4180.0)), (6560, 6560))
    assert reason is not None
    assert "L2" in reason and "829" in reason          # 7388 - (6560 - 1) px past the far edge
    assert "6560" in reason and "rms" in reason.lower()


def test_a_negative_landmark_pixel_is_refused_too():
    assert landmark_frame_block_reason(_lms((-490.0, 10.0)), (192, 256)) is not None


def test_the_tolerance_absorbs_edge_rounding_only():
    """_click_landmark already refuses a click outside the image, so a landmark can only round a
    fraction of a pixel past the last row/column. The failure guarded is off by a CROP ORIGIN —
    roughly a thousand to 47,000 px on the real slide — so the tolerance never has to be tuned."""
    last_col = 256.0 - 1.0          # the last valid column INDEX of a 256-wide image, which is what
                                    # the tolerance is measured from: a click is refused at x >= W, so
                                    # the most a real landmark can be past is a rounding fraction.
    assert landmark_frame_block_reason(_lms((last_col + LANDMARK_FRAME_TOL_PX, 10)),
                                      (192, 256)) is None
    assert landmark_frame_block_reason(_lms((last_col + LANDMARK_FRAME_TOL_PX + 1.0, 10)),
                                      (192, 256)) is not None


def test_an_incomplete_landmark_and_a_missing_image_are_not_the_frame_gates_business():
    assert landmark_frame_block_reason([{"label": "A", "pixel": [9999.0, 9999.0], "stage": None}],
                                       (192, 256)) is None
    assert landmark_frame_block_reason(_lms((9999.0, 9999.0)), None) is None


def test_a_crop_well_that_declares_its_origin_is_not_geometrically_refused():
    """One slide's landmarks are shifted into EVERY well's frame, so a landmark clicked in a
    neighbouring well legitimately lands outside this well's crop. Refusing on that would block every
    well holding no fiducial of its own, which contradicts capture_split.landmark_coverage's
    documented decision to warn rather than block. What keeps a crop well honest is the writer."""
    assert landmark_frame_block_reason(_lms((-490.0, 10.0), (9999.0, 10.0)), (192, 256),
                                       crop_origin=(45.0, 5.0)) is None


def test_the_export_gate_refuses_a_frame_mismatch_before_it_writes_anything(tmp_path):
    """Through the REAL _export_block, the one choke point both the button-enable and the writer use —
    and then through the real ``_export_with_confirm`` against a real output path, so "before it writes
    anything" is checked on the disk rather than assumed from the gate's return value."""
    from raman.targeting.test_export_unification import _StubWindow, _state
    out = tmp_path / "gated.csv"
    win = _StubWindow(_state(), str(out))
    prev = win._preview_plan()
    assert win._export_block(prev) is None                     # control: exportable as it stands
    win._state["landmarks"] = _lms((10.0, 10.0), (90.0, 15.0), (85.0, 92.0), (900.0, 900.0))
    assert "different frame" in (win._export_block(prev) or "")
    msg = win._export_with_confirm()
    # The disk first: this is the assertion that goes red if the refusal ever stops PRECEDING the write,
    # and the message check below would otherwise always fail first and hide it.
    assert not out.exists(), "the refusal must come before anything is written"
    assert msg.startswith("ERROR: ") and "different frame" in msg
    win._state["crop_origin"] = (45.0, 5.0)                    # a declared crop: geometry stands down
    assert win._export_block(prev) is None


def test_the_export_preview_says_why_a_frame_mismatch_blocked_it(_app, tmp_path):
    """The reason has to reach the LABEL the operator reads, not only the button's tooltip.

    Every other block in ``_export_block`` already has a visible surface: the reopen guard
    short-circuits the preview, ``format_plan_preview`` renders "Not calibrated —" and the
    "⚠ Fit RMS … export blocked" line, and the two band gates write the label themselves. A frame
    mismatch used to leave the label rendering a perfectly healthy plan — scope, gate, cell counts,
    "Total spectra to acquire" — beside a silently greyed button, on the one guard that is worth 0.95
    to 43.7 mm. The plan in that state is not merely un-exportable but meaningless: the hull the cells
    are clipped against is built from those same out-of-frame pixels.
    """
    win = _preview_window(str(tmp_path / "gated.csv"))
    win._refresh_export_preview()
    assert "Total spectra" in win._export_preview_lbl.text()    # control: the healthy plan renders
    assert win._export_btn.isEnabled()

    win._state["landmarks"] = _lms((10.0, 10.0), (90.0, 15.0), (85.0, 92.0), (900.0, 900.0))
    win._refresh_export_preview()
    assert not win._export_btn.isEnabled()
    assert "different frame" in win._export_preview_lbl.text(), win._export_preview_lbl.text()
    assert "Total spectra" not in win._export_preview_lbl.text(), (
        "the meaningless plan is still being shown next to the refusal")


def test_the_sensor_grid_export_consults_the_same_interlock():
    """The OTHER writer of a WITec CSV, which does not pass through ``_export_block`` at all.

    The Optimal Sensor Placement "Export" button builds its own pixel->stage fit from the same
    landmarks and writes its own coordinate file, gated only by: three complete landmarks, the stage
    pairs filled in, the fit RMS, and the hull clip. Those are exactly the gates a constant frame
    offset is invisible to, so without this consultation the main export would be refused while this
    one still wrote coordinates tens of millimetres off with every message green.
    """
    import types
    from raman.targeting.targeting_sensor_placement import SensorPlacementMixin
    from raman.targeting.test_export_unification import _StubWindow, _state

    win = _StubWindow(_state(), "")          # no output path: the gate AFTER the frame check speaks
    win._state["landmarks"] = _lms((10.0, 10.0), (90.0, 15.0), (85.0, 92.0), (900.0, 900.0))
    win._selected_sensor_cells = lambda: list(win._state["mosaic_cells"])
    win._export_sensor_grid = types.MethodType(SensorPlacementMixin._export_sensor_grid, win)

    msg = win._export_sensor_grid()
    assert msg.startswith("ERROR: ") and "different frame" in msg
    # A declared crop origin stands the geometry down here exactly as it does at the main gate, and the
    # next gate in line then speaks — which is what proves the refusal above was the frame check and
    # not some other guard this stub happens to trip.
    win._state["crop_origin"] = (45.0, 5.0)
    assert win._export_sensor_grid() == "ERROR: set an Output CSV path in Targeting Setup."


def test_every_in_app_coordinate_writer_is_accounted_for_at_the_interlock():
    """A static tripwire over the writers of a WITec coordinate file, and over the ONE owner of the read.

    The first pass missed one: the Optimal Sensor Placement grid export wrote 43.7 mm off with every
    message green, because the "read the landmarks, the image shape and the crop origin, then ask the
    interlock" incantation lived inline in the gated export only. That read now has a single owner,
    ``_landmark_frame_block``, declared on the mixin surface, so a new writer has one obvious thing to
    call. This is a tripwire and not a proof of reachability — the two behavioural proofs are
    ``test_the_export_gate_refuses_a_frame_mismatch_before_it_writes_anything`` and
    ``test_the_sensor_grid_export_consults_the_same_interlock`` — so if it goes red, route the new
    writer through a gate that asks and name it here rather than deleting the entry.
    """
    import ast
    import os

    pkg = os.path.dirname(os.path.abspath(__file__))
    # Each in-app writer of a point list, and the gate in its own module that asks the interlock for it.
    expected = {("targeting_acquisition.py", "_write_plan"): "_export_block",
                ("targeting_acquisition.py", "_export_one_band"): "_export_block",
                ("targeting_sensor_placement.py", "_export_sensor_grid"): "_export_sensor_grid"}
    writers, owners, sources = {}, [], {}
    for name in sorted(os.listdir(pkg)):
        if not (name.startswith("targeting") and name.endswith(".py")):
            continue
        src = open(os.path.join(pkg, name), encoding="utf-8").read()
        sources[name] = src
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            body = ast.get_source_segment(src, node) or ""
            if "write_point_list_csv" in body and node.name != "write_point_list_csv":
                writers[(name, node.name)] = body
            # ...counting only the real implementation: targeting_surface.py's same-named entry is the
            # Protocol DECLARATION that lets a sibling mixin call it, and is asserted for separately.
            if node.name == "_landmark_frame_block" and name != "targeting_surface.py":
                owners.append((name, node.lineno))

    assert set(writers) == set(expected), (
        "a WITec coordinate writer was added or moved — decide where it asks the frame interlock "
        f"(_landmark_frame_block) and record it here: {sorted(set(writers) ^ set(expected))}")
    assert len(owners) == 1, f"the interlock read must have exactly one owner, found {owners}"
    assert "def _landmark_frame_block(" in sources["targeting_surface.py"], (
        "the owner is called across mixins, so it has to be declared on _TargetingSurface")
    for (module, _writer), gate in expected.items():
        gate_src = ast.get_source_segment(
            sources[module],
            next(n for n in ast.walk(ast.parse(sources[module]))
                 if isinstance(n, ast.FunctionDef) and n.name == gate)) or ""
        assert "_landmark_frame_block(" in gate_src, f"{module}:{gate} no longer asks the interlock"


def test_restoring_a_session_always_sets_the_crop_origin_it_knows_about(_app):
    """_extra is ONE dict for the whole run, so a restore that only assigns when the manifest happens
    to carry the key keeps the PREVIOUS session's origin — which would switch the frame check off for
    an image that never had a crop. Assigned on every path."""
    import types
    from unittest.mock import MagicMock
    from raman.core.app_state import AppState
    from raman.targeting.targeting_session import SessionMixin
    ns = MagicMock()
    ns._state = AppState()
    ns._restore_landmarks = types.MethodType(SessionMixin._restore_landmarks, ns)
    crop = {"landmarks": [{"label": "A", "pixel": [5.0, 7.0], "stage": [1.0, 2.0], "z": None}],
            "crop_origin": [45.0, 5.0]}
    ns._restore_landmarks({}, crop, set(), "/x/A2.zip")
    # A TUPLE, although the manifest carried a JSON list: crop_origin has one representation across the
    # crop swap, the slide split and the restore, and (45.0, 5.0) == [45.0, 5.0] is False, so a well
    # reopened here would otherwise compare unequal to the same well the moment it was cut.
    assert ns._state.get("crop_origin") == (45.0, 5.0)
    ns._restore_landmarks({}, dict(crop, crop_origin=None), set(), "/x/plain.zip")
    assert ns._state.get("crop_origin") is None, "the previous session's origin carried over"
    ns._restore_landmarks({}, dict(crop, crop_origin="nonsense"), set(), "/x/junk.zip")
    assert ns._state.get("crop_origin") is None, "a junk origin must read as unknown, not crash"
    # The read is placed ABOVE the try that swallows a malformed landmark record, deliberately — the
    # origin has to be assigned on every path — which means anything it raises aborts the WHOLE restore:
    # cells, gates, flat-field, fluorescence and display are all still to come. A manifest whose origin
    # is a JSON object is the shape that got past `_coerce_pt`'s TypeError/ValueError/IndexError.
    ns._state["landmarks"] = []
    ns._restore_landmarks({}, dict(crop, crop_origin={"x": 45, "y": 5}), set(), "/x/object.zip")
    assert ns._state.get("crop_origin") is None
    assert len(ns._state.get("landmarks") or []) == 1, (
        "the restore aborted at the origin instead of reading it as unknown")


def test_a_crop_origin_that_is_not_a_pair_of_numbers_reads_as_unknown():
    """``crop_origin_or_none`` is what a manifest's value has to survive, and "unknown" is the only safe
    reading of junk: a WRONG origin switches the frame interlock off, and a raised exception aborts a
    session restore. A bare string is the trap ``_coerce_pt`` alone falls into — ``"45"`` indexes
    happily and would be read as the real origin ``(4.0, 5.0)``."""
    from raman.core.landmarks import crop_origin_or_none as _coo
    assert _coo((45.0, 5.0)) == (45.0, 5.0) and _coo([45, 5]) == (45.0, 5.0)   # the control
    assert _coo((0, 0)) == (0.0, 0.0), "a well at the parent's top-left has a REAL origin"
    for junk in ("45", {"x": 45, "y": 5}, (45.0,), (45.0, 5.0, 0.0), 45.0, None, [None, None]):
        assert _coo(junk) is None, junk


def test_loading_a_new_bright_field_clears_a_prior_wells_crop_origin(_app):
    """A bare 'Load Bright Field Image' has nothing running after it, so a stale origin left by a
    previously open slide well would switch the frame check off for the new image."""
    from raman.targeting.test_layer_show_checkboxes import _bf
    from raman.targeting.test_targeting_window import _mk
    tw, *_ = _mk()
    tw.open()
    tw._state["crop_origin"] = (45.0, 5.0)                     # what a slide well left behind
    tw._apply_bf_loaded(_bf())
    assert tw._state.get("crop_origin") is None


def test_the_ordinary_save_carries_the_crop_origin_so_a_resave_does_not_lose_the_frame(_app, tmp_path,
                                                                                      monkeypatch):
    """A slide well reopened and saved through the ordinary save path must keep its origin, or the
    next reopen would apply the geometric check to landmarks that legitimately sit outside its crop.

    Asserted on the manifest the REAL ``_save_session`` assembles, and then round-tripped through JSON
    and the real restore, rather than on the source text. A source match is still satisfied by a
    commented-out line, which is exactly the shape the regression would take; and the value has to
    survive JSON as well as be written, since the manifest is serialised into the bundle.
    """
    import json
    from unittest.mock import MagicMock

    import numpy as np

    from raman.core import app_state as _app_state, qt_worker as _qw
    from raman.targeting.targeting_session import SessionMixin

    bf = tmp_path / "A2_bright_field.png"
    bf.write_bytes(b"")          # only its existence is checked here: the byte-level read is the
                                 # worker's job, and the worker is stubbed out below.
    ns = MagicMock()
    ns._state = _app_state.AppState()
    ns._state["bf_img"] = np.zeros((120, 100), dtype=float)
    ns._state["bf_path"] = str(bf)
    ns._state["session_path"] = str(tmp_path / "A2.zip")   # already named, so no Save-As dialog opens
    ns._state["crop_origin"] = (45.0, 5.0)                 # what the slide split recorded for this well
    # The zip write is the one part of a save that leaves this process. Running it inline against the
    # stub is what lets the assertion read the manifest the main-thread half actually built; the
    # completion half runs too, because it is what clears the "already saving" flag for the re-save
    # this test performs at the end.
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))

    SessionMixin._save_session(ns)
    manifest = ns._write_session_zip.call_args[0][0]["manifest"]
    assert manifest["crop_origin"] == (45.0, 5.0), "the ordinary save dropped the well's frame"

    # ...and back in again. JSON has no tuples, so the restore is what re-establishes the one
    # representation; without the hop this would pass on a value that cannot reach a bundle at all.
    serialised = json.loads(json.dumps({"crop_origin": manifest["crop_origin"]}))
    assert serialised["crop_origin"] == [45.0, 5.0], "JSON turns the tuple into a list, as expected"
    reopened = MagicMock()
    reopened._state = _app_state.AppState()
    SessionMixin._restore_landmarks(reopened, {}, serialised, set(), str(tmp_path / "A2.zip"))
    assert reopened._state.get("crop_origin") == (45.0, 5.0)

    # The control, for the `or None` in that entry: a plain session states no origin rather than an
    # empty one, which is what keeps the geometric check ON for an image that never had a crop.
    ns._write_session_zip.reset_mock()
    ns._state["crop_origin"] = None
    SessionMixin._save_session(ns)
    assert ns._write_session_zip.call_args[0][0]["manifest"]["crop_origin"] is None
