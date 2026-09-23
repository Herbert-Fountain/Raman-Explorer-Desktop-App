"""The report Herb re-runs the debris decision from: a bundle's fitted scale, its recorded scale, and
what its areas and both debris cutoffs are under each.

``scale_report`` exists because the fix for the 2026-09-23 defect deliberately does NOT retro-edit saved
data. Herb's well A5 holds 20 complete landmarks that fit at 1.5182 µm/px and a recorded measurement
scale of 0.754884 µm/px from the objective pick; the debris rule's 450 µm² floor was converted at the
latter, giving a 790 px² floor which is 1821 µm² at the former, and 231 objects were excluded under it.
Whether to re-run that decision is the operator's call, so the build gives them the numbers instead of
making it for them.

Every bundle here is BUILT UNDER ``tmp_path``. The A5-shaped one is written member by member, because
A5's shape — a fitted well with NO fitted scale recorded and the pixel-size placeholder standing in
``pixel_size_um`` — is exactly what the fix stops the writers from producing, so the real writer can no
longer make one. The second fixture uses the REAL ``slide_bundle.write_well_bundle`` to pin that a bundle
written today records its fitted scale where this reader looks for it.
"""
import json
import zipfile

import numpy as np
import pytest

from raman.imaging import debris_filter as dbf
from raman.imaging import image_scale as isc
from raman.session import scale_report as sr

#: A5's own numbers. The fit is what its 20 landmarks give through the app's own fit; the objective value
#: is the Keyence 10x sheet's 7.54884/10; the placeholder is what its manifest actually recorded.
_A5_FIT = 1.5181909217691885
_OBJECTIVE = 0.754884
_PLACEHOLDER = isc.PIXEL_SIZE_DEFAULT_UM          # 0.363
#: The floor the stored verdicts were judged by: 450 µm² at the objective's value.
_STORED_FLOOR_PX = 790
_STORED_LARGE_PX = 3510


def _landmarks(n, upp):
    """``n`` landmarks on a circle of radius 400 px, mapped to the stage at exactly ``upp`` µm/px, so the
    fit re-derived from them is that number and the test's expectation is not a second implementation."""
    out = []
    for k in range(n):
        ang = 2.0 * np.pi * k / n
        x, y = 500.0 + 400.0 * np.cos(ang), 500.0 + 400.0 * np.sin(ang)
        out.append({"label": f"L{k + 1}", "pixel": [x, y],
                    "stage": [4100.0 + upp * x, -2700.0 + upp * y], "z": None})
    return out


def _verdict_cell(cid, area_px, *, excluded):
    """One cell carrying the EVIDENCE a debris verdict was made on — the metrics and the policy record —
    so the report can re-derive it at another scale without re-measuring a pixel. Darkness is NaN
    (unmeasured), which is what makes the size arm the only arm and the re-derivation depend purely on
    the scale, which is the whole point of the comparison."""
    metrics = {"area_px": float(area_px), "p05_d": float("nan"), "dark_frac_d": float("nan"),
               "d_wall_px": 900.0}
    policy = dbf.policy(min_area_px=_STORED_FLOOR_PX, large_area_px=_STORED_LARGE_PX,
                        um_per_px=_OBJECTIVE, um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    return {"id": cid, "area_px": float(area_px), "excluded": excluded,
            "excl_reason": "debris" if excluded else "",
            "debris_metrics": metrics, "debris_policy": policy}


def _cells_csv(cells):
    from raman.session.slide_bundle import CELL_COLUMNS
    lines = [",".join(CELL_COLUMNS)]
    for c in cells:
        row = {"id": c["id"], "x_px": 500, "y_px": 500, "area_px": c["area_px"], "outline": "",
               "excluded": "True" if c["excluded"] else "False", "excl_reason": c["excl_reason"],
               "fl": "", "fl_raw": "", "provenance": "",
               "debris_metrics": json.dumps(c["debris_metrics"]),
               "debris_policy": json.dumps(c["debris_policy"])}
        lines.append(",".join('"' + str(row[k]).replace('"', '""') + '"' for k in CELL_COLUMNS))
    return "\n".join(lines) + "\n"


@pytest.fixture
def a5_like(tmp_path):
    """A bundle shaped exactly like Herb's well A5 as it sits on disk: 20 complete landmarks, NO
    ``fit_um_per_px``, ``pixel_size_um`` at the shipped placeholder, the objective's scale recorded as the
    measurement one, and stored debris verdicts judged at a 790 px² floor.

    The three cells are chosen so the comparison has to be real: 1146 px² is A5's median cell and is kept
    under both floors; 300 px² is debris at 790 and NOT debris at the fitted scale's 196; 150 px² is
    debris under both."""
    cells = [_verdict_cell(1, 1146, excluded=False),
             _verdict_cell(2, 300, excluded=True),
             _verdict_cell(3, 150, excluded=True)]
    manifest = {"schema_version": 4, "app": "raman_cell_explorer.targeting_setup",
                "landmarks": _landmarks(20, _A5_FIT),
                "pixel_size_um": _PLACEHOLDER,
                "image_um_per_px": _OBJECTIVE,
                "image_um_per_px_source": isc.SCALE_SOURCE_OBJECTIVE,
                "bright_field": {"filename": "A5.tif", "shape": [1000, 1000]}}
    path = tmp_path / "A5_like.zip"
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("mosaic_cells.csv", _cells_csv(cells))
    return path


# --------------------------------------------------------------------------------------------------
# what the report says about an A5-shaped bundle
# --------------------------------------------------------------------------------------------------

def test_the_report_recovers_the_fitted_scale_a_bundle_never_recorded(a5_like):
    rep = sr.report(str(a5_like))
    assert rep["landmarks"] == {"total": 20, "complete": 20}
    assert rep["recorded"]["fit_um_per_px"] is None, (
        "control: this bundle records no fitted scale at all — that is the defect")
    fit_row = next(r for r in rep["scales"] if r["name"] == "landmark fit")
    assert fit_row["um_per_px"] == pytest.approx(_A5_FIT, rel=1e-9), (
        "the fit was not recovered from the bundle's own 20 paired landmarks")
    assert "RE-DERIVED" in fit_row["note"]


def test_the_report_states_the_recorded_scale_and_the_one_in_force(a5_like):
    rep = sr.report(str(a5_like))
    assert rep["recorded"]["pixel_size_um"] == pytest.approx(_PLACEHOLDER)
    assert rep["recorded"]["image_um_per_px"] == pytest.approx(_OBJECTIVE)
    assert rep["recorded"]["image_um_per_px_source"] == isc.SCALE_SOURCE_OBJECTIVE
    # In force TODAY, with the fit recoverable: the fit. (Before the fix, the objective's value.)
    assert rep["scale_in_force"]["um_per_px"] == pytest.approx(_A5_FIT, rel=1e-9)
    assert rep["scale_in_force"]["source"] == isc.SCALE_SOURCE_FIT
    in_force = [r["name"] for r in rep["scales"] if r["in_force"]]
    assert in_force == ["landmark fit"], in_force


def test_the_report_prints_BOTH_debris_cutoffs_and_what_the_stored_floor_really_meant(a5_like):
    rep = sr.report(str(a5_like))
    by_name = {r["name"]: r for r in rep["scales"]}
    assert (by_name["landmark fit"]["min_area_px"],
            by_name["landmark fit"]["large_area_px"]) == (196, 868)
    assert (by_name["image scale"]["min_area_px"],
            by_name["image scale"]["large_area_px"]) == (_STORED_FLOOR_PX, _STORED_LARGE_PX)
    # The number that makes the defect legible: ONE stored floor, two physical meanings.
    assert by_name["image scale"]["stored_floor_as_um2"] == pytest.approx(dbf.MIN_AREA_UM2, abs=1.0)
    assert by_name["landmark fit"]["stored_floor_as_um2"] == pytest.approx(1821, abs=2), (
        "the report does not say that the floor the verdicts were judged by is 1821 µm² at the scale "
        "this well's own landmarks measure")
    assert rep["rule_min_area_um2"] == 450.0


def test_the_report_says_how_many_stored_verdicts_each_scale_would_change(a5_like):
    rep = sr.report(str(a5_like))
    by_name = {r["name"]: r for r in rep["scales"]}
    # At the scale the verdicts were judged at, nothing moves — the control that the re-derivation is
    # the same rule and not a different one.
    assert (by_name["image scale"]["would_become_debris"],
            by_name["image scale"]["would_be_freed"]) == (0, 0), by_name["image scale"]
    # At the fitted scale the 300 px² object is above the 196 px² floor, so it would be freed; the
    # 150 px² one stays debris.
    assert by_name["landmark fit"]["would_be_freed"] == 1, by_name["landmark fit"]
    assert by_name["landmark fit"]["would_become_debris"] == 0
    assert by_name["landmark fit"]["not_rederivable"] == 0
    assert by_name["landmark fit"]["stored_debris"] == 2


def test_the_report_states_the_scale_the_stored_verdicts_were_converted_with(a5_like):
    pol = sr.report(str(a5_like))["stored_debris_policy"]
    assert pol["min_area_px"] == _STORED_FLOOR_PX
    assert pol["um_per_px"] == pytest.approx(_OBJECTIVE)
    assert pol["um_per_px_source"] == isc.SCALE_SOURCE_OBJECTIVE
    assert pol["um_per_px_measured"] is False, (
        "the stored record does not say that its scale was a table value rather than a measurement")
    assert pol["n_cells_with_a_record"] == 3 and pol["n_distinct"] == 1


def test_the_report_names_the_placeholder_as_a_placeholder(a5_like):
    rep = sr.report(str(a5_like))
    row = next(r for r in rep["scales"] if r["name"] == "pixel_size_um")
    assert row["um_per_px"] == pytest.approx(_PLACEHOLDER)
    assert "PLACEHOLDER" in row["note"], row["note"]
    assert row["in_force"] is False
    # It is still costed, because a reader comparing an old figure needs to recognise it.
    assert row["min_area_px"] == 3416, row["min_area_px"]


def test_the_areas_in_the_report_are_area_px_times_the_scale_squared(a5_like):
    rep = sr.report(str(a5_like))
    by_name = {r["name"]: r for r in rep["scales"]}
    assert by_name["landmark fit"]["median_area_um2"] == pytest.approx(300 * _A5_FIT ** 2)
    assert by_name["image scale"]["median_area_um2"] == pytest.approx(300 * _OBJECTIVE ** 2)
    # ...and A5's own median cell, the number in the notebook entry.
    assert 1146 * _A5_FIT ** 2 == pytest.approx(2641, abs=1)
    assert 1146 * _OBJECTIVE ** 2 == pytest.approx(653, abs=1)


def test_the_printed_form_states_all_of_it(a5_like, capsys):
    assert sr.main([str(a5_like)]) == 0
    out = capsys.readouterr().out
    for words in ("landmark fit", "image scale", "1.518191 um/px", "0.754884 um/px", "[IN FORCE]",
                  "196 px^2 (min)", "790 px^2 (min)", "1821 um^2 at this scale",
                  "measured on this image: False", "would be freed", "Nothing was written"):
        assert words in out, f"{words!r} is not in the printed report:\n{out}"


def test_the_report_writes_nothing_to_the_bundle(a5_like):
    before = a5_like.read_bytes()
    sr.report(str(a5_like))
    sr.main([str(a5_like), "--json"])
    assert a5_like.read_bytes() == before, "the report modified the bundle it read"


def test_json_output_is_json(a5_like, capsys):
    assert sr.main([str(a5_like), "--json"]) == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["scale_in_force"]["source"] == isc.SCALE_SOURCE_FIT


# --------------------------------------------------------------------------------------------------
# a bundle written TODAY records its fitted scale where this reader looks
# --------------------------------------------------------------------------------------------------

def test_a_bundle_written_today_records_its_fitted_scale(tmp_path):
    """Through the REAL writer. The fit is passed separately from the registration, which is the case
    that matters: a committed slide reopens with ``um_per_px`` stood down and its measured pixel size
    intact, and a well cut from it must inherit the measurement."""
    import tifffile

    from raman.session import slide_bundle
    bf = tmp_path / "well.tif"
    tifffile.imwrite(str(bf), np.zeros((20, 20), dtype=np.uint16))
    out = tmp_path / "well.zip"
    slide_bundle.write_well_bundle(
        str(out), bf_path=str(bf), crop_hw=(20, 20), labels=None, cells=[],
        landmarks=[], um_per_px=None, fit_um_per_px=_A5_FIT, crop_origin=(0.0, 0.0),
        well_id="A5", image_um_per_px=_OBJECTIVE, image_um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    with zipfile.ZipFile(str(out)) as zf:
        man = json.loads(zf.read("manifest.json"))
    assert man["fit_um_per_px"] == pytest.approx(_A5_FIT), (
        f"the writer did not record the slide's fitted scale: {man.get('fit_um_per_px')!r}")
    assert man["pixel_size_um"] is None, "control: the registration was stood down and stays so"
    rep = sr.report(str(out))
    assert rep["recorded"]["fit_um_per_px"] == pytest.approx(_A5_FIT)
    assert rep["scale_in_force"] == {"um_per_px": pytest.approx(_A5_FIT),
                                     "source": isc.SCALE_SOURCE_FIT}
    row = next(r for r in rep["scales"] if r["name"] == "landmark fit")
    assert row["note"] == "recorded in the bundle"


def test_a_bundle_with_no_scale_at_all_says_the_cutoffs_are_refused(tmp_path):
    path = tmp_path / "bare.zip"
    with zipfile.ZipFile(str(path), "w") as zf:
        zf.writestr("manifest.json", json.dumps({"landmarks": [], "bright_field": {}}))
        zf.writestr("mosaic_cells.csv", _cells_csv([]))
    rep = sr.report(str(path))
    assert rep["scale_in_force"] == {"um_per_px": None, "source": None}
    assert rep["scales"] == []
    assert rep["stored_debris_policy"] is None
    printed = sr.format_report(rep)
    assert "NO SCALE" in printed and "never run on this bundle" in printed


def test_two_landmarks_are_not_a_fit(tmp_path):
    """Two pairs determine a similarity exactly, with no residual and no way to notice a mistyped stage
    coordinate. The app's own minimum is three, so this reader's is three."""
    from raman.session.manifest_scale import manifest_fit_um_per_px
    assert manifest_fit_um_per_px({"landmarks": _landmarks(2, _A5_FIT)}) is None
    assert manifest_fit_um_per_px({"landmarks": _landmarks(3, _A5_FIT)}) == pytest.approx(
        _A5_FIT, rel=1e-9)


def test_a_recorded_fit_that_disagrees_with_the_landmarks_is_SAID(tmp_path):
    """Two independent sources for one number, so the report can cross-check them — and must, because a
    recorded scale that its own landmarks contradict is a corrupted or hand-edited bundle."""
    man = {"landmarks": _landmarks(6, _A5_FIT), "fit_um_per_px": 0.5, "bright_field": {}}
    path = tmp_path / "odd.zip"
    with zipfile.ZipFile(str(path), "w") as zf:
        zf.writestr("manifest.json", json.dumps(man))
        zf.writestr("mosaic_cells.csv", _cells_csv([]))
    row = next(r for r in sr.report(str(path))["scales"] if r["name"] == "landmark fit")
    assert row["um_per_px"] == 0.5, "the RECORDED number is what is in force; it is not overridden"
    assert "DISAGREES" in row["note"] and "1.518191" in row["note"], row["note"]


def test_the_manifest_reader_never_returns_the_pixel_size_widget(tmp_path):
    """The trap, pinned: a bundle with the placeholder in ``pixel_size_um`` and no paired landmarks has
    NO fitted scale, however many landmarks it carries."""
    from raman.session.manifest_scale import manifest_fit_um_per_px, manifest_measurement_scale
    man = {"pixel_size_um": _PLACEHOLDER,
           "landmarks": [{"label": "L1", "pixel": None, "stage": None}] * 4}
    assert manifest_fit_um_per_px(man) is None
    assert manifest_measurement_scale(man) == (None, None)
    # ...and view_repair, which handed 0.363 out as a measurement until 2026-09-23, now agrees.
    from raman.session import view_repair
    assert view_repair._manifest_um_per_px(man) is None
    assert view_repair._manifest_um_per_px({**man, "landmarks": _landmarks(20, _A5_FIT)}) == (
        pytest.approx(_A5_FIT, rel=1e-9))


def test_the_report_survives_a_legacy_console(a5_like):
    """The printed report is pure ASCII, so redirecting it or running it in ``cmd.exe`` cannot lose it.

    This tool's whole job is to be run in a console and read, and it is read on Windows. A console at
    cp437 (plain ``cmd.exe``) cannot encode an em dash, so a report containing one does not come out
    mangled -- ``print`` raises ``UnicodeEncodeError`` and the operator gets a traceback instead of the
    numbers, at the moment they are deciding whether 231 objects were really debris. Verified against the
    real A5 bundle before the prose was changed: position 1154, ``'\u2014'``. The µ and ² of the GUI are
    fine there and stay; this is the one surface that is piped."""
    printed = sr.format_report(sr.report(str(a5_like)))
    for enc in ("cp437", "ascii"):
        printed.encode(enc)          # the assertion: no UnicodeEncodeError
    assert printed.isascii(), [ch for ch in set(printed) if not ch.isascii()]
    # The control: the report still SAYS the things those dashes were joining.
    assert "in force:" in printed and "PLACEHOLDER" in printed
    # ...and the units are spelled, not deleted: a lost "²" would turn an area into a length.
    assert "um^2" in printed and "um/px" in printed


def test_a_quoted_refusal_written_for_a_dialog_is_also_spelled_for_the_console(tmp_path):
    """The one line the report does not write itself: the debris rule's refusal, which is composed for a
    Qt dialog in µm² and quoted here verbatim. It must not be what breaks the pipe."""
    man = {"landmarks": [{"label": "L1", "pixel": None, "stage": None}], "pixel_size_um": 0.0}
    path = tmp_path / "noscale.zip"
    with zipfile.ZipFile(str(path), "w") as zf:
        zf.writestr("manifest.json", json.dumps(man))
        zf.writestr("mosaic_cells.csv", _cells_csv([_verdict_cell("1", 900, excluded=False)]))
    printed = sr.format_report(sr.report(str(path)))
    assert "NO SCALE" in printed, printed
    printed.encode("cp437")
    assert printed.isascii(), [ch for ch in set(printed) if not ch.isascii()]
    # The rule's own message keeps its unicode -- it is written for a dialog, not for a console.
    from raman.imaging.debris_filter import thresholds_for_scale
    with pytest.raises(ValueError) as exc:
        thresholds_for_scale(0)
    assert "µm²" in str(exc.value), "the GUI message is deliberately NOT stripped"
    # SPELLED, not escaped. to_ascii falls back to backslashreplace so an unknown character stays
    # visible, but a character the table is supposed to know must come out READABLE: "450 um^2", never
    # "450 \\xb5m\\xb2". Without this, dropping a spelling degrades silently and still passes isascii.
    spelled = sr.to_ascii(str(exc.value))
    assert "450 um^2" in spelled, spelled
    assert "\\x" not in spelled and "\\u" not in spelled, spelled
