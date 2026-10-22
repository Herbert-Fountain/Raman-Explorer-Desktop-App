"""Cells/cm² from the well's MEASURED circle (Herb, 2026-10-22): the cells kept after exclusions (each has a
nucleus inside the well circle) ÷ that circle's area, the circle converted to µm by the image's LANDMARK FIT
(the WITec stage coordinates) only. It replaced seeded cells ÷ the fixed 24-well growth area of 1.9 cm²."""
import json
import math
import os
import time
import zipfile

import numpy as np
import pytest

from raman.session.experiment_store import INDEX_NAME, create_experiment, load_experiment, sync_wells, write_index
from raman.session.plate_layout import PlateLayout
from raman.session.well_area import area_from_manifest, density_words, kept_cells, probe_well_area

# Herb's pHDF passage 4 well A1, read from its bundle on 2026-10-22: a circle placed by hand of radius
# 3979.4 px, and a landmark fit of 0.5878691360443273 µm/px.
R_PX, UPP = 3979.4, 0.5878691360443273
CM2 = math.pi * (R_PX * UPP * 1e-4) ** 2


def _manifest(well="A1", r=R_PX, fit=UPP, circle=True):
    man = {"fit_um_per_px": fit}
    if circle:
        man["slide_region_wells"] = {well: {"kind": "circle", "cx": 5489.8, "cy": 4378.5, "r": r,
                                            "detector": "placed by hand", "operator_edited": True}}
    return man


def _bundle(path, manifest):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
    return str(path)


def test_the_area_is_the_circle_converted_by_the_landmark_fit():
    fact = area_from_manifest(_manifest(), "A1")
    assert fact["cm2"] == pytest.approx(CM2) and fact["cm2"] == pytest.approx(0.1719, abs=1e-4)
    assert fact["diameter_mm"] == pytest.approx(2 * R_PX * UPP / 1000.0)
    assert fact["um_per_px"] == pytest.approx(UPP) and fact["why"] is None
    assert fact["circle"] == "placed by hand"


def test_a_bundle_holding_one_circle_under_another_name_uses_it():
    # A one-well image's only circle is that well's circle, whatever it was first named.
    assert area_from_manifest(_manifest(well="A1"), "C3")["cm2"] == pytest.approx(CM2)


def test_no_circle_gives_no_area_and_says_so():
    fact = area_from_manifest(_manifest(circle=False), "D1")
    assert fact["cm2"] is None and "no well circle" in fact["why"]


def test_no_landmark_fit_gives_no_area_even_with_an_objective_scale():
    # Herb, 2026-10-22: the landmark fit only. The objective's nominal scale was once measured 2x off.
    man = _manifest(fit=None)
    man["image_um_per_px"] = 0.754884
    fact = area_from_manifest(man, "A1")
    assert fact["cm2"] is None and "landmark fit" in fact["why"]


def test_a_probe_reads_the_bundle_and_stamps_the_fact(tmp_path):
    path = _bundle(tmp_path / "A1.zip", _manifest())
    fact = probe_well_area(path, "A1")
    assert fact["cm2"] == pytest.approx(CM2)
    assert fact["stamp"] == {"mtime": int(os.stat(path).st_mtime), "size": os.stat(path).st_size}


def test_an_unreadable_bundle_is_undetermined_not_no_area(tmp_path):
    (tmp_path / "A1.zip").write_bytes(b"not a zip")
    assert probe_well_area(str(tmp_path / "A1.zip"), "A1") is None


def test_kept_cells_counts_the_cells_that_were_not_excluded(tmp_path):
    path = tmp_path / "A2.npz"
    np.savez_compressed(path, fl=np.zeros(141), excluded=np.array([0] * 101 + [1] * 40, dtype=np.int8))
    assert kept_cells(str(path)) == 101
    assert kept_cells(str(tmp_path / "missing.npz")) is None


def test_density_words_give_the_number_and_its_basis():
    from types import SimpleNamespace
    fact = dict(area_from_manifest(_manifest(), "A1"))
    value, basis = density_words(115, fact)
    assert value == f"{115 / CM2:,.0f}" == "669"
    assert "115 cells" in basis and "0.172 cm²" in basis and "4.68 mm" in basis and "0.5879" in basis


# ---- the cached fact in the experiment index (the has_spectra pattern) -----------------------------

def test_sync_measures_a_saved_well_and_the_index_keeps_the_measurement(tmp_path):
    folder = tmp_path / "P.rexp"
    exp = create_experiment(str(folder), layout=PlateLayout(6, 3))
    _bundle(folder / "wells" / "E1.zip", _manifest(well="E1"))
    sync_wells(exp)
    assert exp.wells["E1"].well_area["cm2"] == pytest.approx(CM2)
    write_index(exp)
    raw = json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))
    assert raw["wells"]["E1"]["well_area"]["cm2"] == pytest.approx(CM2)
    back = load_experiment(str(folder))
    assert back.wells["E1"].well_area["cm2"] == pytest.approx(CM2)


def test_a_bundle_saved_again_is_measured_again(tmp_path, monkeypatch):
    folder = tmp_path / "P.rexp"
    exp = create_experiment(str(folder), layout=PlateLayout(6, 3))
    path = _bundle(folder / "wells" / "A1.zip", _manifest())
    sync_wells(exp)
    write_index(exp)
    _bundle(folder / "wells" / "A1.zip", _manifest(r=R_PX / 2, fit=UPP))      # the circle was moved
    later = time.time() + 5
    os.utime(path, (later, later))
    back = load_experiment(str(folder))
    assert back.wells["A1"].well_area is None, "a stale measurement was trusted"
    sync_wells(back)
    assert back.wells["A1"].well_area["cm2"] == pytest.approx(CM2 / 4)


def test_an_index_written_before_measured_areas_is_measured_on_the_next_sync(tmp_path):
    folder = tmp_path / "P.rexp"
    exp = create_experiment(str(folder))
    _bundle(folder / "wells" / "A1.zip", _manifest())
    sync_wells(exp)
    write_index(exp)
    raw = json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))
    raw["wells"]["A1"].pop("well_area")
    (folder / INDEX_NAME).write_text(json.dumps(raw), encoding="utf-8")
    back = load_experiment(str(folder))
    assert back.wells["A1"].well_area is None
    sync_wells(back)
    assert back.wells["A1"].well_area["cm2"] == pytest.approx(CM2)
