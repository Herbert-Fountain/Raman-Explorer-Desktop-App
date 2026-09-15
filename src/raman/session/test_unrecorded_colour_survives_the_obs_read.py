"""Whether a record's colour was recorded must survive the image-free read.

Gate and Counts and Trends read view records through ``read_view_obs``, which keeps only the keys it
lists. A repaired schema 3 record says ``fl_colours_recorded`` False; if that read dropped the flag, the
record would be read as a real Blue record on those tabs again, the defect the flag exists to prevent.
"""
from raman.session import view_repair
from raman.session.test_view_repair_marks_legacy_colour_unrecorded import _green_record, _v3_green_bundle
from raman.session.well_compare import fl_comparability
from raman.session.well_view import read_view_obs


def test_the_obs_read_keeps_whether_the_colour_was_recorded(tmp_path):
    bundle = _v3_green_bundle(tmp_path / "B1.zip")
    view = str(tmp_path / "B1.npz")
    assert view_repair.rebuild_view_record(bundle, view, well_id="B1", capture_id="cap_001") == view
    obs = read_view_obs(view)
    assert "fl_colours_recorded" in obs and bool(obs["fl_colours_recorded"]) is False
    verdict = fl_comparability([obs, _green_record(tmp_path)])
    assert verdict["channel_match"] == "unrecorded", verdict
