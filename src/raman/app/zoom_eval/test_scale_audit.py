"""The scale audit reads what an export really drew, so it is held to files with and without a bar, and to a bar with no source."""
import json

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.app.zoom_eval import scale_audit
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm


@pytest.fixture(scope="module", autouse=True)
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def rows(tmp_path_factory):
    return scale_audit.matrix(tmp_path_factory.mktemp("matrix"))


def by_source(rows, name):
    return next(row for row in rows if row["source"] == name)


def test_scale_matrix_has_no_bar_without_a_named_source(rows):
    for row in rows:
        assert (row["bar_drawn"] and row["source_in_legend"]) or not row["bar_drawn"]
    assert not by_source(rows, "objective")["bar_drawn"]


@pytest.mark.parametrize("source", ["none", "objective", "pixel_size_tag", "typed_blank", "typed_impossible"])
def test_what_is_no_named_source_is_none_and_draws_nothing(rows, source):
    row = by_source(rows, source)
    assert row["state"] == "None" and not row["bar_drawn"] and row["bar_px"] == 0 and not row["source_in_metadata"]


@pytest.mark.parametrize("source", ["typed", "use_for_all_wells", "typed_one_of_two"])
def test_a_typed_scale_draws_a_bar_of_the_length_its_number_says(rows, source):
    """The record's length comes from the same drawing list that drew the pixels, so the two cannot part; ``expected_px`` is worked out
    from the typed number, the tool's nice length and the panel's reduction, with nothing from that list."""
    row = by_source(rows, source)
    assert row["state"] == "Typed" and row["bar_drawn"] and row["source_in_legend"] and row["source_in_metadata"]
    assert row["bar_px"] == row["record_px"] == row["expected_px"] > 0 and row["status"] == scale_audit.PASS


def test_a_typed_scale_stays_on_its_own_well(rows):
    assert by_source(rows, "typed_one_of_two")["bar_rows"] == [0]
    assert by_source(rows, "use_for_all_wells")["bar_rows"] == [0, 1]


def test_use_for_all_wells_is_recorded_as_such(rows):
    assert by_source(rows, "use_for_all_wells")["how"] == "Typed, Use For All Wells"


def test_an_old_projects_pixel_size_stays_typed_and_says_where_it_came_from(rows):
    row = by_source(rows, "old_project")
    assert row["state"] == "Typed" and row["bar_drawn"] and row["source_in_legend"] and row["read_from"] == "drawing list"


@pytest.mark.parametrize("source", ["measured", "from_file"])
def test_what_is_not_built_yet_is_not_run_and_never_a_pass(rows, source):
    row = by_source(rows, source)
    assert row["status"] == scale_audit.NOT_RUN and not row["bar_drawn"]


@pytest.fixture(scope="module")
def rows_with_a_bar_from_nowhere(tmp_path_factory):
    """What the audit exists to catch: a white mark with no pixel size behind it, under a role no drawing list is searched for."""
    real = zg._scale_bar_ops

    def drawn_anyway(style, p, H):
        ops = real(style, p, H)
        if ops or not p["show_bar"]:
            return ops
        img = p["img"]
        return [{"k": "fill", "role": "from_nowhere", "row": p["row"], "panel": p["column"], "x": img["x"] + 5, "y": img["y"] + 5,
                 "w": 40, "h": 3, "color": "#ffffff"}]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(zg, "_scale_bar_ops", drawn_anyway)
        return scale_audit.matrix(tmp_path_factory.mktemp("from_nowhere"))


@pytest.mark.parametrize("source", ["none", "objective", "pixel_size_tag", "typed_blank", "typed_impossible"])
def test_a_bar_with_no_source_is_seen_in_the_pixels_and_fails_its_row(rows_with_a_bar_from_nowhere, source):
    row = by_source(rows_with_a_bar_from_nowhere, source)
    assert row["bar_drawn"] and row["bar_px"] == 40 and row["status"] == scale_audit.FAIL and "A Bar With No Source" in row["reason"], row


@pytest.fixture(scope="module")
def rows_with_a_doubled_bar(tmp_path_factory):
    """A bar drawn at twice the length its number says, grown leftwards so that it stays whole on its panel. The record reads the same op,
    so it says twice too, and the pixels agree with it."""
    real = zg._scale_bar_ops

    def twice_as_long(style, p, H):
        return [{**op, "x": op["x"] - op["w"], "w": 2 * op["w"]} if op.get("role") == "scalebar" else op for op in real(style, p, H)]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(zg, "_scale_bar_ops", twice_as_long)
        return scale_audit.matrix(tmp_path_factory.mktemp("doubled"))


@pytest.mark.parametrize("source", ["typed", "use_for_all_wells", "typed_one_of_two"])
def test_a_bar_of_another_length_than_its_number_says_fails_its_row_though_its_record_agrees(rows_with_a_doubled_bar, source):
    row = by_source(rows_with_a_doubled_bar, source)
    assert row["bar_px"] == row["record_px"] == 2 * row["expected_px"] > 0
    assert row["status"] == scale_audit.FAIL and "Where Its Number Says" in row["reason"], row


def test_a_rows_baseline_can_hold_no_bar():
    S = zm.new_figure()
    assert scale_audit.without_a_bar(S)["style"]["scale"]["panels"] == [] and S["style"]["scale"]["panels"] != []
    assert not zg._scale_bar_visible_on(zm.figure_state(scale_audit.without_a_bar(S)), S["nPanels"] - 1)


def test_the_measure_sees_a_bar_and_its_length():
    plain = np.zeros((40, 60, 3), np.uint8)
    with_bar = plain.copy()
    with_bar[30:33, 10:35] = 255
    with_bar[20, 12:18] = 255                # its text, in another line and shorter
    assert scale_audit.longest_run(plain, with_bar) == 25
    assert scale_audit.longest_run(plain, plain) == 0


def test_a_sentinel_is_found_wherever_it_lies_and_not_where_it_does_not():
    found = scale_audit.find_sentinel({"a": [{"b": 0.123456}], "c": "x 0.123456 y", "d": 0.12345}, 0.123456)
    assert found == ["a[0].b", "c"]


def test_the_leak_report_finds_the_sentinel_in_the_figure_and_only_where_it_was_handed_in(tmp_path):
    """With nothing handed in there is nothing to search and the report cannot fail: the flow's step hands in the app's state, a manifest
    and an index (``gui_flows._zoom_typed_scale_reaches_no_well``), and this holds that what is handed in is really searched."""
    clean, leaked = {"pixel_size_um": 0.363, "wells": [{"scale": None}]}, {"wells": [{"zoom_typed_um_per_px": scale_audit.SENTINEL}]}
    report = scale_audit.leak_report(tmp_path, app_state=clean, manifest=leaked)
    assert report["sentinel_in_state"] and report["searched"] == ["app_state", "manifest"]
    assert report["found_outside_the_figure"] == {"manifest": ["wells[0].zoom_typed_um_per_px"]}
    written = json.loads((tmp_path / "leak_report.json").read_text(encoding="ascii"))
    assert written == report
