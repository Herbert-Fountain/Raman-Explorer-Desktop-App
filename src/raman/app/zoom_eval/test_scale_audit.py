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


def test_scale_matrix_has_no_bar_without_a_named_source(tmp_path):
    rows = scale_audit.matrix(tmp_path)
    row_for = lambda name: next(row for row in rows if row["source"] == name)  # noqa: E731

    for row in rows:
        assert (row["bar_drawn"] and row["source_in_legend"]) or not row["bar_drawn"]
    assert not row_for("objective")["bar_drawn"]


def by_source(rows, name):
    return next(row for row in rows if row["source"] == name)


@pytest.mark.parametrize("source", ["none", "objective", "pixel_size_tag", "typed_blank", "typed_impossible"])
def test_what_is_no_named_source_is_none_and_draws_nothing(rows, source):
    row = by_source(rows, source)
    assert row["state"] == "None" and not row["bar_drawn"] and row["bar_px"] == 0 and not row["source_in_metadata"]


@pytest.mark.parametrize("source", ["typed", "use_for_all_wells", "typed_one_of_two"])
def test_a_typed_scale_draws_a_bar_of_the_length_its_record_states(rows, source):
    row = by_source(rows, source)
    assert row["state"] == "Typed" and row["bar_drawn"] and row["source_in_legend"] and row["source_in_metadata"]
    assert row["bar_px"] == row["record_px"] > 0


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
    assert row["bar_drawn"] and row["bar_px"] == 40 and row["status"] == scale_audit.FAIL, row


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


def test_a_typed_value_reaches_nothing_of_a_wells_save(tmp_path):
    report = scale_audit.leak_report(tmp_path)
    assert report["sentinel_in_state"] and not report["found_outside_the_figure"]
    written = json.loads((tmp_path / "leak_report.json").read_text(encoding="ascii"))
    assert written == report
