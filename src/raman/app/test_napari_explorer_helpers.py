"""Unit tests for the pure leaf helpers lifted out of ``napari_explorer.main()`` in the
Phase-B decomposition (series B4; see ``docs/CODEBASE_HEALTH.md``).

These functions were previously nested closures inside the ~3.3k-line ``main()`` builder, so they
could not be exercised without booting the whole napari app. ``symtable`` proved them
self-contained (zero free variables), which is exactly why they could move to module scope with
their call sites unchanged. Characterization tests: they lock in the *existing* behaviour so the
lift is provably behaviour-preserving and the helpers can't silently regress as decomposition
continues.
"""
import os
import types

import numpy as np
import pytest

from raman.app import napari_explorer as ne


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    """Turn any un-stubbed modal dialog into a LOUD failure instead of a hang.

    ``dialogs.error`` / ``info`` / ``confirm`` all funnel into ``dialogs._message_box``, which calls
    ``QMessageBox.exec_()`` — a modal loop with nothing offscreen to close it. A test that reaches one
    by accident does not fail, it HANGS, and a hung test is indistinguishable from a slow one: that is
    how a mutation run stalls silently instead of going red (it happened while writing these). Tests
    that WANT a dialog stub the public function above this seam, so this fixture never sees them.
    """
    from raman.app import dialogs

    def _boom(owner, kind, text, *a, **k):
        raise AssertionError(f"an un-stubbed modal {kind} dialog was opened: {text!r}")

    monkeypatch.setattr(dialogs, "_message_box", _boom)


class TestSilhouetteIndicatorHtml:
    """``_silhouette_indicator_html`` — maps a silhouette score to a colored dot + descriptor using the
    Kaufman & Rousseeuw (1990) interpretation thresholds. These are SCIENTIFIC thresholds surfaced in the
    Help tab, so pin the exact boundaries (strict ``>``) and the color codes."""

    def test_strong_above_0_7(self):
        html = ne._silhouette_indicator_html(0.8)
        assert "Strong Clustering" in html and "#2ca02c" in html and "●" in html

    def test_reasonable_between_0_5_and_0_7(self):
        html = ne._silhouette_indicator_html(0.6)
        assert "Reasonable Clustering" in html and "#7fbf3f" in html

    def test_weak_between_0_25_and_0_5(self):
        html = ne._silhouette_indicator_html(0.3)
        assert "Weak Clustering" in html and "#ff9f00" in html

    def test_poor_at_or_below_0_25(self):
        html = ne._silhouette_indicator_html(0.1)
        assert "Poor Clustering" in html and "#d62728" in html

    def test_boundaries_are_strict_greater_than(self):
        # 0.7 is NOT > 0.7 -> reasonable, not strong; 0.5 is NOT > 0.5 -> weak, not reasonable;
        # 0.25 is NOT > 0.25 -> poor. Pin the exact strict-inequality thresholds.
        assert "Reasonable Clustering" in ne._silhouette_indicator_html(0.7)
        assert "Weak Clustering" in ne._silhouette_indicator_html(0.5)
        assert "Poor Clustering" in ne._silhouette_indicator_html(0.25)

    def test_non_finite_is_na_gray(self):
        html = ne._silhouette_indicator_html(np.nan)
        assert "N/A" in html and "gray" in html


class TestColorForCid:
    """``_color_for_cid`` — the group/selection palette: red for group A, green for group B, cyan for the
    live selection, gray otherwise. Reads only the passed ``ctx``'s selection sets. Priority (checked in
    order) is group_a > group_b > selected > default."""

    @staticmethod
    def _ctx(a=(), b=(), sel=()):
        return types.SimpleNamespace(group_a=set(a), group_b=set(b), selected=set(sel))

    def test_group_a_is_red(self):
        assert ne._color_for_cid(1, self._ctx(a={1})) == (214, 39, 40, 200)

    def test_group_b_is_green(self):
        assert ne._color_for_cid(2, self._ctx(b={2})) == (44, 160, 44, 200)

    def test_selected_is_cyan(self):
        assert ne._color_for_cid(3, self._ctx(sel={3})) == (0, 200, 255, 200)

    def test_default_is_gray(self):
        assert ne._color_for_cid(9, self._ctx(a={1}, b={2}, sel={3})) == (80, 80, 80, 160)

    def test_group_a_wins_over_selected(self):
        # A cell in BOTH group A and the live selection colors as group A (red) — group_a is checked first.
        assert ne._color_for_cid(5, self._ctx(a={5}, sel={5})) == (214, 39, 40, 200)

    def test_group_b_wins_over_selected(self):
        assert ne._color_for_cid(6, self._ctx(b={6}, sel={6})) == (44, 160, 44, 200)


class TestStartupSplash:
    """The startup splash's progress bar is advanced by ``_t_mark`` via ``_SPLASH_STAGES``. These pin
    the two ways that wiring can silently rot: a stage key that no longer matches a real ``_t_mark``
    milestone (the bar would stop advancing), and non-monotonic / non-terminal percentages."""

    def test_every_stage_key_is_a_real_t_mark_message(self):
        # If a _t_mark("…") message is renamed without updating _SPLASH_STAGES, the bar silently stops
        # at that milestone. Pin every stage key to an actual _t_mark call in the source.
        import inspect
        src = inspect.getsource(ne)
        for key in ne._SPLASH_STAGES:
            assert f'_t_mark("{key}")' in src, (
                f"_SPLASH_STAGES key {key!r} has no matching _t_mark(...) call — the splash bar would "
                "stop advancing at that stage. Update the key (or the _t_mark message) to match.")

    def test_percentages_are_monotonic_and_reach_100(self):
        pcts = [pct for pct, _ in ne._SPLASH_STAGES.values()]
        assert pcts == sorted(pcts), "startup stages must advance the bar forward, never backward"
        assert pcts[-1] == 100 and 0 <= pcts[0] <= pcts[-1]

    def test_splash_step_is_a_safe_noop_without_a_splash(self, monkeypatch):
        # In unit tests and under the headless capture harness there is no splash; a milestone must
        # never raise. Guards the `_SPLASH is None` short-circuit.
        monkeypatch.setattr(ne, "_SPLASH", None)
        ne._splash_step("napari.Viewer() object constructed")   # a real key, still a no-op
        ne._splash_step("not even a milestone")
        ne._close_splash()                                      # also a no-op when there is no splash


# ---- _reveal_oriented: synchronous, ordered swap+orient (no un-rotated / blank flash) 2026-07-18 --

def test_reveal_oriented_holds_then_shows_then_reapplies_in_order():
    calls = []
    hold = lambda: calls.append("hold")
    show = lambda c: calls.append(("show", c))
    reapply = lambda: calls.append("reapply")
    ne._reveal_oriented("PANEL", show, hold=hold, reapply=reapply)
    # hold BEFORE show BEFORE reapply, and reapply runs synchronously (not deferred).
    assert calls == ["hold", ("show", "PANEL"), "reapply"]


def test_reveal_oriented_never_holds_paint_without_a_releaser():
    # If there is no reapply to release the paint-hold, it must NOT hold (else the BF stays blank).
    calls = []
    ne._reveal_oriented("PANEL", lambda c: calls.append("show"),
                        hold=lambda: calls.append("hold"), reapply=None)
    assert "hold" not in calls and calls == ["show"]


def test_reveal_oriented_survives_a_reapply_error():
    # A failing reapply must not propagate out of the switch (guarded), but show still happens.
    shown = []
    def _boom():
        raise RuntimeError("orient blew up")
    ne._reveal_oriented("PANEL", lambda c: shown.append(c), hold=lambda: None, reapply=_boom)
    assert shown == ["PANEL"]


def test_switch_handlers_apply_orientation_synchronously_not_deferred():
    import os
    src = open(os.path.join(os.path.dirname(ne.__file__), "napari_explorer.py"),
               encoding="utf-8").read()
    # The three mode switches route through the synchronous helper; the old per-switch
    # singleShot(0, reapply) (which let the un-rotated / blank frame flash) is gone.
    assert src.count("_reveal_oriented(central, _show_central_override") >= 3
    assert "singleShot(0, _ro_ex)" not in src
    assert "singleShot(0, _ro)" not in src


# ---- _make_experiment_controller: module-level Experiment-tab controller factory (Phase-2 Task 1) --
# Lifted to module scope (like _make_analysis_panel_controller) so wiring the Experiment mode into main()
# costs it only a compact construction + a ModeSpec/styler/register line, not a full closure body. These
# exercise the factory's contract with FAKE deps — no napari, no real session, no window objects.


def _experiment_controller_deps():
    """Fake keyword-only deps for ``_make_experiment_controller`` + a call recorder."""
    import types as _t
    calls = {"shown": [], "styled": [], "opened_tw": 0, "opened_ew": 0, "routed": []}
    deps = dict(
        cluster_palette=[(1, 2, 3, 255)],
        show_central_override=lambda w: calls["shown"].append(w),
        set_active_mode_style=lambda name: calls["styled"].append(name),
        open_targeting_setup_window=lambda: calls.__setitem__("opened_tw", calls["opened_tw"] + 1),
        open_explore_window=lambda: calls.__setitem__("opened_ew", calls["opened_ew"] + 1),
        router=_t.SimpleNamespace(switch=lambda m: calls["routed"].append(m)),
        targeting_window=_t.SimpleNamespace(),
        explore_window=_t.SimpleNamespace(),
    )
    return deps, calls


def _qapp():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_make_experiment_controller_is_keyword_only():
    import inspect
    sig = inspect.signature(ne._make_experiment_controller)
    assert sig.parameters, "factory takes injected deps"
    assert all(p.kind == inspect.Parameter.KEYWORD_ONLY for p in sig.parameters.values()), (
        "every dep is keyword-only (mirrors _make_analysis_panel_controller)")


def test_make_experiment_controller_build_widget_returns_qwidget():
    _qapp()
    from qtpy.QtWidgets import QWidget
    deps, _ = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    assert isinstance(ctrl.build_widget(), QWidget)


def test_make_experiment_controller_switch_enters_experiment_mode():
    _qapp()
    from qtpy.QtWidgets import QWidget
    deps, calls = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.switch()
    # Switch shows the panel centrally and marks the Experiment mode active in the menubar.
    assert len(calls["shown"]) == 1 and isinstance(calls["shown"][0], QWidget)
    assert calls["styled"] == ["Experiment"]


def _controller_in_an_experiment(tmp_path):
    """A controller with an experiment FOLDER open — the only state in which a well opens (2026-10-02:
    with none open, a well click is offered an experiment instead; see test_work_in_an_experiment)."""
    deps, calls = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.new_experiment(str(tmp_path / "Plate.rexp"))
    calls["routed"].clear()
    return ctrl, calls


def test_make_experiment_controller_open_routes_to_targeting_on_success(monkeypatch, tmp_path):
    _qapp()
    from raman.session import experiment as _exp
    ctrl, calls = _controller_in_an_experiment(tmp_path)
    monkeypatch.setattr(_exp, "swap_active", lambda exp, wid, drv: {"well_id": wid})
    ctrl.on_open_well("A1")
    # Both windows are ensured built BEFORE the swap; a successful swap routes to Targeting Setup.
    assert calls["opened_tw"] == 1 and calls["opened_ew"] == 1
    assert calls["routed"] == ["Targeting Setup"]


def test_make_experiment_controller_open_guarded_abort_does_not_route(monkeypatch, tmp_path):
    _qapp()
    from raman.session import experiment as _exp
    ctrl, calls = _controller_in_an_experiment(tmp_path)
    swapped = []
    monkeypatch.setattr(_exp, "swap_active", lambda exp, wid, drv: swapped.append(wid))   # -> None: abort
    ctrl.on_open_well("A1")
    assert swapped == ["A1"], "the swap was never reached, so this proves nothing about its abort"
    assert calls["routed"] == [], "a guarded-abort swap (None) leaves the active well / mode unchanged"


def test_with_no_experiment_open_a_well_is_offered_one_and_never_swapped_in(monkeypatch):
    """Herb, 2026-10-02: with no experiment open a well click is OFFERED an experiment. Declined (which is
    what a headless run answers), nothing is swapped in, nothing is routed, and the plate is handed the
    sentence that says so — the click used to swap the derived plate's well in, or do nothing silently."""
    _qapp()
    from raman.session import experiment as _exp
    deps, calls = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    swapped = []
    monkeypatch.setattr(_exp, "swap_active", lambda exp, wid, drv: swapped.append(wid) or {"well_id": wid})
    said = ctrl.on_open_well("B2")
    assert swapped == [] and calls["routed"] == [], (swapped, calls["routed"])
    assert isinstance(said, str) and "B2 was not opened" in said and "nothing is filed" in said, said


def test_commit_slide_regions_is_registered_into_the_targeting_shared_bus():
    """The Targeting window never holds the Experiment; it reaches the multi-coverslip commit through
    the shared bus, so the controller must publish the callback there."""
    _qapp()
    import types as _t
    deps, _ = _experiment_controller_deps()
    shared = {}
    deps["targeting_window"] = _t.SimpleNamespace(_targeting_shared=shared, _root=None)
    ctrl = ne._make_experiment_controller(**deps)
    assert shared.get("commit_slide_regions") is ctrl.commit_slide_regions


def test_commit_slide_regions_refuses_without_an_experiment_folder(monkeypatch):
    """The crop sources are saved into the experiment's wells, so a real experiment folder is
    required — the legacy one-well bootstrap has nowhere to persist them. The operator is told, and
    nothing is committed."""
    _qapp()
    import raman.app.dialogs as _dlg
    warned = []
    monkeypatch.setattr(_dlg, "warn", lambda *a, **k: warned.append(a))
    deps, _ = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)     # _get_experiment() has no folder
    drew = {"called": False}
    result = ctrl.commit_slide_regions("/img/slide.tif",
                                       split=lambda bf, wells: drew.__setitem__("called", True))
    assert result is None and warned, "no folder -> warn, commit nothing"
    assert drew["called"] is False, "the region dialog is never even opened without a folder"


def test_save_slide_wells_refuses_without_an_experiment_folder(monkeypatch):
    """Populating the coverslip wells writes into the experiment folder; without one there is nowhere
    to write, so it warns and does nothing."""
    _qapp()
    import raman.app.dialogs as _dlg
    warned = []
    monkeypatch.setattr(_dlg, "warn", lambda *a, **k: warned.append(a))
    deps, _ = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    assert ctrl.save_slide_wells() is None and warned


_SLIDE_HW = (60, 90)
_SLIDE_REGIONS = {"A1": (0, 0, 40, 30), "A2": (45, 5, 40, 30)}


def _slide_controller(tmp_path, monkeypatch):
    """A real experiment controller over a real AppState and a real experiment folder, with the warning
    dialog recorded. Returns ``(ctrl, state, warned)``."""
    _qapp()
    import types as _t
    import raman.app.dialogs as _dlg
    from raman.core.app_state import AppState
    from raman.session import session_io as _sio
    warned = []
    monkeypatch.setattr(_dlg, "warn", lambda *a, **k: warned.append(a))
    # The bootstrap experiment is read from the module-global current session path, which an earlier
    # test in the same run can leave pointing at a saved session; its A1 then arrives "holding
    # measurements" and the coverslip commit is refused. Start from no open session.
    monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
    state = AppState()
    deps, _ = _experiment_controller_deps()
    deps["targeting_window"] = _t.SimpleNamespace(_state=state, _targeting_shared={})
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.new_experiment(str(tmp_path / "E.rexp"), name="E")
    return ctrl, state, warned


def _slide_with_colours(tmp_path, state):
    """A loaded slide: a bright field and all three colours, each colour's plane holding a distinct value
    inside each coverslip box (Blue 100/200, Green 1100/2200, Red 11/22 as uint8), each colour with its
    own per-colour RGB file on disk."""
    import tifffile
    from raman.imaging import fl_slots
    bf = tmp_path / "slide_BF.tif"
    tifffile.imwrite(str(bf), np.zeros(_SLIDE_HW, np.uint16))
    state["bf_img"] = np.zeros(_SLIDE_HW, np.float32)
    state["bf_path"] = str(bf)
    fl = {"channels": {}, "gates": {}, "gate_channel": None,
          "readout_flatfield": {"0": {"applied": True, "method": "poly", "scope": "image"}}}
    base = {"0": (100, np.uint16), "1": (1100, np.uint16), "2": (11, np.uint8)}
    for slot in fl_slots.SLOTS:
        level, dtype = base[slot.cid]
        plane = np.zeros(_SLIDE_HW, dtype)
        for j, (x, y, w, h) in enumerate(_SLIDE_REGIONS.values()):
            plane[y:y + h, x:x + w] = level * (j + 1)
        rgb = np.zeros(_SLIDE_HW + (3,), dtype)
        rgb[..., slot.rgb_index] = plane
        path = tmp_path / f"slide_{slot.label}.tif"
        tifffile.imwrite(str(path), rgb, photometric="rgb")
        fl_slots.ensure_channel(fl, slot.cid).update(plane=plane, path=str(path),
                                                     name=f"Stain {slot.label}")
    state["fl"] = fl
    state["slide_regions"] = dict(_SLIDE_REGIONS)
    state["mosaic_cells"] = [{"id": 1, "x": 10.0, "y": 10.0, "area_px": 5,
                              "fl": {"0": 3.0, "2": 4.0}, "fl_raw": {"0": 3.5, "2": 4.5}}]
    return fl


def test_save_slide_wells_cuts_every_colour_and_records_each_colours_file(tmp_path, monkeypatch):
    """Distinct values per colour AND per coverslip, so a colour cut from the wrong box, a colour left
    out, or a colour filed under another colour lands on a different number."""
    import json
    import zipfile
    from raman.session.well_view import read_view_record
    ctrl, state, warned = _slide_controller(tmp_path, monkeypatch)
    fl = _slide_with_colours(tmp_path, state)
    assert ctrl.save_slide_wells() is not None and not warned, warned
    (cap,) = ctrl.get_experiment().captures.values()
    files = {c: fl["channels"][c]["path"] for c in ("0", "1", "2")}
    assert cap["fl_channels"] == files
    assert cap["fl"] == files["0"], "the legacy path is the first colour's file"
    for j, well in enumerate(_SLIDE_REGIONS):
        rec = read_view_record(str(tmp_path / "E.rexp" / "views" / f"{well}.npz"))
        assert list(rec["fl_image_cids"]) == ["0", "1", "2"], well
        for k, level in enumerate((100, 1100, 11)):
            plane = rec["fl_image"][k]
            assert float(plane.min()) == float(plane.max()) == float(level * (j + 1)), (well, k)
        with zipfile.ZipFile(str(tmp_path / "E.rexp" / "wells" / f"{well}.zip")) as zf:
            man = json.loads(zf.read("manifest.json"))
            members = set(zf.namelist())
        # Each colour's file is kept ONCE in the experiment folder and referenced, never embedded
        # (2026-09-21): the reference names that colour's own file, byte for byte.
        assert not [m for m in members if m.startswith("fluorescence")], members
        by_cid = {e["cid"]: e for e in man["fluorescence_channels"]}
        for cid, path in files.items():
            ref = by_cid[cid]["shared"]
            kept = tmp_path / "E.rexp" / ref["path"]
            assert kept.read_bytes() == open(path, "rb").read(), (well, cid)
        assert by_cid["0"]["readout_flatfield"] == {"applied": True, "method": "poly", "scope": "image"}
        assert by_cid["1"]["readout_flatfield"] is None
        assert by_cid["2"]["name"] == "Stain Red"


def test_save_slide_wells_refuses_a_rotated_colour_and_commits_nothing(tmp_path, monkeypatch):
    """Coverslip wells are cut out of each colour's file as saved, and a crop is never rotated, so a
    rotated colour's coverslips would be cut from the wrong pixels on every reopen. Refused out loud."""
    ctrl, state, warned = _slide_controller(tmp_path, monkeypatch)
    fl = _slide_with_colours(tmp_path, state)
    fl["channels"]["1"]["rot"] = 1
    assert ctrl.save_slide_wells() is None
    assert warned and "Green" in str(warned[-1]), warned
    assert ctrl.get_experiment().captures == {}


def test_save_slide_wells_writes_each_wells_landmarks_in_its_own_frame(tmp_path, monkeypatch):
    """End to end through the real controller: the bundle an operator later reopens and exports from
    must hold WELL-LOCAL landmark pixels plus the origin they are relative to. A1's origin is (0, 0)
    and A2's is (45, 5), so a single shared list cannot satisfy both — the control and the case."""
    import json
    import zipfile
    ctrl, state, warned = _slide_controller(tmp_path, monkeypatch)
    _slide_with_colours(tmp_path, state)
    slide_lms = [{"label": "L1", "pixel": [12.0, 8.0], "stage": [1012.0, 2008.0], "z": 4.5},
                 {"label": "L2", "pixel": [60.0, 25.0], "stage": [1060.0, 2025.0], "z": None}]
    state["landmarks"] = slide_lms
    assert ctrl.save_slide_wells() is not None and not warned, warned
    for well, (ox, oy, _w, _h) in _SLIDE_REGIONS.items():
        with zipfile.ZipFile(str(tmp_path / "E.rexp" / "wells" / f"{well}.zip")) as zf:
            man = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert man["crop_origin"] == [float(ox), float(oy)], well
        assert [lm["pixel"] for lm in man["landmarks"]] == \
            [[12.0 - ox, 8.0 - oy], [60.0 - ox, 25.0 - oy]], well
        assert [lm["stage"] for lm in man["landmarks"]] == \
            [[1012.0, 2008.0], [1060.0, 2025.0]], f"{well}: a crop does not move the stage"
        assert [lm["z"] for lm in man["landmarks"]] == [4.5, None], well
    assert slide_lms[0]["pixel"] == [12.0, 8.0], "the live slide landmarks must not be mutated"


def test_save_slide_wells_gives_every_well_the_slides_measurement_scale(tmp_path, monkeypatch):
    """End to end on the route the cell size columns were added for: the scale reaches every record.

    A PDMS well slide carries no fiducials, so no well this writes has a landmark fit and the slide's
    own measurement scale — the operator's objective pick, or the file's metadata — is the only scale
    those wells' cell areas can be reported at. Without it on the record, all four area columns in
    Gate and Counts are blank for every well of the slide, and the footer's advice ("Pick the imaging
    objective") names a fix that cannot reach them, because the field is well-scoped and is not
    inherited when a well is opened. 0.75488 µm/px is the Keyence 10x objective.
    """
    from raman.session.well_gate import gate_wells
    from raman.session.well_view import read_view_record
    ctrl, state, warned = _slide_controller(tmp_path, monkeypatch)
    _slide_with_colours(tmp_path, state)
    state["image_um_per_px"] = 0.75488
    state["image_um_per_px_source"] = "objective"
    assert ctrl.save_slide_wells() is not None and not warned, warned
    recs = [read_view_record(str(tmp_path / "E.rexp" / "views" / f"{w}.npz")) for w in _SLIDE_REGIONS]
    for rec, well in zip(recs, _SLIDE_REGIONS):
        assert not np.isfinite(float(rec["um_per_px"])), f"{well}: control — no landmarks were fitted"
        assert float(rec["image_um_per_px"]) == pytest.approx(0.75488), well
        assert str(rec["um_per_px_source"]) == "objective", well
    assert gate_wells(recs, threshold=0.0)["wells_without_scale"] == [], \
        "no well of the slide may be reported as having no pixel size"


def test_save_slide_wells_records_the_origin_the_split_wrote_not_the_region_box(tmp_path, monkeypatch):
    """Both writers per well must read the origin ``write_slide_wells`` RECORDED beside the landmark
    pixels it shifted by it, never re-derive it from the region box — equal values would hide a wrong
    binding, so the split is stubbed to record a DISTINCT origin that is neither well's box (A1 is
    (0, 0), A2 is (45, 5)). Only a read of the recorded value can produce (7, 9) for both wells."""
    import json
    import zipfile
    from raman.session import capture_split as _cs
    from raman.session.well_view import read_view_record
    ctrl, state, warned = _slide_controller(tmp_path, monkeypatch)
    _slide_with_colours(tmp_path, state)

    def _fake_split(work, *, regions, materialize, save_well, **_kw):
        for well in sorted(regions):
            materialize(well)
            work["crop_origin"] = (7.0, 9.0)      # neither region box: only a READ of this can match
            save_well(well)
        return {"by_well": {w: 0 for w in regions}, "unassigned": 0}

    monkeypatch.setattr(_cs, "write_slide_wells", _fake_split)
    assert ctrl.save_slide_wells() is not None and not warned, warned
    for well in _SLIDE_REGIONS:
        with zipfile.ZipFile(str(tmp_path / "E.rexp" / "wells" / f"{well}.zip")) as zf:
            man = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert man["crop_origin"] == [7.0, 9.0], f"{well}: the bundle must record what was written"
        rec = read_view_record(str(tmp_path / "E.rexp" / "views" / f"{well}.npz"))
        assert [int(v) for v in rec["origin"]] == [7, 9], f"{well}: so must the comparison record"


def test_save_slide_wells_refuses_to_guess_an_unrecorded_crop_origin(tmp_path, monkeypatch):
    """A well written without its crop origin recorded is a bundle whose landmark pixels state no
    frame, which is the one thing a later reopen cannot recover. It fails loudly here rather than
    substituting a second source for the same fact."""
    from raman.session import capture_split as _cs
    ctrl, state, warned = _slide_controller(tmp_path, monkeypatch)
    _slide_with_colours(tmp_path, state)

    def _split_without_the_origin(work, *, regions, materialize, save_well, **_kw):
        for well in sorted(regions):
            materialize(well)
            save_well(well)          # the origin was never recorded: no silent fallback may cover it
        return {"by_well": {w: 0 for w in regions}, "unassigned": 0}

    monkeypatch.setattr(_cs, "write_slide_wells", _split_without_the_origin)
    with pytest.raises(KeyError, match="crop_origin"):
        ctrl.save_slide_wells()


# A1's well as the detector records it: a disc inside A1's box (0, 0, 40, 30), with numbers distinct
# from the box's so a source record that took the box's values instead cannot pass.
_A1_DISC = {"kind": "circle", "cx": 20.0, "cy": 15.0, "r": 14.0,
            "fit": {"rms_px": 0.5, "inlier_frac": 0.97, "radius_fixed": False},
            "detector": "well_detection/1"}


def test_save_slide_wells_records_a_circle_wells_shape_on_its_source(tmp_path, monkeypatch):
    """Save Slide Wells is the one place the app files a slide's wells into the experiment, so it is
    where each circular well's shape has to reach the well's source record. Driven through the real
    controller and read back from the experiment index ON DISK, which is what the next session opens.
    A2 stays a rectangle in the same capture, the control: its source carries no shape key."""
    from raman.session import experiment_store as _store
    ctrl, state, warned = _slide_controller(tmp_path, monkeypatch)
    _slide_with_colours(tmp_path, state)
    state["slide_region_wells"] = {"A1": dict(_A1_DISC)}
    assert ctrl.save_slide_wells() is not None and not warned, warned
    for exp in (ctrl.get_experiment(), _store.load_experiment(str(tmp_path / "E.rexp"))):
        a1 = exp.well("A1").source
        assert a1["roi"] == list(_SLIDE_REGIONS["A1"]), "the crop is still the box"
        assert (a1.get("shape") or {}).get("kind") == "circle", (
            f"Save Slide Wells filed a circular well as a rectangle: {a1}")
        assert a1["shape"] == _A1_DISC
        assert "shape" not in exp.well("A2").source, "a rectangle states no shape"


def test_save_slide_wells_leaves_a_cell_in_a_circle_wells_corner_out_of_the_well(tmp_path, monkeypatch):
    """A circular well's box corners are PDMS, not sample. A cell there sits inside the box and
    outside the disc, and must not be written into the well: it is kept as unassigned, and the
    well's own bundle holds only the cell inside the disc."""
    from raman.session import capture_split as _cs
    from raman.session.view_repair import bundle_cells
    ctrl, state, warned = _slide_controller(tmp_path, monkeypatch)
    _slide_with_colours(tmp_path, state)
    state["mosaic_cells"] = [
        {"id": 1, "x": 21.0, "y": 16.0, "area_px": 5},   # near A1's centre: in its box AND its disc
        {"id": 2, "x": 2.0, "y": 2.0, "area_px": 5},     # A1's top-left box corner, off its disc
        {"id": 3, "x": 60.0, "y": 20.0, "area_px": 5},   # in A2, a rectangle
    ]
    # The control, run first: judged by the box alone the corner cell IS in A1, so the split below
    # has to be reading the disc to leave it out.
    assert _cs.region_of_point(_SLIDE_REGIONS, 2.0, 2.0) == "A1"
    state["slide_region_wells"] = {"A1": dict(_A1_DISC)}
    report = ctrl.save_slide_wells()
    assert not warned, warned
    assert report == {"by_well": {"A1": 1, "A2": 1}, "unassigned": 1}, (
        f"the cell in A1's box corner was counted into the well: {report}")
    a1_ids = [int(c["id"]) for c in bundle_cells(str(tmp_path / "E.rexp" / "wells" / "A1.zip"))]
    assert a1_ids == [1], f"A1's bundle holds a cell from outside the well: {a1_ids}"


def test_make_experiment_controller_hydrates_metadata_from_the_session(monkeypatch):
    """A loaded session carrying ``experiment_meta`` re-hydrates the Experiment container: plate defaults
    cascade and per-well overrides re-appear (the load side of the persistence round-trip)."""
    _qapp()
    import types
    from raman.core.app_state import AppState
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
    st = AppState()
    st["experiment_meta"] = {"name": "Dox #3", "plate_meta": {"cell_type": "Huh7"},
                             "wells": {"B1": {"treatment": "Dox 200nM"}}}
    deps, _ = _experiment_controller_deps()
    deps["targeting_window"] = types.SimpleNamespace(_state=st)
    ctrl = ne._make_experiment_controller(**deps)
    exp = ctrl.get_experiment()
    assert exp.name == "Dox #3"
    assert exp.resolve_field("A2", "cell_type") == ("Huh7", "plate")     # plate default cascades
    assert exp.resolve_field("B1", "treatment") == ("Dox 200nM", "well")  # per-well override restored


def test_make_experiment_controller_edit_persists_experiment_meta(monkeypatch):
    """The save side: editing a field in the Experiment tab writes the container's metadata into the
    SAVABLE ``experiment_meta`` state key AND fires the AppState dirty hook (session marked dirty)."""
    _qapp()
    import types
    from raman.core.app_state import AppState
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
    st = AppState()
    fired = []
    st._dirty_cb = fired.append
    deps, _ = _experiment_controller_deps()
    deps["targeting_window"] = types.SimpleNamespace(_state=st)
    ctrl = ne._make_experiment_controller(**deps)
    root = ctrl.build_widget()
    panel = root._experiment_panel
    panel._plate.select("A1")
    wdg, _kind = panel._field_inputs["cell_type"]
    wdg.setCurrentText("Huh7")
    panel._on_field_edit("cell_type")
    meta = st.get("experiment_meta") or {}
    assert meta.get("wells", {}).get("A1", {}).get("cell_type") == "Huh7"
    assert "experiment_meta" in fired                                    # the write marked the session dirty


def test_experiment_mode_is_wired_first_into_the_menubar():
    """Static guard on the Phase-2 wiring (main() can't be exercised without booting): the Experiment
    ModeSpec is FIRST — so the menubar reads File · Experiment · Targeting Setup · Explore · Results —
    and it is registered as a central-swap mode + carries a styler tuple. Mirrors the source-grep style
    of test_switch_handlers_apply_orientation_synchronously_not_deferred above."""
    import os
    src = open(os.path.join(os.path.dirname(ne.__file__), "napari_explorer.py"),
               encoding="utf-8").read()
    i_exp = src.index('ModeSpec("Experiment"')
    i_tgt = src.index('ModeSpec("Targeting Setup"')
    assert i_exp < i_tgt, "Experiment must be the FIRST ModeSpec (left of Targeting Setup)"
    assert '_mode_router.register("Experiment", _experiment_controller.switch, kind="central")' in src
    assert '("Experiment", _mode_handle.actions["Experiment"], "&Experiment")' in src


def test_zoom_figure_is_right_of_machine_learning_and_registered():
    import inspect
    src = inspect.getsource(ne.main)
    assert src.index('ModeSpec("Machine Learning"') < src.index('ModeSpec("Zoom Figure"')
    assert '_mode_router.register("Zoom Figure"' in src
    assert '("Zoom Figure", _mode_handle.actions["Zoom Figure"], "&Zoom Figure")' in src


def test_zoom_figure_is_not_well_bound():
    assert "Zoom Figure" not in ne._WELL_BOUND_MODES


def test_help_says_what_the_zoom_figure_tab_does():
    """It read "a first trial ... on two named P5 B1 files ... saves nothing yet" past the day all three stopped being true."""
    import inspect
    from raman.analysis import help_panel
    line = next(line for line in inspect.getsource(help_panel).splitlines() if "<b>Zoom Figure</b>" in line)
    assert not any(stale in line for stale in ("first trial", "two named", "saves nothing"))
    assert all(word in line for word in ("Add Files", "Merged", "Legend", ".zoomfigure.json", "No number leaves it"))


def _zoom_figure_controller(owner="owner", **wired):
    shown, styled = [], []
    controller = ne._make_zoom_figure_controller(
        show_central_override=shown.append, set_active_mode_style=styled.append,
        get_experiment=lambda: pytest.fail("the tab asks for an experiment only when one is open"),
        experiment_folder=lambda: None, owner=owner, cfg={}, **wired)
    return controller, shown, styled


def test_zoom_figure_builds_once_and_keeps_its_panel(monkeypatch):
    """The figure survives leaving the tab: this is Help's lifetime, not Machine Learning's rebuild."""
    from raman.app import zoom_figure_panel
    built = []

    class _Panel:
        def __init__(self, **_kw):
            built.append(self)
            self.entered_times = 0

        files = types.SimpleNamespace(end_of_run=lambda: None)

        def refresh_from_app(self):
            self.entered_times += 1

    monkeypatch.setattr(zoom_figure_panel, "build_zoom_figure_panel", _Panel)
    controller, shown, styled = _zoom_figure_controller()
    controller.switch()
    controller.switch()
    assert len(built) == 1 and shown == [built[0], built[0]] and built[0].entered_times == 2
    assert styled == ["Zoom Figure", "Zoom Figure"] and controller.held["widget"] is built[0]


def test_zoom_figure_shows_a_build_failure_and_stays_where_it_was(monkeypatch):
    """A builder that raises must not be a click into the void: ``_safe_switch_mode`` only logs. It raises on after
    saying so, so the router does not record a tab that never appeared."""
    from raman.app import dialogs, zoom_figure_panel
    said = []

    def _no_panel(**_kw):
        raise OSError("no panel today")

    monkeypatch.setattr(zoom_figure_panel, "build_zoom_figure_panel", _no_panel)
    monkeypatch.setattr(dialogs, "error", lambda owner, text: said.append((owner, text)))
    controller, shown, styled = _zoom_figure_controller(owner="the owner")
    with pytest.raises(OSError):
        controller.switch()
    assert said and said[0][0] == "the owner" and "no panel today" in said[0][1]
    assert not shown and not styled and controller.held["widget"] is None


class _Count:
    """How many times a save ran, to read as a number."""

    def __init__(self):
        self.times = 0

    def __call__(self):
        self.times += 1
        return True

    def __eq__(self, other):
        return self.times == other

    __hash__ = None


class _PanelStandIn:
    """What the controller asks of the tab's panel."""

    def __init__(self, figure_saves, figure_saves_as, unsaved=False):
        self.save_project, self.save_project_as = figure_saves, figure_saves_as
        self.files = types.SimpleNamespace(end_of_run=lambda: None, not_saved_because="")
        self.unsaved, self.moved = unsaved, False

    def refresh_from_app(self):
        pass

    def unsaved_at_the_close(self):
        return self.unsaved

    def moves_not_done(self):
        return self.moved


@pytest.fixture
def figure_saves():
    return _Count()


@pytest.fixture
def figure_saves_as():
    return _Count()


@pytest.fixture
def well_saves():
    return _Count()


@pytest.fixture
def well_saves_as():
    return _Count()


@pytest.fixture
def wired_tab(monkeypatch, figure_saves, figure_saves_as, well_saves, well_saves_as):
    """The real router with the real controller on it, and the floppy, Ctrl+S and Ctrl+Shift+S as ``_install_save_button`` is
    handed them. Another mode is registered beside it, so a press can be made from elsewhere."""
    from raman.app import app_shell, zoom_figure_panel
    panel = _PanelStandIn(figure_saves, figure_saves_as)
    monkeypatch.setattr(zoom_figure_panel, "build_zoom_figure_panel", lambda **_kw: panel)
    router = app_shell.ModeRouter(swapper=None, styler=None)
    button = types.SimpleNamespace(tip="Save session (Ctrl+S)")
    button.setToolTip = lambda text: setattr(button, "tip", text)
    menubar = types.SimpleNamespace(_save_button=button)
    exits = types.SimpleNamespace()
    controller, _shown, _styled = _zoom_figure_controller(router=router, menubar=menubar, exit_controller=exits)
    router.register("Zoom Figure", controller.switch, kind="central")
    router.register("Experiment", lambda: None, kind="central")
    save, save_as = controller.routed_saves(well_saves, well_saves_as)
    return types.SimpleNamespace(router=router, save=save, save_as=save_as, button=button, exits=exits, panel=panel,
                           controller=controller)


@pytest.fixture
def router_on_zoom(wired_tab):
    wired_tab.router.switch("Zoom Figure")
    return wired_tab


def trigger_save(wired):
    return wired.save()


def test_ctrl_s_on_the_tab_saves_the_figure_not_the_well(router_on_zoom, figure_saves, well_saves):
    trigger_save(router_on_zoom)
    assert figure_saves == 1 and well_saves == 0


def test_ctrl_s_on_another_tab_saves_the_well_not_the_figure(router_on_zoom, figure_saves, well_saves):
    router_on_zoom.router.switch("Experiment")
    trigger_save(router_on_zoom)
    assert figure_saves == 0 and well_saves == 1


def test_save_as_on_the_tab_is_the_figures_and_elsewhere_the_wells(router_on_zoom, figure_saves_as, well_saves_as):
    router_on_zoom.save_as()
    assert figure_saves_as == 1 and well_saves_as == 0
    router_on_zoom.router.switch("Experiment")
    router_on_zoom.save_as()
    assert figure_saves_as == 1 and well_saves_as == 1


def test_a_save_before_the_tab_was_ever_built_is_the_wells(wired_tab, figure_saves, well_saves):
    wired_tab.router.register("Zoom Figure", lambda: None, kind="central")
    wired_tab.router.switch("Zoom Figure")       # a router that says so, with no panel behind it
    trigger_save(wired_tab)
    assert figure_saves == 0 and well_saves == 1


def test_the_floppys_tooltip_says_whose_it_is(router_on_zoom):
    assert "Zoom Figure" in router_on_zoom.button.tip and "Ctrl+S" in router_on_zoom.button.tip
    router_on_zoom.router.switch("Experiment")
    assert router_on_zoom.button.tip == "Save session (Ctrl+S)"


def test_the_shared_bus_keeps_the_real_floppy():
    """Only the button and the shortcuts are routed. The well's close question and the well swap press the bus's floppy, and on
    this tab a routed one would save the figure and leave the well unsaved."""
    import inspect
    src = inspect.getsource(ne.main)
    assert "_targeting_shared[_new_experiment.SAVE_SESSION] = _toolbar_save_session\n" in src
    assert "routed_saves(_toolbar_save_session, _toolbar_save_session_as)" in src


def test_the_close_guard_is_told_about_the_figure(wired_tab):
    assert not wired_tab.exits.zoom_figure_unsaved(), "no panel yet, so nothing unsaved"
    assert not wired_tab.exits.zoom_figure_moves_not_done()
    wired_tab.router.switch("Zoom Figure")
    wired_tab.panel.unsaved = wired_tab.panel.moved = True
    assert wired_tab.exits.zoom_figure_unsaved() and wired_tab.exits.zoom_figure_save()
    assert wired_tab.exits.zoom_figure_moves_not_done()


def test_the_end_of_a_run_reaches_the_figure_once_and_only_once_its_tab_is_built(wired_tab, monkeypatch):
    """Without this connection every settled run is offered again at the next launch."""
    from qtpy import QtCore
    connected, ended = [], []
    wired_tab.panel.files.end_of_run = lambda: ended.append(True)
    application = types.SimpleNamespace(aboutToQuit=types.SimpleNamespace(connect=connected.append))
    monkeypatch.setattr(QtCore, "QCoreApplication", types.SimpleNamespace(instance=lambda: application))
    wired_tab.router.switch("Experiment")
    assert not connected, "no tab yet, so nothing to tell"
    wired_tab.router.switch("Zoom Figure")
    wired_tab.router.switch("Experiment")
    wired_tab.router.switch("Zoom Figure")
    assert len(connected) == 1
    connected[0]()
    assert ended == [True]


def test_a_figure_save_that_did_not_land_at_the_close_says_why_and_a_cancelled_one_says_nothing(router_on_zoom, monkeypatch):
    from raman.app import dialogs
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda owner, text: said.append(text))
    router_on_zoom.panel.save_project = lambda: False
    assert not router_on_zoom.exits.zoom_figure_save() and not said
    router_on_zoom.panel.files.not_saved_because = "A.zoomfigure.json Could Not Be Saved: Disk Full."
    assert not router_on_zoom.exits.zoom_figure_save()
    assert said == ["A.zoomfigure.json Could Not Be Saved: Disk Full. The Window Was Not Closed."]


class TestExperimentFolderName:
    """``_experiment_folder_name`` — the operator names an experiment and that name becomes a
    DIRECTORY, so it is sanitised rather than handed to the filesystem verbatim."""

    def test_a_plain_name_just_gains_the_suffix(self):
        assert ne._experiment_folder_name("Dox dose response") == "Dox dose response.rexp"

    def test_path_separators_and_reserved_characters_are_replaced(self):
        # "Dox 200nM / 24h" would otherwise create a nested directory, silently putting the
        # experiment somewhere the operator did not choose.
        out = ne._experiment_folder_name('Dox 200nM / 24h: run "2"?')
        assert "/" not in out and ":" not in out and '"' not in out and "?" not in out
        assert out.endswith(".rexp")

    def test_a_backslash_is_replaced_too(self):
        assert "\\" not in ne._experiment_folder_name(r"plate\one")

    def test_trailing_dots_and_spaces_are_stripped(self):
        # Windows cannot create a directory whose name ends in a dot or space.
        assert ne._experiment_folder_name("plate . ") == "plate.rexp"

    def test_an_empty_name_still_yields_a_usable_folder(self):
        assert ne._experiment_folder_name("   ") == "Experiment.rexp"


class _FakeAction:
    """A stand-in QAction. A real one is HASHABLE and goes into the prune set, so this must be too —
    a SimpleNamespace here would fail on set insertion for a reason the production code never has."""

    def __init__(self, text, handler=None):
        self.text = text
        self.handler = handler
        self.visible = True
        self.enabled = True
        self.tooltip = ""

    def setVisible(self, on):
        self.visible = bool(on)

    def setEnabled(self, on):
        self.enabled = bool(on)

    def setToolTip(self, text):
        self.tooltip = text

    def setStatusTip(self, text):
        self.status_tip = text


class _FakeMenu:
    """Records addAction calls and exposes the resulting fake actions."""

    def __init__(self):
        self.added = []
        self.stylesheet = ""
        self._about_to_show = []

    def addAction(self, text, handler=None):
        act = _FakeAction(text, handler)
        self.added.append(act)
        return act

    def addMenu(self, title):
        """A submenu, as QMenu.addMenu makes one: its menuAction is one of THIS menu's actions."""
        sub = _FakeMenu()
        sub.title = title
        sub._menu_action = _FakeAction(title)
        self.added.append(sub._menu_action)
        return sub

    def menuAction(self):
        return self._menu_action

    def addSeparator(self):
        return self.addAction("-")

    def clear(self):
        self.added = []

    def actions(self):
        return list(self.added)

    def setStyleSheet(self, qss):
        self.stylesheet = qss

    @property
    def aboutToShow(self):
        menu = self

        class _Sig:
            def connect(self, fn):
                menu._about_to_show.append(fn)
        return _Sig()

    def show_menu(self):
        for fn in self._about_to_show:
            fn()


class TestBuildFileMenu:
    """``_build_file_menu`` — the frame styling plus the prune that hides napari's own File actions
    (hidden, not removed, so napari's internals and shortcuts stay intact).

    It adds NO entries of its own from 2026-07-28: the File menu's entries are all added later by
    ``_wire_experiment_file_actions`` once the controller they need exists.
    """

    def test_it_adds_no_entries_of_its_own(self, monkeypatch):
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        assert [a.text for a in menu.added] == []
        assert acts == set()

    def test_pruning_hides_napari_own_entries_but_keeps_ours(self, monkeypatch):
        """The prune re-reads the set on every show, so the entries registered LATER survive it —
        which is the only reason a two-phase menu build works at all."""
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ours = menu.addAction("Save As")
        acts.add(ours)                                  # as _wire_experiment_file_actions does
        intruder = menu.addAction("Save Screenshot")    # as if napari repopulated the menu
        menu.show_menu()
        assert intruder.visible is False
        assert ours.visible is True

    def test_no_file_menu_is_a_safe_no_op(self):
        assert ne._build_file_menu(None) == set()

    def test_main_builds_the_menu_before_the_controller_exists(self):
        """Ordering guard: the styling/prune half runs early, the entries half runs after the
        experiment controller is built. Reversing them would leave the prune installed over entries it
        had never been told about, hiding the whole menu on the first show."""
        import inspect
        src = inspect.getsource(ne.main)
        assert "_session_acts = _build_file_menu(_file_menu)" in src
        assert (src.index("_build_file_menu(_file_menu)")
                < src.index("_wire_experiment_file_actions(_file_menu, _menubar, _session_acts,"))


class TestWireExperimentFileActions:
    """``_wire_experiment_file_actions`` — the whole File menu: ▸ Save As, ▸ Open Experiment.
    Wired AFTER ``_build_file_menu``, because both entries need a controller that cannot exist that early.

    Asserted against ``FILE_MENU_ENTRIES`` rather than hard-coded labels: the open entry was renamed on
    2026-10-10 when it learnt to open a session bundle as well, and a test spelling the old name would have
    failed for the renaming rather than for anything being wrong."""

    def _controller(self):
        calls = []
        return types.SimpleNamespace(
            calls=calls,
            get_experiment=lambda: types.SimpleNamespace(name="Dox #3"),
            save_experiment_as=lambda folder, name="": calls.append(("save_as", folder, name)),
            open_experiment=lambda folder: calls.append(("open", folder)),
            open_session=lambda path: calls.append(("session", path)))

    def test_adds_both_actions_and_registers_them_with_the_prune_set(self, monkeypatch):
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ne._wire_experiment_file_actions(menu, None, acts, self._controller())
        assert [a.text for a in menu.added] == list(ne.FILE_MENU_ENTRIES) + [ne.OPEN_RECENT_MENU]
        # Registering into the prune set is what stops them being hidden on the next show — the set is
        # re-read by the closure, so a late addition survives.
        menu.show_menu()
        assert all(a.visible for a in menu.added)

    def test_the_menubar_fallback_adds_both_actions(self):
        """No File menu to hang a submenu on: the entries alone, no Open Recent."""
        bar = _FakeMenu()
        ne._wire_experiment_file_actions(None, bar, None, self._controller())
        assert [a.text for a in bar.added] == list(ne.FILE_MENU_ENTRIES)

    def test_save_as_reaches_the_controller_with_the_folder_the_operator_named(self, monkeypatch):
        """Asserts the entry SAVES, not that a label exists: the controller records the call. Driven
        through the menu action rather than the returned closure, because the wiring between the two
        is exactly what a name check cannot see."""
        from raman.app import dialogs
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        ctl = self._controller()
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ne._wire_experiment_file_actions(menu, None, acts, ctl)
        by_text = {a.text: a for a in menu.added}
        assert "Save As" in by_text, f"no way to save an experiment: {list(by_text)}"
        by_text["Save As"].handler()
        (kind, folder, name), = ctl.calls
        assert kind == "save_as" and name == "Dox #3"
        assert folder.replace("\\", "/").endswith("/plates/Dox #3.rexp")
        # ...and it is NOT the same action as the open entry — distinct handlers, distinct effects.
        assert by_text["Save As"].handler is not by_text[ne.OPEN_ENTRY].handler

    def test_the_suffix_is_appended_when_the_operator_leaves_it_off(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3")
        ctl = self._controller()
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        (_kind, folder, name), = ctl.calls
        assert folder.endswith(ne.EXPERIMENT_SUFFIX) and name == "Dox #3"

    def test_the_prompt_is_seeded_with_the_open_experiments_name(self, monkeypatch):
        """A Save As that offered "Experiment.rexp" every time would quietly invite the operator to
        overwrite a neighbouring folder. The seed is a sanitised FOLDER name, not the raw one."""
        from raman.app import dialogs
        seen = {}

        def _save(owner, title, *, start_dir="", name="", filt=""):
            seen["name"] = name
            return ""
        monkeypatch.setattr(dialogs, "get_save_file", _save)
        ctl = self._controller()
        ctl.get_experiment = lambda: types.SimpleNamespace(name='Dox 200nM / 24h')
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert seen["name"] == f"Dox 200nM _ 24h{ne.EXPERIMENT_SUFFIX}"

    def test_save_as_does_nothing_if_the_prompt_is_dismissed(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "")
        ctl = self._controller()
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert ctl.calls == []

    def test_an_existing_experiment_is_reported_not_overwritten(self, monkeypatch):
        from raman.app import dialogs
        shown = []
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: (_ for _ in ()).throw(FileExistsError()),
            open_experiment=lambda *a, **k: None)
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()                                # must not raise out to the menu
        assert shown and "already contains an experiment" in shown[0]

    def test_a_write_that_reports_failure_is_shown_not_swallowed(self, monkeypatch):
        """``save_experiment_as`` reports a failed index write as ``{"saved": False}`` rather than
        raising, so a handler that only catches exceptions would let a failed save look like a
        success."""
        from raman.app import dialogs
        shown = []
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: {"saved": False, "note": "Disk is full."},
            open_experiment=lambda *a, **k: None)
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert shown == ["Disk is full."]

    def test_a_successful_save_shows_nothing(self, monkeypatch):
        from raman.app import dialogs
        shown = []
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: {"saved": True, "note": "Saved to Dox #3.rexp."},
            open_experiment=lambda *a, **k: None)
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert shown == []

    def test_opening_a_folder_that_is_not_an_experiment_is_reported(self, monkeypatch, tmp_path):
        """Two ways to miss, both reported by name rather than raised into a Qt slot: a folder whose index
        has gone (the picker answered with the folder, which the load then cannot read) and a pick that is
        neither kind of save."""
        from raman.app import dialogs
        shown = []
        folder = tmp_path / "Gone.rexp"
        folder.mkdir()
        (folder / "experiment.json").write_text("{}")
        monkeypatch.setattr(dialogs, "get_experiment_or_session", lambda *a, **k: str(folder))
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: None,
            open_session=lambda *a, **k: None,
            open_experiment=lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
        _save_as, open_exp = ne._wire_experiment_file_actions(None, None, None, ctl)
        open_exp()
        assert shown and "Gone.rexp" in shown[0] and "not an experiment folder" in shown[0], shown
        other = tmp_path / "Well A1.tif"
        other.write_bytes(b"II*\x00")
        monkeypatch.setattr(dialogs, "get_experiment_or_session", lambda *a, **k: str(other))
        open_exp()
        assert "Well A1.tif" in shown[-1], shown


def _menu_routes_named_in_source():
    """Every ``File ▸ <Entry>`` an app string tells the operator to use, as ``{entry: [where]}``.

    A static scan of the shipped ``raman.app`` sources (tests excluded), because these sentences are
    scattered across widgets that no single test builds and the ones that go stale do so silently:
    they are still perfectly grammatical, they just name a route that was removed.
    """
    import pathlib
    import re
    found = {}
    root = pathlib.Path(ne.__file__).resolve().parent
    # "File ▸ Save As to store…" / "(File ▸ Save As)" — take the words up to the first token that
    # cannot be part of a menu entry (lower-case word, punctuation, end of string). A lower-case
    # CONNECTOR is part of the entry only when a capitalised word follows it, which is what reads a
    # leftover old entry name built as entry + connector + capitalised word (the open entry before
    # 2026-10-20) as one removed entry, rather than as the live "Open Experiment", and what keeps "Save As to store these parameters" from being read as
    # one long entry name.
    # "File" after a connector is the NEXT route being named ("File ▸ Save As and File ▸ Open …"), never
    # part of this entry's name, so it ends the match instead of extending it.
    pattern = re.compile(r"File\s*▸\s*((?:[A-Z][A-Za-z]*)"
                         r"(?:\s+(?:or|and|of)\s+(?!File\b)[A-Z][A-Za-z]*|\s+[A-Z][A-Za-z]*)*)")
    for py in sorted(root.glob("*.py")):
        if py.name.startswith("test_"):
            continue
        for i, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            for m in pattern.finditer(line):
                found.setdefault(m.group(1).strip(), []).append(f"{py.name}:{i}")
    return found


def test_no_app_string_sends_the_operator_to_a_file_menu_entry_that_is_gone():
    """Three strings in ``experiment_panel`` still said "File ▸ New Experiment" after that entry was
    absorbed into Save As — an instruction that cannot be followed, on the page the app now LAUNCHES
    onto. The counterpart sentence in ``napari_explorer`` had been fixed, so the same "held in the
    session only" message read two different ways depending on which widget drew it.

    Scanned rather than asserted string-by-string: the failure mode is a route being renamed in one
    place and left behind in another, which only a scan of all of them can see.
    """
    named = _menu_routes_named_in_source()
    assert named, "the scanner found no 'File ▸ …' strings at all — it is broken, not clean"
    unreachable = {entry: where for entry, where in named.items()
                   if entry not in ne.FILE_MENU_ROUTES}
    assert not unreachable, (
        f"app strings name File-menu entries that do not exist: {unreachable}; "
        f"the menu is {list(ne.FILE_MENU_ROUTES)}")


class TestFileMenuContents:
    """The WHOLE File menu, assembled the way ``main()`` assembles it: ``_build_file_menu`` first, then
    ``_wire_experiment_file_actions`` once the experiment controller exists.

    **Two entries, decided by the operator on 2026-07-28**, both acting on the EXPERIMENT FOLDER, and
    from 2026-10-19 the Open Recent submenu after them (not an entry: ``FILE_MENU_ENTRIES`` is zipped with
    one handler each). **Three from 2026-10-20**: New Experiment first, because once an experiment is open
    Save As copies it and there was no way to start afresh (Herb). A session ``.zip`` is saved by the menubar's floppy (``TestSessionToolbar``)
    and opened by the open entry, which lists bundles beside experiments.

    This class is the guard that nothing else creeps in from either helper. What the
    entries DO is asserted by effect in ``TestWireExperimentFileActions`` and, on real disk, in
    ``TestSaveAsRoundTrip``: a menu that lists a save entry but saves nothing is the same dead end with a
    label on it.
    """

    @staticmethod
    def _build(monkeypatch, controller=None):
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ne._wire_experiment_file_actions(
            menu, None, acts,
            controller or types.SimpleNamespace(save_experiment_as=lambda *a, **k: None,
                                                open_experiment=lambda *a, **k: None))
        return menu

    _EXPECTED = ["New Experiment", "Save As", "Open Experiment"]
    #: What the operator sees: the three entries, then the Open Recent submenu (2026-10-19).
    _VISIBLE = _EXPECTED + ["Open Recent"]

    def test_the_file_menu_is_these_entries_and_open_recent(self, monkeypatch):
        menu = self._build(monkeypatch)
        assert [a.text for a in menu.added] == self._VISIBLE

    def test_the_declared_order_is_what_gets_added(self):
        """The constant and the menu must not be able to drift apart — the constant is what the
        boot-level test in ``test_targeting_docks.py`` reads."""
        assert list(ne.FILE_MENU_ENTRIES) == self._EXPECTED

    def test_it_stays_exact_after_napari_repopulates_and_the_menu_is_shown(self, monkeypatch):
        """The prune runs on every ``aboutToShow``; what the operator SEES is the visible subset, so
        assert on that rather than on the raw action list."""
        menu = self._build(monkeypatch)
        menu.addAction("Save Screenshot")                # as if napari repopulated the menu
        menu.show_menu()
        assert [a.text for a in menu.added if a.visible] == self._VISIBLE

    def test_every_entry_carries_its_own_handler(self, monkeypatch, tmp_path):
        """DISTINCT probes, so an equal-value coincidence cannot hide a crossed wiring: each entry is
        fired and must reach its OWN controller method. The open entry is answered with a REAL experiment
        folder, because it resolves what it was given before opening anything."""
        from raman.app import dialogs
        folder = tmp_path / "P.rexp"
        folder.mkdir()
        (folder / "experiment.json").write_text("{}")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: str(tmp_path / "P.rexp"))
        monkeypatch.setattr(dialogs, "get_experiment_or_session", lambda *a, **k: str(folder))
        fired = []
        monkeypatch.setattr(ne, "_start_new_experiment", lambda **k: fired.append("new"))
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: fired.append("save_as"),
            open_experiment=lambda *a, **k: fired.append("open"),
            open_session=lambda *a, **k: fired.append("session"))
        menu = self._build(monkeypatch, controller=ctl)
        by_text = {a.text: a for a in menu.added if a.text in self._EXPECTED}
        assert sorted(by_text) == sorted(self._EXPECTED), sorted(by_text)
        by_text[ne.NEW_ENTRY].handler()
        by_text["Save As"].handler()
        by_text[ne.OPEN_ENTRY].handler()
        assert fired == ["new", "save_as", "open"]
        assert len({id(by_text[t].handler) for t in self._EXPECTED}) == 3, (
            "two File-menu entries share one handler")

    def test_the_removed_entries_stay_removed(self, monkeypatch):
        """"Save Experiment" was redundant (the index is rewritten on every Experiment-tab edit), and
        sessions are saved by the floppy and opened by the open entry. "New Experiment" was absorbed by Save
        As on 2026-07-28 and is back from 2026-10-20, as its own route."""
        menu = self._build(monkeypatch)
        texts = [a.text for a in menu.added]
        for gone in ("Save Experiment", "Open Session", "Save Session"):
            assert gone not in texts, texts
        assert ne.NEW_ENTRY in texts, texts

    def test_the_new_entry_reaches_the_route_with_the_menus_owner_and_router(self, monkeypatch):
        seen = []
        monkeypatch.setattr(ne, "_start_new_experiment", lambda **k: seen.append(k))
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        ctl = types.SimpleNamespace(save_experiment_as=lambda *a, **k: None, open_experiment=lambda *a, **k: None)
        owner, router = object(), object()
        menu = _FakeMenu()
        ne._wire_experiment_file_actions(menu, None, ne._build_file_menu(menu), ctl, owner=owner, router=router)
        next(a for a in menu.added if a.text == ne.NEW_ENTRY).handler()
        assert seen == [{"controller": ctl, "owner": owner, "router": router}]

    def test_the_open_entry_is_found_by_name(self):
        """By NAME, not by position: an entry added in front must not silently repoint the open entry."""
        import inspect
        assert ne.OPEN_ENTRY == "Open Experiment"
        assert ne.OPEN_ENTRY in ne.FILE_MENU_ENTRIES
        assert "FILE_MENU_ENTRIES[1]" not in inspect.getsource(ne)


class TestOpenExperimentOrSession:
    """ONE File entry that opens either kind of save, from one picker.

    OPERATOR REPORT 2026-10-10 (Herb): "When I open the app and click File and then Open Experiment I can
    not find Well A1 40x 10_2_26." It was a session BUNDLE — one 1.03 GB ``.zip`` — and the entry asked
    for an existing DIRECTORY, which cannot show a file.

    From 2026-10-19 the picker is the app's own window (``dialogs.get_experiment_or_session``, replaced in
    these tests), which returns an experiment FOLDER as one item beside the ``.zip`` sessions.
    :mod:`raman.app.open_target` decides which was picked; this class asserts each lands on its own
    controller route, and that anything else is refused with a sentence instead of opened on a guess.
    """

    @staticmethod
    def _wire(monkeypatch, picked, calls, *, start_dir="/data/targeting/sessions"):
        from raman.app import dialogs
        asked = {}

        def _pick(owner, *, start_dir="", sessions_dir=""):
            asked.update(start_dir=start_dir, sessions_dir=sessions_dir)
            return picked
        monkeypatch.setattr(dialogs, "get_experiment_or_session", _pick)
        monkeypatch.setattr(dialogs, "error", lambda *a, **k: calls.append(("error", str(a[1]))))
        ctl = types.SimpleNamespace(default_location=lambda: start_dir,
                                    save_experiment_as=lambda *a, **k: None,
                                    open_experiment=lambda folder: calls.append(("experiment", folder)),
                                    open_session=lambda path: calls.append(("session", path)))
        _save_as, open_either = ne._wire_experiment_file_actions(None, None, None, ctl)
        return open_either, asked

    def test_an_experiments_index_opens_that_experiment(self, monkeypatch, tmp_path):
        folder = tmp_path / "Doxo.rexp"
        folder.mkdir()
        (folder / "experiment.json").write_text("{}")
        calls = []
        open_either, _asked = self._wire(monkeypatch, str(folder / "experiment.json"), calls)
        open_either()
        assert calls == [("experiment", os.path.abspath(str(folder)))], calls

    def test_a_session_bundle_opens_as_a_session(self, monkeypatch, tmp_path):
        import zipfile
        bundle = tmp_path / "Well A1 Bright Field 40x 10_2_26.zip"
        with zipfile.ZipFile(bundle, "w") as z:          # a session is a zip holding a manifest
            z.writestr("manifest.json", "{}")
        calls = []
        open_either, _asked = self._wire(monkeypatch, str(bundle), calls)
        open_either()
        assert calls == [("session", os.path.abspath(str(bundle)))], calls

    def test_the_picker_starts_where_the_saves_live(self, monkeypatch, tmp_path):
        """Experiments and loose bundles both live in the sessions folder; with nothing opened before, the
        picker starts there, and that folder is its first shortcut either way."""
        calls = []
        _open, asked = self._wire(monkeypatch, "", calls)
        _open()
        assert asked == {"start_dir": "/data/targeting/sessions",
                         "sessions_dir": "/data/targeting/sessions"}, asked
        assert calls == [], "a cancelled picker opened something"

    def test_the_picker_starts_where_the_last_open_came_from(self, monkeypatch, tmp_path):
        from raman.app import recent_experiments
        recent_experiments.set_last_folder(str(tmp_path))
        calls = []
        _open, asked = self._wire(monkeypatch, "", calls)
        _open()
        assert asked["start_dir"] == os.path.abspath(str(tmp_path)), asked
        assert asked["sessions_dir"] == "/data/targeting/sessions", asked

    def test_anything_else_is_refused_by_name_and_opens_nothing(self, monkeypatch, tmp_path):
        tiff = tmp_path / "Well A1 Bright Field 40x.tif"
        tiff.write_bytes(b"II*\x00")
        calls = []
        open_either, _asked = self._wire(monkeypatch, str(tiff), calls)
        open_either()
        assert [k for k, _v in calls] == ["error"], calls
        assert "Well A1 Bright Field 40x.tif" in calls[0][1], calls

    def test_a_controller_that_cannot_open_sessions_says_so_rather_than_raising(self, monkeypatch,
                                                                               tmp_path):
        """A Qt slot swallows exceptions, so a route the controller lacks must be a sentence, not silence."""
        import zipfile
        bundle = tmp_path / "loose.zip"
        with zipfile.ZipFile(bundle, "w") as z:          # a real session, so only the controller can refuse
            z.writestr("manifest.json", "{}")
        calls = []
        open_either, _asked = self._wire(monkeypatch, str(bundle), calls)
        from raman.app import dialogs
        ctl = types.SimpleNamespace(default_location=lambda: "", save_experiment_as=lambda *a, **k: None,
                                    open_experiment=lambda folder: None)
        monkeypatch.setattr(dialogs, "get_experiment_or_session", lambda *a, **k: str(bundle))
        _save_as, open_either = ne._wire_experiment_file_actions(None, None, None, ctl)
        open_either()
        assert [k for k, _v in calls] == ["error"], calls


class TestNewExperimentLocation:
    """Save As asks ONCE, in the folder where session bundles already live.

    The first cut asked for a name with ``dialogs.text_input`` and then a directory. That shipped two
    bugs in one line: ``text_input`` returns ``(text, ok)`` — a TUPLE — so a Cancel returned
    ``("", False)``, which is truthy and sailed past the falsiness check; and the tuple travelled into
    ``Experiment.name``, where the panel's ``QLabel(name)`` raised. One save-file prompt has neither
    failure mode and puts the experiment in the right place by default.
    """

    def _ctl(self, calls):
        return types.SimpleNamespace(
            default_location=lambda: "/data/targeting/sessions",
            save_experiment_as=lambda folder, name="": calls.append(("save_as", folder, name)),
            open_experiment=lambda folder: calls.append(("open", folder)))

    def test_it_starts_in_the_sessions_folder(self, monkeypatch):
        from raman.app import dialogs
        seen = {}

        def _save(owner, title, *, start_dir="", name="", filt=""):
            seen.update(start_dir=start_dir, name=name)
            return "/data/targeting/sessions/Dox #3.rexp"

        monkeypatch.setattr(dialogs, "get_save_file", _save)
        calls = []
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        save_as()
        assert seen["start_dir"] == "/data/targeting/sessions"
        assert calls and calls[0][1].endswith("Dox #3.rexp")

    def test_the_name_is_a_string_taken_from_the_folder_stem(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file",
                            lambda *a, **k: "/data/targeting/sessions/Dox #3.rexp")
        calls = []
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        save_as()
        _kind, _folder, name = calls[0]
        assert isinstance(name, str), f"name reached the container as {type(name).__name__}"
        assert name == "Dox #3", "the suffix is not part of the experiment's name"

    def test_the_suffix_is_added_when_the_operator_omits_it(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file",
                            lambda *a, **k: "/data/targeting/sessions/Plate 7")
        calls = []
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        save_as()
        assert calls[0][1].endswith(".rexp") and calls[0][2] == "Plate 7"

    def test_cancelling_creates_nothing(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "")
        calls = []
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        save_as()
        assert calls == []

    def test_open_experiment_also_starts_in_the_sessions_folder(self, monkeypatch, tmp_path):
        """The experiments AND the loose bundles both live there, which is the whole reason one entry can
        now open either: in that folder the operator sees both kinds of save side by side."""
        from raman.app import dialogs
        seen = {}
        folder = tmp_path / "Plate 7.rexp"
        folder.mkdir()
        (folder / "experiment.json").write_text("{}")

        def _pick(owner, *, start_dir="", sessions_dir=""):
            seen.update(start_dir=start_dir, sessions_dir=sessions_dir)
            return str(folder)

        monkeypatch.setattr(dialogs, "get_experiment_or_session", _pick)
        calls = []
        _save_as, open_exp = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        open_exp()
        assert seen["start_dir"] == "/data/targeting/sessions"
        assert seen["sessions_dir"] == "/data/targeting/sessions"
        assert calls == [("open", os.path.abspath(str(folder)))], calls

    def test_a_controller_without_a_location_still_works(self, monkeypatch):
        """The targeting window may not be built yet; an empty start dir is the Qt default, not a
        crash."""
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/x/E.rexp")
        calls = []
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda folder, name="": calls.append(("save_as", folder, name)),
            open_experiment=lambda folder: None)
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert calls and calls[0][2] == "E"


class TestExperimentNameIsAlwaysDisplayable:
    """Belt and braces on the crash itself: whatever a caller hands in, the container must hold a
    STRING, because the panel puts it straight into a QLabel and Qt raises on anything else."""

    def test_a_non_string_name_is_coerced_by_the_store(self, tmp_path):
        from raman.session.experiment_store import create_experiment
        exp = create_experiment(str(tmp_path / "e.rexp"), name=("Dox #3", True))
        assert isinstance(exp.name, str)

    def test_the_panel_titles_a_non_string_name_without_raising(self, tmp_path):
        from qtpy.QtWidgets import QApplication
        from raman.app import experiment_panel as ep
        from raman.session.experiment import new_experiment
        QApplication.instance() or QApplication([])
        exp = new_experiment(name="ok")
        exp.name = ("a", "tuple")                      # as the prompt bug produced
        panel = ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                                    cluster_palette=[(1, 2, 3)])
        assert isinstance(panel._title_lbl.text(), str)


class TestLandOnStartupMode:
    """``_land_on_startup_mode`` — the app's first screen.

    Changed 2026-07-28 (operator request) from Targeting Setup to the Experiment plate. The ORDER is
    load-bearing: the Targeting Setup panel is built (not shown) BEFORE the switch, because its
    ``open()`` is what creates and publishes the shared ``AppState`` that the Experiment page reads
    for its held plate parameters and that the window title is refreshed from.
    """

    @staticmethod
    def _router(switched, fail_on=()):
        def switch(name):
            if name in fail_on:
                raise RuntimeError(f"{name} is broken")
            switched.append(name)
        return types.SimpleNamespace(switch=switch)

    def test_it_lands_on_the_experiment_page(self):
        switched = []
        got = ne._land_on_startup_mode(self._router(switched), lambda: None)
        assert switched == ["Experiment"]
        assert got == "Experiment"

    def test_targeting_setup_is_built_before_the_switch(self):
        """Distinct markers in ONE ordered log, so this pins the sequence and not merely that both
        happened — landing on Experiment with no shared state silently drops typed parameters."""
        events = []
        router = types.SimpleNamespace(switch=lambda name: events.append(f"switch:{name}"))
        ne._land_on_startup_mode(router, lambda: events.append("build:targeting"))
        assert events == ["build:targeting", "switch:Experiment"]

    def test_it_never_lands_on_targeting_setup_when_the_plate_works(self):
        switched = []
        ne._land_on_startup_mode(self._router(switched), lambda: None)
        assert "Targeting Setup" not in switched

    def test_a_broken_plate_falls_back_to_targeting_setup(self):
        """A first screen that cannot be entered must not leave napari's bare canvas showing."""
        switched = []
        got = ne._land_on_startup_mode(self._router(switched, fail_on=("Experiment",)), lambda: None)
        assert switched == ["Targeting Setup"]
        assert got == "Targeting Setup"

    def test_a_failed_build_still_reaches_a_mode(self):
        switched = []
        def boom():
            raise RuntimeError("panel build failed")
        got = ne._land_on_startup_mode(self._router(switched), boom)
        # the build raised before the Experiment switch, so the fallback is what runs
        assert switched == ["Targeting Setup"] and got == "Targeting Setup"

    def test_both_failing_returns_none_rather_than_raising(self):
        """Startup continues to the window-reveal either way; a mode that cannot be entered is a
        logged warning, not a launch that dies."""
        switched = []
        router = self._router(switched, fail_on=("Experiment", "Targeting Setup"))
        assert ne._land_on_startup_mode(router, lambda: None) is None

    def test_main_uses_the_helper_and_hands_it_the_targeting_builder(self):
        import inspect
        src = inspect.getsource(ne.main)
        assert "_land_on_startup_mode(_mode_router, _open_targeting_setup_window)" in src
        assert '_mode_router.switch("Targeting Setup")' not in src.split("_land_on_startup_mode")[-1]

    def test_the_experiment_mode_is_fully_wired_before_startup_lands_on_it(self):
        """Ordering guard on ``main()`` itself.

        The experiment controller is built LATE — later than the rest of the File menu — because it
        needs both the Targeting Setup and Explore window objects. Landing on "Experiment" before
        ``register`` would raise ``KeyError`` from the router (and, before ``add_pre_switch``, would
        land without the selected-well hook). ``inspect.getsource`` gives the statements in order, so
        the constraint is checkable without booting napari (which needs a GL context).
        """
        import inspect
        src = inspect.getsource(ne.main)
        landing = src.index("_land_on_startup_mode(_mode_router")
        for earlier in ('_experiment_controller = _make_experiment_controller(',
                        '_mode_router.register("Experiment", _experiment_controller.switch',
                        '_mode_router.add_pre_switch(_experiment_controller.follow_selection)'):
            assert earlier in src, earlier
            assert src.index(earlier) < landing, (
                f"{earlier!r} must run BEFORE the startup landing — the app would open on a mode "
                "that is not registered yet")

    def test_the_plate_builds_with_no_experiment_open(self, monkeypatch):
        """The fresh-launch case, end to end through the controller.

        Startup now SHOWS this page, so "no experiment open" is the first thing the operator sees on a
        clean install. With no session path and no folder the controller derives a brand-new in-memory
        ``Experiment`` (zero wells) — and the page must still draw the full 24-well grid rather than
        raising or rendering blank.

        ``session_io._current_session_path`` is cleared explicitly because it is a MODULE global: any
        earlier test in the same interpreter that read a session leaves it set, and the controller then
        derives a one-well "Imported experiment" from it. Without this the test passes alone and fails
        in a full-suite run — and, worse, it would be asserting the wrong case.
        """
        from qtpy.QtWidgets import QWidget
        from raman.session import session_io as _sio
        from raman.session.experiment import plate_well_ids
        monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
        _qapp()
        deps, _calls = _experiment_controller_deps()
        ctrl = ne._make_experiment_controller(**deps)
        exp = ctrl.get_experiment()
        assert exp is not None and not exp.wells, "a fresh launch has no acquired wells"
        assert isinstance(ctrl.build_widget(), QWidget)
        # every plate position is drawn, not just the (zero) wells the container holds
        assert len(plate_well_ids()) == 24

    def test_the_launch_dirty_state_is_settled_after_the_landing(self):
        """``_settle_launch_state`` reads ``TargetingWindow._state``, which only exists once the panel
        has been built — which is what the landing does. If it ever runs first, a fresh launch claims
        "Unsaved changes" before the operator has touched anything."""
        import inspect
        src = inspect.getsource(ne.main)
        assert (src.index("_land_on_startup_mode(_mode_router")
                < src.index("_targeting_window_obj._settle_launch_state()"))

    def test_a_router_veto_takes_the_fallback_rather_than_passing_for_success(self):
        """A pre-switch hook returning ``False`` aborts the switch WITHOUT raising
        (``app_shell.ModeRouter.switch``), so "the call returned" does not mean "the mode was
        entered". Driven through a REAL ``ModeRouter`` — the veto is its behaviour, and a stand-in
        that merely returned early would be testing the stand-in.

        No hook vetoes at startup today, which is exactly why this needs a test: the helper's contract
        is that it always lands somewhere, and nothing else would notice when that stopped being true.
        """
        from raman.app import app_shell as _ash
        entered = []
        router = _ash.ModeRouter(swapper=None, styler=None)
        router.register("Experiment", lambda: entered.append("Experiment"))
        router.register("Targeting Setup", lambda: entered.append("Targeting Setup"))
        router.add_pre_switch(lambda name: name != "Experiment")     # veto the plate, allow the rest
        got = ne._land_on_startup_mode(router, lambda: None)
        assert entered == ["Targeting Setup"], entered
        assert got == "Targeting Setup", (
            "a vetoed switch was reported as a successful landing — the operator would be looking at "
            "napari's bare canvas")
        assert router.current == "Targeting Setup"

    def test_a_real_router_with_no_veto_still_lands_on_the_plate(self):
        """The control for the veto test above: same real router, no hook, and the plate must win.
        Without this, a ``_switched_to`` that ALWAYS reported a veto would pass the test above."""
        from raman.app import app_shell as _ash
        entered = []
        router = _ash.ModeRouter(swapper=None, styler=None)
        router.register("Experiment", lambda: entered.append("Experiment"))
        router.register("Targeting Setup", lambda: entered.append("Targeting Setup"))
        assert ne._land_on_startup_mode(router, lambda: None) == "Experiment"
        assert entered == ["Experiment"]

    def test_both_modes_vetoed_returns_none(self):
        from raman.app import app_shell as _ash
        router = _ash.ModeRouter(swapper=None, styler=None)
        router.register("Experiment", lambda: None)
        router.register("Targeting Setup", lambda: None)
        router.add_pre_switch(lambda _name: False)
        assert ne._land_on_startup_mode(router, lambda: None) is None


class TestSwitchedTo:
    """``_switched_to`` — did the router actually ENTER the mode, or merely return?"""

    def test_a_router_that_cannot_be_interrogated_is_taken_at_its_word(self):
        """A stand-in with no ``current`` attribute cannot report a veto, and inventing a failure
        there would break every caller that hands in a simple fake."""
        seen = []
        assert ne._switched_to(types.SimpleNamespace(switch=seen.append), "Explore") is True
        assert seen == ["Explore"]

    def test_none_before_the_first_switch_is_read_as_not_entered(self):
        """The case a naive ``getattr(..., name)`` default gets wrong: a REAL router reports
        ``current is None`` until its first successful switch, which is precisely the state a vetoed
        FIRST switch leaves behind."""
        router = types.SimpleNamespace(switch=lambda _n: None, current=None)
        assert ne._switched_to(router, "Explore") is False

    def test_landing_on_a_different_mode_is_not_this_mode(self):
        router = types.SimpleNamespace(switch=lambda _n: None, current="Results")
        assert ne._switched_to(router, "Explore") is False
        router.current = "Explore"
        assert ne._switched_to(router, "Explore") is True


def _read_index(folder):
    import json
    import os
    with open(os.path.join(str(folder), "experiment.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _cold_start_controller(monkeypatch):
    """A real experiment controller with NOTHING open — the cold-start case Save As has to work from.

    ``session_io._current_session_path`` is a MODULE global: any earlier test in this interpreter that
    read a session leaves it set, and the controller would then derive a one-well "Imported
    experiment" from it. Clearing it is what makes this the fresh-launch case and not a coincidence of
    test ordering.
    """
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
    _qapp()
    deps, calls = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    assert ctrl.experiment_folder() is None, "the cold-start fixture must start with nothing open"
    return ctrl, calls


class TestSaveAsRoundTrip:
    """File ▸ Save As, against REAL disk, through the REAL controller and the REAL menu action.

    Save As is the app's only route to an experiment folder from 2026-07-28 — "New Experiment" was
    removed and absorbed into it — so the case that has to work is a cold start: no session, no
    experiment, operator picks a name, and a valid ``.rexp`` folder exists afterwards that Open
    Experiment can read back. Everything here is driven through the menu action, because the wiring
    between the label and the writer is the part a unit test on the writer alone cannot see.
    """

    @staticmethod
    def _menu(monkeypatch, ctrl, shown=None):
        """The File menu as ``main()`` assembles it, with the notice dialogs redirected into
        ``shown``. Redirected rather than left alone: ``dialogs.error`` opens a real modal, so an
        unexpected failure inside Save As would hang this test instead of failing it — and a test that
        passes an empty ``shown`` is also asserting that the save raised no complaint."""
        from raman.app import dialogs
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        sink = [] if shown is None else shown
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: sink.append(msg))
        monkeypatch.setattr(dialogs, "info", lambda _o, msg: sink.append(msg))
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ne._wire_experiment_file_actions(menu, None, acts, ctrl)
        return {a.text: a for a in menu.added}

    def test_a_cold_start_save_as_creates_a_valid_experiment_folder(self, monkeypatch, tmp_path):
        import os
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        dest = str(tmp_path / "Cold Start.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        shown = []
        self._menu(monkeypatch, ctrl, shown)["Save As"].handler()
        assert shown == [], shown
        assert os.path.isfile(os.path.join(dest, "experiment.json")), os.listdir(tmp_path)
        assert os.path.isdir(os.path.join(dest, "wells"))
        assert os.path.isdir(os.path.join(dest, "views"))
        assert _read_index(dest)["name"] == "Cold Start"
        # ...and the controller is now working IN it, not merely next to it.
        assert os.path.abspath(str(ctrl.experiment_folder())) == os.path.abspath(dest)

    def test_open_experiment_reads_back_what_save_as_wrote(self, monkeypatch, tmp_path):
        """The round trip the operator actually performs. A SECOND controller stands in for a relaunch,
        so nothing in memory can make the read-back look like it worked."""
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        dest = str(tmp_path / "Round Trip.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        self._menu(monkeypatch, ctrl)["Save As"].handler()

        reopened, _c = _cold_start_controller(monkeypatch)
        assert reopened.get_experiment().name != "Round Trip", "the control: nothing is open yet"
        monkeypatch.setattr(dialogs, "get_experiment_or_session", lambda *a, **k: dest)
        self._menu(monkeypatch, reopened)[ne.OPEN_ENTRY].handler()
        assert reopened.get_experiment().name == "Round Trip"
        assert reopened.experiment_folder() is not None

    def test_parameters_typed_before_the_save_survive_it(self, monkeypatch, tmp_path):
        """The Experiment page tells the operator their entries are "held in the session only — File
        Save As to store these parameters on disk". That sentence is only true if Save As carries them:
        ``create_experiment`` mints a BRAND-NEW empty container, so adopting it verbatim would discard
        every entry at the exact moment the operator asked for them to be written.

        Probed with DISTINCT values at both cascade levels, so a plate default cannot stand in for a
        per-well override or vice versa.
        """
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        held = ctrl.get_experiment()
        held.set_field("", "cell_type", "Huh7", scope="plate")
        held.set_field("B3", "dose_uM", "200", scope="well")     # B3: the plate on screen is 6 x 3
        dest = str(tmp_path / "Held.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        self._menu(monkeypatch, ctrl)["Save As"].handler()

        raw = _read_index(dest)
        assert raw["plate_meta"]["cell_type"] == "Huh7", raw
        assert raw["wells"]["B3"]["metadata"]["dose_uM"] == "200", raw["wells"]
        # the typed FOLDER name wins over the placeholder the bootstrap carried
        assert raw["name"] == "Held" and ctrl.get_experiment().name == "Held"

    def test_a_loaded_session_stays_visible_as_a_well_after_the_save(self, monkeypatch, tmp_path):
        """A session loaded before any experiment exists appears on the plate as well A1 — the legacy
        bootstrap. Save As must not blank it: ``create_experiment`` hands back an empty container, so
        the well reference is carried across.

        By REFERENCE, not by copy: that bundle is an existing session ``.zip`` living somewhere else
        (Herb's run ~1.6 GB), and duplicating it into the new folder behind the operator's back is not
        what "save the experiment" asked for. The index keeps out-of-folder paths absolute, so the
        reference still resolves after a reload.
        """
        import os
        from raman.app import dialogs
        from raman.session import experiment_store as _store
        from raman.session import session_io as _sio
        loose = tmp_path / "Old Session.zip"
        loose.write_bytes(b"PK\x03\x04 a bundle that already lives somewhere else")
        ctrl, _calls = _cold_start_controller(monkeypatch)
        monkeypatch.setattr(_sio, "_current_session_path", str(loose), raising=False)
        assert "A1" in ctrl.get_experiment().wells, "the control: the bootstrap reads it as well A1"

        dest = str(tmp_path / "From Session.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        shown = []
        self._menu(monkeypatch, ctrl, shown)["Save As"].handler()
        assert shown == [], shown

        reloaded = _store.load_experiment(dest)
        assert "A1" in reloaded.wells, _read_index(dest)
        assert (os.path.abspath(str(reloaded.wells["A1"].bundle_path))
                == os.path.abspath(str(loose))), reloaded.wells["A1"].bundle_path
        assert not os.path.exists(os.path.join(dest, "wells", "A1.zip")), (
            "the session bundle was silently duplicated into the experiment")

    def test_save_as_with_an_experiment_open_copies_its_well_bundles(self, monkeypatch, tmp_path):
        """Save As on an OPEN experiment writes it somewhere new. Re-pointing (a fresh index at the new
        location, bundles left behind) would produce a folder that looks complete and holds no data, so
        the whole tree is copied — this is the guard on that choice."""
        import os
        from raman.app import dialogs
        from raman.session import experiment_store as _store
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        self._menu(monkeypatch, ctrl)["Save As"].handler()
        # a well bundle, as an ordinary save would leave behind
        exp = ctrl.get_experiment()
        bundle = _store.bundle_path_for(exp, "C2")
        with open(bundle, "wb") as fh:
            fh.write(b"PK\x03\x04 not a real zip, but a real file")
        exp.ensure_well("C2").bundle_path = bundle

        second = str(tmp_path / "Second.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: second)
        shown = []
        self._menu(monkeypatch, ctrl, shown)["Save As"].handler()
        assert shown == [], shown

        copied = os.path.join(second, "wells", "C2.zip")
        assert os.path.isdir(os.path.join(second, "wells")), sorted(os.listdir(second))
        assert os.path.isfile(copied), os.listdir(os.path.join(second, "wells"))
        with open(copied, "rb") as fh:
            assert fh.read() == b"PK\x03\x04 not a real zip, but a real file"
        assert os.path.isfile(bundle), "the original must survive a Save As"
        assert _read_index(second)["name"] == "Second"
        assert os.path.abspath(str(ctrl.experiment_folder())) == os.path.abspath(second)

    def test_a_save_as_copy_is_a_new_record_that_names_its_source(self, monkeypatch, tmp_path):
        """2026-10-19: the copy gets its own experiment_id and records the source's in
        ``derived_from``, so future pooling can tell the two apart without treating them as
        independent. The source's index is untouched, and the controller works in the copy."""
        import os
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        self._menu(monkeypatch, ctrl)["Save As"].handler()
        source = _read_index(first)

        second = str(tmp_path / "Second.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: second)
        shown = []
        self._menu(monkeypatch, ctrl, shown)["Save As"].handler()
        assert shown == [], shown

        copy = _read_index(second)
        assert copy["experiment_id"] and copy["experiment_id"] != source["experiment_id"]
        assert copy["derived_from"] == source["experiment_id"]
        assert _read_index(first) == source, "Save As changed the source experiment's index"
        assert ctrl.get_experiment().experiment_id == copy["experiment_id"]
        assert os.path.abspath(str(ctrl.experiment_folder())) == os.path.abspath(second)

    def test_saving_onto_a_folder_that_already_holds_an_experiment_is_refused(self, monkeypatch,
                                                                              tmp_path):
        import os
        from raman.app import dialogs
        from raman.session import experiment_store as _store
        shown = []
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        self._menu(monkeypatch, ctrl)["Save As"].handler()
        other = str(tmp_path / "Other.rexp")
        _store.create_experiment(other, name="Other")

        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: other)
        self._menu(monkeypatch, ctrl, shown)["Save As"].handler()
        assert shown and "already contains an experiment" in shown[0]
        assert _read_index(other)["name"] == "Other", "the other experiment's index was overwritten"
        assert os.path.abspath(str(ctrl.experiment_folder())) == os.path.abspath(first)

    def test_saving_onto_the_open_folder_is_a_plain_save(self, monkeypatch, tmp_path):
        """The degenerate case: the operator picks the folder that is already open. Copying a tree onto
        itself would at best duplicate and at worst raise, so it flushes the index instead."""
        import os
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        dest = str(tmp_path / "Same.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        self._menu(monkeypatch, ctrl)["Save As"].handler()
        ctrl.get_experiment().set_field("A2", "cell_type", "pHDF", scope="well")

        status = ctrl.save_experiment_as(dest, name="Same")
        assert status.get("saved") is True, status
        assert _read_index(dest)["wells"]["A2"]["metadata"]["cell_type"] == "pHDF"
        assert not os.path.isdir(os.path.join(dest, "Same.rexp")), "it copied itself into itself"

    def test_saving_inside_the_open_folder_is_refused(self, monkeypatch, tmp_path):
        import pytest
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        outer = str(tmp_path / "Outer.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: outer)
        self._menu(monkeypatch, ctrl)["Save As"].handler()
        with pytest.raises(ValueError, match="inside itself"):
            ctrl.save_experiment_as(str(tmp_path / "Outer.rexp" / "Inner.rexp"), name="Inner")

    def test_a_failed_index_flush_aborts_the_copy(self, monkeypatch, tmp_path):
        """``save_experiment`` reports a failed write as ``{"saved": False}`` rather than raising.
        Copying anyway would put an out-of-date plate map beside up-to-date bundles — a silently wrong
        experiment, which is worse than a refused save."""
        import os
        from raman.app import dialogs
        from raman.session import experiment_store as _store
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        self._menu(monkeypatch, ctrl)["Save As"].handler()

        def _boom(_exp):
            raise OSError("disk is full")
        monkeypatch.setattr(_store, "write_index", _boom)
        second = str(tmp_path / "Second.rexp")
        status = ctrl.save_experiment_as(second, name="Second")
        assert status.get("saved") is False, status
        assert not os.path.exists(second), "a failed flush still copied the folder"


class TestSaveAsIsAllOrNothing:
    """The Save As folder copy: staged beside the destination, published in one move, discarded whole
    on any failure.

    The predecessor was a bare ``shutil.copytree(src, dest, dirs_exist_ok=True)`` writing straight
    into the destination. Reproduced 2026-07-28: a mid-copy ``OSError`` left ``dest`` holding a
    complete ``experiment.json`` beside ONE of three well bundles, the controller stayed on the
    source, and the retry was refused with "already contains an experiment. Open it instead" —
    following which opens an index whose bundle refs name files that were never copied. A real plate
    is 24 × ~1.6 GB, so a full disk or a dropped share during a multi-minute copy is an ordinary
    Tuesday, not an exotic case.
    """

    @staticmethod
    def _source(tmp_path, wells=("A1", "A2", "A3")):
        """A real experiment folder with real bundle FILES, each with distinct bytes so a wrong or
        truncated copy is visible in the content rather than only in the file count."""
        import os
        from raman.session import experiment_store as _store
        src = str(tmp_path / "Source.rexp")
        exp = _store.create_experiment(src, name="Source")
        for wid in wells:
            exp.ensure_well(wid)
            with open(os.path.join(src, "wells", f"{wid}.zip"), "wb") as fh:
                fh.write(b"PK\x03\x04 bundle for " + wid.encode())
        _store.write_index(exp)
        return src

    @staticmethod
    def _fails_on_nth(monkeypatch, n, exc=None):
        """Make the ``n``-th file copy raise. Returns a dict whose ``armed`` key can be cleared so a
        retry succeeds — which is the second half of the defect: not merely "it broke", but "it broke
        and could never be retried into that folder"."""
        real = ne._copy_one_file
        state = {"armed": True, "n": 0}

        def _maybe_boom(s, d, **kw):
            state["n"] += 1
            if state["armed"] and state["n"] == n:
                raise (exc or OSError("the disk filled up"))
            return real(s, d, **kw)

        monkeypatch.setattr(ne, "_copy_one_file", _maybe_boom)
        return state

    def test_a_copy_that_dies_part_way_leaves_no_destination_at_all(self, monkeypatch, tmp_path):
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Copy.rexp")
        self._fails_on_nth(monkeypatch, 2)
        with pytest.raises(OSError):
            ne._copy_experiment_tree(src, dest)
        assert not os.path.exists(dest), sorted(os.listdir(dest))
        assert not os.path.exists(dest + ne._PARTIAL_SUFFIX), "the staging folder was left behind"
        assert sorted(os.listdir(tmp_path)) == ["Source.rexp"], sorted(os.listdir(tmp_path))

    def test_the_same_folder_can_be_retried_after_a_failed_copy(self, monkeypatch, tmp_path):
        """The half that made the first defect permanent. ``dest`` must still be a legal Save As
        destination, and the retry must land the WHOLE experiment — every bundle, byte for byte."""
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Copy.rexp")
        state = self._fails_on_nth(monkeypatch, 2)
        with pytest.raises(OSError):
            ne._copy_experiment_tree(src, dest)

        state["armed"] = False
        assert ne._copy_experiment_tree(src, dest) == dest
        assert os.path.isfile(os.path.join(dest, "experiment.json"))
        for wid in ("A1", "A2", "A3"):
            with open(os.path.join(dest, "wells", f"{wid}.zip"), "rb") as fh:
                assert fh.read() == b"PK\x03\x04 bundle for " + wid.encode()

    def test_a_failed_copy_leaves_the_controller_and_the_source_alone(self, monkeypatch, tmp_path):
        """Through the REAL controller, not the helper: a Save As that fails must not adopt the
        half-copy, and the source must survive intact."""
        import os
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        TestSaveAsRoundTrip._menu(monkeypatch, ctrl)["Save As"].handler()
        with open(os.path.join(first, "wells", "C2.zip"), "wb") as fh:
            fh.write(b"PK\x03\x04 real bytes")

        self._fails_on_nth(monkeypatch, 1)
        second = str(tmp_path / "Second.rexp")
        with pytest.raises(OSError):
            ctrl.save_experiment_as(second, name="Second")
        assert not os.path.exists(second)
        assert os.path.abspath(str(ctrl.experiment_folder())) == os.path.abspath(first)
        assert os.path.isfile(os.path.join(first, "wells", "C2.zip")), "the source lost a bundle"

    def test_a_failed_save_as_can_be_retried_into_the_same_folder(self, monkeypatch, tmp_path):
        """The reported symptom, end to end through the controller. The old copy left a complete
        ``experiment.json`` beside a missing bundle, so the retry hit the ``FileExistsError`` refusal
        — "already contains an experiment. Open it instead, or choose a different name." — and
        following that advice opens an index whose bundle refs name files that were never copied.

        Fails on the SECOND file so the index is already written when the copy dies: that is what
        makes the folder read as an experiment on the retry.
        """
        import os
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        TestSaveAsRoundTrip._menu(monkeypatch, ctrl)["Save As"].handler()
        with open(os.path.join(first, "wells", "C2.zip"), "wb") as fh:
            fh.write(b"PK\x03\x04 real bytes")

        state = self._fails_on_nth(monkeypatch, 2)
        second = str(tmp_path / "Second.rexp")
        with pytest.raises(OSError):
            ctrl.save_experiment_as(second, name="Second")

        state["armed"] = False
        status = ctrl.save_experiment_as(second, name="Second")      # must not be refused
        assert status.get("saved") is True, status
        with open(os.path.join(second, "wells", "C2.zip"), "rb") as fh:
            assert fh.read() == b"PK\x03\x04 real bytes"

    @staticmethod
    def _instrumented_merge(monkeypatch, dest, snapshots, fail_on=None):
        """Watch the publish-side merge file by file. After every file that lands in ``dest``, record
        ``(the index is there, which bundles are there)``; optionally raise on the named file.

        Instrumented rather than asserted-after-the-fact because the claim is about an ORDER, and the
        finished folder looks identical whichever order produced it. Only the merge is intercepted —
        the staging copy runs untouched.
        """
        import os
        import shutil
        real_copytree = shutil.copytree

        def _snapshot():
            wells = os.path.join(dest, "wells")
            snapshots.append((os.path.isfile(os.path.join(dest, "experiment.json")),
                              sorted(os.listdir(wells)) if os.path.isdir(wells) else []))

        def _copy(a, b):
            if fail_on is not None and os.path.basename(str(a)) == fail_on:
                raise OSError("the share dropped")
            out = shutil.copy2(a, b)
            _snapshot()
            return out

        def _maybe_watch(s, d, *a, **kw):
            # copytree recurses through the MODULE attribute, positionally, already carrying the
            # instrumented copy_function — forward those calls verbatim.
            if a:
                return real_copytree(s, d, *a, **kw)
            if not os.path.basename(str(s)).endswith(ne._PARTIAL_SUFFIX):
                return real_copytree(s, d, **kw)
            return real_copytree(s, d, copy_function=_copy, **kw)

        monkeypatch.setattr(shutil, "copytree", _maybe_watch)

    def test_a_merge_into_an_existing_folder_writes_the_index_last(self, monkeypatch, tmp_path):
        """``dest`` can already exist while holding no ``experiment.json`` — an empty folder the
        operator made in the save dialog. That branch cannot be a single rename, so the ORDER carries
        the guarantee instead: every bundle first, the index last. Until the index lands, the folder
        does not read as an experiment, so a failure at any point leaves something the operator can
        retry into rather than something that claims to be complete.
        """
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Existing.rexp")
        os.makedirs(dest)
        snapshots = []
        self._instrumented_merge(monkeypatch, dest, snapshots)

        ne._copy_experiment_tree(src, dest)
        assert snapshots, "the merge branch was never taken — the test proves nothing"
        assert not any(index_there for index_there, _wells in snapshots), (
            f"the index landed while bundles were still missing: {snapshots}")
        assert os.path.isfile(os.path.join(dest, "experiment.json")), "the index never landed"
        assert sorted(os.listdir(os.path.join(dest, "wells"))) == ["A1.zip", "A2.zip", "A3.zip"]

    def test_a_merge_that_dies_leaves_no_index_and_no_leftovers(self, monkeypatch, tmp_path):
        """The consequence of that order, and the tidy-up around it: a failed merge leaves the
        operator's folder without an index (so a retry is allowed) and nothing parked beside it."""
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Existing.rexp")
        os.makedirs(dest)
        self._instrumented_merge(monkeypatch, dest, [], fail_on="A2.zip")

        with pytest.raises(OSError):
            ne._copy_experiment_tree(src, dest)
        assert os.path.isdir(dest), "the operator's own pre-existing folder was deleted"
        assert not os.path.isfile(os.path.join(dest, "experiment.json")), (
            "a folder missing a bundle still reads as a complete experiment")
        leftovers = [n for n in os.listdir(tmp_path) if ne._PARTIAL_SUFFIX in n]
        assert leftovers == [], leftovers

    def test_the_copy_carries_the_empty_well_and_view_folders(self, tmp_path):
        """A freshly created experiment has empty ``wells/`` and ``views/``. A copy that dropped them
        would hand ``load_experiment`` a folder it has to repair."""
        import os
        src = self._source(tmp_path, wells=())
        dest = str(tmp_path / "Copy.rexp")
        ne._copy_experiment_tree(src, dest)
        assert os.path.isdir(os.path.join(dest, "wells"))
        assert os.path.isdir(os.path.join(dest, "views"))

    def test_a_cancelled_copy_writes_nothing_and_says_so(self, tmp_path):
        """Cancellation is cooperative: the worker checks ``task.cancelled`` between chunks. Nothing
        in ``dest`` was ever touched, so there is nothing to undo — only staging to discard."""
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Copy.rexp")
        cancelled = types.SimpleNamespace(cancelled=True)
        with pytest.raises(ne._CopyCancelled):
            ne._copy_experiment_tree(src, dest, task=cancelled)
        assert not os.path.exists(dest) and not os.path.exists(dest + ne._PARTIAL_SUFFIX)

    def test_the_copy_reports_progress_as_a_rising_fraction(self, tmp_path):
        """The progress dialog needs a fraction, not a spinner — otherwise a 40 GB plate copy is
        indistinguishable from a hang, which is what invites the force-quit."""
        src = self._source(tmp_path)
        seen = []
        ne._copy_experiment_tree(src, str(tmp_path / "Copy.rexp"), on_progress=seen.append)
        assert seen, "the copy reported no progress at all"
        assert seen == sorted(seen), seen
        assert 0.0 < seen[-1] <= 1.0 and abs(seen[-1] - 1.0) < 1e-9, seen


class TestSaveAsRunsOffTheUiThread:
    """The copy is scheduled through ``qt_worker.run_task``, not run inline in the QAction handler.

    On the module's own figures — up to 24 wells at ~1.6 GB — an inline copy freezes the window for
    minutes with no repaint, which reads as a crash and invites the force-quit that produces the
    half-written destination the class above exists to prevent.
    """

    def test_the_folder_copy_is_scheduled_through_run_task(self, monkeypatch, tmp_path):
        """Asserted on the SCHEDULER, not on a thread id: ``run_task`` is the project's single
        background-work primitive, and in tests it runs inline (``RAMAN_SYNC_COMPUTE=1``), so "did it
        go through the primitive" is the checkable claim. The recorded worker NAME must be the one
        classified swap-safe in ``test_well_swap._UNGROUPED_CLASSIFICATION``, so the two cannot drift.
        """
        import os
        from raman.core import qt_worker
        src = TestSaveAsIsAllOrNothing._source(tmp_path)
        dest = str(tmp_path / "Copy.rexp")
        scheduled = []
        real = qt_worker.run_task

        def _record(fn, **kw):
            scheduled.append(kw.get("name"))
            return real(fn, **kw)

        monkeypatch.setattr(qt_worker, "run_task", _record)
        assert ne._copy_experiment_tree_off_thread(src, dest) is True
        assert scheduled == ["experiment-save-as"], scheduled
        assert os.path.isfile(os.path.join(dest, "experiment.json"))

    def test_the_controller_save_as_goes_through_the_scheduler_too(self, monkeypatch, tmp_path):
        """The binding that matters: it is ``save_experiment_as`` — the function the QAction calls —
        that must schedule, not merely a helper nothing reaches. Probed through the real controller
        with a real folder-to-folder copy."""
        import os
        from raman.app import dialogs
        from raman.core import qt_worker
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        TestSaveAsRoundTrip._menu(monkeypatch, ctrl)["Save As"].handler()

        scheduled = []
        real = qt_worker.run_task
        monkeypatch.setattr(qt_worker, "run_task",
                            lambda fn, **kw: (scheduled.append(kw.get("name")), real(fn, **kw))[1])
        second = str(tmp_path / "Second.rexp")
        assert ctrl.save_experiment_as(second, name="Second").get("saved") is True
        assert scheduled == ["experiment-save-as"], scheduled
        assert os.path.isfile(os.path.join(second, "experiment.json"))

    def test_a_copy_failure_comes_back_out_of_the_scheduler(self, monkeypatch, tmp_path):
        """``run_task`` hands a raised exception to ``on_error`` instead of propagating it, so the
        wrapper has to re-raise or a failed Save As would report success."""
        src = TestSaveAsIsAllOrNothing._source(tmp_path)
        TestSaveAsIsAllOrNothing._fails_on_nth(monkeypatch, 1)
        with pytest.raises(OSError):
            ne._copy_experiment_tree_off_thread(src, str(tmp_path / "Copy.rexp"))

    #: Driven in a SUBPROCESS, with a timeout. Under the test conftest ``run_task`` is synchronous
    #: (``RAMAN_SYNC_COMPUTE=1``), so the dialog and the nested event loop below are never entered by
    #: any other test in this file — the one piece of this change whose failure mode is a HANG rather
    #: than a wrong answer is therefore the one piece nothing exercises. A hung test in-process is
    #: indistinguishable from a slow one; a subprocess with a timeout fails.
    _ASYNC_DRIVER = '''
import os, sys, time
sys.path.insert(0, {src!r})
os.environ["RAMAN_SYNC_COMPUTE"] = "0"
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from qtpy.QtCore import QTimer
from qtpy.QtWidgets import QApplication, QProgressDialog
app = QApplication.instance() or QApplication([])
from raman.app import napari_explorer as ne
from raman.core import qt_worker
qt_worker.set_synchronous(False)

slow = {slow!r}
real_copy_one = ne._copy_one_file
def _slow_copy(s, d, **kw):
    time.sleep(0.4)
    return real_copy_one(s, d, **kw)
if slow:
    ne._copy_one_file = _slow_copy

if {pump!r}:
    # Reproduce what a modal QProgressDialog does on a real platform: setValue() pumps the event
    # queue. Held long enough for the worker to finish first, so its terminal callback is delivered
    # BEFORE exec() would be reached — the race the `if not outcome` guard exists for. Only the first
    # call waits; the later progress updates must not each cost a second.
    from qtpy.QtWidgets import QProgressDialog as _QPD
    _real_set_value, _first = _QPD.setValue, [True]
    def _pumping(self, v):
        if _first[0]:
            _first[0] = False
            time.sleep(0.6)
            app.processEvents()
        return _real_set_value(self, v)
    _QPD.setValue = _pumping

if {cancel!r}:
    from qtpy.QtWidgets import QPushButton
    def _press_cancel(tries=40):
        for w in app.topLevelWidgets():
            if isinstance(w, QProgressDialog):
                btn = w.findChild(QPushButton)
                print("FOUND_DIALOG", btn is not None)
                # CLICK the button: QProgressDialog.cancel() is the SLOT the click is wired to and
                # does not itself emit canceled(), so calling it proves nothing about the wiring.
                btn.click()
                return
        if tries:
            QTimer.singleShot(50, lambda: _press_cancel(tries - 1))
        else:
            print("FOUND_DIALOG never")
    QTimer.singleShot(250, _press_cancel)

t0 = time.time()
ok = ne._copy_experiment_tree_off_thread({src_dir!r}, {dest!r})
print("RESULT", ok, round(time.time() - t0, 2))
print("DEST_EXISTS", os.path.isdir({dest!r}))
print("LEFTOVERS", [n for n in os.listdir({parent!r}) if ".part" in n])
'''

    @staticmethod
    def _drive_async(tmp_path, *, cancel, slow, pump=False, timeout=180):
        """Run the asynchronous copy in a child process and return its stdout."""
        import os
        import subprocess
        import sys
        src_dir = TestSaveAsIsAllOrNothing._source(tmp_path, wells=("A1", "A2", "A3", "A4", "A5"))
        dest = str(tmp_path / "Copy.rexp")
        src_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(ne.__file__))))
        script = TestSaveAsRunsOffTheUiThread._ASYNC_DRIVER.format(
            src=src_root, src_dir=src_dir, dest=dest, parent=str(tmp_path),
            cancel=cancel, slow=slow, pump=pump)
        done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                              timeout=timeout)
        assert done.returncode == 0, done.stderr[-3000:]
        return done.stdout

    def test_the_asynchronous_copy_finishes_and_leaves_the_nested_loop(self, tmp_path):
        """The hang guard. A modal ``QProgressDialog.setValue`` pumps the event queue itself, so the
        task's terminal callback can be delivered BEFORE ``exec()`` is reached — and ``quit()`` before
        ``exec()`` is a no-op, which would leave the app stuck on a dialog nothing can close."""
        out = self._drive_async(tmp_path, cancel=False, slow=False)
        assert "RESULT True" in out, out
        assert "DEST_EXISTS True" in out, out
        assert "LEFTOVERS []" in out, out

    def test_a_copy_that_finishes_before_the_dialog_is_shown_does_not_hang(self, tmp_path):
        """The specific race, made deterministic. On a real platform a MODAL ``QProgressDialog``
        pumps the event queue inside ``setValue``, so a short copy's terminal callback can be
        delivered before ``exec()`` is reached — and ``QEventLoop.quit()`` before ``exec()`` is a
        no-op, leaving the application frozen on a dialog nothing can close. The child reproduces the
        pump; if the guard before ``exec()`` is removed, this stops returning at all, which is why it
        runs out of process on a short timeout instead of in this one."""
        out = self._drive_async(tmp_path, cancel=False, slow=False, pump=True, timeout=30)
        assert "RESULT True" in out, out
        assert "DEST_EXISTS True" in out, out

    def test_cancelling_the_progress_dialog_returns_without_writing_anything(self, tmp_path):
        """Cancel must be a live button, not decoration: pressing it has to end the wait AND leave the
        destination absent, with the staging folder cleaned up by the worker as it unwinds."""
        out = self._drive_async(tmp_path, cancel=True, slow=True)
        assert "RESULT False" in out, out
        assert "DEST_EXISTS False" in out, out

    def test_the_helper_is_qt_free_so_it_can_run_on_a_worker(self):
        """The body handed to the thread must touch no Qt: the dialog, the loop and the adoption all
        stay on the main thread in :func:`_copy_experiment_tree_off_thread`. Checked by source, since
        the failure is an import or an attribute reached at run time on a real 40 GB copy."""
        import inspect
        body = "".join(inspect.getsource(fn) for fn in
                       (ne._copy_experiment_tree, ne._copy_one_file, ne._tree_contents,
                        ne._publish_copied_tree, ne._discard_tree))
        for banned in ("qtpy", "QProgressDialog", "QEventLoop", "dialogs."):
            assert banned not in body, f"the worker body references {banned}"



class TestSessionToolbar:
    """``_install_save_button`` — ONE corner button, and the session verbs that have no icon.

    A Save-As and an Open button were added here on 2026-07-28, when the File-menu rewrite left
    session ``.zip`` saving-under-a-new-name and opening with no route at all. The operator removed
    both icons the same day. The VERBS are kept on shortcuts, because the reason they were added has
    not gone away — so these tests pin BOTH halves: the icons are gone AND the capability is not.
    """

    @staticmethod
    def _window():
        from qtpy.QtCore import Qt
        from qtpy.QtWidgets import QMainWindow
        _qapp()
        win = QMainWindow()
        win.resize(900, 400)
        bar = win.menuBar()
        bar.addMenu("&File")
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
        return win, bar

    def _install(self, saves=None, save_as=None):
        # `sink is not None`, NOT `sink or []` — an EMPTY list is falsy, so `sink or []` binds a fresh
        # list and every append lands in the discarded one. That made the handler tests assert
        # [] == [1] against working code.
        def _sink(target):
            return None if target is None else (lambda: target.append(1))
        win, bar = self._window()
        ne._install_save_button(bar, win, _sink(saves if saves is not None else []), _sink(save_as))
        return win, bar

    # ---- the icons are gone ------------------------------------------------------------------
    def test_only_the_save_icon_is_drawn(self):
        """The operator removed the other two. A corner widget holding three buttons would put them
        back, so this asserts on what is actually PARENTED into the menubar corner, not on a flag."""
        from qtpy.QtWidgets import QToolButton
        _win, bar = self._install(saves=[], save_as=[])
        corner = bar.cornerWidget(__import__("qtpy.QtCore", fromlist=["Qt"]).Qt.Corner.TopLeftCorner)
        assert isinstance(corner, QToolButton), type(corner)
        assert corner is bar._save_button
        assert len(corner.findChildren(QToolButton)) == 0, "the corner still nests more buttons"

    def test_the_removed_buttons_report_absent(self):
        _win, bar = self._install(saves=[], save_as=[])
        assert bar._save_as_button is None and bar._open_session_button is None

    def test_the_icons_nobody_draws_are_deleted_too(self):
        """Dead painters left behind get re-wired by a later edit that assumes they are in use."""
        for gone in ("_bw_open_icon", "_bw_save_as_icon"):
            assert not hasattr(ne, gone), f"{gone} survived"

    def test_the_save_icon_still_paints_inside_the_menubar(self):
        """The one surviving button must still be visible — removing its two neighbours changed the
        corner from a laid-out wrapper back to a bare widget, which is exactly where an icon vanishes.

        Counts INK inside the button's rect rather than trusting isVisible(), which is true for a
        widget laid out to zero width."""
        from qtpy.QtGui import QImage
        _win, bar = self._install(saves=[])
        bar.resize(900, bar.sizeHint().height())
        btn = bar._save_button
        img = QImage(bar.size(), QImage.Format_ARGB32)
        img.fill(0xFFFFFFFF)
        bar.render(img)          # render(QPaintDevice); render(painter) needs a target offset too
        r = btn.geometry()
        assert r.width() > 4 and r.height() > 4, r
        ink = sum(1 for y in range(r.top(), min(r.bottom() + 1, img.height()))
                  for x in range(r.left(), min(r.right() + 1, img.width()))
                  if img.pixelColor(x, y).lightness() < 200)
        assert ink > 50, f"the save icon did not paint ({ink} px)"

    # ---- the capability is NOT gone ----------------------------------------------------------
    def test_no_shortcut_opens_a_session(self):
        """Ctrl+Shift+O is gone (2026-10-19): File ▸ Open Experiment opens sessions too, so the
        shortcut with no visible affordance has nothing left to do."""
        from qtpy.QtWidgets import QShortcut
        win, bar = self._install(saves=[], save_as=[])
        keys = [sc.key().toString().lower() for sc in win.findChildren(QShortcut)]
        assert "ctrl+shift+o" not in keys, keys
        assert not hasattr(bar, "_open_session_shortcut")

    def test_saving_under_a_new_name_is_still_reachable_without_an_icon(self):
        """The floppy hard-codes save_as=False, so without this a named session can only be
        OVERWRITTEN — no forking a lab data record before editing it."""
        forked = []
        _win, bar = self._install(saves=[], save_as=forked)
        assert bar._save_as_shortcut is not None
        bar._save_as_shortcut.activated.emit()
        assert forked == [1]

    def test_the_two_verbs_reach_two_different_handlers(self):
        """Distinct sinks, so a crossed wiring cannot pass on equal values (house rule 4)."""
        saved, forked = [], []
        _win, bar = self._install(saves=saved, save_as=forked)
        bar._save_button.click()
        assert (saved, forked) == ([1], [])
        bar._save_as_shortcut.activated.emit()
        assert (saved, forked) == ([1], [1])

    def test_nothing_claims_ctrl_o(self):
        """napari's own hidden "Open File(s)" owns Ctrl+O; two actions on one sequence resolve to an
        ambiguous shortcut that fires NEITHER."""
        from qtpy.QtWidgets import QShortcut
        win, _bar = self._install(saves=[], save_as=[])
        assert "ctrl+o" not in [sc.key().toString().lower() for sc in win.findChildren(QShortcut)]

    def test_omitting_a_handler_leaves_no_dangling_shortcut(self):
        _win, bar = self._install(saves=[])
        assert bar._save_as_shortcut is None
        assert bar._save_button is not None


class TestTheSaveButtonSavesWhatIsInFront:
    """``_make_session_toolbar_ops`` — what the menubar floppy actually saves.

    OPERATOR REPORT 2026-07-29: they opened an experiment, changed the gate threshold from 1000 to
    5000, saw no unsaved marker, pressed the floppy to be safe, and were asked "Which well of 'Plate A
    Experiment' did you just image?".

    Two separate faults met there. The threshold HAD saved (the experiment index is written on the
    edit), so the title was honest, but nothing said so. And the floppy is the SESSION save: it called
    ``open_targeting_setup_window()`` FIRST, which builds the panel and its state, then aimed the save
    at a well, which asks that question. So pressing save on the Experiment page CONSTRUCTED a
    targeting session out of nothing and then asked the operator to file it against a well they had
    not imaged.

    The rule these tests pin: the floppy saves a session only when a session HOLDS something. With no
    bright field loaded there is nothing a .zip could contain, and the question is about a workflow
    the operator is not in.

    Since 2026-09-22 the floppy never asks which well at all (``raman.app.floppy_save``; the real-object
    tests are ``test_floppy_saves_the_experiment``). ``aimed`` counts any well prompt, which is now
    always zero; it is kept so these tests still say out loud that no prompt happened.
    """

    @staticmethod
    def _ops(*, bf_loaded, experiment_open=True):
        import types as _t
        calls = {"opened": 0, "aimed": 0, "session_saved": 0, "experiment_saved": 0}
        shared = {"state": {"bf_img": object()}} if bf_loaded else {"state": {}}
        slide_saves = []

        class _Window:                   # the slide save goes through the window's one session writer
            def _save_session(self, save_as=False, *, into=None):
                slide_saves.append(into)

            def _log(self, *_a, **_k):
                pass

        def _open():
            calls["opened"] += 1

        session_ops = {"save": lambda save_as=False: calls.__setitem__(
            "session_saved", calls["session_saved"] + 1)}

        class _Ctl:
            targeting_window = _Window()

            def experiment_folder(self):
                return "/somewhere.rexp" if experiment_open else None

            def get_experiment(self):
                return _t.SimpleNamespace(folder="/somewhere.rexp", active_well_id=None, wells={})

            def save_experiment(self):
                calls["experiment_saved"] += 1
                return {"saved": True, "note": "written"}

        save, save_as = ne._make_session_toolbar_ops(
            _open, session_ops, targeting_shared=shared, controller=_Ctl())
        save.slide_saves = slide_saves
        return save, save_as, calls

    def test_with_no_images_loaded_the_floppy_does_not_ask_which_well_was_imaged(self):
        """THE REPORTED BUG. Nothing may aim the save at a well when nothing was imaged."""
        save, _save_as, calls = self._ops(bf_loaded=False)
        save()
        assert calls["aimed"] == 0, "it asked which well was imaged with no image loaded"

    def test_with_no_images_loaded_the_floppy_does_not_build_a_targeting_session(self):
        """Constructing the panel is what MAKES a session out of nothing, so it must not happen."""
        save, _save_as, calls = self._ops(bf_loaded=False)
        save()
        assert calls["opened"] == 0, "it built a targeting session nobody asked for"
        assert calls["session_saved"] == 0, "it wrote a session .zip holding no images"

    def test_with_no_images_loaded_it_saves_the_experiment_instead(self):
        """The operator pressed save meaning "save what I am looking at". On the Experiment page with
        nothing loaded, that is the experiment."""
        save, _save_as, calls = self._ops(bf_loaded=False)
        save()
        assert calls["experiment_saved"] == 1

    def test_with_images_loaded_and_no_experiment_the_session_save_is_unchanged(self):
        """THE CONTROL. With no experiment open the floppy is still the session save; a guard that saved
        the experiment always would pass every test above and delete the feature."""
        save, _save_as, calls = self._ops(bf_loaded=True, experiment_open=False)
        save()
        assert calls["opened"] == 1 and calls["session_saved"] == 1
        assert calls["experiment_saved"] == 0, "it saved an experiment that is not open"

    def test_with_an_unfiled_image_in_an_experiment_it_saves_the_experiment_and_asks_nothing(self):
        """CHANGED 2026-09-22 (was: "the session save is unchanged", which asked which well). An image
        that is neither a named slide nor the well opened from the plate is filed under NO well by
        guess: the experiment's index is saved and — changed again the same day — the image is saved as
        a SLIDE of the experiment, through the window's session writer aimed by the experiment (no file
        prompt, the prompting session save is not called). Real-object tests:
        test_floppy_saves_the_slide."""
        from raman.app.slide_files import SlideSave
        save, _save_as, calls = self._ops(bf_loaded=True)
        save()
        assert calls["experiment_saved"] == 1
        assert calls["session_saved"] == 0 and calls["aimed"] == 0
        assert [type(j) for j in save.slide_saves] == [SlideSave]

    def test_with_no_images_and_no_experiment_nothing_is_invented(self):
        save, _save_as, calls = self._ops(bf_loaded=False, experiment_open=False)
        save()
        assert calls == {"opened": 0, "aimed": 0, "session_saved": 0, "experiment_saved": 0}

    def test_save_as_still_prompts_for_a_session_regardless(self):
        """Save As is an explicit "write a session .zip somewhere", so it is not rerouted."""
        _save, save_as, calls = self._ops(bf_loaded=True)
        save_as()
        assert calls["session_saved"] == 1


class TestOpenResolved:
    """The one open route behind File ▸ Open Experiment and File ▸ Open Recent (2026-10-19).

    Against a REAL controller over a REAL AppState: the experiment already open asks nothing and shows its
    plate; another experiment over unsaved work asks first, and Save or Discard leaves a cleared, clean
    workspace (opening an experiment loads nothing, so without that Discard would discard nothing); a running
    segmentation and a save still being written are dealt with before anything is asked; a session is asked
    about once (its own loader asks); an opened experiment is recorded for Open Recent; what is missing is
    said once with the plate colours unchanged; an unreachable drive is named, not frozen on.
    """

    @staticmethod
    def _ctrl(monkeypatch):
        from raman.core.app_state import AppState
        ctrl, calls = _cold_start_controller(monkeypatch)
        ctrl.targeting_window._state = AppState()
        return ctrl, calls

    @staticmethod
    def _router():
        seen = []
        return types.SimpleNamespace(switch=lambda m: seen.append(m), seen=seen)

    @staticmethod
    def _exp(tmp_path, name):
        from raman.session import experiment_store as _store
        folder = str(tmp_path / f"{name}.rexp")
        _store.create_experiment(folder, name=name)
        return folder

    @staticmethod
    def _said(monkeypatch):
        from raman.app import dialogs
        said = []
        for kind in ("warn", "error", "info"):
            monkeypatch.setattr(dialogs, kind, lambda _o, msg, kind=kind: said.append((kind, str(msg))))
        return said

    @staticmethod
    def _same(a, b):
        return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))

    def test_the_experiment_already_open_shows_its_plate_and_asks_nothing(self, monkeypatch, tmp_path):
        from raman.app import well_swap
        ctrl, _calls = self._ctrl(monkeypatch)
        a = self._exp(tmp_path, "A")
        ctrl.open_experiment(a)
        st = ctrl.targeting_window._state
        st["_dirty"] = True
        monkeypatch.setattr(well_swap, "keep_unsaved_work_before",
                            lambda *x, **k: pytest.fail("asked about work that nothing replaces"))
        router = self._router()
        assert ne._open_resolved(a + os.sep, controller=ctrl, owner=None, router=router) is True
        assert router.seen == ["Experiment"]
        assert st["_dirty"] is True, "the edits on the open well were dropped"

    def test_a_different_experiment_over_unsaved_work_asks_first(self, monkeypatch, tmp_path):
        from raman.app import well_swap
        ctrl, _calls = self._ctrl(monkeypatch)
        a, b = self._exp(tmp_path, "A"), self._exp(tmp_path, "B")
        ctrl.open_experiment(a)
        ctrl.targeting_window._state["_dirty"] = True
        asked = []
        monkeypatch.setattr(well_swap, "keep_unsaved_work_before",
                            lambda _w, opening="", **k: (asked.append(opening), False)[1])
        assert ne._open_resolved(b, controller=ctrl, owner=None, router=self._router()) is False
        assert len(asked) == 1 and self._same(asked[0], b), asked
        assert self._same(ctrl.experiment_folder(), a)

    def test_cancel_opens_nothing_and_changes_nothing(self, monkeypatch, tmp_path):
        import numpy as np
        from raman.app import well_swap
        ctrl, _calls = self._ctrl(monkeypatch)
        a, b = self._exp(tmp_path, "A"), self._exp(tmp_path, "B")
        ctrl.open_experiment(a)
        st = ctrl.targeting_window._state
        img = np.ones((4, 4), dtype=np.float32)
        st["bf_img"] = img
        st["_dirty"] = True
        monkeypatch.setattr(well_swap, "keep_unsaved_work_before", lambda *x, **k: False)
        ne._open_resolved(b, controller=ctrl, owner=None, router=self._router())
        assert st["bf_img"] is img and st["_dirty"] is True

    def test_save_or_discard_leaves_a_clear_clean_workspace_and_the_new_plate(self, monkeypatch, tmp_path):
        import numpy as np
        from raman.app import well_swap
        ctrl, calls = self._ctrl(monkeypatch)
        a, b = self._exp(tmp_path, "A"), self._exp(tmp_path, "B")
        ctrl.open_experiment(a)
        st = ctrl.targeting_window._state
        st["bf_img"] = np.ones((4, 4), dtype=np.float32)
        st["session_path"] = os.path.join(a, "wells", "A1.zip")
        st["_dirty"] = True
        monkeypatch.setattr(well_swap, "keep_unsaved_work_before", lambda *x, **k: True)   # Discard
        assert ne._open_resolved(b, controller=ctrl, owner=None, router=self._router()) is True
        assert st.get("bf_img") is None and st.get("session_path") is None
        assert not st.get("_dirty")
        assert self._same(ctrl.experiment_folder(), b)
        assert calls["routed"][-1] == "Experiment", "the new experiment did not land on its plate"

    def test_a_running_segmentation_is_refused(self, monkeypatch, tmp_path):
        ctrl, _calls = self._ctrl(monkeypatch)
        said = self._said(monkeypatch)
        b = self._exp(tmp_path, "B")
        ctrl.targeting_window._segmentation_in_flight = lambda: True
        assert ne._open_resolved(b, controller=ctrl, owner=None, router=self._router()) is False
        assert said and "segmentation is still running" in said[0][1], said
        assert ctrl.experiment_folder() is None

    def test_an_open_waits_for_a_save_in_flight(self, monkeypatch, tmp_path):
        """Asked before the wait, the dirty flag reports work the app is writing at that moment as unsaved
        (the order swap_active learned on 2026-09-28)."""
        from raman.app import well_swap
        ctrl, _calls = self._ctrl(monkeypatch)
        b = self._exp(tmp_path, "B")
        st = ctrl.targeting_window._state
        st["_saving"] = True
        st["_dirty"] = True
        order = []

        def _wait(window, timeout_s):
            order.append("wait")
            st["_saving"] = False
            return True
        monkeypatch.setattr(well_swap, "wait_for_save", _wait)
        monkeypatch.setattr(well_swap, "keep_unsaved_work_before",
                            lambda *x, **k: (order.append("ask"), True)[1])
        assert ne._open_resolved(b, controller=ctrl, owner=None, router=self._router()) is True
        assert order == ["wait", "ask"], order

    def test_a_save_that_never_lands_refuses_the_open(self, monkeypatch, tmp_path):
        from raman.app import well_swap
        ctrl, _calls = self._ctrl(monkeypatch)
        said = self._said(monkeypatch)
        b = self._exp(tmp_path, "B")
        ctrl.targeting_window._state["_saving"] = True
        monkeypatch.setattr(well_swap, "wait_for_save", lambda *x, **k: False)
        assert ne._open_resolved(b, controller=ctrl, owner=None, router=self._router()) is False
        assert said and "still being written" in said[0][1], said

    def test_a_session_is_asked_about_once(self, monkeypatch, tmp_path):
        import zipfile
        from raman.app import well_swap
        ctrl, _calls = self._ctrl(monkeypatch)
        loose = tmp_path / "loose.zip"
        with zipfile.ZipFile(loose, "w") as z:
            z.writestr("manifest.json", "{}")
        ctrl.targeting_window._state["_dirty"] = True
        ctrl.targeting_window._load_session = lambda path: None
        asked = []
        monkeypatch.setattr(well_swap, "keep_unsaved_work_before",
                            lambda *x, **k: (asked.append(1), True)[1])
        ne._open_resolved(str(loose), controller=ctrl, owner=None, router=self._router())
        assert len(asked) == 1, f"asked {len(asked)} times about one session"

    def test_an_opened_experiment_is_recorded_and_its_folder_remembered(self, monkeypatch, tmp_path):
        from raman.app import recent_experiments
        ctrl, _calls = self._ctrl(monkeypatch)
        b = self._exp(tmp_path, "B")
        assert ne._open_resolved(b, controller=ctrl, owner=None, router=self._router()) is True
        assert self._same(recent_experiments.entries()[0], b)
        assert self._same(recent_experiments.last_folder(), tmp_path)

    def test_missing_files_are_said_once_and_the_plate_colours_do_not_change(self, monkeypatch, tmp_path):
        from raman.session import experiment_store as _store
        ctrl, _calls = self._ctrl(monkeypatch)
        said = self._said(monkeypatch)
        b = self._exp(tmp_path, "B")
        exp = _store.load_experiment(b)
        h = exp.ensure_well("A1")
        h.bundle_path = _store.bundle_path_for(exp, "A1")
        with open(h.bundle_path, "wb") as fh:
            fh.write(b"PK\x03\x04")
        h.has_spectra = False
        h.bundle_stamp = _store._stamp(h.bundle_path)
        _store.write_index(exp)
        os.remove(h.bundle_path)
        assert ne._open_resolved(b, controller=ctrl, owner=None, router=self._router()) is True
        warns = [m for k, m in said if k == "warn"]
        assert len(warns) == 1 and "well A1" in warns[0] and "not on this PC" in warns[0], said
        assert ctrl.get_experiment().well_status_of("A1") == "imaged"

    def test_an_unreachable_root_is_named_not_connected(self, monkeypatch, tmp_path):
        from raman.app import open_target
        ctrl, _calls = self._ctrl(monkeypatch)
        said = self._said(monkeypatch)
        b = self._exp(tmp_path, "B")
        monkeypatch.setattr(open_target, "is_network", lambda _p: True)
        monkeypatch.setattr(open_target, "reachability", lambda _p: "not-connected")
        monkeypatch.setattr(open_target, "root_of", lambda _p: r"\\server\share" + os.sep)
        assert ne._open_resolved(b, controller=ctrl, owner=None, router=self._router()) is False
        assert said and "is not connected" in said[0][1], said
        assert ctrl.experiment_folder() is None

    def test_opening_changes_no_file_but_the_index_and_views(self, monkeypatch, tmp_path):
        """Herb's definition of 'opens without being modified': no bundle, image or data file is touched;
        experiment.json and the derived views/*.npz records may be refreshed; no file appears or goes."""
        import hashlib
        import zipfile
        from raman.session import experiment_store as _store
        b = self._exp(tmp_path, "B")
        exp = _store.load_experiment(b)
        h = exp.ensure_well("A1")
        h.bundle_path = _store.bundle_path_for(exp, "A1")
        with zipfile.ZipFile(h.bundle_path, "w") as z:
            z.writestr("manifest.json", "{}")
        _store.write_index(exp)

        def _files():
            out = {}
            for root, _d, names in os.walk(b):
                for n in names:
                    p = os.path.join(root, n)
                    with open(p, "rb") as fh:
                        out[os.path.relpath(p, b)] = hashlib.sha256(fh.read()).hexdigest()
            return out
        before = _files()
        ctrl, _calls = self._ctrl(monkeypatch)
        assert ne._open_resolved(b, controller=ctrl, owner=None, router=self._router()) is True
        after = _files()
        assert set(after) == set(before), (sorted(before), sorted(after))
        changed = {p for p in before if before[p] != after[p]}
        allowed = {p for p in changed
                   if p == "experiment.json" or (p.startswith("views") and p.endswith(".npz"))}
        assert changed == allowed, changed


class TestOpenRecentMenu:
    """File ▸ Open Recent (Herb, 2026-10-19): the last experiments opened or made, one click each.

    On a REAL QMenu: the submenu follows the two entries and survives napari repopulating the File menu;
    each entry opens its own path through the shared open route; labels show '&' (every real path has one)
    rather than eating it as a shortcut marker; showing the menu stats none of the listed folders (one on an
    offline share would freeze it); a drive that is not connected keeps its entry, a folder that is gone is
    forgotten only if the operator says so; an experiment made by the save offer (which never passes
    through the File menu) is there the next time the menu opens; Save As records the folder it adopted.
    """

    @staticmethod
    def _menus(monkeypatch, controller=None):
        from qtpy.QtWidgets import QMenu
        _qapp()
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = QMenu()
        acts = ne._build_file_menu(menu)
        ctl = controller or types.SimpleNamespace(save_experiment_as=lambda *a, **k: None,
                                                  open_experiment=lambda *a, **k: None)
        ne._wire_experiment_file_actions(menu, None, acts, ctl)
        recent = next(a.menu() for a in menu.actions() if a.text() == ne.OPEN_RECENT_MENU)
        return menu, recent

    @staticmethod
    def _shown(recent):
        recent.aboutToShow.emit()
        return [a for a in recent.actions() if not a.isSeparator()]

    @staticmethod
    def _exp(tmp_path, name):
        folder = tmp_path / name
        folder.mkdir(parents=True)
        (folder / "experiment.json").write_text("{}")
        return str(folder)

    def test_open_recent_is_a_submenu_after_open(self, monkeypatch):
        menu, recent = self._menus(monkeypatch)
        texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        assert texts == list(ne.FILE_MENU_ENTRIES) + [ne.OPEN_RECENT_MENU] == [
            "New Experiment", "Save As", "Open Experiment", "Open Recent"], texts
        assert recent is not None

    def test_new_experiment_has_no_shortcut(self, monkeypatch):
        """napari 0.7 binds Ctrl+N to its own New Image from Clipboard, so New Experiment ships without one
        (spec 2026-10-20 §3.1: if it collides, ship without)."""
        menu, _recent = self._menus(monkeypatch)
        act = next(a for a in menu.actions() if a.text() == ne.NEW_ENTRY)
        assert act.shortcut().isEmpty(), act.shortcut().toString()

    def test_it_survives_a_napari_repopulate_and_show(self, monkeypatch):
        menu, _recent = self._menus(monkeypatch)
        menu.addAction("Save Screenshot")                       # as if napari repopulated the menu
        menu.aboutToShow.emit()
        visible = [a.text() for a in menu.actions() if a.isVisible() and not a.isSeparator()]
        assert visible == list(ne.FILE_MENU_ENTRIES) + [ne.OPEN_RECENT_MENU], visible

    def test_each_entry_opens_its_own_path(self, monkeypatch, tmp_path):
        from raman.app import recent_experiments as rx
        a, b = self._exp(tmp_path, "A.rexp"), self._exp(tmp_path, "B.rexp")
        rx.record(a)
        rx.record(b)
        opened = []
        monkeypatch.setattr(ne, "_open_resolved", lambda path, **k: opened.append(path) or True)
        _menu, recent = self._menus(monkeypatch)
        entries = self._shown(recent)
        assert [e.text() for e in entries[:2]] == ["&1 B.rexp", "&2 A.rexp"]
        entries[1].trigger()
        entries[0].trigger()
        assert [os.path.normcase(p) for p in opened] == [os.path.normcase(os.path.abspath(a)),
                                                         os.path.normcase(os.path.abspath(b))], opened

    def test_an_ampersand_is_shown_not_eaten(self, monkeypatch, tmp_path):
        from raman.app import recent_experiments as rx
        rx.record(self._exp(tmp_path, "a & b.rexp"))
        _menu, recent = self._menus(monkeypatch)
        first = self._shown(recent)[0]
        assert first.text() == "&1 a && b.rexp", first.text()
        assert first.toolTip().endswith("a & b.rexp"), first.toolTip()

    def test_an_empty_list_says_so(self, monkeypatch):
        _menu, recent = self._menus(monkeypatch)
        shown = self._shown(recent)
        assert [a.text() for a in shown] == ["(No Recent Experiments)"]
        assert not shown[0].isEnabled()

    def test_clear_list_empties_it(self, monkeypatch, tmp_path):
        from raman.app import recent_experiments as rx
        rx.record(self._exp(tmp_path, "A.rexp"))
        _menu, recent = self._menus(monkeypatch)
        clear = next(a for a in self._shown(recent) if a.text() == "Clear List")
        clear.trigger()
        assert rx.entries() == []

    def test_showing_the_menu_touches_no_disk(self, monkeypatch, tmp_path):
        """An entry on an offline share must not be stat'ed to draw the menu: one stat took 21 s."""
        import os as _os
        from raman.app import recent_experiments as rx
        # Built under tmp_path, so the label is "Far.rexp" on every OS (a UNC spelling is one opaque name
        # on Linux); the guard matches the folder name, which nothing else here contains.
        offline = os.path.join(str(tmp_path), "offline-host", "share", "Far.rexp")
        rx.record(self._exp(tmp_path, "Near.rexp"))
        rx.record(offline)
        real = {n: getattr(_os.path, n) for n in ("exists", "isdir", "isfile")}

        def _guard(name):
            def _check(p, *a, **k):
                assert "offline-host" not in str(p), f"the menu touched {p} with os.path.{name}"
                return real[name](p, *a, **k)
            return _check
        _menu, recent = self._menus(monkeypatch)
        for n in real:
            monkeypatch.setattr(_os.path, n, _guard(n))
        texts = [a.text() for a in self._shown(recent)]
        assert texts[0] == "&1 Far.rexp", texts

    def test_an_unreachable_entry_is_kept_and_named(self, monkeypatch, tmp_path):
        from raman.app import dialogs, open_target
        from raman.app import recent_experiments as rx
        far = str(tmp_path / "unplugged" / "Far.rexp")
        rx.record(far)
        said = []
        monkeypatch.setattr(dialogs, "warn", lambda _o, msg: said.append(msg))
        monkeypatch.setattr(open_target, "is_network", lambda _p: True)
        monkeypatch.setattr(open_target, "reachability", lambda _p: "not-connected")
        monkeypatch.setattr(open_target, "root_of", lambda _p: "E:\\")
        _menu, recent = self._menus(monkeypatch)
        self._shown(recent)[0].trigger()
        assert said and "is not connected" in said[0], said
        assert [os.path.normcase(p) for p in rx.entries()] == [os.path.normcase(os.path.abspath(far))]

    def test_a_gone_entry_is_removed_only_on_yes(self, monkeypatch, tmp_path):
        from raman.app import dialogs
        from raman.app import recent_experiments as rx
        moved = str(tmp_path / "Moved.rexp")                     # never made: gone, on a drive that is here
        rx.record(moved)
        answers = [False, True]
        asked, kwargs = [], []
        monkeypatch.setattr(dialogs, "confirm",
                            lambda _o, text, **k: (asked.append(text), kwargs.append(k), answers.pop(0))[2])
        _menu, recent = self._menus(monkeypatch)
        self._shown(recent)[0].trigger()
        assert len(rx.entries()) == 1, "an entry was dropped without asking"
        self._shown(recent)[0].trigger()
        assert rx.entries() == []
        assert "Moved.rexp" in asked[0] and "Remove it from Open Recent" in asked[0], asked
        assert kwargs[0].get("default_no") is True, "forgetting an experiment must not be the default"

    def test_an_experiment_made_by_the_save_offer_appears_next_time_the_menu_opens(self, monkeypatch,
                                                                                 tmp_path):
        made = self._exp(tmp_path, "Made By The Offer.rexp")
        ctl = types.SimpleNamespace(save_experiment_as=lambda *a, **k: None,
                                    open_experiment=lambda *a, **k: None,
                                    experiment_folder=lambda: made)
        _menu, recent = self._menus(monkeypatch, controller=ctl)
        assert self._shown(recent)[0].text() == "&1 Made By The Offer.rexp"

    def test_save_as_records_the_adopted_folder(self, monkeypatch, tmp_path):
        from raman.app import dialogs
        from raman.app import recent_experiments as rx
        ctrl, _calls = _cold_start_controller(monkeypatch)
        dest = str(tmp_path / "Saved.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        TestSaveAsRoundTrip._menu(monkeypatch, ctrl)["Save As"].handler()
        assert [os.path.normcase(p) for p in rx.entries()] == [os.path.normcase(os.path.abspath(dest))]



def test_an_open_recent_entry_on_an_unplugged_local_drive_is_kept_and_named(monkeypatch, tmp_path):
    """Herb's E: is a USB disk, which Windows reports as a FIXED drive, not a network one. Unplugged, its
    entries must read "not connected" and stay — never "no longer at …, remove it?" (final review)."""
    from raman.app import dialogs, open_target
    from raman.app import recent_experiments as rx
    far = str(tmp_path / "unplugged" / "Far.rexp")
    rx.record(far)
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda _o, msg: said.append(msg))
    monkeypatch.setattr(dialogs, "confirm",
                        lambda *a, **k: pytest.fail("offered to forget an experiment on an unplugged drive"))
    monkeypatch.setattr(open_target, "root_of", lambda _p: str(tmp_path / "no such drive"))
    assert not open_target.is_network(far), "control: a local path"
    _menu, recent = TestOpenRecentMenu._menus(monkeypatch)
    TestOpenRecentMenu._shown(recent)[0].trigger()
    assert said and "is not connected" in said[0], said
    assert [os.path.normcase(p) for p in rx.entries()] == [os.path.normcase(os.path.abspath(far))]


class TestStartNewExperiment:
    """File ▸ New Experiment's route, ``_start_new_experiment`` (Herb, 2026-10-20; spec §3.2).

    Herb: "When a user starts a new experiment … the currently open one should be saved and closed." Saved
    work closes without a question; work never named is offered a name; modified work is asked about; the new
    experiment is named right away and its empty plate shown. A Cancel anywhere leaves everything as it was,
    because nothing is closed until the new folder exists. Built on TestOpenResolved's real controller over a
    real AppState; every box is answered here, never left to a real modal."""

    _ctrl = staticmethod(TestOpenResolved._ctrl)
    _exp = staticmethod(TestOpenResolved._exp)
    _said = staticmethod(TestOpenResolved._said)
    _same = staticmethod(TestOpenResolved._same)

    @staticmethod
    def _names(monkeypatch, *paths, order=None):
        """``dialogs.get_save_file`` answers ``paths`` in turn (then "", a Cancel) and records each title."""
        from raman.app import dialogs
        titles, queue = [], [str(p) for p in paths]

        def _save(_owner, title, *, start_dir="", name="", filt=""):
            titles.append(title)
            if order is not None:
                order.append("name")
            return queue.pop(0) if queue else ""
        monkeypatch.setattr(dialogs, "get_save_file", _save)
        return titles

    @staticmethod
    def _never_named_answer(monkeypatch, answer=None):
        """``dialogs.save_discard_cancel`` gives ``answer`` and records (text, save_label, discard_label);
        with no answer, being asked at all fails the test."""
        from raman.app import dialogs
        asked = []

        def _box(_owner, text, *, save_label="", discard_label=""):
            asked.append((text, save_label, discard_label))
            if answer is None:
                pytest.fail(f"asked about never-named work: {text}")
            return answer
        monkeypatch.setattr(dialogs, "save_discard_cancel", _box)
        return asked

    @staticmethod
    def _no_modified_question(monkeypatch):
        from raman.app import well_swap
        monkeypatch.setattr(well_swap, "keep_unsaved_work_before_a_new_experiment",
                            lambda *a, **k: pytest.fail("asked about modified work that is not there"))

    @staticmethod
    def _image():
        import numpy as np
        return np.ones((4, 4), dtype=np.float32)

    @staticmethod
    def _new(ctrl):
        return ne._start_new_experiment(controller=ctrl, owner=None, router=TestOpenResolved._router())

    @staticmethod
    def _norms(paths):
        return [os.path.normcase(os.path.abspath(str(p))) for p in paths]

    # ---- the basic route --------------------------------------------------------------------------------

    def test_with_nothing_on_screen_only_the_name_is_asked_and_the_empty_plate_shown(self, monkeypatch, tmp_path):
        from raman.app import recent_experiments as rx
        from raman.session import experiment_store as store
        ctrl, calls = self._ctrl(monkeypatch)
        said = self._said(monkeypatch)
        self._never_named_answer(monkeypatch)
        self._no_modified_question(monkeypatch)
        titles = self._names(monkeypatch, tmp_path / "New")
        assert self._new(ctrl) is True
        new = tmp_path / "New.rexp"
        assert titles == ["New Experiment"]
        assert calls["routed"][-1] == "Experiment"
        assert self._same(ctrl.experiment_folder(), new)
        exp = store.load_experiment(str(new))
        assert not exp.wells and exp.plate_meta == {}
        assert self._same(rx.entries()[0], new) and self._same(rx.last_folder(), tmp_path)
        assert said == []

    def test_a_saved_experiment_closes_without_a_question(self, monkeypatch, tmp_path):
        import pathlib
        from raman.app import recent_experiments as rx
        ctrl, _calls = self._ctrl(monkeypatch)
        self._said(monkeypatch)
        self._never_named_answer(monkeypatch)
        self._no_modified_question(monkeypatch)
        a = self._exp(tmp_path, "A")
        ctrl.open_experiment(a)
        ctrl.targeting_window._state["bf_img"] = self._image()        # on screen, and saved
        index = pathlib.Path(a, "experiment.json")
        before = index.read_bytes()
        self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is True
        assert index.read_bytes() == before
        assert self._norms(rx.entries()) == self._norms([tmp_path / "N.rexp", a])

    # ---- modified work ----------------------------------------------------------------------------------

    def _modified(self, monkeypatch, tmp_path, answer):
        from raman.app import well_swap
        ctrl, _calls = self._ctrl(monkeypatch)
        a = self._exp(tmp_path, "A")
        ctrl.open_experiment(a)
        st = ctrl.targeting_window._state
        img = self._image()
        st["bf_img"], st["bf_path"], st["_dirty"] = img, str(tmp_path / "a5.tif"), True
        asked = []
        monkeypatch.setattr(well_swap, "keep_unsaved_work_before_a_new_experiment",
                            lambda w, **k: (asked.append(k), answer)[1])
        return ctrl, st, img, a, asked

    def test_modified_work_is_asked_with_the_new_experiment_question(self, monkeypatch, tmp_path):
        self._said(monkeypatch)
        ctrl, _st, _img, _a, asked = self._modified(monkeypatch, tmp_path, False)
        self._names(monkeypatch)
        self._new(ctrl)
        assert len(asked) == 1, asked
        assert asked[0]["waiting_label"] == "Saving a5.tif before starting the new experiment…", asked

    def test_cancel_at_the_question_changes_nothing(self, monkeypatch, tmp_path):
        self._said(monkeypatch)
        ctrl, st, img, a, _asked = self._modified(monkeypatch, tmp_path, False)
        titles = self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is False
        assert titles == []
        assert self._same(ctrl.experiment_folder(), a)
        assert st["bf_img"] is img and st["_dirty"] is True

    def test_cancel_at_the_name_closes_nothing_and_discards_nothing(self, monkeypatch, tmp_path):
        self._said(monkeypatch)
        ctrl, st, img, a, _asked = self._modified(monkeypatch, tmp_path, True)      # Discard, then...
        titles = self._names(monkeypatch)                                           # ...Cancel at the name
        assert self._new(ctrl) is False
        assert titles == ["New Experiment"]
        assert self._same(ctrl.experiment_folder(), a)
        assert st["bf_img"] is img and st["_dirty"] is True

    def test_a_cancelled_save_wait_closes_nothing(self, monkeypatch, tmp_path):
        from raman.app import well_swap
        said = self._said(monkeypatch)
        ctrl, st, img, a, asked = self._modified(monkeypatch, tmp_path, True)
        st["_saving"] = True
        monkeypatch.setattr(well_swap, "wait_until_saved", lambda *x, **k: False)    # Cancel pressed
        titles = self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is False
        assert titles == [] and asked == [] and said == []
        assert self._same(ctrl.experiment_folder(), a) and st["bf_img"] is img

    # ---- refusals ---------------------------------------------------------------------------------------

    @pytest.mark.parametrize("which", ["another", "the open one"])
    def test_a_folder_that_holds_an_experiment_is_refused_before_anything_closes(self, monkeypatch, tmp_path,
                                                                                 which):
        said = self._said(monkeypatch)
        self._no_modified_question(monkeypatch)
        ctrl, _calls = self._ctrl(monkeypatch)
        a, b = self._exp(tmp_path, "A"), self._exp(tmp_path, "B")
        ctrl.open_experiment(a)
        st = ctrl.targeting_window._state
        img = self._image()
        st["bf_img"] = img
        self._names(monkeypatch, b if which == "another" else a)
        assert self._new(ctrl) is False
        assert said and said[0][0] == "error" and "already contains an experiment" in said[0][1], said
        assert self._same(ctrl.experiment_folder(), a) and st["bf_img"] is img

    @pytest.mark.parametrize("job", ["cells", "nuclei", "band-build", "debris_filter", "find_wells", "gif"])
    def test_a_running_job_is_refused_by_name(self, monkeypatch, tmp_path, job):
        from raman.app import work_on_screen
        from raman.core import qt_worker
        said = self._said(monkeypatch)
        ctrl, _calls = self._ctrl(monkeypatch)
        if job == "cells":
            ctrl.targeting_window._segmentation_in_flight = lambda: True
            expected = "segmentation is still running"
        elif job == "nuclei":
            ctrl.targeting_window._state["_nuc_seg_running"] = True
            expected = "Segment Nuclei"
        elif job == "gif":
            monkeypatch.setattr(qt_worker, "_LIVE", [types.SimpleNamespace(name="perp-gif-save", cancelled=False)])
            expected = "Saving a t-SNE animation"
        else:
            monkeypatch.setitem(qt_worker._GROUPS, job, types.SimpleNamespace(
                name=job, cancelled=False, is_alive=lambda: True, cancel=lambda: None))
            if job == "band-build":
                ctrl.explore_window._build_busy = {"on": True}          # how a live build looks
            expected = dict(work_on_screen.JOB_GROUPS)[job]
        titles = self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is False
        assert said and said[0][0] == "warn" and expected in said[0][1], said
        assert titles == [] and ctrl.experiment_folder() is None

    def test_a_save_in_flight_is_waited_for_before_anything_is_asked(self, monkeypatch, tmp_path):
        from raman.app import well_swap
        self._said(monkeypatch)
        ctrl, _calls = self._ctrl(monkeypatch)
        st = ctrl.targeting_window._state
        st["_saving"] = True
        order = []
        monkeypatch.setattr(well_swap, "wait_until_saved",
                            lambda w, label, **k: (order.append("wait"), st.__setitem__("_saving", False),
                                                   True)[2])
        self._names(monkeypatch, tmp_path / "N", order=order)
        assert self._new(ctrl) is True
        assert order == ["wait", "name"]

    @pytest.mark.parametrize("lands", ["cells", "a save", "nuclei"])
    def test_work_that_lands_while_naming_closes_nothing(self, monkeypatch, tmp_path, lands):
        from raman.app import dialogs
        said = self._said(monkeypatch)
        self._no_modified_question(monkeypatch)
        ctrl, _calls = self._ctrl(monkeypatch)
        a = self._exp(tmp_path, "A")
        ctrl.open_experiment(a)
        st = ctrl.targeting_window._state
        new = tmp_path / "N.rexp"

        def _save(*_a, **_k):
            if lands == "cells":
                st["mosaic_cells"] = [{"id": 1, "x": 1.0, "y": 1.0}]
            elif lands == "a save":
                st["_saving"] = True
            else:
                st["_nuc_seg_running"] = True
            return str(new)
        monkeypatch.setattr(dialogs, "get_save_file", _save)
        assert self._new(ctrl) is False
        assert said and said[-1][0] == "warn" and "nothing was closed" in said[-1][1], said
        assert not new.exists()
        assert self._same(ctrl.experiment_folder(), a)

    # ---- an index write that failed (final review, 2026-10-20) ------------------------------------------

    def _failed_index(self, monkeypatch, tmp_path, failures):
        """A open with a typed plate parameter whose index write failed ``failures`` times (None: always) —
        the title reads NOT SAVED and the in-memory experiment is the only copy of the change."""
        from raman.session import experiment_store as store
        ctrl, _calls = self._ctrl(monkeypatch)
        a = self._exp(tmp_path, "A")
        ctrl.open_experiment(a)
        real = store.write_index
        left = [failures]

        def _flaky(exp, *args, **kw):
            if self._same(getattr(exp, "folder", "") or "", a) and (left[0] is None or left[0] > 0):
                if left[0] is not None:
                    left[0] -= 1
                raise OSError("device not ready")
            return real(exp, *args, **kw)
        monkeypatch.setattr(store, "write_index", _flaky)
        ctrl.get_experiment().plate_meta["cell_type"] = "HeLa"
        assert ctrl.save_experiment()["saved"] is False, "control: the edit's index write failed"
        assert ctrl.targeting_window._state["experiment_saved"] is False
        return ctrl, a

    def test_an_index_that_failed_to_save_is_written_before_the_close(self, monkeypatch, tmp_path):
        from raman.app import dialogs
        from raman.session import experiment_store as store
        self._said(monkeypatch)
        ctrl, a = self._failed_index(monkeypatch, tmp_path, failures=1)       # the drive is back
        monkeypatch.setattr(dialogs, "confirm", lambda *x, **k: pytest.fail("asked although the retry saved it"))
        self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is True
        assert store.load_experiment(a).plate_meta.get("cell_type") == "HeLa", "the typed parameter was lost"

    def test_an_index_that_still_cannot_be_saved_is_asked_about(self, monkeypatch, tmp_path):
        from raman.app import dialogs
        self._said(monkeypatch)
        ctrl, a = self._failed_index(monkeypatch, tmp_path, failures=None)    # the drive stays gone
        asked = []
        monkeypatch.setattr(dialogs, "confirm",
                            lambda _o, text, **k: (asked.append((text, k)), False)[1])        # Cancel
        titles = self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is False
        assert len(asked) == 1 and "device not ready" in asked[0][0] and "discard" in asked[0][0], asked
        assert asked[0][1].get("destructive", True) is not False
        assert titles == [] and self._same(ctrl.experiment_folder(), a)
        assert ctrl.get_experiment().plate_meta.get("cell_type") == "HeLa"
        monkeypatch.setattr(dialogs, "confirm", lambda *x, **k: True)                       # Discard
        assert self._new(ctrl) is True
        assert self._same(ctrl.experiment_folder(), tmp_path / "N.rexp")

    # ---- never-named work -------------------------------------------------------------------------------

    def _never_named_image(self, monkeypatch, tmp_path):
        ctrl, _calls = self._ctrl(monkeypatch)
        st = ctrl.targeting_window._state
        img = self._image()
        st["bf_img"], st["bf_path"], st["_dirty"] = img, str(tmp_path / "well.tif"), True
        return ctrl, st, img

    @staticmethod
    def _typed_parameters(ctrl, st):
        from raman.session import experiment as exp_mod
        exp = ctrl.get_experiment()
        exp.plate_meta = {"cell_type": "HeLa"}
        st["experiment_meta"] = exp_mod.experiment_meta_dict(exp)

    def test_a_never_named_image_offers_to_save_it_as_an_experiment(self, monkeypatch, tmp_path):
        self._said(monkeypatch)
        ctrl, st, img = self._never_named_image(monkeypatch, tmp_path)
        asked = self._never_named_answer(monkeypatch, "cancel")
        titles = self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is False
        text, save_label, discard_label = asked[0]
        assert (save_label, discard_label) == ("Save It as an Experiment…", "Discard It")
        assert "“well.tif”" in text and "not in an experiment yet" in text, text
        assert titles == [] and st["bf_img"] is img and ctrl.experiment_folder() is None

    def test_never_named_parameters_are_named_them(self, monkeypatch, tmp_path):
        self._said(monkeypatch)
        ctrl, _calls = self._ctrl(monkeypatch)
        st = ctrl.targeting_window._state
        self._typed_parameters(ctrl, st)
        asked = self._never_named_answer(monkeypatch, "cancel")
        self._names(monkeypatch)
        assert self._new(ctrl) is False
        text, save_label, discard_label = asked[0]
        assert (save_label, discard_label) == ("Save Them as an Experiment…", "Discard Them")
        assert text.startswith("The plate parameters you typed are not in an experiment yet."), text

    def test_saving_never_named_parameters_makes_that_experiment_then_the_blank_one(self, monkeypatch, tmp_path):
        from raman.app import recent_experiments as rx
        from raman.session import experiment_store as store
        self._said(monkeypatch)
        ctrl, _calls = self._ctrl(monkeypatch)
        st = ctrl.targeting_window._state
        self._typed_parameters(ctrl, st)
        self._never_named_answer(monkeypatch, "save")
        old, new = tmp_path / "Old.rexp", tmp_path / "New.rexp"
        titles = self._names(monkeypatch, old, new)
        assert self._new(ctrl) is True
        assert titles == ["Save experiment as", "New Experiment"]
        assert store.load_experiment(str(old)).plate_meta == {"cell_type": "HeLa"}
        assert store.load_experiment(str(new)).plate_meta == {}
        assert self._norms(rx.entries()) == self._norms([new, old])
        assert self._same(ctrl.experiment_folder(), new)
        assert "experiment_meta" not in st

    def test_discarding_never_named_work_takes_effect_only_at_the_close(self, monkeypatch, tmp_path):
        self._said(monkeypatch)
        ctrl, st, img = self._never_named_image(monkeypatch, tmp_path)
        self._never_named_answer(monkeypatch, "discard")
        self._names(monkeypatch)                                       # Cancel at the name...
        assert self._new(ctrl) is False
        assert st["bf_img"] is img, "a Discard answer is only carried out when the old work closes"
        self._names(monkeypatch, tmp_path / "N")                       # ...and this time a name
        assert self._new(ctrl) is True
        assert st.get("bf_img") is None
        assert self._same(ctrl.experiment_folder(), tmp_path / "N.rexp")

    # The image Save, with the bus. Save As's creation route reads the image from the bus's "state", so the
    # saver is published there over the SAME AppState the controller reads.
    @staticmethod
    def _bus(ctrl, st, saver):
        from raman.app import new_experiment as _new_exp
        ctrl.targeting_window._targeting_shared = {"state": st, _new_exp.SAVE_SESSION: saver}

    def test_saving_a_never_named_image_files_it_then_names_the_blank_one(self, monkeypatch, tmp_path):
        from raman.app import recent_experiments as rx
        said = self._said(monkeypatch)
        ctrl, st, _img = self._never_named_image(monkeypatch, tmp_path)

        def _saver():
            st["_session_bf_path"] = st["bf_path"]
            st["_dirty"] = False
            return "well"
        self._bus(ctrl, st, _saver)
        self._never_named_answer(monkeypatch, "save")
        old, new = tmp_path / "Old.rexp", tmp_path / "New.rexp"
        titles = self._names(monkeypatch, old, new)
        assert self._new(ctrl) is True, said
        assert titles == ["Save experiment as", "New Experiment"]
        assert self._norms(rx.entries()) == self._norms([new, old])
        assert self._same(ctrl.experiment_folder(), new)
        assert st.get("bf_img") is None

    def test_a_never_named_image_that_did_not_land_stops_new_experiment(self, monkeypatch, tmp_path):
        said = self._said(monkeypatch)
        ctrl, st, img = self._never_named_image(monkeypatch, tmp_path)
        self._bus(ctrl, st, lambda: "well")                          # pressed; the work stays unsaved
        self._never_named_answer(monkeypatch, "save")
        old = tmp_path / "Old.rexp"
        titles = self._names(monkeypatch, old, tmp_path / "New.rexp")
        assert self._new(ctrl) is False
        assert titles == ["Save experiment as"]
        assert self._same(ctrl.experiment_folder(), old), "Save As already made and opened it"
        assert st["bf_img"] is img and st["_dirty"] is True
        assert [k for k, m in said if "New Experiment was stopped" in m] == ["warn"], said

    def test_a_cancelled_wait_for_the_never_named_image_closes_nothing(self, monkeypatch, tmp_path):
        from raman.app import well_swap
        said = self._said(monkeypatch)
        ctrl, st, img = self._never_named_image(monkeypatch, tmp_path)
        self._bus(ctrl, st, lambda: (st.__setitem__("_saving", True), "well")[1])
        monkeypatch.setattr(well_swap, "wait_until_saved", lambda *x, **k: False)
        self._never_named_answer(monkeypatch, "save")
        titles = self._names(monkeypatch, tmp_path / "Old.rexp", tmp_path / "New.rexp")
        assert self._new(ctrl) is False
        assert titles == ["Save experiment as"]
        assert st["bf_img"] is img
        assert [k for k, m in said if "New Experiment was stopped" in m] == ["info"], said

    def test_an_image_that_was_saved_but_is_still_unsaved_says_it_did_not_land(self, monkeypatch, tmp_path):
        from raman.app import well_swap
        said = self._said(monkeypatch)
        ctrl, st, _img = self._never_named_image(monkeypatch, tmp_path)
        self._bus(ctrl, st, lambda: (st.__setitem__("_saving", True), "well")[1])
        monkeypatch.setattr(well_swap, "wait_until_saved",
                            lambda *x, **k: (st.__setitem__("_saving", False), True)[1])   # landed, still dirty
        self._never_named_answer(monkeypatch, "save")
        titles = self._names(monkeypatch, tmp_path / "Old.rexp", tmp_path / "New.rexp")
        assert self._new(ctrl) is False
        assert titles == ["Save experiment as"]
        assert said and said[-1][0] == "warn" and "did not land" in said[-1][1], said

    def test_parameters_saved_by_save_as_leave_nothing_to_ask(self, monkeypatch, tmp_path):
        """Typed parameters, then Save As: the dirty flag is never cleared, but there is no image and the
        index already holds the parameters, so New Experiment asks only for the name."""
        self._said(monkeypatch)
        ctrl, _calls = self._ctrl(monkeypatch)
        st = ctrl.targeting_window._state
        st._dirty_cb = lambda *_a: st.__setitem__("_dirty", True)      # as the window wires it
        self._typed_parameters(ctrl, st)
        ctrl.save_experiment_as(str(tmp_path / "A.rexp"), name="A")
        assert st["_dirty"] is True, "control: the flag outlives the cold-start Save As"
        self._no_modified_question(monkeypatch)
        self._never_named_answer(monkeypatch)
        titles = self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is True
        assert titles == ["New Experiment"]

    # ---- leftovers of the old experiment ----------------------------------------------------------------

    def test_the_old_selection_opens_nothing_in_the_new_experiment(self, monkeypatch, tmp_path):
        from raman.core.app_state import AppState
        from raman.session import session_io as _sio
        monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
        _qapp()
        self._said(monkeypatch)
        deps, calls = _experiment_controller_deps()
        deps["targeting_window"] = types.SimpleNamespace(_state=AppState(), _targeting_shared={})
        ctrl = ne._make_experiment_controller(**deps)
        st = ctrl.targeting_window._state
        ctrl.open_experiment(self._exp(tmp_path, "A"))
        ctrl.targeting_window._targeting_shared["well_filed"]("A3")
        assert st["active_well_id"] == "A3", "control: the selection reached the controller"
        self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is True
        assert ctrl.follow_selection("Targeting Setup") is True
        assert calls["opened_tw"] == 0, "the old experiment's selection opened a well in the new one"

    def test_explore_forgets_and_workers_are_quiesced(self, monkeypatch, tmp_path):
        from raman.app import well_swap
        self._said(monkeypatch)
        ctrl, _calls = self._ctrl(monkeypatch)
        done = []
        ctrl.explore_window.forget_built_data = lambda: done.append("forget")
        monkeypatch.setattr(well_swap.WellSwapDriver, "quiesce_workers", lambda self: done.append("quiesce"))
        self._names(monkeypatch, tmp_path / "N")
        assert self._new(ctrl) is True
        assert done == ["quiesce", "forget"]

    def test_an_ampersand_path_is_recorded_and_named(self, monkeypatch, tmp_path):
        from raman.app import recent_experiments as rx
        self._said(monkeypatch)
        ctrl, _calls = self._ctrl(monkeypatch)
        parent = tmp_path / "Raman & Fluorescence"
        parent.mkdir()
        self._names(monkeypatch, parent / "Day 3 & 4.rexp")
        assert self._new(ctrl) is True
        new = parent / "Day 3 & 4.rexp"
        assert os.path.normcase(rx.entries()[0]) == os.path.normcase(os.path.abspath(new))
        assert ctrl.targeting_window._state["experiment_name"] == "Day 3 & 4"
        _menu, recent = TestOpenRecentMenu._menus(monkeypatch)
        assert TestOpenRecentMenu._shown(recent)[0].text() == "&1 Day 3 && 4.rexp"
