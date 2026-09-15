"""A record that does not say which COLOUR its fluorescence is must not be matched to a colour.

Two kinds of record carry a channel id that is not a colour slot:

* one written before colours were tracked, whose flat column is the first of ``fl_channels``. That id
  is ``"0"`` for every single-channel well, whatever colour the stain was displayed in; and
* one rebuilt by ``view_repair`` from a schema 3 bundle, which keeps that bundle's one channel under
  ``"0"`` because its cells table is keyed ``"0"``.

Opening the same well migrates it into the row of its saved display colour, so one stain in one capture
can be ``"0"`` in one well's record and ``"1"`` in its neighbour's. Comparing those ids as colours said
"not the same stain" about one stain, and matched a legacy ``"0"`` to a real Blue record of a different
stain. Every record here is written by the real writer from a real ``AppState``, with a DISTINCT stain
name and value per well, so a verdict that matched by id alone cannot pass by coincidence.
"""
import numpy as np

from raman.core.app_state import AppState
from raman.session.well_compare import fl_comparability
from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record

_PRE_COLOUR_KEYS = ("fl_flat_cid", "fl_raw_flat_cid", "fl_channel_names", "fl_image_cids",
                    "fl_image_names", "fl_flatfield_scopes", "fl_colours_recorded")


def _record(tmp_path, well_id, cid, values, *, name, capture_id="cap_001"):
    """A real record whose only readouts are colour ``cid``, from a real AppState."""
    st = AppState()
    st["bf_img"] = np.zeros((20, 30), np.uint16)
    st["labels"] = np.zeros((20, 30), np.int32)
    st["um_per_px"] = 0.65
    st["fl"] = fl_state_from_planes({cid: np.full((20, 30), 7 + int(cid), np.uint16)},
                                    names={cid: name},
                                    readout_flatfield={cid: {"applied": True, "scope": "capture"}})
    st["mosaic_cells"] = [{"id": i + 1, "x": float(i), "y": 1.0, "area_px": 50.0, "fl": {cid: v},
                           "fl_raw": {cid: 2 * v}, "excluded": False} for i, v in enumerate(values)]
    path = tmp_path / f"{well_id}.npz"
    write_view_record(st, str(path), well_id=well_id, capture_id=capture_id)
    return dict(read_view_record(str(path)))


def _pre_colour(rec):
    """The same record as the writer before per-colour channels produced it: no colour keys at all."""
    for key in _PRE_COLOUR_KEYS:
        rec.pop(key, None)
    return rec


def test_a_pre_colour_record_beside_a_green_record_makes_no_different_stains_claim(tmp_path):
    """The operator's case: A1 was never reopened (its record predates colours, keyed "0"), A3 was
    reopened and migrated into Green. They may well be one stain, so "not the same stain" is a claim the
    records cannot support."""
    old = _pre_colour(_record(tmp_path, "A1", "0", [10.0, 11.0], name="EdU"))
    new = _record(tmp_path, "A3", "1", [20.0, 21.0], name="LaminB1")
    v = fl_comparability([old, new])
    assert v["channel_caveat"], "a colour the record does not name was silently matched"
    assert "not the same stain" not in v["channel_caveat"], v["channel_caveat"]
    assert v["channel_match"] == "unrecorded", v
    assert "before colours were tracked" in v["channel_caveat"], v["channel_caveat"]
    assert "A3 reads Green (LaminB1)" in v["channel_caveat"], v["channel_caveat"]
    assert v["channel_caveat"] in v["caveat"], "every surface that prints the caveat must say it"


def test_a_pre_colour_record_is_not_matched_to_a_blue_record_by_its_channel_id(tmp_path):
    """The reverse failure: a legacy "0" beside a real Blue "0" of a different stain raised nothing,
    because the ids are equal. The legacy id is not Blue, so the pair is not known to be one stain."""
    old = _pre_colour(_record(tmp_path, "A1", "0", [10.0, 11.0], name="EdU"))
    blue = _record(tmp_path, "A2", "0", [30.0, 31.0], name="Hoechst")
    v = fl_comparability([old, blue])
    assert v["channel_caveat"] is not None, "a legacy channel 0 was taken to be the Blue slot"
    assert v["channel_match"] == "unrecorded", v
    assert "Blue" not in v["channel_caveat"].split("A2 reads")[0], (
        "the legacy well was labelled with a colour it never recorded: " + v["channel_caveat"])


def test_wells_that_all_predate_colours_carry_no_colour_caveat(tmp_path):
    """The control. Records that all predate colours share the one convention they were written under
    (the single fluorescence channel), so there is no colour to disagree about and no new caveat on
    every old experiment."""
    recs = [_pre_colour(_record(tmp_path, w, "0", [10.0 + k], name="")) for k, w in
            enumerate(("A1", "A2"))]
    v = fl_comparability(recs)
    assert v["channel_caveat"] is None and v["channel_match"] is None, v


def test_two_recorded_colours_are_still_named_different_stains(tmp_path):
    """The control for the wording: the "not the same stain" claim stays where the records support it."""
    v = fl_comparability([_record(tmp_path, "A1", "0", [10.0], name="EdU"),
                          _record(tmp_path, "A3", "2", [20.0], name="LaminB1")])
    assert v["channel_match"] == "different", v
    assert "not the same stain" in v["channel_caveat"]


def test_a_record_that_says_its_colour_was_not_recorded_is_treated_like_a_pre_colour_one(tmp_path):
    """The repair's own marker, read by the comparison: a record carrying ``fl_flat_cid`` "0" but
    ``fl_colours_recorded`` False is compared as an unrecorded colour, not as Blue."""
    repaired = _record(tmp_path, "A1", "0", [10.0], name="EdU")
    repaired["fl_colours_recorded"] = np.array(False)
    green = _record(tmp_path, "A3", "1", [20.0], name="EdU")
    v = fl_comparability([repaired, green])
    assert "A1 reads Blue" not in v["channel_caveat"], v["channel_caveat"]
    assert "not the same stain" not in v["channel_caveat"], v["channel_caveat"]
    assert v["channel_match"] == "unrecorded", v
