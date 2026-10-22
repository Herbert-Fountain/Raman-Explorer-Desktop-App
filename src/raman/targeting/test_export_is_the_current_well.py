"""An export writes the well on screen: there is no "Wells to export" choice (Herb, 2026-10-21).

HERB: "Export of coordinates should only ever be for the well the user is currently on. There is no need for them to
specify 'All wells - one file' or 'All wells - one file each'." He images one well at a time and never loads a
whole-slide image that is then cut into wells, so the chooser of 2026-09-22 offered choices that do not apply to
his work. It is gone: every export writes one coordinate file of the cells of the image on screen — the one well
it is — exactly what the chooser's default ("All wells — one file") wrote. The export planner keeps its per-well
options (targeting_export.plan_gated_targets, tested in test_export_per_well); nothing in the app asks for them.
"""
import json
import os

import pytest


@pytest.fixture(scope="module")
def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_there_is_no_wells_to_export_row_even_on_an_image_with_named_wells(_app, tmp_path, monkeypatch):
    from qtpy.QtWidgets import QComboBox, QLabel
    from raman.targeting.test_segment_inside_the_wells import _well_slide_window
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    assert sorted(tw._state.get("slide_regions") or {}), "control: the image has named wells"
    panel = tw._export_cells_combo.window()
    assert [c.objectName() for c in panel.findChildren(QComboBox) if c.objectName() == "cmb_export_cells"], \
        "control: the export panel is the one searched"
    assert not [lb.text() for lb in panel.findChildren(QLabel) if "Wells to export" in lb.text()]
    assert not [c for c in panel.findChildren(QComboBox) if c.objectName() == "cmb_export_scope"]
    assert not hasattr(tw, "_export_scope_combo") and not hasattr(tw, "_sync_export_scope_combo")


def test_the_export_writes_one_file_of_every_cell_on_the_image(tmp_path):
    from raman.targeting import test_export_per_well as t
    msg, rows, _win = t._export(tmp_path, "well")
    assert list(rows) == ["well.csv"], rows
    cells = {r[0].rsplit("_p", 1)[0] for r in rows["well.csv"] if "blank" not in r[0]}
    assert len(cells) == 3 + 5 + 5, (msg, sorted(cells))      # every well's cells, five at most per well


def test_the_preview_and_the_manifest_name_no_well_scope(tmp_path):
    from raman.targeting import test_export_per_well as t
    _msg, _rows, win = t._export(tmp_path, "well")
    with open(os.path.join(str(tmp_path), "well.manifest.json"), encoding="utf-8") as f:
        man = json.load(f)
    assert "export_scope" not in man and man.get("scope") == "all gated cells", man.get("scope")
    from raman.targeting.targeting_acquisition import EXPORT_SCOPE_TEXT
    assert EXPORT_SCOPE_TEXT == "all gated cells"
