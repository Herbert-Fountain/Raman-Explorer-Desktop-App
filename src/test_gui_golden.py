"""Durable GUI golden regression (roadmap: GUI harness).

Boots the real app with a real session (via gui_capture in a clean subprocess), then checks each
rendered panel + the napari canvas against committed goldens. Two golden kinds per view:
  * TEXT goldens (`gui_golden/<name>.tree.txt`) — the widget hierarchy + input values. Tiny, diff cleanly
    in git, the PRIMARY structural signal (a widget moving/renaming/disappearing, a default changing).
  * IMAGE goldens (`gui_golden/<name>.png`, downscaled to width 1000, incl. the GL canvas) — the visual
    backstop. Renders are pixel-deterministic on a given machine (verified), so a tight tolerance holds.

Covered:
  * The static contact-sheet tour (Targeting Setup / Explore / Results / Help panels + napari canvas).
  * INTERACTION scenarios — sequences that DRIVE the app and pin the reaction. `band_a_1700`: set Band A
    center 1440->1700 and confirm the two-band scatter x-axis relabels to "1700 +/- 50 cm-1".

REQUIRES a real desktop (native Qt platform + GL) + a real session bundle, and is slow (~50s per boot),
so it is SKIPPED unless `RAMAN_GUI_GOLDEN=1` — the fast `pytest src` unit suite stays headless-safe.
Regenerate with `RAMAN_GUI_BLESS=1`; override the bundle with `RAMAN_GUI_SESSION=...`. On drift, the
actual render + an amplified diff heatmap are written to a temp dir and the path is printed.
"""
import json
import os
import tempfile

import numpy as np
import pytest

HERE = os.path.dirname(__file__)
REPO = os.path.dirname(HERE)
GOLDEN_DIR = os.path.join(HERE, "gui_golden")
DEFAULT_SESSION = os.path.join(REPO, "data", "targeting", "sessions", "Save_Session_21_Date_7_7_26.zip")
SESSION = os.environ.get("RAMAN_GUI_SESSION", DEFAULT_SESSION)

IMAGE_TARGETS = ["targeting_setup", "explore", "results", "help"]
TEXT_TARGETS = ["targeting_setup", "explore", "results", "help"]   # the four live full-window modes
GOLDEN_WIDTH = 1000
TOL_MEAN = 1.0          # mean abs pixel diff (0-255) — renders are byte-identical across runs
TOL_FRAC_GT25 = 0.001   # fraction of pixels differing by > 25

_BLESS = os.environ.get("RAMAN_GUI_BLESS") == "1"

pytestmark = pytest.mark.skipif(
    os.environ.get("RAMAN_GUI_GOLDEN") != "1",
    reason="GUI golden suite needs a real desktop (native platform + GL) and is slow; set "
           "RAMAN_GUI_GOLDEN=1 to run (RAMAN_GUI_BLESS=1 to (re)generate goldens).",
)


def _capture(tmp_path_factory, scenario, expect):
    """Run gui_capture in a CLEAN subprocess (QT_QPA_PLATFORM removed → native platform, real fonts +
    GL) and return its output dir. ``expect`` = the base names whose ``.png`` must exist."""
    if not os.path.exists(SESSION):
        pytest.skip(f"session bundle not found: {SESSION} (set RAMAN_GUI_SESSION)")
    import subprocess
    import sys
    out = str(tmp_path_factory.mktemp("gui_render"))
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    env.pop("QT_OPENGL", None)
    # Run the app PRODUCTION-LIKE: async background scheduling (qt_worker.run_task on real daemon
    # threads), not conftest's RAMAN_SYNC_COMPUTE=1 inline mode. This genuinely exercises the migrated
    # threaded paths the scenarios DRIVE (FL/BF load, embeddings, band-build, Save) and wait on via settle().
    # NOTE: no scenario clicks Segment cells / Segment nuclei, so the cellpose + nucleus-seg run_task paths
    # are covered by the qt_worker unit tests (src/raman/core/test_qt_worker.py), not by this golden.
    env.pop("RAMAN_SYNC_COMPUTE", None)
    # gui_capture is now a package module (raman.app.gui_capture); run it via -m with src/ on
    # PYTHONPATH so `import raman` resolves in the clean subprocess.
    env["PYTHONPATH"] = os.path.join(REPO, "src") + os.pathsep + env.get("PYTHONPATH", "")
    cmd = [sys.executable, "-m", "raman.app.gui_capture", "--session", SESSION, "--out", out]
    if scenario:
        cmd += ["--scenario", scenario]
    r = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        pytest.fail(f"gui_capture failed (rc={r.returncode}):\n{r.stdout[-2000:]}\n{r.stderr[-1500:]}")
    missing = [n for n in expect if not os.path.exists(os.path.join(out, f"{n}.png"))]
    if missing:
        pytest.fail(f"capture missing outputs {missing}:\n{r.stdout[-1500:]}")
    return out


@pytest.fixture(scope="module")
def _rendered(tmp_path_factory):
    return _capture(tmp_path_factory, None, IMAGE_TARGETS)


@pytest.fixture(scope="module")
def _rendered_band_a_1700(tmp_path_factory):
    return _capture(tmp_path_factory, "band_a_1700", ["explore_band_a_1700"])


@pytest.fixture(scope="module")
def _rendered_compute_bands(tmp_path_factory):
    return _capture(tmp_path_factory, "compute_bands", ["targeting_bands_computed"])


@pytest.fixture(scope="module")
def _rendered_export_gated(tmp_path_factory):
    return _capture(tmp_path_factory, "export_gated", ["targeting_export_gated"])


@pytest.fixture(scope="module")
def _rendered_run_pipeline(tmp_path_factory):
    return _capture(tmp_path_factory, "run_pipeline", ["targeting_run_pipeline"])


@pytest.fixture(scope="module")
def _rendered_export_bands(tmp_path_factory):
    return _capture(tmp_path_factory, "export_bands", ["targeting_export_bands"])


@pytest.fixture(scope="module")
def _rendered_save_session(tmp_path_factory):
    return _capture(tmp_path_factory, "save_session", ["targeting_save_session"])


@pytest.fixture(scope="module")
def _rendered_zoom_lod(tmp_path_factory):
    return _capture(tmp_path_factory, "zoom_lod", ["targeting_zoom_lod"])


@pytest.fixture(scope="module")
def _rendered_compute_readouts(tmp_path_factory):
    return _capture(tmp_path_factory, "compute_readouts", ["targeting_compute_readouts"])


@pytest.fixture(scope="module")
def _rendered_exclude_cell(tmp_path_factory):
    return _capture(tmp_path_factory, "exclude_cell", ["targeting_exclude_cell"])


@pytest.fixture(scope="module")
def _rendered_set_band_results(tmp_path_factory):
    return _capture(tmp_path_factory, "set_band_results", ["targeting_set_band_results"])


@pytest.fixture(scope="module")
def _rendered_coverage(tmp_path_factory):
    return _capture(tmp_path_factory, "coverage", ["targeting_coverage"])


@pytest.fixture(scope="module")
def _rendered_export_remaining(tmp_path_factory):
    return _capture(tmp_path_factory, "export_remaining", ["targeting_export_remaining"])


def _downscaled(path, width=GOLDEN_WIDTH):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    h = max(1, int(im.height * (width / im.width)))
    return np.asarray(im.resize((width, h), Image.LANCZOS))


def _assert_image_golden(out, name):
    actual = os.path.join(out, f"{name}.png")
    assert os.path.exists(actual), f"{name}.png not rendered"
    os.makedirs(GOLDEN_DIR, exist_ok=True)
    golden = os.path.join(GOLDEN_DIR, f"{name}.png")
    a = _downscaled(actual)
    if _BLESS or not os.path.exists(golden):
        from PIL import Image
        Image.fromarray(a).save(golden, "PNG", optimize=True)
        pytest.skip(f"blessed image golden {name}")
    g = _downscaled(golden)
    if a.shape != g.shape:
        pytest.fail(f"{name}: shape {a.shape} vs golden {g.shape}")
    d = np.abs(a.astype(np.int16) - g.astype(np.int16))
    mean, frac = float(d.mean()), float((d > 25).mean())
    if mean > TOL_MEAN or frac > TOL_FRAC_GT25:
        dd = os.path.join(tempfile.gettempdir(), "raman_gui_golden_diffs")
        os.makedirs(dd, exist_ok=True)
        from PIL import Image
        Image.fromarray(a).save(os.path.join(dd, f"{name}.actual.png"))
        heat = np.clip(d.sum(axis=2) * 3, 0, 255).astype(np.uint8)
        Image.fromarray(heat).save(os.path.join(dd, f"{name}.diff.png"))
        pytest.fail(f"{name} image drift: mean={mean:.3f} frac>25={frac*100:.4f}% — see {dd}")


def _assert_json_golden(out, name):
    """Compare a JSON artifact (e.g. the computed band-plan fingerprint) to a committed golden.
    Unlike the image/tree goldens this pins numeric SCIENTIFIC output, so a refactor that silently
    changes band assignment / gated-cell selection fails here even though the panel still renders."""
    import json
    actual = os.path.join(out, f"{name}.json")
    assert os.path.exists(actual), f"{name}.json not written"
    os.makedirs(GOLDEN_DIR, exist_ok=True)
    golden = os.path.join(GOLDEN_DIR, f"{name}.json")
    with open(actual, encoding="utf-8") as f:
        got = json.load(f)
    if _BLESS or not os.path.exists(golden):
        with open(golden, "w", encoding="utf-8") as f:
            json.dump(got, f, indent=2, sort_keys=True)
        pytest.skip(f"blessed json golden {name}")
    with open(golden, encoding="utf-8") as f:
        want = json.load(f)
    if got != want:
        keys = sorted(set(got) | set(want))
        diffs = [f"  [{k}]: golden={str(want.get(k))[:80]} != actual={str(got.get(k))[:80]}"
                 for k in keys if got.get(k) != want.get(k)]
        pytest.fail(f"{name} fingerprint drift ({len(diffs)} field(s) changed):\n" + "\n".join(diffs[:30]))


def _assert_text_golden(out, name):
    actual = os.path.join(out, f"{name}.tree.txt")
    assert os.path.exists(actual), f"{name}.tree.txt not rendered"
    os.makedirs(GOLDEN_DIR, exist_ok=True)
    golden = os.path.join(GOLDEN_DIR, f"{name}.tree.txt")
    with open(actual, encoding="utf-8") as f:
        got = f.read().rstrip()
    if _BLESS or not os.path.exists(golden):
        with open(golden, "w", encoding="utf-8") as f:
            f.write(got + "\n")
        pytest.skip(f"blessed text golden {name}")
    with open(golden, encoding="utf-8") as f:
        want = f.read().rstrip()
    if got != want:
        import difflib
        diff = "\n".join(list(difflib.unified_diff(
            want.splitlines(), got.splitlines(), "golden", "actual", lineterm=""))[:60])
        pytest.fail(f"{name} widget-tree drift:\n{diff}")


@pytest.mark.parametrize("name", IMAGE_TARGETS)
def test_image_golden(_rendered, name):
    _assert_image_golden(_rendered, name)


@pytest.mark.parametrize("name", TEXT_TARGETS)
def test_text_golden(_rendered, name):
    _assert_text_golden(_rendered, name)


# --- interaction golden: Band A 1440 -> 1700 relabels the two-band scatter x-axis to "1700 +/- 50" ---
def test_scenario_band_a_1700_image(_rendered_band_a_1700):
    _assert_image_golden(_rendered_band_a_1700, "explore_band_a_1700")


def test_scenario_band_a_1700_text(_rendered_band_a_1700):
    _assert_text_golden(_rendered_band_a_1700, "explore_band_a_1700")


# --- interaction golden: Compute Bands pins the focal-band plan (guards _compute_band_plan +
# _gated_cells_for_banding, the acquisition target-selection + band-assignment paths the static tour
# never exercises). The numeric fingerprint is the primary signal; the panel PNG/tree are the backstop.
def test_scenario_compute_bands_fingerprint(_rendered_compute_bands):
    _assert_json_golden(_rendered_compute_bands, "band_compute_fingerprint")


def test_scenario_compute_bands_image(_rendered_compute_bands):
    _assert_image_golden(_rendered_compute_bands, "targeting_bands_computed")


def test_scenario_compute_bands_text(_rendered_compute_bands):
    _assert_text_golden(_rendered_compute_bands, "targeting_bands_computed")


# --- interaction golden: the gated WITec point-list export (guards _export_gated_targets, the
# acquisition export path). ONLY the JSON fingerprint (summary + hash of the written point list) is
# pinned: the scenario points the Output CSV at a per-run temp path, so the panel's image/tree embed a
# volatile path and can't be a stable golden — but the fingerprint stores only the basename + coordinate
# hash, so it is deterministic and is the real scientific signal here. ---
def test_scenario_export_gated_fingerprint(_rendered_export_gated):
    _assert_json_golden(_rendered_export_gated, "export_gated_fingerprint")


# --- interaction golden: the whole-population "Run pipeline" export (guards _on_run's full-mosaic
# export branch). JSON-only for the same reason as export_gated (per-run temp output path). ---
def test_scenario_run_pipeline_fingerprint(_rendered_run_pipeline):
    _assert_json_golden(_rendered_run_pipeline, "run_pipeline_fingerprint")


# --- interaction golden: per-band WITec export (guards _export_one_band, called by the batch loop +
# per-band Export button). Computes bands, exports EVERY band's CSV, pins each file's summary + sorted
# AND order-sensitive hash. Closes the B2.10 unguarded-acquisition-writer gap flagged in dual review. ---
def test_scenario_export_bands_fingerprint(_rendered_export_bands):
    _assert_json_golden(_rendered_export_bands, "export_bands_fingerprint")


# --- interaction golden: Save Session (guards _save_session, converted to a method in B2.17). Drives
# the real save entry point and pins the `data` dict it assembles — every acquisition parameter read
# off a widget into the manifest, plus the exact artifact selection. The write is intercepted (a real
# save is a 1.65 GB zip; session_io's writer is tested separately). PCA-bearing caches are excluded
# because PC1/PC2 are not bit-reproducible run-to-run (measured: up to 6.2e-15 absolute); the stable
# columns of results_snapshot are still pinned. See _save_session_fingerprint. ---
def test_scenario_save_session_fingerprint(_rendered_save_session):
    _assert_json_golden(_rendered_save_session, "save_session_fingerprint")


# --- WIDGET-BINDING probe (dual-review follow-up). The fingerprint above pins VALUES, and values
# cannot detect a cross-binding between two widgets holding the same number — in the real session
# `acq_accumulations` and `points_per_cell` are BOTH 5, so `self._accum_spin = pts_per_cell_spin`
# would pass it. Phase 2 gives every acquisition widget a distinct value and pins what the manifest
# reports, so an alias (last-write-wins) or a read-site swap moves the golden. ---
def test_scenario_save_session_widget_binding(_rendered_save_session):
    _assert_json_golden(_rendered_save_session, "save_session_binding")


def test_save_session_binding_probe_values_are_pairwise_distinct(_rendered_save_session):
    """Guard the guard: if two probe values collide, the binding test silently stops discriminating —
    which is the exact defect (5 == 5) this probe was added to fix."""
    with open(os.path.join(_rendered_save_session, "save_session_binding.json"), encoding="utf-8") as f:
        b = json.load(f)
    vals = list(b["probe_values"].values())
    assert b["all_distinct"] and len(set(vals)) == len(vals), f"probe values collide: {vals}"
    # and the manifest must report exactly the probes, field for field
    assert sorted(b["manifest_reports"].values()) == sorted(vals)


# --- interaction golden: zoom level-of-detail (guards _lod_update / _lod_update_single, converted in
# B2.18). Every other scenario renders at the default full view, where the LOD path only takes its
# zoomed-out branch and clears the detail layer — the crop itself was unguarded. The scenario finds the
# image items by walking the ViewBox rather than via self._bf_detail, so it tests the widget BINDING as
# well as the crop arithmetic (an AST proof cannot show `self._bf_detail is _bf_detail`). ---
def test_scenario_zoom_lod_fingerprint(_rendered_zoom_lod):
    _assert_json_golden(_rendered_zoom_lod, "zoom_lod_fingerprint")


def test_zoom_lod_actually_composited_a_detail_crop(_rendered_zoom_lod):
    """Guard the guard: if the zoom never trips the LOD threshold, the fingerprint above would pin an
    empty canvas and quietly stop testing anything."""
    with open(os.path.join(_rendered_zoom_lod, "zoom_lod_fingerprint.json"), encoding="utf-8") as f:
        fp = json.load(f)
    assert fp["n_image_items"] >= 2, "expected at least the overview + detail ImageItems"
    assert fp["n_with_image"] >= 1, "no ImageItem carries pixels — the LOD crop never ran"


# --- interaction golden: per-cell FL readouts (guards _on_compute_readouts, converted in B2.20, plus
# fl_channels.compute_cell_readouts / estimate_flatfield / correct_readouts). These numbers are what the
# FL gate thresholds on, so they decide which cells reach the WITec point list. The scenario clears the
# session's restored readouts first, so the golden pins what the click COMPUTED. ---
def test_scenario_compute_readouts_fingerprint(_rendered_compute_readouts):
    _assert_json_golden(_rendered_compute_readouts, "compute_readouts_fingerprint")


def test_compute_readouts_actually_produced_values(_rendered_compute_readouts):
    """Guard the guard: if the click silently no-ops (no FL stack, no intensity channel), the
    fingerprint above would pin an empty table and quietly stop testing anything."""
    with open(os.path.join(_rendered_compute_readouts, "compute_readouts_fingerprint.json"),
              encoding="utf-8") as f:
        fp = json.load(f)
    assert fp["n_readouts"] > 1000, f"only {fp['n_readouts']} readouts — the compute did not run"
    assert fp["n_nan"] < fp["n_readouts"] // 10, "suspiciously many NaN readouts"
    assert fp["channels"], "no FL channel produced a readout"


# --- interaction golden: manual cell exclusion (guards _toggle_cell_exclusion + _append_exclusion_log +
# _ensure_exclusion_log, converted in B2.25). Fires a REAL sigMouseClicked through the real
# CanvasClickDispatcher, so the whole click->toggle->audit-row chain runs. The exclusions audit trail is
# data integrity: an excluded cell must drop out of ALL analysis, and the log records whether it had
# already been measured. `timestamp`/`user` are dropped (wall-clock + machine identity). ---
def test_scenario_exclude_cell_fingerprint(_rendered_exclude_cell):
    _assert_json_golden(_rendered_exclude_cell, "exclude_cell_fingerprint")


def test_exclude_cell_actually_excluded_and_logged(_rendered_exclude_cell):
    """Guard the guard: if the click missed every cell, the fingerprint would pin a no-op and quietly
    stop testing the audit trail."""
    with open(os.path.join(_rendered_exclude_cell, "exclude_cell_fingerprint.json"), encoding="utf-8") as f:
        fp = json.load(f)
    assert fp["clicked_excluded"] is True, "the click did not exclude the target cell"
    assert fp["clicked_excl_reason"] == "manual"
    assert fp["newly_excluded"] == [fp["clicked_cell_id"]]
    assert fp["excluded_after"] == fp["excluded_before"] + 1
    log = fp["audit_log"]
    assert log["exists"] and log["n_rows"] >= 1, "no audit row was written"
    assert "was_measured" in log["header_kept"], "audit trail lost the was_measured column"
    assert log["last_row"][0] == str(fp["clicked_cell_id"])
    assert log["last_row"][4] == "excluded"


# --- interaction golden: the band-result INGEST (guards _set_band_results, converted in B2.26). Clicks the
# real "Load band results…" button; the parser is fed the session's OWN real MergedResult because this repo
# carries no raw WITec export (see the blocker note). Pins the spectra/wavenumbers/cell-ids/point-spectra
# hashes of what becomes the ACTIVE analysis source, plus the generation counter and Explore's rebuild
# token. The WITec PARSING branch is not exercised — test_pointlist_results.py covers it. ---
def test_scenario_set_band_results_fingerprint(_rendered_set_band_results):
    _assert_json_golden(_rendered_set_band_results, "set_band_results_fingerprint")


def test_set_band_results_actually_became_the_active_source(_rendered_set_band_results):
    """Guard the guard: if the click no-ops, the fingerprint would pin the pre-existing state and quietly
    stop testing the ingest."""
    with open(os.path.join(_rendered_set_band_results, "set_band_results_fingerprint.json"),
              encoding="utf-8") as f:
        fp = json.load(f)
    assert fp["active_is_the_injected_result"] is True, "the loaded result did not become active"
    assert fp["gen_after"] == fp["gen_before"] + 1, "the generation counter did not advance"
    assert fp["token"].startswith("bandresults:live:"), f"unexpected rebuild token {fp['token']!r}"
    m = fp["merged"]
    assert m["spectra"]["shape"][0] > 100 and m["point_spectra_n"] > 100, "suspiciously small result"


# --- interaction golden: the coverage / cell-fill path (guards _apply_scan_from_path → _show_coverage_image
# / _render_cell_fills / _refresh_cov_counts). No other golden touches it: the session bundle carries no
# scan, so the "Measured …" QLabel was only ever its constructor default `(no scan loaded)` and this whole
# chain never ran (CODEBASE_HEALTH P3). The scenario drives the real "Load Raman scan file…" button with the
# committed band-09 WITec fixture and pins the measured-cell ids + the tally the label reports. ---
def test_scenario_coverage_fingerprint(_rendered_coverage):
    _assert_json_golden(_rendered_coverage, "coverage_fingerprint")


def test_coverage_actually_ran_the_scan_classification(_rendered_coverage):
    """Guard the guard: if the button early-returned (no point list / dialog cancelled) the fingerprint
    would pin an empty tally and quietly stop testing the coverage path. Assert the scan was really
    classified and the label left its `(no scan loaded)` default."""
    with open(os.path.join(_rendered_coverage, "coverage_fingerprint.json"), encoding="utf-8") as f:
        fp = json.load(f)
    assert fp["n_measured"] >= 1, "no measured cell ids parsed from the scan header — the classify no-oped"
    assert fp["cov_args_present"] is True, "_show_coverage_image never cached its args — the fill never ran"
    assert fp["n_measured_in_target"] >= 1, "no measured cell overlaps the target list — wrong fixture pairing"
    assert fp["coverage_label"] and fp["coverage_label"].startswith("Measured:"), (
        f"coverage label was not refreshed (still {fp['coverage_label']!r}) — _refresh_cov_counts did not run")


# --- interaction golden: "Export remaining targets" (guards _export_remaining + remaining_point_list_rows).
# This writes a WITec acquisition target file — the resume-collection point list of cells that still need a
# spectrum — which no other golden covered. Partial-acquisition fixture state (3 of 10 cells measured -> 7
# remain); the fingerprint pins the SHA-256 + row count + remaining cell ids of the WRITTEN file, so a change
# to the filter (e.g. a regression to the old cell_{id} regex that dropped nothing) moves the golden. ---
def test_scenario_export_remaining_fingerprint(_rendered_export_remaining):
    _assert_json_golden(_rendered_export_remaining, "export_remaining_fingerprint")


def test_export_remaining_actually_filtered_measured_cells(_rendered_export_remaining):
    """Guard the guard: if the click no-oped (button gate, cancelled dialog) or the filter dropped nothing,
    the fingerprint would pin an empty or unfiltered file and quietly stop testing the export."""
    with open(os.path.join(_rendered_export_remaining, "export_remaining_fingerprint.json"),
              encoding="utf-8") as f:
        fp = json.load(f)
    assert fp["written"] is True, "no point list written — the export button no-oped"
    assert fp["n_rows"] > 0, "the written point list is empty — nothing was exported"
    assert not fp["measured_leaked_into_output"], (
        f"already-measured cells {fp['measured_leaked_into_output']} were re-exported — the remaining filter "
        "dropped nothing (the stale cell_{id}-regex regression)")
    assert set(fp["remaining_cell_ids"]).isdisjoint(fp["measured_ids"]), (
        "remaining output overlaps the measured set — the filter is not excluding measured cells")
