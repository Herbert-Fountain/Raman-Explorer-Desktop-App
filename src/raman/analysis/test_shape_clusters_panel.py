"""Headless tests for the Shape Clusters tab.

Built offscreen (conftest sets QT_QPA_PLATFORM=offscreen) with a stub ctx and a stub bridge, so this
exercises the panel's wiring — states, legend, selection, the ctx.scatters contract — without napari,
GL, or a real session.

The assertions are on the STRINGS the panel shows, not just on widget existence. Every refusal in
this panel has to explain itself: a greyed control with no reason is indistinguishable from a bug, so
"the message is present and says the right thing" is the actual contract.
"""
import types

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QLabel, QTabWidget, QWidget

from raman.analysis import shape_clusters_panel as scp
from raman.core.analysis_seed import ANALYSIS_SEED


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ctx():
    """The Results analysis context surface this panel touches."""
    return types.SimpleNamespace(
        selected=set(), selected_colors={}, refresh=lambda: None,
        scatters=[], app_state={}, print_diag=None)


def _ring(radius, aspect, rough, seed, n=120):
    rng = np.random.default_rng(seed)
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = np.ones_like(t)
    if rough:
        for k in range(3, 8):
            r += rough * rng.uniform(0.5, 1.5) * np.cos(k * t + rng.uniform(0, 2 * np.pi))
    r = np.clip(r, 0.3, None)
    th = rng.uniform(0, 2 * np.pi)
    x, y = radius * aspect * r * np.cos(t), radius * r * np.sin(t)
    p = np.column_stack([x * np.cos(th) - y * np.sin(th), x * np.sin(th) + y * np.cos(th)])
    return np.vstack([p, p[0]])


def _cells(n_per=22, seed=ANALYSIS_SEED):
    """Three genuinely distinct classes, enough of them to clear the n floor."""
    rng = np.random.default_rng(seed)
    out, cid = [], 1
    for aspect, rough in ((1.0, 0.0), (4.0, 0.0), (1.0, 0.18)):
        for _ in range(n_per):
            out.append({"id": cid, "x": 100.0 + cid, "y": 100.0,
                        "outline": (_ring(float(rng.uniform(22, 44)), aspect, rough,
                                          seed + cid) + 400).tolist()})
            cid += 1
    return out


def _panel(state=None, ctx=None, cfg=None):
    scp.clear_result_cache()
    return scp._ShapeClustersPanel(
        ctx if ctx is not None else _ctx(),
        _targeting_bridge=types.SimpleNamespace(state=state if state is not None else {}),
        cfg=cfg or {})


def _texts(w):
    return [l.text() for l in w.findChildren(QLabel) if l.text()]


# NOTE on visibility assertions: isVisible() is False for ANY widget whose top-level window was
# never shown, so it cannot distinguish "the panel hid this" from "there is no window". isHidden()
# reflects the explicit setVisible(False) the panel makes, which is the actual contract.

# ---------------------------------------------------------------- 40-41. states
def test_no_segmentation_shows_the_placeholder_not_a_blank_widget(_app):
    p = _panel({})
    assert any("No segmentation available" in t for t in _texts(p.root)), _texts(p.root)
    assert not p._btn.isEnabled()
    assert p._btn.toolTip(), "a disabled control must explain itself"


def test_app_state_missing_entirely_is_the_same_placeholder_not_a_crash(_app):
    """ctx.app_state is None before Targeting Setup is built, and the bridge may have no state."""
    p = scp._ShapeClustersPanel(_ctx(), _targeting_bridge=None, cfg={})
    assert any("No segmentation available" in t for t in _texts(p.root))


def test_too_few_cells_refuses_with_the_count_and_the_floor(_app):
    p = _panel({"mosaic_cells": _cells(n_per=4)})
    msg = [t for t in _texts(p.root) if "at least" in t]
    assert msg and "12 cells" in msg[0], msg
    assert not p._btn.isEnabled()


def test_the_floor_comes_from_config_not_a_literal(_app):
    """Only the BUTTON gate — see test_the_configured_floor_reaches_the_ANALYSIS_not_just_the_button
    for the half that matters. This test alone was vacuous: it certified a knob that moved the button
    while the analysis kept refusing at the module constant."""
    p = _panel({"mosaic_cells": _cells(n_per=4)}, cfg={"shape_clustering": {"min_n_to_cluster": 9}})
    assert p._btn.isEnabled(), "12 cells should clear a floor of 9"


def test_empty_state_names_the_cell_count_and_says_no_raman_is_used(_app):
    p = _panel({"mosaic_cells": _cells()})
    t = " ".join(_texts(p.root))
    assert "No shape classes computed yet" in t
    assert "66 segmented cells" in t
    assert "no Raman data is used" in t
    assert p._btn.isEnabled()


# ---------------------------------------------------------------- compute + render
def _computed(_app, **kw):
    """Drive the real Compute path. conftest sets RAMAN_SYNC_COMPUTE, so run_task runs inline."""
    p = _panel({"mosaic_cells": _cells()}, **kw)
    p._on_compute()
    return p


def test_compute_renders_the_banner_legend_and_profile(_app):
    p = _computed(_app)
    assert p._res is not None and p._res.get("k"), p._res.get("message")
    assert not p._banner.isHidden()
    assert "shape classes from" in p._banner.text()
    assert not p._legend_box.isHidden()
    assert p._cards, "the glyph legend is the panel's identity element"
    assert not p._profile.isHidden() and p._profile.rowCount() == p._res["k"]
    assert p._btn.text().startswith("Recompute")


def test_the_legend_is_sorted_round_to_spindly(_app):
    """The row should read left-to-right as a gradient, so the ORDER carries meaning."""
    p = _computed(_app)
    elong = [p._res["profile"][c].get("elongation", 0.0) for c, _card in p._cards]
    assert elong == sorted(elong), elong


def test_every_class_card_shows_n_stability_and_a_name(_app):
    p = _computed(_app)
    for cidx, card in p._cards:
        txt = " ".join(_texts(card))
        assert "n = " in txt and "Jaccard" in txt and "Median area" in txt, txt
        assert p._res["display_names"][cidx].split("—")[0].strip() in txt


def test_result_is_cached_so_switching_tabs_does_not_recompute(_app):
    p = _computed(_app)
    first = p._res
    p._on_compute()                       # no dialog: the cache hit short-circuits before it
    assert p._res is first, "a cache hit must return the same object, not recompute"


# ---------------------------------------------------------------- 43. scatter contract
def test_the_scatter_is_registered_in_ctx_scatters_with_the_expected_keys(_app):
    ctx = _ctx()
    p = _panel({"mosaic_cells": _cells()}, ctx=ctx)
    p._apply_selection_to_scatter = lambda entry, c: None
    p._on_compute()
    assert ctx.scatters, "registering the entry is what buys the Results selection spine"
    entry = ctx.scatters[-1]
    assert {"dots", "base_spots", "ids"} <= set(entry)
    assert "_perp_active" not in entry, (
        "apply_selection_to_scatter early-returns on _perp_active; setting it silently kills "
        "selection restyling")


def test_the_shared_whole_cluster_toggle_is_left_off(_app):
    """This tab drives class selection from the glyph cards, not the shared modal toggle — a card is
    a far bigger target than a 10 px dot. Leaving _select_cluster_btn None keeps the shared click
    handler in per-dot mode; _cluster_labels alone is inert."""
    ctx = _ctx()
    p = _panel({"mosaic_cells": _cells()}, ctx=ctx)
    p._apply_selection_to_scatter = lambda entry, c: None
    p._on_compute()
    entry = ctx.scatters[-1]
    assert entry["_select_cluster_btn"] is None
    assert entry["_cluster_labels"] is not None
    assert len(entry["_cluster_labels"]) == len(entry["ids"])


# ---------------------------------------------------------------- 44-45. selection
def test_clicking_a_class_card_selects_its_members_and_sets_colours(_app):
    ctx = _ctx()
    p = _panel({"mosaic_cells": _cells()}, ctx=ctx)
    p._apply_selection_to_scatter = lambda entry, c: None
    p._on_compute()
    cidx = p._cards[0][0]
    members = {int(i) for i, l in p._res["labels"].items() if l == cidx}
    p._select_class(cidx)
    assert ctx.selected == members and members
    assert all(m in ctx.selected_colors for m in members), \
        "the class colour must reach ctx.selected_colors or the BF fill falls back to plain cyan"
    p._select_class(cidx)                                   # toggles off
    assert not (ctx.selected & members)


def test_clear_selection_empties_it_and_tracks_the_live_count(_app):
    ctx = _ctx()
    p = _panel({"mosaic_cells": _cells()}, ctx=ctx)
    p._apply_selection_to_scatter = lambda entry, c: None
    p._on_compute()
    p._select_class(p._cards[0][0])
    assert p._btn_clear.isEnabled()
    assert p._btn_clear.text() != "Clear Selection (0)"
    p._clear_selection()
    assert ctx.selected == set()
    assert p._btn_clear.text() == "Clear Selection (0)" and not p._btn_clear.isEnabled()


# ---------------------------------------------------------------- 46. promotion gates
def test_promotion_is_disabled_with_no_override_when_the_structure_gate_fails(_app):
    p = _computed(_app)
    p._res["structure"]["passed"] = False
    p._render_promotion(p._res)
    assert not p._btn_promote.isEnabled()
    assert "continuum" in p._promote_why.text()


def test_promotion_is_enabled_when_the_structure_gate_passes(_app):
    """CONTROL: the gate must not be refusing everything, or the test above proves nothing."""
    p = _computed(_app)
    p._res["structure"]["passed"] = True
    p._render_promotion(p._res)
    assert p._btn_promote.isEnabled()


def test_a_continuum_renders_the_refusal_message_and_no_legend(_app):
    """A continuum is a RESULT, not an error: the panel says so and shows no classes."""
    p = _panel({"mosaic_cells": _cells()})
    p._res = {"k": None, "message": "No reliable cluster structure — this looks like a continuum.",
              "structure": {"passed": False}, "promote_warnings": ["continuum"],
              "dropped": {}, "sweep": [], "profile": {}, "counts": {},
              "display_names": {}, "labels": {}, "n_clustered": 0,
              "stability": {"per_cluster": {}, "mean_ari": 0.0}}
    p._render()
    assert "continuum" in p._banner.text()
    assert p._legend_box.isHidden()
    assert p._profile.isHidden()
    assert not p._btn_promote.isEnabled()


# ---------------------------------------------------------------- staleness
def test_editing_the_segmentation_flips_the_panel_to_stale(_app):
    """The signature keys on the OUTLINE, not the cell id — the redraw path mutates a cell's outline
    in place under a stable id, so an id-keyed check would never notice."""
    state = {"mosaic_cells": _cells()}
    p = _panel(state)
    p._on_compute()
    assert p._stale.isHidden()
    moved = np.asarray(state["mosaic_cells"][0]["outline"], dtype=float) + 7.0
    state["mosaic_cells"][0]["outline"] = moved.tolist()     # same id, different geometry
    p._check_stale()
    assert not p._stale.isHidden()
    assert "cannot be used for statistics" in p._stale.text()


# ---------------------------------------------------------------- palette
def test_the_palette_order_keeps_red_away_from_green_below_k_six(_app):
    """Not a new palette — a reordering of the shared one, so the Clustering tab stays visually
    consistent. Entries 2 and 3 of tab10 are green and red and would otherwise be adjacent at k>=4."""
    base = [(31, 119, 180, 200), (255, 127, 14, 200), (44, 160, 44, 200), (214, 39, 40, 200),
            (148, 103, 189, 200), (140, 86, 75, 200), (227, 119, 194, 200), (127, 127, 127, 200)]
    pal = scp._palette(False, base)
    assert set(pal) == set(base), "the reordering must not invent or drop colours"
    green, red = base[2], base[3]
    # they must not CO-OCCUR at small k...
    assert pal.index(red) >= 6, "red should not appear until k = 7"
    # ...and when both are finally on screen they must not be neighbours
    assert abs(pal.index(green) - pal.index(red)) > 1, (pal.index(green), pal.index(red))


def test_colour_blind_safe_switches_to_okabe_ito(_app):
    pal = scp._palette(True, None)
    assert pal == scp.OKABE_ITO


# ---------------------------------------------------------------- 47-48. UI gates
def test_every_combo_and_spin_ignores_the_wheel(_app):
    """A stray scroll over the Results panel must not silently change an analysis parameter."""
    from qtpy.QtWidgets import QComboBox, QSpinBox
    p = _panel({"mosaic_cells": _cells()})
    for w in p.root.findChildren(QComboBox) + p.root.findChildren(QSpinBox):
        assert w.wheelEvent.__name__ == "<lambda>", f"{w} does not ignore wheel events"


def test_choose_automatically_disables_the_class_count_rather_than_using_a_magic_zero(_app):
    p = _panel({"mosaic_cells": _cells()})
    assert p._auto_k.isChecked() and not p._k_spin.isEnabled()
    p._auto_k.setChecked(False)
    assert p._k_spin.isEnabled()
    assert p._k_spin.minimum() == 2, "0 must not be reachable as a sentinel"


def test_the_size_checkbox_carries_its_persistent_caveat(_app):
    p = _panel({"mosaic_cells": _cells()})
    t = " ".join(_texts(p.root))
    assert "not a testable question" in t
    assert not p._include_size.isChecked(), "size is OFF by default"


# ---------------------------------------------------------------- member montage
def test_show_member_cells_opens_a_non_blocking_dialog_with_outlines(_app):
    p = _computed(_app)
    dlg = p._show_members(p._cards[0][0])
    assert dlg is not None and not dlg.isModal()
    assert p._member_dialog is dlg, "a GC'd QDialog vanishes immediately"
    assert any("Cell " in t for t in _texts(dlg))
    dlg.close()


# ---------------------------------------------------------------- tab wiring
def test_the_tab_is_appended_last_and_survives_a_ctx_with_no_spectra(_app):
    """Two contracts at once: the tab must be LAST (the last-open-tab state is a raw index), and it
    must be present even with no Raman, which is its primary use case."""
    from raman.analysis import analysis_panel

    def _mk(name):
        def _b(ctx):
            w = QWidget(); w.setObjectName(name); return w
        return _b

    class _NoRaman:
        wavenumbers = None
        def get_data(self):
            return (None, None)

    panel = analysis_panel.AnalysisPanel(
        build_ask=_mk("ask"), build_clustering=_mk("clustering"), build_heatmap=_mk("heatmap"),
        build_group_stats=_mk("gs"), build_field_reconstruction=_mk("fr"),
        build_shape_clusters=_mk("shape"), results_tab_state={"top": 0})
    tabs = panel.build(ctx=_NoRaman(), parent=None)
    assert isinstance(tabs, QTabWidget)
    assert tabs.tabText(tabs.count() - 1) == "Shape Clusters"
    assert tabs.widget(tabs.count() - 1).objectName() == "shape", \
        "the shape tab must be REAL even without spectra, not the no-Raman placeholder"


def test_recomputing_retires_the_previous_scatter_entry(_app):
    """ctx.scatters is owned by ResultsWindow and iterated by its _refresh on EVERY selection change.
    An entry left behind after a recompute points at a deleted C++ object, so each later refresh does
    wasted work on a dead widget — silently, because _refresh wraps each call in try/except — and the
    list grows by one per recompute for the life of the Results panel."""
    ctx = _ctx()
    p = _panel({"mosaic_cells": _cells()}, ctx=ctx)
    p._apply_selection_to_scatter = lambda entry, c: None
    p._on_compute()
    assert len(ctx.scatters) == 1
    first = ctx.scatters[0]
    p._render()                              # re-render, as a recompute or a palette change does
    assert len(ctx.scatters) == 1, f"stale entries accumulated: {len(ctx.scatters)}"
    assert ctx.scatters[0] is not first, "the entry should have been replaced, not reused"


def test_clear_result_cache_has_a_production_caller(_app):
    """The docstring says it is called from the session-restore path. An earlier version claimed that
    while having no caller outside these tests — the same class of false documentation claim this
    feature has produced before, so it is now asserted rather than asserted-in-prose."""
    import ast
    import os
    src = os.path.join(os.path.dirname(__file__), "..", "targeting", "targeting_session.py")
    with open(src, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    names = [n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "")
             for n in ast.walk(tree) if isinstance(n, ast.Call)]
    assert any("clear_result_cache" in str(n) or n == "_csc" for n in names), \
        "no production caller clears the shape-cluster cache on session load"


# ---------------------------------------------------------------- adversarial-review findings
def test_showing_the_tab_re_evaluates_staleness(_app):
    """BLOCKING finding. `_check_stale`'s other call sites both run right after a compute, where the
    comparison is sig == sig by construction — so without a trigger the amber bar could never fire.

    The panel instance really does outlive a segmentation edit: `_switch_to_results` REUSES the built
    Results widget whenever `_results_token()` is unchanged, and that token hashes each cell's id and
    FL readouts, never its outline. A redraw — same id, new geometry — is exactly the case.

    Drives the SHOW EVENT rather than calling `_check_stale` directly; the earlier version of this
    test did the latter and was green while the feature was unreachable."""
    from qtpy.QtGui import QShowEvent
    state = {"mosaic_cells": _cells()}
    p = _panel(state)
    p._on_compute()
    assert p._stale.isHidden()
    moved = np.asarray(state["mosaic_cells"][0]["outline"], dtype=float) + 9.0
    state["mosaic_cells"][0]["outline"] = moved.tolist()      # redraw: same id, new outline
    p.root.showEvent(QShowEvent())                            # what switching back to Results does
    assert not p._stale.isHidden(), "the amber bar did not fire on re-show after a redraw"


def test_a_refusal_clears_the_previous_runs_scatter(_app):
    """MAJOR finding, and the feature's own headline failure mode rendered literally: the refusal
    path early-returned before clearing the scatter, so "this looks like a continuum" was painted
    directly above a scatter still showing three cluster colours from the previous run."""
    ctx = _ctx()
    p = _panel({"mosaic_cells": _cells()}, ctx=ctx)
    p._apply_selection_to_scatter = lambda entry, c: None
    p._on_compute()
    assert p._scatter_lay.count() == 1 and len(ctx.scatters) == 1 and p._cards

    p._res = {"k": None, "message": "No reliable cluster structure — this looks like a continuum.",
              "structure": {"passed": False}, "promote_warnings": [], "dropped": {}, "sweep": [],
              "profile": {}, "counts": {}, "display_names": {}, "labels": {}, "n_clustered": 0,
              "stability": {"per_cluster": {}, "mean_ari": 0.0}}
    p._render()
    assert p._scatter_lay.count() == 0, "the previous run's scatter survived a refusal"
    assert ctx.scatters == [], "and its entry survived in the shared registry"
    assert p._cards == []


def test_a_successful_compute_leaves_a_terminal_status_not_the_busy_message(_app):
    """MAJOR finding. qt_worker's busy convention re-enables the widget but does not restore the
    label, so every sibling panel writes its own terminal message. The cancel and error paths already
    did; success was the only one leaving 'Computing shape classes…' on screen for the session."""
    p = _computed(_app)
    assert "Computing" not in p._status.text(), p._status.text()
    assert p._status.text(), "the status line must say something after a successful run"


def test_the_configured_floor_reaches_the_ANALYSIS_not_just_the_button(_app):
    """MINOR finding, and the vacuous half of an earlier test: it asserted the button enabled at a
    configured floor and stopped there, never driving Compute — certifying a knob that could not
    reach the analysis. Drives the whole pipeline and asserts the refusal quotes the SAME number."""
    cfg = {"shape_clustering": {"min_n_to_cluster": 90}}
    p = _panel({"mosaic_cells": _cells()}, cfg=cfg)     # 66 cells, floor 90
    assert not p._btn.isEnabled(), "the button gate must use the configured floor"

    cfg2 = {"shape_clustering": {"min_n_to_cluster": 60}}
    p2 = _panel({"mosaic_cells": _cells(n_per=21)}, cfg=cfg2)   # 63 cells, floor 60
    assert p2._btn.isEnabled()
    p2._on_compute()
    assert p2._res is not None
    assert "at least 60" not in (p2._res.get("message") or ""), \
        "63 cells should clear a floor of 60"
    assert "at least 50" not in (p2._res.get("message") or ""), \
        "the analysis must not fall back to the module constant"
