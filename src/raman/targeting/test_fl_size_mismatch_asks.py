"""A fluorescence file a few percent off the bright field's size is placed after the operator confirms it.

HERB, well D1 (2026-10-20): "I am trying to add the hoechst channel and the app seems to not let me add anymore
images." His Hoechst export was 8908 x 10088 px and the DIC 9216 x 10199 — the same well, 3.3% fewer rows (a
different stitch margin), but the app accepted at most 2% and refused it in one red line at the bottom of the left
column, saying the two must be "the same field of view" and suggesting the rotate control. Both were wrong, and the
refused file still marked the well unsaved.

His decision: say the sizes and ask "Place it pixel-for-pixel and align it?", and remember the answer so the well
reopens without asking again. A file that is not a stitch-margin difference (more than 10% on an axis, and not a
uniform rescale) is refused with its real sizes in a pop-up.
"""
import numpy as np
import pytest
import tifffile

from raman.core.app_state import FLChannelState
from raman.imaging import fl_channels as flc
from raman.imaging import fl_slots
from raman.targeting.test_fl_channels_window import _H, _W, _app, _window  # noqa: F401

BF = (_H, _W)                          # 60 x 84
D1_LIKE = (58, 83)                     # 3.3% fewer rows, 1.2% fewer columns: a stitch-margin difference
TOO_FAR = (50, 84)                     # 16.7% fewer rows: not this well's canvas


# --- the size rule ----------------------------------------------------------------------------------------------

def test_a_stitch_margin_difference_needs_confirmation_and_then_fits_as_a_canvas():
    assert flc.fl_size_fit(BF, D1_LIKE) is None                                   # as before: not automatic
    assert flc.canvas_needs_confirmation(BF, D1_LIKE)
    assert flc.fl_size_fit(BF, D1_LIKE, canvas_confirmed=True) == "canvas"
    placed = flc.resample_fl_to_bf(np.ones(D1_LIKE, np.uint16), BF, canvas_confirmed=True)
    assert placed.shape == BF and placed[:58, :83].all() and not placed[58:].any()   # pixel-for-pixel, padded


def test_a_file_too_far_off_is_never_offered_and_rescales_and_small_differences_are_unchanged():
    assert not flc.canvas_needs_confirmation(BF, TOO_FAR)
    assert flc.fl_size_fit(BF, TOO_FAR, canvas_confirmed=True) is None
    assert flc.fl_size_fit(BF, (20, 28)) == "resampled" and not flc.canvas_needs_confirmation(BF, (20, 28))
    assert flc.fl_size_fit(BF, (59, 83)) == "canvas" and not flc.canvas_needs_confirmation(BF, (59, 83))
    assert flc.fl_size_fit(BF, BF) == "exact" and not flc.canvas_needs_confirmation(BF, BF)


def test_the_size_text_says_the_real_sizes():
    assert flc.size_difference_text(BF, D1_LIKE) == (
        "58 x 83 px against the bright field's 60 x 84 px: 3.3% fewer rows and 1.2% fewer columns")
    assert flc.size_difference_text(BF, TOO_FAR) == "50 x 84 px against the bright field's 60 x 84 px: 16.7% fewer rows"
    assert "rotate" not in flc.size_refusal_text("Blue", BF, TOO_FAR)
    assert "rotate" in flc.size_refusal_text("Blue", BF, (84, 60))                # a quarter turn would fit


# --- the saved choice -------------------------------------------------------------------------------------------

def test_the_confirmation_is_saved_with_the_colour_and_only_when_given():
    d = {"cid": "0", "slot": "blue", "canvas_confirmed": True}
    st = FLChannelState.from_dict(d)
    assert st.canvas_confirmed is True and st.to_dict()["canvas_confirmed"] is True
    plain = FLChannelState.from_dict({"cid": "0", "slot": "blue"})
    assert plain.canvas_confirmed is False and "canvas_confirmed" not in plain.to_dict()    # old manifests unchanged
    from raman.session.session_io import fl_channel_manifest_entry
    assert fl_channel_manifest_entry(st, stored_as="fluorescence_blue.tif", shape=BF,
                                     readout_flatfield=None)["canvas_confirmed"] is True
    assert "canvas_confirmed" not in fl_channel_manifest_entry(plain, stored_as="x.tif", shape=BF,
                                                                readout_flatfield=None)


def test_a_reopened_session_reads_a_confirmed_colour_with_its_confirmation():
    from raman.session import session_io as sio
    plan = sio._fl_decode_plan({}, True, [{"cid": "0", "slot": "blue", "stored_as": "fluorescence_blue.tif",
                                           "rot": 0, "collapse": "plane", "canvas_confirmed": True}],
                               {"fluorescence_blue.tif"})
    assert plan[0]["canvas_confirmed"] is True
    seen = []

    def _read(path, bf_hw, rot, slot, **kw):
        seen.append(kw)
        return {"plane": np.zeros(BF)}
    sio._decode_fl_channels(plan, {"fluorescence_blue.tif": "x"}, BF, None, _read)
    assert seen == [{"canvas_confirmed": True}]
    plan[0]["canvas_confirmed"] = False
    seen.clear()
    sio._decode_fl_channels(plan, {"fluorescence_blue.tif": "x"}, BF, None, _read)
    assert seen == [{}]                                   # an ordinary colour is read exactly as before


def test_the_record_repair_reads_a_confirmed_colour_too(tmp_path):
    import io
    import zipfile
    from raman.session import view_repair as vr
    buf = io.BytesIO()
    tifffile.imwrite(buf, np.full(D1_LIKE, 7, np.uint16))
    zpath = tmp_path / "w.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("fluorescence_blue.tif", buf.getvalue())
    entry = {"cid": "0", "slot": "blue", "stored_as": "fluorescence_blue.tif", "rot": 0, "collapse": "plane"}
    with zipfile.ZipFile(zpath) as zf:
        assert vr._bundle_channel_plane(zf, {}, entry, BF) is None                    # unconfirmed: refused
        plane = vr._bundle_channel_plane(zf, {}, dict(entry, canvas_confirmed=True), BF)
    assert plane is not None and plane.shape == BF


# --- the window --------------------------------------------------------------------------------------------------

def _tif(tmp_path, hw, name="hoechst.tif"):
    p = tmp_path / name
    tifffile.imwrite(str(p), np.full(hw, 900, np.uint16))
    return str(p)


def _press_add(w, monkeypatch, path, *, answer=None):
    """Blue row's Add Tiff File on ``path``; ``answer`` is the reply to the size question (None: never asked)."""
    from raman.app import dialogs
    asked, warned = [], []
    monkeypatch.setattr(dialogs, "get_open_file", lambda *a, **k: path)

    def _question(_parent, text, **_k):
        asked.append(text)
        if answer is None:
            raise AssertionError(f"the size question was asked: {text}")
        return answer
    monkeypatch.setattr(dialogs, "question", _question)
    monkeypatch.setattr(dialogs, "warn", lambda _p, text, **_k: warned.append(text))
    w._on_load_fl_channel("0")
    return asked, warned


def test_a_d1_like_file_is_placed_after_the_operator_confirms(_app, tmp_path, monkeypatch):
    w = _window()
    asked, warned = _press_add(w, monkeypatch, _tif(tmp_path, D1_LIKE), answer=True)
    assert len(asked) == 1 and not warned
    assert "58 x 83 px against the bright field's 60 x 84 px" in asked[0] and asked[0].rstrip().endswith(
        "Place it pixel-for-pixel and align it?"), asked[0]
    ch = fl_slots.channel(w._state["fl"], "0")
    assert ch is not None and ch.get("plane") is not None and ch["plane"].shape == BF
    assert ch["size_fit"] == "canvas" and ch["canvas_confirmed"] is True
    assert w.dirty, "a loaded colour is a saved change"


def test_declining_loads_nothing_and_changes_nothing(_app, tmp_path, monkeypatch):
    w = _window()
    asked, _warned = _press_add(w, monkeypatch, _tif(tmp_path, D1_LIKE), answer=False)
    assert len(asked) == 1
    ch = fl_slots.channel(w._state["fl"], "0")
    assert ch is None or ch.get("plane") is None
    assert not w.dirty, "a file that was not loaded marked the well unsaved"


def test_a_file_too_far_off_is_refused_in_a_pop_up_with_its_sizes(_app, tmp_path, monkeypatch):
    w = _window()
    asked, warned = _press_add(w, monkeypatch, _tif(tmp_path, TOO_FAR))
    assert not asked and len(warned) == 1
    assert "50 x 84 px against the bright field's 60 x 84 px" in warned[0], warned[0]
    assert "same field of view" not in warned[0]
    ch = fl_slots.channel(w._state["fl"], "0")
    assert ch is None or ch.get("plane") is None
    assert not w.dirty, "a refused file marked the well unsaved"


def test_a_matching_file_is_loaded_without_a_question(_app, tmp_path, monkeypatch):
    w = _window()
    asked, warned = _press_add(w, monkeypatch, _tif(tmp_path, BF))
    assert not asked and not warned
    ch = fl_slots.channel(w._state["fl"], "0")
    assert ch["size_fit"] == "exact" and not ch.get("canvas_confirmed")
    assert w.dirty


def test_a_confirmed_colour_whose_file_cannot_be_read_keeps_its_confirmation(_app):
    """Metadata-only on reopen (its file did not decode): the next Save must still say it was confirmed."""
    w = _window()
    w._restore_fl_channel({"meta": {"cid": "0", "slot": "blue", "orig_name": "D1_Hoechst.tif",
                                    "canvas_confirmed": True}, "res": None, "error": "not decoded"})
    assert fl_slots.channel(w._state["fl"], "0")["canvas_confirmed"] is True
