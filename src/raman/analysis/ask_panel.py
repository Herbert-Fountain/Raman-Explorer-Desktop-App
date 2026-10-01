"""ask_panel.py — the Results/Analysis "Ask" tab (plain-language Compare/Correlate/Nuc-vs-Cyt front-end), extracted from napari_explorer.main()'s _build_ask_widget (roadmap E13 stage B — the single largest builder), then class-wrapped into the _AskPanel controller (panel class-wrap refactor). Each of the 10 nested closures (_group_counts, _on_template, _gs_corr_sig, _ask_variable_values, _ask_run_compare/correlate/nuc_cyt, _run, _ask_save, _ask_refresh) is a method whose body is byte-for-byte the original closure, preceded by a capture-binding preamble that re-binds its free vars as same-named locals from self (X = self.X) — so no body moved. Injected deps + ctx (_explore_source, _targeting_bridge, _targeting_shared, cfg, _label_css, _draw_diff_on, _gs_sig_mask) are stored on self in __init__; the ~24 captured assembly-locals (the plot/combo/spin/button/label widgets, the local imports group_stats as _gsx + QApplication, and the shared _last payload dict) are stored on self at their creation site inside _build, so methods and assembly share the SAME objects (critical for _last, which _ask_run_* writes and _ask_save reads). build_ask_widget is now a thin factory (returns _AskPanel(...).root) so main()'s _build_ask_widget delegator and the AnalysisPanel injection are unchanged.

EXCEPTION to "byte-for-byte", 2026-07-22: the two Nuclear-vs-Cytoplasm handlers (_ask_run_nuc_cyt and
_ask_run_nuc_cyt_equiv) were rewritten. Their shared data preparation — reconstructing each acquired
point's position, labelling it against the nucleus mask, and pairing the per-cell differences — moved
out of the two bodies into _nuc_cyt_inputs (a main-thread snapshot of live state) plus
nucleus_confound.prepare_region_comparison (pure, run on the worker with the statistical test, because
it costs ~10 s on a real well). prepare_region_comparison also returns a CONFOUND VERDICT, and a
"blocked" verdict means the test is not run at all: on the well this was built against the template's
difference spectrum was reproduced at r = +0.9996 by a control that never loaded the mask, so what it
measured was cell centre vs cell edge. See nucleus_confound for what is measured and why refusing
beats captioning."""

from qtpy.QtCore import Qt
import pyqtgraph as pg
import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.core import qt_worker as _qw
from raman.imaging import nucleus_confound as _ncc
from raman.imaging.image_scale import measurement_scale as _mscale
from raman.analysis.group_stats_panel import stack_panel_title as _title

_logger = _get_logger("ask")

#: The one chemistry mistake the nuclear-vs-cytoplasm template invites: the
#: phosphodiester bands are the strongest nuclear signal AND cannot tell DNA from
#: RNA, so "nucleic acid up in the nucleus" is silently read as "DNA up" without it.
NUC_CYT_TEMPLATE_NOTE = (
    "The phosphodiester bands (785, 1094 cm⁻¹) do not distinguish DNA from RNA — a "
    "nucleic-acid band higher in the nucleus is not evidence that DNA specifically "
    "is higher.")


#: The confound verdict is styled by severity, not decorated: a refusal must not read like a
#: footnote. Left-bar + tint, one per verdict.
_CONFOUND_CSS = {
    "blocked": ("color:#7a1010; background:#fdf0f0; border-left:4px solid #c0392b;"
                " padding:8px 10px; font-size:12px;"),
    "warn": ("color:#6b4a00; background:#fdf8e8; border-left:4px solid #d4a017;"
             " padding:8px 10px; font-size:12px;"),
    "ok": ("color:#356135; background:#f2f8f2; border-left:4px solid #4a8a4a;"
           " padding:6px 10px; font-size:11px;"),
}


def _ncc_template_note(report):
    """The chemistry note that rides under the interpretation.

    On a clean verdict it is the template note verbatim. On a WARN it is prefixed
    with the caveats, because the interpretation block is the part of the output a
    reader is most likely to quote — a chemical reading of a comparison whose
    labelling is in doubt is exactly the sentence that must not travel alone."""
    if report is None or report.verdict == "ok":
        return NUC_CYT_TEMPLATE_NOTE
    caveats = " ".join(report.warnings)
    return ("READ WITH CAUTION — this comparison did not pass the confound check: "
            f"{caveats} The bands below are named from a difference that may not be "
            f"nuclear-vs-cytoplasmic in origin. {NUC_CYT_TEMPLATE_NOTE}")


class _AskPanel:
    def __init__(self, ctx=None, *, _explore_source, _targeting_bridge, _targeting_shared, cfg, _label_css, _draw_diff_on, _gs_sig_mask, _draw_equiv_on=None):
        self.ctx = ctx
        self._explore_source = _explore_source
        self._targeting_bridge = _targeting_bridge
        self._targeting_shared = _targeting_shared
        self.cfg = cfg
        self._label_css = _label_css
        self._draw_diff_on = _draw_diff_on
        self._draw_equiv_on = _draw_equiv_on   # equivalence (TOST) renderer; None outside the full app
        self._gs_sig_mask = _gs_sig_mask
        self.root = None
        self._build()

    def _group_counts(self, grp):
        """{name: n_cells} for the distinct named groups, sorted by name."""
        out = {}
        for _c, _L in (grp or {}).items():
            out[str(_L)] = out.get(str(_L), 0) + 1
        return out

    def _on_template(self, *_a):
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _label_css = self._label_css
        _diff_legend = self._diff_legend
        corr_combo = self.corr_combo
        crow = self.crow
        diff_plot = self.diff_plot
        eqrow = self.eqrow
        header = self.header
        korow = self.korow
        mean_plot = self.mean_plot
        means_box = self.means_box
        means_lbl = self.means_lbl
        nperm_spin = self.nperm_spin
        raw_diff_plot = self.raw_diff_plot
        quest_combo = self.quest_combo
        save_btn = self.save_btn
        status = self.status
        t_plot = self.t_plot
        raw_t_plot = self.raw_t_plot
        tmpl_combo = self.tmpl_combo
        wn_note = self.wn_note
        _mode = tmpl_combo.currentData()
        is_cmp = _mode == "compare"
        is_nuc = _mode == "nuc_cyt"
        is_corr = _mode == "correlate"
        # "Test for equivalence?" applies only to the two group-mean comparisons (Compare + Nuclear vs
        # Cytoplasm), not Correlate. The toggle is hidden (and forced to difference) for Correlate.
        equiv_capable = is_cmp or is_nuc
        quest_combo.setVisible(equiv_capable)
        is_equiv = equiv_capable and quest_combo.currentData() == "equivalence"
        # The shared count spin means PERMUTATIONS for a difference test but BOOTSTRAP RESAMPLES for the
        # equivalence (bootstrap-CI) test — relabel it so the number isn't mistaken for permutations.
        nperm_spin.setPrefix("Bootstraps=" if is_equiv else "N=")
        crow.setVisible(is_cmp)                # A/B group pickers — Compare only (either question)
        eqrow.setVisible(is_equiv)             # the equivalence-margin control
        korow.setVisible(is_corr)
        raw_diff_plot.setVisible(not is_nuc and not is_equiv)   # no raw per-point / co-primary axis
        # The studentized axes belong to the Compare DIFFERENCE test alone (see their construction).
        t_plot.setVisible(is_cmp and not is_equiv)
        raw_t_plot.setVisible(is_cmp and not is_equiv)
        # The FWER/FDR/raw dropdown selects a DIFFERENCE-test correction; it is meaningless for the
        # bootstrap-CI equivalence test, so hide it there rather than have it silently do nothing.
        corr_combo.setVisible(not is_equiv)
        # The bottom legend has INVERTED meaning for equivalence (colored = "same", not "different"),
        # so swap it to the equivalence palette in equivalence mode.
        from raman.analysis import diff_display as _dd_tmpl
        _diff_legend.setText(_dd_tmpl.equiv_legend_html() if is_equiv
                             else _dd_tmpl.legend_html())
        header.setText(""); wn_note.setText("")   # clear stale interpretation
        means_lbl.setText(""); means_box.setVisible(False)
        # A confound verdict belongs to the run that produced it; leaving a REFUSAL standing over a
        # different template would misattribute it, and leaving a PASS standing would be worse.
        self._clear_confound_note()
        # The band reading belongs to the result that produced it: a template/question switch must
        # not leave one question's chemistry sitting under another question's plots.
        from raman.analysis.group_stats_panel import clear_interpretation as _clear_interp
        _ibox = getattr(self, "interp_box", None)   # not yet built if a combo fires early
        if _ibox is not None:
            _clear_interp(_ibox, self.interp_lbl)
        # Relabel the plots + status for the active (template × question).
        if is_corr:
            _title(mean_plot, "(no group means for correlation)", _label_css)
            _title(diff_plot, "ρ preprocessed", _label_css)
            _title(raw_diff_plot, "ρ raw", _label_css)
            status.setText("Pick a variable + direction and press Run.")
        elif is_equiv:
            _pair = "nuclear vs cytoplasm" if is_nuc else "the two groups"
            _title(mean_plot, ("Region mean (nuclear/cytoplasm)" if is_nuc
                               else "Group mean ± std"), _label_css)
            _title(diff_plot, ("Δ = nuclear − cytoplasm with ±equivalence margin" if is_nuc
                               else "Δ = B − A with ±equivalence margin"), _label_css)
            status.setText(f"Set an equivalence margin, then Run to test whether {_pair} are the "
                           "SAME (not just 'no significant difference')."
                           + ("" if is_nuc else " Pick two groups first."))
        elif is_cmp:
            _title(mean_plot, "Group mean ± std", _label_css)
            _title(diff_plot, "Δ preprocessed = B − A", _label_css)
            _title(raw_diff_plot, "Δ raw = B − A", _label_css)
            status.setText("Pick two groups and press Run.")
        else:  # nuc_cyt difference
            _title(mean_plot, "Region mean (nuclear/cytoplasm)", _label_css)
            _title(diff_plot, "Δ = nuclear − cytoplasm", _label_css)
            status.setText("Press Run to compare nuclear vs cytoplasm "
                           "(needs a nucleus mask + per-point spectra).")
        # The stack carries ONE shared x-axis caption, on its bottom VISIBLE panel — and which panel
        # that is has just changed with the visibility flags above, so it is re-placed here rather
        # than pinned at construction (correlation and equivalence both hide the bottom panels).
        from raman.analysis.group_stats_panel import label_bottom_axis_of_stack as _label_stack
        _stack_order = getattr(self, "_plot_stack_order", None)   # not yet set if a combo fires early
        if _stack_order:
            _label_stack(_stack_order, "Raman Shift (cm⁻¹)", _label_css)
        save_btn.setEnabled(False)

    def _apply_eqkind(self, *_a):
        """Reconfigure the equivalence-margin spin for the selected margin kind (Cohen's d vs raw Δ):
        range/decimals/default and the tooltip. Cohen's d is a small standardized number (~0.2); raw
        Δ is a tiny absolute number in L2-residual units (the d=0.2 equivalent is ~0.001 on this data),
        so the two need very different spin configs."""
        kind = self.eqkind_combo.currentData()
        sp = self.eqmargin_spin
        sp.blockSignals(True)
        if kind == "delta":
            sp.setDecimals(5); sp.setRange(0.0001, 0.5); sp.setSingleStep(0.0005)
            sp.setValue(0.001)
            sp.setToolTip("Absolute equivalence bound in the SAME raw units as the Δ (difference) plot "
                          "(baseline-subtracted, L2-normalized residuals). Two regions are equivalent "
                          "at a wavenumber when the whole bootstrap CI stays within ±this. On typical "
                          "single-cell data a Cohen's d = 0.2 bound is ≈ 0.001. A raw bound avoids the "
                          "slight bias of standardizing by the same sample (Lakens 2018).")
        else:  # cohens_d
            sp.setDecimals(2); sp.setRange(0.01, 3.0); sp.setSingleStep(0.05)
            sp.setValue(0.20)
            sp.setToolTip("Equivalence bound as a STANDARDIZED effect size (Cohen's d = margin in "
                          "pooled/paired within-group SDs), so it self-scales to each band. There is NO "
                          "Raman-specific convention — general-stats bounds are 0.2 (strict, 'small') "
                          "and 0.5 (lenient, 'medium'). Best practice (Lakens 2017/2018): report 0.2 and "
                          "0.5 as a sensitivity pair and justify the bound from what difference is "
                          "biologically negligible, not from the label. Smaller bounds need more cells.")
        sp.blockSignals(False)

    def _drop_interpretation(self):
        """Invalidate the previous result's chemical reading.

        Called from every Run path that returns WITHOUT producing a new result — a missing input, a
        degenerate group, a worker error. The plots go stale on those paths too, but they carry no
        group names; this block prints "Higher in Stored" in bold, so a run abandoned after the
        operator re-pointed a combo would leave a named chemical claim attached to a comparison that
        was never made. Tolerant of being called before the box exists (a combo can fire during the
        build), for the same reason the template switch is."""
        from raman.analysis.group_stats_panel import clear_interpretation as _clear_interp
        box = getattr(self, "interp_box", None)
        if box is not None:
            _clear_interp(box, self.interp_lbl)

    # --- nuclear-vs-cytoplasm: snapshot, refusal, and the confound note -------------------------
    def _nuc_cyt_inputs(self):
        """Snapshot everything :func:`nucleus_confound.prepare_region_comparison` needs, on the
        MAIN thread, as plain arrays/dicts — or None after writing the reason into the status line.

        Two jobs. It is the single place both nuc-vs-cyt templates read live application state, so
        the two cannot drift apart; and it hands the worker a snapshot rather than the live
        AppState, because the prep it feeds (a per-cell sampler replay plus a 190-megapixel label
        image) takes ~10 s and must not run on the UI thread."""
        status = self.status
        save_btn = self.save_btn
        st = self._targeting_bridge.state or {}
        mask = st.get("nucleus_mask")
        if mask is None:
            status.setText("Segment nuclei first (Targeting Setup → "
                           "Segment nuclei), then Run.")
            save_btn.setEnabled(False)
            self._clear_confound_note(); self._drop_interpretation(); return None
        psp = self._explore_source.get_point_spectra() or {}
        if not psp:
            status.setText("No per-point spectra — import banded results first.")
            save_btn.setEnabled(False)
            self._clear_confound_note(); self._drop_interpretation(); return None
        art = self._explore_source.get_art() or {}
        cells = st.get("mosaic_cells") or []
        # `band_plan` is recomputed at load and its band INDEX is z0-fragile, so a stale cell->band
        # assignment is possible; the resolver treats it as a candidate and checks that the point
        # count it implies can actually have produced the spectra in hand.
        _bp = st.get("band_plan") or {}
        _br = st.get("band_results")
        return {
            "cells_by_id": {int(c["id"]): c for c in cells
                            if c.get("id") is not None and not c.get("excluded")},
            "point_spectra": psp,
            "nucleus_mask": mask,
            "wn": np.asarray(art.get("wn"), dtype=float),
            # The only assumption-free source of a point's position: the XY recorded AT
            # acquisition. Empty on wells collected before it was persisted, which is when
            # everything below matters.
            "sample_points": getattr(_br, "sample_points", None),
            "band_npts": st.get("band_npts"),
            "cell_band": _bp.get("cell_band"),
            "default_npts": st.get("points_per_cell"),
            "cell_labels": st.get("labels"),
            "point_spectra_raw": art.get("point_spectra_raw"),
            "wn_raw": art.get("wn_raw"),
            # The scale the EXPORT placed the points with. The replay's edge margin takes one
            # laser-spot diameter as a floor, so a replay without it erodes the cell's interior
            # differently and can put a point where the laser never went.
            "um_per_px": _mscale(st)[0],
        }

    def _show_nuc_cyt_points(self, positions, labels):
        """Overlay the labelled points on the Targeting Setup brightfield (cross-scope)."""
        self._targeting_bridge.show_nucleus_points(
            [(positions[k][0], positions[k][1], labels[k])
             for k in positions if k in labels])

    def _refuse_nuc_cyt(self, prep, header, status, save_btn, plots):
        """Render a REFUSED run: no plot, no result, no chemistry — only the numbers.

        Refusing rather than captioning is deliberate. A caption travels separately from the
        figure it qualifies; the only output that cannot be mistaken for a biological result is
        the one that was never drawn. The refusal is not a dead end — every measured value and the
        threshold it failed are printed, so the operator can see the whole evidence base."""
        for p in plots:
            p.clear()
            # An empty axes still carries its title. Leaving "Δ = nuclear − cytoplasm" over a blank
            # panel would caption the refusal with the very claim it refuses.
            _title(p, "Not run — see the confound check above", self._label_css)
        self.wn_note.setText("")
        save_btn.setEnabled(False)
        self._drop_interpretation()
        self._last["payload"] = None
        if prep.blocked:
            header.setText(_ncc.BLOCK_HEADLINE)
            status.setText(
                f"{prep.counts.get('n_paired_cells', 0)} cells would have been paired · "
                f"{prep.counts.get('n_nuclear_points', 0)} 'nuclear' pts · "
                f"{prep.counts.get('n_cytoplasm_points', 0)} 'cytoplasm' pts.")
        else:
            header.setText("Nuclear vs cytoplasm — not run.")
            status.setText("Not enough cells with BOTH a nuclear and a cytoplasm point "
                           f"(need ≥2; have {len(prep.cell_ids)}).")
        self._show_confound_note(prep.report)

    def _show_confound_note(self, report):
        """Print the verdict above the plots. Returns True when the caller must also mark the
        RESULT itself as confounded (a warn), so the header and the chemical reading carry it —
        one report, one place it is computed, three places it is visible."""
        lbl = getattr(self, "confound_lbl", None)
        if lbl is None:
            return report is not None and report.verdict == "warn"
        if report is None:
            lbl.setText(""); lbl.setVisible(False); return False
        lbl.setText("\n".join(_ncc.report_lines(report)))
        lbl.setStyleSheet(_CONFOUND_CSS.get(report.verdict, _CONFOUND_CSS["ok"]))
        lbl.setVisible(True)
        return report.verdict == "warn"

    def _clear_confound_note(self):
        lbl = getattr(self, "confound_lbl", None)   # not yet built if a combo fires early
        if lbl is not None:
            lbl.setText(""); lbl.setVisible(False)

    def _gs_corr_sig(self, res, corr):
        """Significant-wavenumber bool for a correlation.CorrResult under `corr`
        ('raw' -> p_raw<alpha, 'fdr' -> fdr_sig, else fwer_sig)."""
        return ((res.p_raw < res.alpha) if corr == "raw"
                else (res.fdr_sig if corr == "fdr" else res.fwer_sig))

    def _ask_variable_values(self, label):
        """Per-cell values for the chosen continuous variable, aligned to
        art['ids'] (== the Ask tab's `ids` from ctx.get_data())."""
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _explore_source = self._explore_source
        from raman.session import raman_dataset as _rds
        rd = _rds.RamanDataset.from_art(_explore_source.get_art())
        if label == "Cell Area":
            return np.asarray(rd.area, dtype=float)
        if label in ("Band A Mean", "Band B Mean"):
            bm = _explore_source.band_means()
            a, b = bm
            return np.asarray(a if label == "Band A Mean" else b, dtype=float)
        if label.startswith("Fluorescence: "):
            ch = label.split(": ", 1)[1]
            return np.asarray(rd.fl.get(ch), dtype=float)
        if label == "Storage days":
            # Per-cell days since the earliest round, keyed by the cell's OWN round_id (crit-1) —
            # never derived from the band index. A cell whose round has no dated session gets NaN and
            # is counted; spearman_perm surfaces that count as CorrResult.n_dropped rather than
            # silently dropping the row.
            from raman.core.acquisition_session import storage_days_for_ids
            _art = _explore_source.get_art() or {}
            days, _ = storage_days_for_ids(np.asarray(rd.ids), _art.get("round_id"),
                                           _explore_source.get_acquisition_sessions())
            return days
        return None

    def _ask_run_compare(self, *_a):
        # Re-fetch spectra/ids/wavenumbers FRESH each run — the dataset can be
        # replaced after this panel is built (session reload, re-segmentation,
        # or newly loaded band results reassign art['ids']/art['spectra']).
        # Using the build-time snapshot could silently pair current groups
        # against stale spectra by cell-id coincidence. (Mirrors
        # _ask_run_correlate + Group Stats' _spec_ids_wn.)
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _draw_diff_on = self._draw_diff_on
        _explore_source = self._explore_source
        _gs_sig_mask = self._gs_sig_mask
        _gsx = self._gsx
        _label_css = self._label_css
        _last = self._last
        _targeting_bridge = self._targeting_bridge
        alpha_spin = self.alpha_spin
        corr_combo = self.corr_combo
        ctx = self.ctx
        diff_plot = self.diff_plot
        groupA_combo = self.groupA_combo
        groupB_combo = self.groupB_combo
        header = self.header
        mean_plot = self.mean_plot
        means_box = self.means_box
        means_lbl = self.means_lbl
        nperm_spin = self.nperm_spin
        raw_diff_plot = self.raw_diff_plot
        t_plot = self.t_plot
        raw_t_plot = self.raw_t_plot
        run_btn = self.run_btn
        save_btn = self.save_btn
        status = self.status
        wn_note = self.wn_note
        try:
            spec_now, ids_now = ctx.get_data() if ctx is not None else (None, None)
        except Exception:
            spec_now, ids_now = None, None
        wn_now = None if ctx is None else getattr(ctx, "wavenumbers", None)
        if spec_now is None or ids_now is None or wn_now is None:
            status.setText("Load band results, then set groups in Explore.")
            self._drop_interpretation(); return
        # Re-read groups fresh so the latest Explore gating is reflected.
        grp = _explore_source.get_groups() or {}
        nameA = groupA_combo.currentData() or groupA_combo.currentText()
        nameB = groupB_combo.currentData() or groupB_combo.currentText()
        if not nameA or not nameB or str(nameA) == str(nameB):
            status.setText("Pick two DIFFERENT named groups (gate + name them "
                           "in Explore).")
            self._drop_interpretation(); return
        a_set = {int(c) for c, L in grp.items() if str(L) == str(nameA)}
        b_set = {int(c) for c, L in grp.items() if str(L) == str(nameB)}
        if not a_set or not b_set:
            status.setText("Each group needs ≥1 named cell — gate + name some "
                           "cells in Explore.")
            self._drop_interpretation(); return
        ids_arr = np.asarray(ids_now)
        in_a = np.array([int(c) in a_set for c in ids_arr])
        in_b = np.array([int(c) in b_set for c in ids_arr])
        keep = in_a | in_b
        if in_a.sum() < 1 or in_b.sum() < 1:
            status.setText("Each group needs ≥1 cell WITH spectra (check the "
                           "gate/name labels).")
            self._drop_interpretation(); return
        X = np.asarray(spec_now)[keep]; mask_b = in_b[keep]
        wn_a = np.asarray(wn_now)
        n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
        corr = corr_combo.currentData()
        run_btn.setText("Running")
        save_btn.setEnabled(False)   # stale-Save guard: a new run invalidates the previous result's Save
        # Snapshot shared state on the MAIN thread; the compute runs on a worker (no Qt, no live state).
        st = _targeting_bridge.state or {}
        br = st.get("band_results")
        _bgv = st.get("background_spectrum")

        def _compute():
            res = _gsx.permutation_test(X, mask_b, n_perm=n_perm,
                                        alpha=alpha, seed=0)
            # CO-PRIMARY raw test — truly-raw per-cell spectra for the SAME
            # cells from band_results, cropped to the identical preprocessed
            # wavenumber window. (Crop logic copied from
            # _build_group_stats_widget._run so the two paths are identical.)
            res_raw = None; raw_X = None; raw_wn = None
            if br is not None:
                # ONE pure join (coprimary.raw_coprimary_matrix) — identical to
                # Group-Stats / correlate; cropped arm is None on an empty window.
                from raman.analysis import coprimary as _cop
                _rc = _cop.raw_coprimary_matrix(br, ids_arr[keep], wn_a, _bgv)
                if _rc is not None and _rc.X is not None:
                    raw_X, raw_wn = _rc.X, _rc.wn
                    res_raw = _gsx.permutation_test(raw_X, mask_b,
                                                    n_perm=n_perm,
                                                    alpha=alpha, seed=0)
            return {"res": res, "res_raw": res_raw, "raw_wn": raw_wn}

        def _err(_e):
            run_btn.setText("Run")            # busy re-enables the button; restore its label
            status.setText(f"Error: {_e}")
            self._drop_interpretation()   # a failed run must not leave the last one's chemistry

        def _disp(_bundle):
            res = _bundle["res"]; res_raw = _bundle["res_raw"]; raw_wn = _bundle["raw_wn"]
            # Draw: mean±std (blue A / red B), then the two co-primary diff plots via
            # the shared _draw_diff_on / _gs_sig_mask helpers (no duplicated logic).
            mean_plot.clear()
            for _mask, _name, _col in ((~mask_b, str(nameA), (31, 119, 180)),
                                       (mask_b, str(nameB), (214, 39, 40))):
                m = X[_mask].mean(0); s = X[_mask].std(0)
                up = mean_plot.plot(wn_a, m + s, pen=None)
                dn = mean_plot.plot(wn_a, m - s, pen=None)
                mean_plot.addItem(pg.FillBetweenItem(up, dn, brush=(*_col, 40)))
                mean_plot.plot(wn_a, m, pen=pg.mkPen(_col, width=2), name=_name)
            # Δ carries NO threshold guides — since 2026-07-21 the threshold is on the
            # studentized |t| scale, drawn on its own axis below.
            _draw_diff_on(diff_plot, wn_a, res.delta, _gs_sig_mask(res, corr), Qt=Qt)
            _draw_diff_on(t_plot, wn_a, res.t_stat, _gs_sig_mask(res, corr),
                          fwer_threshold=(res.fwer_threshold_t if corr == "fwer"
                                          else None), Qt=Qt)
            raw_diff_plot.clear(); raw_t_plot.clear()
            if res_raw is not None and raw_wn is not None:
                _draw_diff_on(raw_diff_plot, raw_wn, res_raw.delta,
                              _gs_sig_mask(res_raw, corr), Qt=Qt)
                _draw_diff_on(raw_t_plot, raw_wn, res_raw.t_stat,
                              _gs_sig_mask(res_raw, corr),
                              fwer_threshold=(res_raw.fwer_threshold_t
                                              if corr == "fwer" else None), Qt=Qt)

            # Group-named diff-plot titles (clearer than the fixed "B − A"). These interpolate a
            # USER-TYPED name, so they are unbounded — the reason the identity is a horizontal title
            # and not a rotated axis label, which would truncate into a plausible shorter one.
            _title(diff_plot, f"Δ = {nameB} − {nameA} (×0.001)", _label_css)
            _title(t_plot, "t preprocessed", _label_css)
            _title(raw_diff_plot, f"Δ raw = {nameB} − {nameA}", _label_css)
            _title(raw_t_plot, "t raw", _label_css)

            sig = _gs_sig_mask(res, corr)
            msg = f"{nameA} vs {nameB}: Preprocessed {int(np.sum(sig))} sig"
            if res_raw is not None:
                sig_r = _gs_sig_mask(res_raw, corr)
                msg += f" · Raw {int(np.sum(sig_r))} sig"
                if raw_wn is not None and raw_wn.shape == wn_a.shape \
                        and np.allclose(raw_wn, wn_a):
                    msg += f" · agree on {int(np.sum(sig & sig_r))}"
            status.setText(msg)
            _last["payload"] = {"res": res, "res_raw": res_raw, "raw_wn": raw_wn,
                                "wn": wn_a, "corr": corr, "alpha": alpha,
                                "n_perm": n_perm, "template": "compare",
                                "group_a": str(nameA), "group_b": str(nameB)}
            # Restore the UI FIRST so a header-formatting hiccup can never leave the
            # Run button disabled. (busy already re-enabled it on this terminal callback.)
            run_btn.setText("Run")
            save_btn.setEnabled(True)

            # Plain-language header (A→B transition framing) + wavenumber-window note.
            from raman.analysis import ask_summary as _asum
            _cname = {"fwer": "Max-stat FWER", "fdr": "Permutation-FDR",
                      "raw": "Raw p"}.get(corr, corr)
            _h = _asum.compare_highlights(res.delta, sig, wn_a, res.p_raw)
            if _h is None:
                header.setText(f"From {nameA} to {nameB}: no wavenumbers reach "
                               f"significance ({_cname}, α={alpha:g}).")
            else:
                _pfl = 1.0 / (n_perm + 1)
                _ptxt = (f"p<{_pfl:.2g}" if _h["p"] <= _pfl else f"p={_h['p']:.3g}")
                _verb = "rises" if _h["rises"] else "falls"
                header.setText(
                    f"From {nameA} to {nameB}: {_h['n_sig']} wavenumbers change "
                    f"significantly ({_cname}, α={alpha:g}). Largest change at "
                    f"~{_h['wn']:.0f} cm⁻¹ — the signal {_verb} there "
                    f"(Δ={_h['delta']:+.3g}, {_ptxt}).")
            wn_note.setText(
                f"Analysis: {wn_a.min():.0f}–{wn_a.max():.0f} cm⁻¹ ({wn_a.size} points). "
                "Preprocessing crops to the informative Raman window — the region near "
                "the laser line and beyond ~3100 cm⁻¹ carries little cell signal and is "
                "dropped.")

            # "What this means" — raw (amplitude) vs preprocessed (composition), neutral.
            _sig_r2 = None; _aligned = False
            if res_raw is not None:
                _sig_r2 = _gs_sig_mask(res_raw, corr)
                _aligned = bool(raw_wn is not None and raw_wn.shape == wn_a.shape
                                and np.allclose(raw_wn, wn_a))
                _n_raw = int(np.sum(_sig_r2))
                _n_agree = int(np.sum(sig & _sig_r2)) if _aligned else 0
            else:
                _n_raw = 0; _n_agree = 0
            _rvp = _asum.raw_vs_preprocessed(int(np.sum(sig)), _n_raw, _n_agree, wn_a.size)
            _parts = [
                f"Comparing the mean spectra of {nameA} and {nameB}.",
                f"Preprocessed (baseline removed, then L2-normalized → shape / "
                f"composition, independent of overall brightness): {_rvp['n_pre']} "
                f"wavenumbers differ significantly.",
                (f"Raw (amplitude and shape): {_rvp['n_raw']}"
                 + (f"; {_rvp['n_agree']} agree." if res_raw is not None else ".")),
            ]
            if _rvp["raw_broad"]:
                _parts.append("The raw difference is broad — an overall-amplitude "
                              "difference (total signal), not band-specific; the "
                              "preprocessed result isolates the compositional bands.")
            if _h is not None:
                _parts.append(f"Largest preprocessed change: ~{_h['wn']:.0f} cm⁻¹ "
                              f"({nameA}→{nameB} the signal "
                              f"{'rises' if _h['rises'] else 'falls'} there).")
            # WHAT the significant bands are. Δ (native units) with the SAME mask the dots above are
            # coloured by; nameB is the positive direction because Δ = B − A. The raw co-primary mask
            # rides along only when the two arms are on the same axis (_aligned above), so a
            # preprocessed-only band is marked as such instead of reading like a two-arm finding.
            from raman.analysis.group_stats_panel import (fill_interpretation as _fill_interp,
                                                          interpretation_pointer as _interp_ptr)
            _cn = {"fwer": "Max-stat FWER", "fdr": "Permutation-FDR",
                   "raw": "Raw p (uncorrected)"}.get(corr, str(corr))
            _interp = _fill_interp(
                self.interp_box, self.interp_lbl, wn_a, res.delta, sig, str(nameB), str(nameA),
                arm_label="Preprocessed arm", correction_label=_cn, alpha=alpha,
                arm_note=("Read from the preprocessed Δ (baseline-corrected, L2-normalised) and its "
                          f"significance mask. Because the spectra are L2-normalised, “higher in "
                          f"{nameB}” means a larger share of that cell's total Raman signal at this "
                          "shift, not a higher absolute amount."),
                sig_raw=(_sig_r2 if (res_raw is not None and _aligned) else None))
            _p = _interp_ptr(_interp)
            if _p:
                _parts.append(_p)
            means_lbl.setText("  ".join(_parts))
            means_box.setVisible(True)

        _qw.run_task(
            _compute, on_done=_disp, on_error=_err, group="ask", name="ask-compare",
            busy=(run_btn, status,
                  f"Running {n_perm} permutations over {X.shape[1]} wavenumbers…"))

    def _ask_run_correlate(self, *_a):
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _ask_variable_values = self._ask_variable_values
        _draw_diff_on = self._draw_diff_on
        _gs_corr_sig = self._gs_corr_sig
        _label_css = self._label_css
        _last = self._last
        _targeting_bridge = self._targeting_bridge
        alpha_spin = self.alpha_spin
        corr_combo = self.corr_combo
        ctx = self.ctx
        diff_plot = self.diff_plot
        dir_combo = self.dir_combo
        header = self.header
        mean_plot = self.mean_plot
        means_box = self.means_box
        means_lbl = self.means_lbl
        nperm_spin = self.nperm_spin
        raw_diff_plot = self.raw_diff_plot
        run_btn = self.run_btn
        save_btn = self.save_btn
        status = self.status
        var_combo = self.var_combo
        wn_note = self.wn_note
        from raman.analysis import correlation as _corr
        spec, ids = ctx.get_data() if ctx is not None else (None, None)
        wn_a = np.asarray(ctx.wavenumbers) if (
            ctx is not None and ctx.wavenumbers is not None) else None
        if spec is None or wn_a is None:
            status.setText("Load band results first.")
            self._drop_interpretation(); return
        dir_map = {"increases": "increase", "decreases": "decrease",
                   "changes either way": "either"}
        d = dir_map.get(dir_combo.currentText(), "either")
        _varname = var_combo.currentText()
        xv = _ask_variable_values(_varname)
        if xv is None or np.asarray(xv).size != np.asarray(spec).shape[0]:
            status.setText("That variable has no values for these cells.")
            self._drop_interpretation(); return
        n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
        corr = corr_combo.currentData()
        run_btn.setText("Running")
        save_btn.setEnabled(False)   # stale-Save guard: a new run invalidates the previous result's Save
        # Snapshot on the MAIN thread; the compute runs on a worker (no Qt, no live state).
        _spec = np.asarray(spec)
        _ids = np.asarray(ids)
        st = _targeting_bridge.state or {}
        br = st.get("band_results")
        _bgv = st.get("background_spectrum")

        def _compute():
            res = _corr.spearman_perm(_spec, xv, direction=d,
                                      n_perm=n_perm, alpha=alpha, seed=0)
            # CO-PRIMARY raw: truly-raw band_results spectra for these cells, cropped
            # to the SAME wavenumber window as the preprocessed spectra (identical
            # searchsorted crop to _ask_run_compare / Group Stats _run).
            res_raw = None; raw_wn = None
            if br is not None:
                # ONE pure join (coprimary.raw_coprimary_matrix), still wrapped so a
                # background-length mismatch degrades the RAW arm to None rather than
                # wedging the Run button (the preprocessed result still shows).
                from raman.analysis import coprimary as _cop
                try:
                    _rc = _cop.raw_coprimary_matrix(br, _ids, wn_a, _bgv)
                    if _rc is not None and _rc.X is not None:
                        raw_wn = _rc.wn
                        res_raw = _corr.spearman_perm(_rc.X, xv, direction=d,
                                                      n_perm=n_perm, alpha=alpha,
                                                      seed=0)
                except Exception:
                    res_raw = None; raw_wn = None
            return {"res": res, "res_raw": res_raw, "raw_wn": raw_wn}

        def _err(_e):
            run_btn.setText("Run")            # busy re-enables the button; restore its label
            status.setText(f"Error: {_e}")
            self._drop_interpretation()   # a failed run must not leave the last one's chemistry

        def _disp(_bundle):
            res = _bundle["res"]; res_raw = _bundle["res_raw"]; raw_wn = _bundle["raw_wn"]
            mean_plot.clear()   # no A/B means for a correlation; top plot stays empty
            _draw_diff_on(diff_plot, wn_a, res.rho, _gs_corr_sig(res, corr),
                          fwer_threshold=(res.fwer_threshold if corr == "fwer"
                                          else None), Qt=Qt)
            _title(diff_plot, "ρ preprocessed", _label_css)
            if res_raw is not None:
                _draw_diff_on(raw_diff_plot, raw_wn, res_raw.rho,
                              _gs_corr_sig(res_raw, corr),
                              fwer_threshold=(res_raw.fwer_threshold
                                              if corr == "fwer" else None), Qt=Qt)
                _title(raw_diff_plot, "ρ raw", _label_css)
            else:
                raw_diff_plot.clear()
            _msg = (f"{_varname} vs Raman ({d}): "
                    f"{int(_gs_corr_sig(res, corr).sum())} sig (n={res.n})")
            # Cells dropped for a non-finite variable or spectrum. For "Storage days" that is
            # literally the missing-timestamp count (a round with no operator-confirmed date), which
            # must never be invisible: silently dropping those rows would quietly narrow the question
            # from "does storage matter" to "does storage matter among the cells we happened to date".
            if getattr(res, "n_dropped", 0):
                _msg += f" · {int(res.n_dropped)} cell(s) dropped (no value)"
            if res_raw is not None:
                _msg += (f" · Raw: {int(_gs_corr_sig(res_raw, corr).sum())} sig "
                         f"(n={res_raw.n})")
                # spearman_perm drops non-finite rows independently for the raw vs
                # preprocessed spectra; if a preprocessing step introduced a NaN in
                # one but not the other the co-primary counts are over different
                # cells — surface that rather than compare them silently.
                if res_raw.n != res.n:
                    _msg += " · ⚠ raw/preprocessed used different cell counts"
            status.setText(_msg)
            _last["payload"] = {"template": "correlate",
                                "variable": _varname,
                                "direction": d, "res": res, "res_raw": res_raw,
                                "wn": wn_a, "raw_wn": raw_wn, "corr": corr,
                                "alpha": alpha, "n_perm": n_perm}
            # Restore the UI FIRST so a header-formatting hiccup can never leave the
            # Run button disabled. (busy already re-enabled it on this terminal callback.)
            run_btn.setText("Run")
            save_btn.setEnabled(True)

            # Plain-language header + wavenumber-window note.
            from raman.analysis import ask_summary as _asum2
            _sig_c = _gs_corr_sig(res, corr)
            _hc = _asum2.correlate_highlights(res.rho, _sig_c, wn_a, res.p_raw)
            _var = _varname
            _dirw = {"increase": "increases", "decrease": "decreases",
                     "either": "changes"}.get(d, "changes")
            if _hc is None:
                header.setText(f"As {_var} {_dirw}: no wavenumbers reach significance "
                               f"(α={alpha:g}).")
            else:
                _pfl = 1.0 / (n_perm + 1)
                _ptxt = (f"p<{_pfl:.2g}" if _hc["p"] <= _pfl else f"p={_hc['p']:.3g}")
                _sign = "positively" if _hc["positive"] else "negatively"
                header.setText(
                    f"As {_var} {_dirw}, the Raman signal correlates most strongly at "
                    f"~{_hc['wn']:.0f} cm⁻¹ (ρ={_hc['rho']:+.2f}, {_sign}; {_ptxt}); "
                    f"{_hc['n_sig']} of {wn_a.size} wavenumbers significant.")
            wn_note.setText(
                f"Analysis: {wn_a.min():.0f}–{wn_a.max():.0f} cm⁻¹ ({wn_a.size} points). "
                "Preprocessing crops to the informative Raman window — the region near "
                "the laser line and beyond ~3100 cm⁻¹ carries little cell signal and is "
                "dropped.")

            # "What this means" — raw (amplitude) vs preprocessed (composition), neutral.
            _n_raw_c = 0; _n_agree_c = 0
            _sig_rc = None; _aligned_c = False
            if res_raw is not None:
                _sig_rc = _gs_corr_sig(res_raw, corr)
                _n_raw_c = int(np.sum(_sig_rc))
                _aligned_c = bool(raw_wn is not None and raw_wn.shape == wn_a.shape
                                  and np.allclose(raw_wn, wn_a))
                if _aligned_c:
                    _n_agree_c = int(np.sum(_sig_c & _sig_rc))
            _rvp_c = _asum2.raw_vs_preprocessed(int(np.sum(_sig_c)), _n_raw_c,
                                                _n_agree_c, wn_a.size)
            _cparts = [
                f"Correlating {_var} with the Raman intensity at each wavenumber.",
                f"Preprocessed (shape): {_rvp_c['n_pre']} bands correlate significantly.",
                f"Raw (amplitude): {_rvp_c['n_raw']}.",
            ]
            if _rvp_c["raw_broad"]:
                _cparts.append("Raw is broadly correlated across the window — an "
                               f"overall-amplitude effect (brighter cells); preprocessed "
                               f"isolates which bands track {_var}. Trust the "
                               "preprocessed bands for composition.")
            if _hc is not None:
                _cparts.append(f"Strongest preprocessed correlation: ~{_hc['wn']:.0f} "
                               f"cm⁻¹ (ρ={_hc['rho']:+.2f}, "
                               f"{'positively' if _hc['positive'] else 'negatively'}).")

            # WHAT the correlated bands are. "A Spearman ρ vs an FL score is precisely where 'what is
            # it?' is asked", so this template gets the same reading as the two group comparisons —
            # with three wording changes that keep it from claiming more than a rank correlation can:
            #   * the SIGNED effect is ρ itself (spearman_perm's `direction` only selects the p-value
            #     tail; rho keeps its sign either way), so ▲/▼ mean the same thing as the dots above;
            #   * the direction reads "higher in cells with higher/lower <var>" — a group of cells
            #     defined by the variable, never a named experimental group that does not exist here;
            #   * the peak is the STRONGEST CORRELATION, not "the largest change": ρ is a rank
            #     statistic and its extremum is not an intensity difference in any units.
            from raman.analysis.group_stats_panel import (fill_interpretation as _fill_interp,
                                                          interpretation_pointer as _interp_ptr)
            _cn_c = {"fwer": "Max-stat FWER", "fdr": "Permutation-FDR",
                     "raw": "Raw p (uncorrected)"}.get(corr, str(corr))
            _interp_c = _fill_interp(
                self.interp_box, self.interp_lbl, wn_a, res.rho, _sig_c,
                f"cells with higher {_var}", f"cells with lower {_var}",
                arm_label="Preprocessed arm", correction_label=_cn_c, alpha=alpha,
                peak_phrase="strongest correlation",
                arm_note=(f"Read from the per-wavenumber Spearman ρ between {_var} and the "
                          "preprocessed (baseline-corrected, L2-normalised) intensity. ρ is a RANK "
                          "correlation: it says the two move together, not by how much, and not "
                          "that one causes the other."),
                sig_raw=(_sig_rc if (res_raw is not None and _aligned_c) else None))
            _pc = _interp_ptr(_interp_c)
            if _pc:
                _cparts.append(_pc)
            means_lbl.setText("  ".join(_cparts))
            means_box.setVisible(True)

        _qw.run_task(
            _compute, on_done=_disp, on_error=_err, group="ask", name="ask-correlate",
            busy=(run_btn, status,
                  f"Running {n_perm} permutations over {_spec.shape[1]} wavenumbers…"))

    def _ask_run_nuc_cyt(self, *_a):
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _draw_diff_on = self._draw_diff_on
        _gs_sig_mask = self._gs_sig_mask
        _gsx = self._gsx
        _last = self._last
        alpha_spin = self.alpha_spin
        corr_combo = self.corr_combo
        diff_plot = self.diff_plot
        header = self.header
        mean_plot = self.mean_plot
        nperm_spin = self.nperm_spin
        run_btn = self.run_btn
        save_btn = self.save_btn
        status = self.status
        prep_in = self._nuc_cyt_inputs()
        if prep_in is None:
            return
        wn = prep_in["wn"]
        n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
        corr = corr_combo.currentData()
        # The Run button is SHARED with Compare/Correlate under the same group="ask"; set/restore its
        # label here too so superseding an in-flight sibling can't leave it stuck reading "Running…".
        run_btn.setText("Running")
        save_btn.setEnabled(False)   # stale-Save guard: a new run invalidates the previous result's Save

        def _compute():
            # Position recovery + labelling + the confound diagnostic are ~10 s on a real well
            # (a 190-megapixel label image and a per-cell sampler replay), so they moved OFF the
            # UI thread with the permutation test. Pure numpy on the snapshot taken above.
            prep = _ncc.prepare_region_comparison(**prep_in)
            if prep.blocked or len(prep.cell_ids) < 2:
                return prep, None
            return prep, _gsx.paired_permutation_test(prep.deltas, n_perm=n_perm,
                                                      alpha=alpha, seed=0)

        def _err(_e):
            run_btn.setText("Run")           # busy re-enables Run; restore its label
            status.setText(f"Error: {_e}")
            self._clear_confound_note()
            self._drop_interpretation()   # a failed run must not leave the last one's chemistry

        def _disp(out):
            prep, res = out
            positions, labels, counts = prep.positions, prep.labels, prep.counts
            cell_ids = prep.cell_ids
            nm, ns_, cm, cs = prep.pooled
            # Overlay the labeled points on the Targeting Setup BF (cross-scope) — done for a
            # refused run TOO: seeing every "nuclear" cross sitting on a cell centre is the
            # picture the refusal is describing.
            self._show_nuc_cyt_points(positions, labels)
            if res is None:
                run_btn.setText("Run")
                self._refuse_nuc_cyt(prep, header, status, save_btn,
                                     (mean_plot, diff_plot))
                return
            run_btn.setText("Run")
            mean_plot.clear()
            if nm.size:
                mean_plot.plot(wn, nm, pen=pg.mkPen((200, 30, 200), width=2),
                               name="nuclear")
            if cm.size:
                mean_plot.plot(wn, cm, pen=pg.mkPen((0, 170, 200), width=2),
                               name="cytoplasm")
            sig = _gs_sig_mask(res, corr)
            _draw_diff_on(diff_plot, wn, res.delta, sig,
                          fwer_threshold=(res.fwer_threshold if corr == "fwer"
                                          else None), Qt=Qt)
            n_sig = int(np.asarray(sig).sum())
            _warned = self._show_confound_note(prep.report)
            header.setText(f"{_ncc.WARN_HEADLINE_PREFIX if _warned else ''}"
                           f"Nuclear vs cytoplasm — {len(cell_ids)} cells paired, "
                           f"{n_sig} significant wavenumber(s) ({str(corr).upper()}).")
            # Disclose the tested window + point count (like Compare/Correlate) so the
            # "N significant" figure is read against the number actually tested — the raw
            # CCD axis is 1024 px; preprocessing crops to the informative Raman window.
            if wn.size:
                self.wn_note.setText(
                    f"Analysis: {wn.min():.0f}–{wn.max():.0f} cm⁻¹ ({wn.size} wavenumbers "
                    "tested). The raw detector records ~1024 points spanning the "
                    "near-laser region to >3800 cm⁻¹; preprocessing crops to the "
                    "informative Raman window (little cell signal lies outside it).")
            status.setText(
                f"{counts['n_paired_cells']} cells paired · "
                f"{counts['n_nuclear_points']} nuclear pts · "
                f"{counts['n_cytoplasm_points']} cytoplasm pts · "
                f"{counts['n_excluded_cells']} cells excluded (single-region).")
            _last["payload"] = {"template": "nuc_cyt", "res": res,
                                "wn": wn, "n_perm": n_perm, "alpha": alpha,
                                "corr": corr, "counts": counts,
                                "cell_ids": list(cell_ids),
                                "confound": prep.report.to_dict()}
            save_btn.setEnabled(True)
            # WHAT the significant bands are. The paired Δ is nuclear − cytoplasm per cell, so a
            # positive band is higher in the NUCLEUS; the two region names carry that direction.
            # There is no raw co-primary arm on this template (the per-point spectra are the only
            # source), so sig_raw stays None — which the reading renders as "not compared", never as
            # agreement. The template note is the one chemistry mistake this template invites: the
            # phosphodiester bands are the strongest nuclear signal AND cannot tell DNA from RNA, so
            # "nucleic acid up in the nucleus" is silently read as "DNA up" without it.
            from raman.analysis.group_stats_panel import fill_interpretation as _fill_interp
            _cn = {"fwer": "Max-stat FWER", "fdr": "Permutation-FDR",
                   "raw": "Raw p (uncorrected)"}.get(corr, str(corr))
            _fill_interp(
                self.interp_box, self.interp_lbl, wn, res.delta, sig, "Nuclear", "Cytoplasm",
                arm_label="Paired per-point arm", correction_label=_cn, alpha=alpha,
                arm_note=("Read from the paired per-cell Δ (nuclear − cytoplasm) on the "
                          "baseline-corrected, L2-normalised point spectra. Because they are "
                          "L2-normalised, “higher in Nuclear” means a larger share of that point's "
                          "total Raman signal at this shift, not a higher absolute amount."),
                template_note=_ncc_template_note(prep.report))

        _qw.run_task(
            _compute, on_done=_disp, on_error=_err, group="ask", name="ask-nuc-cyt",
            busy=(run_btn, status,
                  "Locating the acquired points, checking the confound, then running "
                  f"{n_perm} permutations over {wn.size} wavenumbers…"))

    def _ask_run_nuc_cyt_equiv(self, *_a):
        # PAIRED equivalence (TOST) for nuclear vs cytoplasm: are the two regions the SAME within a
        # margin at each wavenumber? Same paired data-prep as _ask_run_nuc_cyt, but the compute is the
        # paired bootstrap-CI equivalence test and the render is the equivalence plot.
        _draw_equiv_on = self._draw_equiv_on
        _gsx = self._gsx
        _last = self._last
        alpha_spin = self.alpha_spin
        diff_plot = self.diff_plot
        eqkind_combo = self.eqkind_combo
        eqmargin_spin = self.eqmargin_spin
        header = self.header
        mean_plot = self.mean_plot
        nperm_spin = self.nperm_spin
        run_btn = self.run_btn
        save_btn = self.save_btn
        status = self.status
        prep_in = self._nuc_cyt_inputs()
        if prep_in is None:
            return
        wn = prep_in["wn"]
        n_boot = int(nperm_spin.value()); alpha = float(alpha_spin.value())
        margin = float(eqmargin_spin.value())
        margin_kind = eqkind_combo.currentData()
        _mdesc = (f"Cohen's d = {margin:g}" if margin_kind == "cohens_d"
                  else f"Δ = {margin:g} (raw units)")
        run_btn.setText("Running")
        save_btn.setEnabled(False)

        def _compute():
            # Equivalence asks the SAME confounded question ("are these two regions the same?"),
            # so it takes the same refusal — an equivalence claim about a thickness artifact is
            # no more publishable than a difference claim about one.
            prep = _ncc.prepare_region_comparison(**prep_in)
            if prep.blocked or len(prep.cell_ids) < 2:
                return prep, None
            return prep, _gsx.paired_equivalence_test(prep.deltas, margin,
                                                      margin_kind=margin_kind,
                                                      n_boot=n_boot, alpha=alpha, seed=0)

        def _err(_e):
            run_btn.setText("Run")
            status.setText(f"Error: {_e}")
            self._clear_confound_note()
            self._drop_interpretation()   # a failed run must not leave the last one's chemistry

        def _disp(out):
            prep, res = out
            counts, cell_ids = prep.counts, prep.cell_ids
            nm, ns_, cm, cs = prep.pooled
            self._show_nuc_cyt_points(prep.positions, prep.labels)
            if res is None:
                run_btn.setText("Run")
                self._refuse_nuc_cyt(prep, header, status, save_btn,
                                     (mean_plot, diff_plot))
                return
            run_btn.setText("Run")
            mean_plot.clear()
            if nm.size:
                mean_plot.plot(wn, nm, pen=pg.mkPen((200, 30, 200), width=2), name="nuclear")
            if cm.size:
                mean_plot.plot(wn, cm, pen=pg.mkPen((0, 170, 200), width=2), name="cytoplasm")
            if _draw_equiv_on is not None:
                _draw_equiv_on(diff_plot, wn, res.delta, res.ci_lo, res.ci_hi,
                               res.margin, res.equiv_sig, Qt=Qt)
            n_eq = int(np.asarray(res.equiv_sig).sum())
            _warned = self._show_confound_note(prep.report)
            header.setText(
                f"{_ncc.WARN_HEADLINE_PREFIX if _warned else ''}"
                f"Nuclear vs cytoplasm — {len(cell_ids)} cells paired; EQUIVALENT at {n_eq} of "
                f"{wn.size} wavenumbers (|difference| ruled out beyond {_mdesc}, "
                f"α={alpha:g}).")
            if wn.size:
                self.wn_note.setText(
                    f"Analysis: {wn.min():.0f}–{wn.max():.0f} cm⁻¹ ({wn.size} wavenumbers tested). "
                    "Paired (per-cell) two one-sided tests via the "
                    f"{int(round((1 - 2 * alpha) * 100))}% bootstrap CI ⊂ ±margin; per-wavenumber, "
                    "NOT corrected across the spectrum. 'Not established' (too few cells → CI wider "
                    "than the margin) is not evidence of a difference.")
            status.setText(
                f"{counts['n_paired_cells']} cells paired · "
                f"{counts['n_nuclear_points']} nuclear pts · "
                f"{counts['n_cytoplasm_points']} cytoplasm pts · "
                f"{counts['n_excluded_cells']} cells excluded (single-region).")
            _last["payload"] = {"template": "nuc_cyt_equiv", "res": res, "wn": wn,
                                "margin": margin, "margin_kind": margin_kind,
                                "n_boot": n_boot, "alpha": alpha, "counts": counts,
                                "cell_ids": list(cell_ids),
                                "confound": prep.report.to_dict()}
            save_btn.setEnabled(True)

        _qw.run_task(
            _compute, on_done=_disp, on_error=_err, group="ask", name="ask-nuc-cyt-equiv",
            busy=(run_btn, status,
                  "Locating the acquired points, checking the confound, then bootstrapping "
                  f"{n_boot} resamples over {wn.size} wavenumbers…"))

    def _ask_run_equiv(self, *_a):
        # Per-wavenumber EQUIVALENCE test (TOST via the bootstrap-CI duality): are two named
        # groups the SAME (difference within a margin) at each wavenumber? Reuses Compare's A/B
        # pickers; preprocessed-only in v1 (no co-primary raw arm). Data-prep mirrors
        # _ask_run_compare so the same fresh-fetch / group-mask semantics apply.
        _draw_equiv_on = self._draw_equiv_on
        _explore_source = self._explore_source
        _gsx = self._gsx
        _label_css = self._label_css
        _last = self._last
        alpha_spin = self.alpha_spin
        ctx = self.ctx
        diff_plot = self.diff_plot
        eqkind_combo = self.eqkind_combo
        eqmargin_spin = self.eqmargin_spin
        groupA_combo = self.groupA_combo
        groupB_combo = self.groupB_combo
        header = self.header
        mean_plot = self.mean_plot
        nperm_spin = self.nperm_spin
        raw_diff_plot = self.raw_diff_plot
        run_btn = self.run_btn
        save_btn = self.save_btn
        status = self.status
        wn_note = self.wn_note
        try:
            spec_now, ids_now = ctx.get_data() if ctx is not None else (None, None)
        except Exception:
            spec_now, ids_now = None, None
        wn_now = None if ctx is None else getattr(ctx, "wavenumbers", None)
        if spec_now is None or ids_now is None or wn_now is None:
            status.setText("Load band results, then set groups in Explore.")
            self._drop_interpretation(); return
        grp = _explore_source.get_groups() or {}
        nameA = groupA_combo.currentData() or groupA_combo.currentText()
        nameB = groupB_combo.currentData() or groupB_combo.currentText()
        if not nameA or not nameB or str(nameA) == str(nameB):
            status.setText("Pick two DIFFERENT named groups (gate + name them in Explore).")
            self._drop_interpretation(); return
        a_set = {int(c) for c, L in grp.items() if str(L) == str(nameA)}
        b_set = {int(c) for c, L in grp.items() if str(L) == str(nameB)}
        if not a_set or not b_set:
            status.setText("Each group needs ≥1 named cell — gate + name some cells in Explore.")
            self._drop_interpretation(); return
        ids_arr = np.asarray(ids_now)
        in_a = np.array([int(c) in a_set for c in ids_arr])
        in_b = np.array([int(c) in b_set for c in ids_arr])
        keep = in_a | in_b
        if in_a.sum() < 1 or in_b.sum() < 1:
            status.setText("Each group needs ≥1 cell WITH spectra (check the gate/name labels).")
            self._drop_interpretation(); return
        X = np.asarray(spec_now)[keep]; mask_b = in_b[keep]
        wn_a = np.asarray(wn_now)
        # nperm_spin is reused as the bootstrap-resample count here (equivalence uses a bootstrap CI,
        # not a permutation null); alpha sets the (1-2*alpha) CI level via the TOST duality.
        n_boot = int(nperm_spin.value()); alpha = float(alpha_spin.value())
        margin = float(eqmargin_spin.value())
        margin_kind = eqkind_combo.currentData()
        _mdesc = (f"Cohen's d = {margin:g}" if margin_kind == "cohens_d"
                  else f"Δ = {margin:g} (raw units)")
        run_btn.setText("Running")
        save_btn.setEnabled(False)

        def _compute():
            return _gsx.equivalence_test(X, mask_b, margin, margin_kind=margin_kind,
                                         n_boot=n_boot, alpha=alpha, seed=0)

        def _err(_e):
            run_btn.setText("Run")
            status.setText(f"Error: {_e}")
            self._drop_interpretation()   # a failed run must not leave the last one's chemistry

        def _disp(res):
            run_btn.setText("Run")
            mean_plot.clear()
            for _mask, _name, _col in ((~mask_b, str(nameA), (31, 119, 180)),
                                       (mask_b, str(nameB), (214, 39, 40))):
                m = X[_mask].mean(0); s = X[_mask].std(0)
                up = mean_plot.plot(wn_a, m + s, pen=None)
                dn = mean_plot.plot(wn_a, m - s, pen=None)
                mean_plot.addItem(pg.FillBetweenItem(up, dn, brush=(*_col, 40)))
                mean_plot.plot(wn_a, m, pen=pg.mkPen(_col, width=2), name=_name)
            raw_diff_plot.clear()               # no co-primary raw arm for equivalence (v1)
            if _draw_equiv_on is not None:
                _draw_equiv_on(diff_plot, wn_a, res.delta, res.ci_lo, res.ci_hi,
                               res.margin, res.equiv_sig, Qt=Qt)
            _title(diff_plot, f"Δ = {nameB} − {nameA} (×0.001) ± margin", _label_css)
            n_eq = int(np.asarray(res.equiv_sig).sum())
            header.setText(
                f"{nameA} vs {nameB}: EQUIVALENT at {n_eq} of {wn_a.size} wavenumbers "
                f"(|difference| ruled out beyond {_mdesc}, α={alpha:g}).")
            status.setText(
                f"Two one-sided tests via the {int(round((1 - 2 * alpha) * 100))}% bootstrap CI "
                f"({n_boot} resamples) ⊂ ±margin. Per-wavenumber (NOT corrected for testing the "
                "whole spectrum): 'equivalent' means equivalent at that wavenumber.")
            if wn_a.size:
                wn_note.setText(
                    f"Analysis: {wn_a.min():.0f}–{wn_a.max():.0f} cm⁻¹ ({wn_a.size} wavenumbers "
                    "tested). Equivalence needs PRECISION: a wavenumber stays 'not established' "
                    "when its CI is wider than the margin (too few cells), which is not evidence "
                    "of a difference.")
            _last["payload"] = {"template": "equiv", "res": res, "wn": wn_a,
                                "margin": margin, "margin_kind": margin_kind,
                                "n_boot": n_boot, "alpha": alpha,
                                "group_a": str(nameA), "group_b": str(nameB)}
            save_btn.setEnabled(True)

        _qw.run_task(
            _compute, on_done=_disp, on_error=_err, group="ask", name="ask-equiv",
            busy=(run_btn, status,
                  f"Bootstrapping {n_boot} resamples over {X.shape[1]} wavenumbers…"))

    def _run(self, *_a):
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _ask_run_compare = self._ask_run_compare
        _ask_run_correlate = self._ask_run_correlate
        _ask_run_nuc_cyt = self._ask_run_nuc_cyt
        _ask_run_nuc_cyt_equiv = self._ask_run_nuc_cyt_equiv
        _ask_run_equiv = self._ask_run_equiv
        tmpl_combo = self.tmpl_combo
        quest_combo = self.quest_combo
        _m = tmpl_combo.currentData()
        _equiv = quest_combo.currentData() == "equivalence"
        if _m == "correlate":
            _ask_run_correlate()                 # equivalence toggle is hidden for correlate
        elif _m == "nuc_cyt":
            _ask_run_nuc_cyt_equiv() if _equiv else _ask_run_nuc_cyt()
        else:  # compare
            _ask_run_equiv() if _equiv else _ask_run_compare()

    def _ask_save(self, *_a):
        """Persist the last Ask result as a provenance-stamped, JSON-friendly
        record appended to _state['ask_results'] (bundled into the next session
        save). Mirrors _build_group_stats_widget._save — same git-commit stamp,
        same co-primary preprocessed + raw payload structure. Handles both the
        Compare (delta / mean_B-mean_A) and Correlate (Spearman ρ) templates."""
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _last = self._last
        _targeting_bridge = self._targeting_bridge
        _targeting_shared = self._targeting_shared
        cfg = self.cfg
        status = self.status
        import datetime as _dt, os as _os_ask
        from raman.core import provenance as _prov
        pay = _last["payload"]
        if pay is None:
            return
        res = pay["res"]
        _commit = "unknown"
        try:
            import subprocess as _sp
            _commit = _sp.check_output(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=_os_ask.path.dirname(_os_ask.path.abspath(__file__)),
                stderr=_sp.DEVNULL).decode().strip() or "unknown"
        except Exception:
            _logger.debug("git commit hash lookup for provenance record", exc_info=True)
        if pay.get("template") == "correlate":
            payload = {
                "template": "correlate",
                "variable": pay["variable"], "direction": pay["direction"],
                "wavenumbers": np.asarray(pay["wn"]).tolist(),
                "rho": np.asarray(res.rho).tolist(),
                "p_raw": np.asarray(res.p_raw).tolist(),
                "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
                "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
                "params": {"preprocessing": _prov.preprocessing_params(cfg),
                           "correction": pay["corr"], "n_perm": pay["n_perm"],
                           "alpha": pay["alpha"], "n": res.n,
                           "fwer_threshold": float(res.fwer_threshold),
                           "test": "per-wavenumber Spearman ρ; permutation-only "
                                   "inference (x-rank shuffle w/o replacement); "
                                   "empirical (count+1)/(N+1) p; tail per "
                                   "direction; corrections max-stat FWER / "
                                   "permutation-FDR; CO-PRIMARY preprocessed + raw",
                           "git_commit": _commit,
                           "saved_at": _dt.datetime.now().isoformat(
                               timespec="seconds")},
            }
            _res_raw = pay.get("res_raw")
            if _res_raw is not None:
                payload["raw"] = {
                    "wavenumbers": np.asarray(pay["raw_wn"]).tolist(),
                    "rho": np.asarray(_res_raw.rho).tolist(),
                    "p_raw": np.asarray(_res_raw.p_raw).tolist(),
                    "fwer_sig": np.asarray(_res_raw.fwer_sig).astype(int).tolist(),
                    "fdr_sig": np.asarray(_res_raw.fdr_sig).astype(int).tolist(),
                    "n": _res_raw.n,
                    "fwer_threshold": float(_res_raw.fwer_threshold),
                }
                payload["raw"]["preprocessing"] = _prov.RAW_ARM_NOTE
            _targeting_shared.setdefault("state", {})
            _st = _targeting_bridge.state
            _st.setdefault("ask_results", []).append(payload)
            status.setText(status.text() +
                           f"  ✓ saved to session (commit {_commit}).")
            return
        if pay.get("template") == "equiv":
            payload = {
                "template": "equiv",
                "group_a": pay["group_a"], "group_b": pay["group_b"],
                "wavenumbers": np.asarray(pay["wn"]).tolist(),
                "delta": np.asarray(res.delta).tolist(),
                # jsonsafe_list maps any NaN (a Cohen's-d margin undefined where the within-group
                # SD is 0) to None so the persisted record stays valid JSON.
                "ci_lo": _prov.jsonsafe_list(res.ci_lo),
                "ci_hi": _prov.jsonsafe_list(res.ci_hi),
                "margin": _prov.jsonsafe_list(res.margin),
                "equiv_sig": np.asarray(res.equiv_sig).astype(int).tolist(),
                "params": {"preprocessing": _prov.preprocessing_params(cfg),
                           "margin_kind": pay["margin_kind"],
                           "margin_value": pay["margin"],
                           "n_boot": pay["n_boot"], "alpha": pay["alpha"],
                           "n_a": int(res.n_a), "n_b": int(res.n_b),
                           "test": "per-wavenumber EQUIVALENCE (two one-sided tests) via "
                                   "the (1-2*alpha) percentile-bootstrap CI on "
                                   "delta=mean_B-mean_A; equivalent where the CI lies "
                                   "entirely inside (-margin,+margin); margin = "
                                   "margin_value * pooled within-group SD (Cohen's d "
                                   "units); PER-WAVENUMBER, NOT corrected for testing the "
                                   "whole spectrum; preprocessed arm only",
                           "git_commit": _commit,
                           "saved_at": _dt.datetime.now().isoformat(
                               timespec="seconds")},
            }
            _targeting_shared.setdefault("state", {})
            _st = _targeting_bridge.state
            _st.setdefault("ask_results", []).append(payload)
            status.setText(status.text() +
                           f"  ✓ saved to session (commit {_commit}).")
            return
        if pay.get("template") == "nuc_cyt_equiv":
            payload = {
                "template": "nuc_cyt_equiv",
                # The confound verdict travels WITH the numbers, at the TOP level and not
                # buried in params: a saved record that carries the delta but not the check
                # that qualified it is exactly how a caveat gets separated from its figure.
                "confound": pay.get("confound"),
                "wavenumbers": np.asarray(pay["wn"]).tolist(),
                "delta": np.asarray(res.delta).tolist(),
                "ci_lo": _prov.jsonsafe_list(res.ci_lo),
                "ci_hi": _prov.jsonsafe_list(res.ci_hi),
                "margin": _prov.jsonsafe_list(res.margin),
                "equiv_sig": np.asarray(res.equiv_sig).astype(int).tolist(),
                "params": {"preprocessing": _prov.preprocessing_params(cfg),
                           "margin_kind": pay["margin_kind"],
                           "margin_value": pay["margin"],
                           "n_boot": pay["n_boot"], "alpha": pay["alpha"],
                           "n_paired_cells": pay["counts"]["n_paired_cells"],
                           "n_excluded_cells": pay["counts"]["n_excluded_cells"],
                           "n_nuclear_points": pay["counts"]["n_nuclear_points"],
                           "n_cytoplasm_points": pay["counts"]["n_cytoplasm_points"],
                           "cell_ids": pay["cell_ids"],
                           "test": "per-wavenumber PAIRED EQUIVALENCE (two one-sided tests) "
                                   "via the (1-2*alpha) paired percentile-bootstrap CI on "
                                   "mean(nuclear-cytoplasm per cell); equivalent where the CI "
                                   "lies entirely inside (-margin,+margin); margin = "
                                   "margin_value * SD(paired deltas) (Cohen's d units); "
                                   "PER-WAVENUMBER, NOT corrected for testing the whole "
                                   "spectrum; preprocessed arm only",
                           "git_commit": _commit,
                           "saved_at": _dt.datetime.now().isoformat(
                               timespec="seconds")},
            }
            _targeting_shared.setdefault("state", {})
            _st = _targeting_bridge.state
            _st.setdefault("ask_results", []).append(payload)
            status.setText(status.text() +
                           f"  ✓ saved to session (commit {_commit}).")
            return
        if pay.get("template") == "nuc_cyt":
            res = pay["res"]
            payload = {
                "template": "nuc_cyt",
                # The confound verdict travels WITH the numbers, at the TOP level and not
                # buried in params: a saved record that carries the delta but not the check
                # that qualified it is exactly how a caveat gets separated from its figure.
                "confound": pay.get("confound"),
                "wavenumbers": np.asarray(pay["wn"]).tolist(),
                "delta": np.asarray(res.delta).tolist(),
                "p_raw": np.asarray(res.p_raw).tolist(),
                "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
                "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
                # Standardized per-wavenumber effect size (rank-biserial for the paired test) — additive.
                # jsonsafe_list maps any undefined (NaN) band to None so the persisted result is valid JSON.
                "effect_size": _prov.jsonsafe_list(res.effect_size),
                "effect_kind": res.effect_kind,
                "params": {"preprocessing": _prov.preprocessing_params(cfg),
                           "correction": pay["corr"], "n_perm": pay["n_perm"],
                           "alpha": pay["alpha"],
                           "n_paired_cells": pay["counts"]["n_paired_cells"],
                           "n_excluded_cells": pay["counts"]["n_excluded_cells"],
                           "n_nuclear_points": pay["counts"]["n_nuclear_points"],
                           "n_cytoplasm_points": pay["counts"]["n_cytoplasm_points"],
                           "cell_ids": pay["cell_ids"],
                           "fwer_threshold": float(res.fwer_threshold),
                           "test": "within-cell paired sign-flip permutation; "
                                   "delta=mean(nuclear)-mean(cytoplasm) per cell; "
                                   "empirical (count+1)/(N+1) p; corrections "
                                   "max-stat FWER / permutation-FDR",
                           "git_commit": _commit,
                           "saved_at": _dt.datetime.now().isoformat(
                               timespec="seconds")},
            }
            _targeting_shared.setdefault("state", {})
            _targeting_bridge.state.setdefault(
                "ask_results", []).append(payload)
            status.setText(status.text() +
                           f"  ✓ saved to session (commit {_commit}).")
            return
        payload = {
            "template": "compare",
            "group_a": pay["group_a"], "group_b": pay["group_b"],
            "wavenumbers": np.asarray(pay["wn"]).tolist(),
            "delta": np.asarray(res.delta).tolist(),
            # The studentized statistic the p-values and both masks come from, persisted next to the
            # native-unit effect so a saved record says which quantity was tested.
            "t_stat": _prov.jsonsafe_list(res.t_stat),
            "stat_kind": res.stat_kind,
            "p_raw": np.asarray(res.p_raw).tolist(),
            "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
            "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
            "degenerate_wn": np.asarray(res.degenerate_wn).astype(int).tolist(),
            # Standardized per-wavenumber effect size (Cohen's d) — additive; magnitude alongside the p-value.
            # jsonsafe_list maps any undefined (NaN) band to None so the persisted result is valid JSON.
            "effect_size": _prov.jsonsafe_list(res.effect_size),
            "effect_kind": res.effect_kind,
            "params": {"preprocessing": _prov.preprocessing_params(cfg),
                       "correction": pay["corr"], "n_perm": pay["n_perm"],
                       "alpha": pay["alpha"], "n_a": res.n_a, "n_b": res.n_b,
                       "fwer_threshold_t": float(res.fwer_threshold_t),
                       "n_floored": int(res.n_floored),
                       "test": "two-tailed permutation (without replacement) on the "
                               "STUDENTIZED (Welch) statistic t=(mean_B-mean_A)/"
                               "sqrt(var_B/n_B+var_A/n_A), both ddof=1, the full statistic "
                               "recomputed per relabelling (Janssen 1997; Chung & Romano 2013 "
                               "— the unstudentized mean difference is anti-conservative at "
                               "unequal n and unequal variance); empirical (count+1)/(N+1) p; "
                               "corrections max-stat FWER / permutation-FDR; wavenumbers with "
                               "no within-group dispersion excluded as untestable; "
                               "delta=mean_B-mean_A reported as the effect size, NOT tested; "
                               "CO-PRIMARY preprocessed + raw",
                       "git_commit": _commit,
                       "saved_at": _dt.datetime.now().isoformat(
                           timespec="seconds")},
        }
        _res_raw = pay.get("res_raw")
        if _res_raw is not None:
            payload["raw"] = {
                "wavenumbers": np.asarray(pay["raw_wn"]).tolist(),
                "delta": np.asarray(_res_raw.delta).tolist(),
                "t_stat": _prov.jsonsafe_list(_res_raw.t_stat),
                "stat_kind": _res_raw.stat_kind,
                "p_raw": np.asarray(_res_raw.p_raw).tolist(),
                "fwer_sig": np.asarray(_res_raw.fwer_sig).astype(int).tolist(),
                "fdr_sig": np.asarray(_res_raw.fdr_sig).astype(int).tolist(),
                "degenerate_wn": np.asarray(_res_raw.degenerate_wn).astype(int).tolist(),
                "effect_size": _prov.jsonsafe_list(_res_raw.effect_size),
                "effect_kind": _res_raw.effect_kind,
                "n_a": _res_raw.n_a, "n_b": _res_raw.n_b,
                "fwer_threshold_t": float(_res_raw.fwer_threshold_t),
                "n_floored": int(_res_raw.n_floored),
            }
            payload["raw"]["preprocessing"] = _prov.RAW_ARM_NOTE
        _targeting_shared.setdefault("state", {})
        _st = _targeting_bridge.state
        _st.setdefault("ask_results", []).append(payload)
        status.setText(status.text() +
                       f"  ✓ saved to session (commit {_commit}).")

    def _ask_refresh(self, *_a):
        """Repopulate the group + variable pickers from the LIVE named groups /
        art, so groups gated or renamed (and FL channels loaded) AFTER this
        panel was first built appear as selectable options. Wired to fire when
        the Ask tab becomes visible; preserves the current selections when they
        are still valid so switching tabs never silently changes a run."""
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _explore_source = self._explore_source
        _group_counts = self._group_counts
        groupA_combo = self.groupA_combo
        groupB_combo = self.groupB_combo
        groups_lbl = self.groups_lbl
        var_combo = self.var_combo
        grp_live = _explore_source.get_groups() or {}
        cnt = _group_counts(grp_live)
        if cnt:
            groups_lbl.setText("Groups: " + " · ".join(
                f"{_n} ({_k})" for _n, _k in sorted(cnt.items())))
        else:
            groups_lbl.setText("No named groups yet — gate + name some cells in "
                               "Explore.")
        names_live = sorted(cnt.keys())
        for _cb, _default_idx in ((groupA_combo, 0), (groupB_combo, 1)):
            _prev = _cb.currentData()
            _cb.blockSignals(True)
            _cb.clear()
            for _n in names_live:
                _cb.addItem(_n, _n)
            if _prev in names_live:
                _cb.setCurrentIndex(names_live.index(_prev))
            elif _cb.count() > _default_idx:
                _cb.setCurrentIndex(_default_idx)
            _cb.blockSignals(False)
        _artL = _explore_source.get_art() or {}
        _prevv = var_combo.currentData()
        var_combo.blockSignals(True)
        var_combo.clear()
        for _ch in ((_artL.get("fl") or {}).keys()):
            var_combo.addItem(f"Fluorescence: {_ch}", f"Fluorescence: {_ch}")
        for _vn in ("Cell Area", "Band A Mean", "Band B Mean"):
            var_combo.addItem(_vn, _vn)
        if _explore_source.get_acquisition_sessions():
            var_combo.addItem("Storage Days", "Storage days")
        _vi = var_combo.findData(_prevv)
        if _vi >= 0:
            var_combo.setCurrentIndex(_vi)
        var_combo.blockSignals(False)

    def _show_explainer(self, *_a):
        """Open (or re-raise) the MODELESS "How This Test Works" window from the link beside the
        correction dropdown. The one window is held on self and handed back to show_explainer, so
        repeated clicks raise it instead of stacking copies; a window Qt has already destroyed is
        detected there and rebuilt."""
        from raman.analysis import stats_explainer as _sx
        self._explainer_dlg = _sx.show_explainer(
            owner=self, parent=self.root, existing=getattr(self, "_explainer_dlg", None))

    def _build(self):
        _ask_refresh = self._ask_refresh
        _ask_save = self._ask_save
        _explore_source = self._explore_source
        _group_counts = self._group_counts
        _label_css = self._label_css
        _on_template = self._on_template
        _run = self._run
        ctx = self.ctx
        """Results tab: a plain-language "Ask" front-end that picks the right test
    and runs it. This task implements the **Compare** template only (Correlate
    is a disabled placeholder built in a later task). Compare reuses the SAME
    co-primary permutation test as the Group Stats tab — preprocessed spectra
    vs. truly-raw band_results spectra, restricted to the identical wavenumber
    window — so its result is directly comparable and identically corrected.
    Groups come from the named-group map (gate + name cells in Explore)."""
        from raman.analysis import group_stats as _gsx
        self._gsx = _gsx
        from qtpy.QtWidgets import (
            QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QSpinBox,
            QDoubleSpinBox, QCheckBox, QPushButton, QApplication)
        self.QApplication = QApplication
        w = QWidget(); lay = QVBoxLayout(w)

        # Snapshot of data + groups at build time. Groups are re-read fresh on each
        # run (see _ask_run_compare) so the latest gating is always used; the build-
        # time copy only seeds the combos + the "Your groups" summary label.
        try:
            spec, ids = ctx.get_data() if ctx is not None else (None, None)
        except Exception:
            spec, ids = None, None
        wn = None if ctx is None else getattr(ctx, "wavenumbers", None)
        groups = _explore_source.get_groups() or {}


        counts = _group_counts(groups)
        groups_lbl = QLabel(); groups_lbl.setWordWrap(True)
        self.groups_lbl = groups_lbl
        groups_lbl.setStyleSheet("color:#333;")
        if counts:
            groups_lbl.setText("Groups: " + " · ".join(
                f"{_n} ({_k})" for _n, _k in sorted(counts.items())))
        else:
            groups_lbl.setText("No named groups yet — gate + name some cells in "
                               "Explore.")
        lay.addWidget(groups_lbl)

        # Template selector. "compare" is implemented; "correlate" is present but
        # its controls are a disabled placeholder for the next task.
        trow = QWidget(); tr = QHBoxLayout(trow); tr.setContentsMargins(0, 0, 0, 0)
        tmpl_combo = QComboBox()
        self.tmpl_combo = tmpl_combo
        tmpl_combo.addItem("Compare Two Groups", "compare")
        tmpl_combo.addItem("Correlate With A Variable", "correlate")
        tmpl_combo.addItem("Nuclear Vs Cytoplasm", "nuc_cyt")
        tr.addWidget(QLabel("Ask:")); tr.addWidget(tmpl_combo)
        # Question toggle: is the comparison a DIFFERENCE test ("are they different?") or an
        # EQUIVALENCE test ("are they the same, within a margin?"). Applies to the two group-mean
        # comparisons — Compare (two named groups) and Nuclear vs Cytoplasm (paired) — NOT Correlate.
        # This replaces the earlier standalone equivalence template, which could only use named groups.
        quest_combo = QComboBox()
        self.quest_combo = quest_combo
        quest_combo.addItem("Test For A Difference", "difference")
        quest_combo.addItem("Test For Equivalence", "equivalence")
        tr.addSpacing(14); tr.addWidget(quest_combo)
        tr.addStretch(1); lay.addWidget(trow)

        # --- Compare row ---------------------------------------------------------
        crow = QWidget(); cr = QHBoxLayout(crow); cr.setContentsMargins(0, 0, 0, 0)
        self.crow = crow
        groupA_combo = QComboBox(); groupB_combo = QComboBox()
        self.groupA_combo = groupA_combo
        self.groupB_combo = groupB_combo
        _names = sorted(counts.keys())
        for _n in _names:
            groupA_combo.addItem(_n, _n); groupB_combo.addItem(_n, _n)
        if groupB_combo.count() > 1:
            groupB_combo.setCurrentIndex(1)   # default B to a different name
        # Compare-ONLY controls (this row is HIDDEN in Correlate mode). The shared
        # N / α / correction / Run / Save live in `srow` below so switching template
        # never hides the Run button (it used to live here → Correlate had no Run).
        for _wd in (QLabel("A:"), groupA_combo, QLabel("B:"), groupB_combo):
            cr.addWidget(_wd)
        cr.addStretch(1); lay.addWidget(crow)

        # --- Equivalence-margin row (only in equivalence mode; reuses the A/B pickers) -----------
        # The margin is the smallest difference still considered REAL. Two kinds are offered:
        #   Cohen's d  — STANDARDIZED (per-wn pooled/paired SD); self-scales to each band's dispersion;
        #                default 0.20 (Lakens "small"). No Raman convention exists; see the tooltip.
        #   Raw Δ      — an ABSOLUTE bound in the same raw (L2-residual) units as the Δ plot; avoids the
        #                slight bias of standardizing by the same sample (Lakens), for those who prefer it.
        eqrow = QWidget(); eqr = QHBoxLayout(eqrow); eqr.setContentsMargins(0, 0, 0, 0)
        self.eqrow = eqrow
        eqmargin_spin = QDoubleSpinBox()
        self.eqmargin_spin = eqmargin_spin
        eqkind_combo = QComboBox()
        self.eqkind_combo = eqkind_combo
        eqkind_combo.addItem("Cohen's d", "cohens_d")
        eqkind_combo.addItem("Raw Δ", "delta")
        eqkind_combo.setToolTip("Cohen's d = margin in pooled/paired within-group SDs (self-scaling). "
                                "Raw Δ = an absolute bound in the same units as the difference plot.")
        eqr.addWidget(QLabel("Equivalence margin:"))
        eqr.addWidget(eqmargin_spin)
        eqr.addWidget(eqkind_combo)
        eqr.addStretch(1); eqrow.setVisible(False); lay.addWidget(eqrow)
        self._apply_eqkind()                                    # set decimals/range/default/tooltip
        eqkind_combo.currentIndexChanged.connect(lambda *_a: self._apply_eqkind())

        # --- Correlate row -------------------------------------------------------
        # Correlate the Raman spectrum, per wavenumber, against ONE continuous
        # per-cell variable (fluorescence channel / area / band mean) via Spearman
        # ρ with permutation inference (correlation.spearman_perm). The N=/α=/
        # correction/Run/Save/status controls are SHARED with Compare (built above);
        # this row only adds the variable + direction pickers.
        korow = QWidget(); ko = QHBoxLayout(korow); ko.setContentsMargins(0, 0, 0, 0)
        self.korow = korow
        var_combo = QComboBox()
        self.var_combo = var_combo
        _art0 = (_explore_source.get_art() or {})
        for _ch in ((_art0.get("fl") or {}).keys()):
            var_combo.addItem(f"Fluorescence: {_ch}", f"Fluorescence: {_ch}")
        for _vn in ("Cell Area", "Band A Mean", "Band B Mean"):
            var_combo.addItem(_vn, _vn)
        # "Storage days" appears only once the well HAS dated acquisition rounds. On a legacy
        # single-round well it would be 0 for every cell — correlating Raman against a constant, which
        # is not a question worth offering. Keeping it absent there also leaves the existing
        # targeting/analysis goldens (built from a legacy session) byte-identical.
        if _explore_source.get_acquisition_sessions():
            var_combo.addItem("Storage Days", "Storage days")
        dir_combo = QComboBox()
        self.dir_combo = dir_combo
        for _dn in ("increases", "decreases", "changes either way"):
            dir_combo.addItem(_dn, _dn)
        ko.addWidget(QLabel("As")); ko.addWidget(var_combo)
        ko.addWidget(dir_combo); ko.addWidget(QLabel(", the Raman signal…"))
        ko.addStretch(1); korow.setVisible(False); lay.addWidget(korow)

        # --- Shared controls (ALWAYS visible, both templates) --------------------
        # N / α / correction / Run / Save. These MUST be outside crow/korow — the
        # template toggle hides one of those rows, and the Run button used to sit in
        # crow, so Correlate showed no Run button.
        srow = QWidget(); sr = QHBoxLayout(srow); sr.setContentsMargins(0, 0, 0, 0)
        nperm_spin = QSpinBox(); nperm_spin.setRange(200, 500000)
        self.nperm_spin = nperm_spin
        nperm_spin.setSingleStep(1000); nperm_spin.setValue(5000)
        nperm_spin.setPrefix("N=")
        alpha_spin = QDoubleSpinBox(); alpha_spin.setRange(0.001, 0.5)
        self.alpha_spin = alpha_spin
        alpha_spin.setDecimals(3); alpha_spin.setSingleStep(0.01)
        alpha_spin.setValue(0.05); alpha_spin.setPrefix("α=")
        corr_combo = QComboBox()
        self.corr_combo = corr_combo
        for _cn, _cd in (("Max-stat FWER", "fwer"), ("Permutation-FDR", "fdr"),
                         ("Raw p", "raw")):
            corr_combo.addItem(_cn, _cd)
        # "What does this test do?" — a link sitting immediately right of the correction dropdown,
        # the control whose three entries are hardest to read cold. Opens the MODELESS explainer
        # window (stats_explainer) so the operator can keep the plots in view while reading about
        # them. A link rather than a button on purpose: it is a hint, and one more push-button here
        # would read as another action next to Run.
        from raman.analysis import stats_explainer as _sx_ask
        explain_lbl = QLabel(f'<a href="#stats-explainer" style="color:#2f6fdb;">'
                             f'{_sx_ask.EXPLAINER_LINK_TEXT}</a>')
        self.explain_lbl = explain_lbl
        explain_lbl.setToolTip(_sx_ask.EXPLAINER_LINK_TOOLTIP)
        explain_lbl.setTextFormat(Qt.TextFormat.RichText)
        explain_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        explain_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        explain_lbl.linkActivated.connect(self._show_explainer)
        run_btn = QPushButton("Run")
        self.run_btn = run_btn
        save_btn = QPushButton("Save → Session"); save_btn.setEnabled(False)
        self.save_btn = save_btn
        for _wd in (nperm_spin, alpha_spin, corr_combo, explain_lbl, run_btn, save_btn):
            sr.addWidget(_wd)
        sr.addStretch(1); lay.addWidget(srow)

        # Plain-language result header (auto-filled on Run) above the terse status.
        header = QLabel("")
        self.header = header
        header.setWordWrap(True)
        header.setStyleSheet("color:#111; font-size:13px; font-weight:600;"
                             " padding:2px 0;")
        header.setToolTip("A between-group difference of the mean spectra (a permutation "
                          "test), not an observed time course.")
        lay.addWidget(header)
        status = QLabel("Pick two groups and press Run.")
        self.status = status
        status.setWordWrap(True); status.setStyleSheet("color:#555;")
        lay.addWidget(status)

        # The confound verdict for the nuclear-vs-cytoplasm templates. ABOVE the plots on purpose:
        # when a run is refused there is no plot, and when it is only warned the caveat has to be
        # read before the figure, not after it. Selectable so the numbers can be copied into a
        # methods section verbatim.
        confound_lbl = QLabel("")
        self.confound_lbl = confound_lbl
        confound_lbl.setWordWrap(True)
        confound_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        confound_lbl.setVisible(False)
        lay.addWidget(confound_lbl)

        mean_plot = pg.PlotWidget()
        self.mean_plot = mean_plot
        _title(mean_plot, "Group mean ± std", _label_css)
        mean_plot.addLegend()
        diff_plot = pg.PlotWidget()
        self.diff_plot = diff_plot
        _title(diff_plot, "Δ preprocessed = B − A", _label_css)
        diff_plot.setXLink(mean_plot)
        raw_diff_plot = pg.PlotWidget()
        self.raw_diff_plot = raw_diff_plot
        _title(raw_diff_plot, "Δ raw = B − A", _label_css)
        raw_diff_plot.setXLink(mean_plot)
        # Compare-template only: EFFECT (Δ, native units, above) and INFERENCE (the studentized t,
        # here) live on SEPARATE axes, because the FWER threshold is on the |t| scale and drawing it
        # over Δ would compare a unitless statistic to native units. Hidden for the other templates,
        # whose statistics (Spearman ρ, the paired sign-flip mean) are unchanged and already carry
        # their own correctly-scaled threshold.
        # The label SPELLS THE STATISTIC OUT ("= Δ / SE"): "t preprocessed" names the panel without
        # saying what a t is, next to a Δ panel that carries both its units and its sign convention.
        t_plot = pg.PlotWidget()
        self.t_plot = t_plot
        _title(t_plot, "t preprocessed = Δ / SE", _label_css)
        t_plot.setXLink(mean_plot)
        raw_t_plot = pg.PlotWidget()
        self.raw_t_plot = raw_t_plot
        _title(raw_t_plot, "t raw = Δ / SE", _label_css)
        raw_t_plot.setXLink(mean_plot)
        # Same five X-linked plots as the Group Stats tab, same scroll-area + readability-floor
        # treatment + the same single shared x-axis caption, from the SAME helpers — so the two
        # stacks cannot drift apart. Unlike Group Stats this stack hides panels per template, so
        # _on_template re-runs the caption placement after every visibility change.
        from raman.analysis.group_stats_panel import (scrollable_plot_stack as _plot_stack,
                                                      label_bottom_axis_of_stack as _label_stack,
                                                      make_interpretation_box as _mk_interp)
        _stack = [mean_plot, diff_plot, t_plot, raw_diff_plot, raw_t_plot]
        self._plot_stack_order = _stack
        # The chemical reading of the result rides INSIDE the same scroll area, below the last panel
        # (see group_stats_panel.make_interpretation_box) — filled by the two comparison templates.
        self.interp_box, self.interp_lbl = _mk_interp()
        lay.addWidget(_plot_stack(_stack, footer=self.interp_box), 1)
        _label_stack(_stack, "Raman Shift (cm⁻¹)", _label_css)   # after they are parented
        from raman.analysis import diff_display as _dd_ask
        _diff_legend = QLabel(_dd_ask.legend_html())
        self._diff_legend = _diff_legend   # swapped per-template (_on_template): diff vs equivalence
        _diff_legend.setStyleSheet("padding:2px 0 4px 2px; color:#333;")
        lay.addWidget(_diff_legend)

        # Explains the analysed wavenumber window (answers "why ~600, not all?").
        wn_note = QLabel("")
        self.wn_note = wn_note
        wn_note.setWordWrap(True); wn_note.setStyleSheet("color:#777; font-size:11px;")
        lay.addWidget(wn_note)

        # Collapsible plain-language interpretation (filled on Run).
        from qtpy.QtWidgets import QGroupBox as _QGB_ask
        means_box = _QGB_ask("What this means")
        self.means_box = means_box
        means_box.setCheckable(True); means_box.setChecked(True)
        _mb_l = QVBoxLayout(means_box); _mb_l.setContentsMargins(8, 4, 8, 6)
        means_lbl = QLabel(""); means_lbl.setWordWrap(True)
        self.means_lbl = means_lbl
        means_lbl.setStyleSheet("color:#222; font-size:12px;")
        _mb_l.addWidget(means_lbl)
        means_box.toggled.connect(means_lbl.setVisible)   # uncheck → collapse content
        means_box.setVisible(False)                       # shown once there's a result
        lay.addWidget(means_box)
        try:
            lay.setSpacing(6)              # a little breathing room between rows/plots
        except Exception:
            _logger.debug("ask-tab layout spacing tweak", exc_info=True)

        _last = {"payload": None}
        self._last = _last

        tmpl_combo.currentIndexChanged.connect(_on_template)
        quest_combo.currentIndexChanged.connect(_on_template)   # toggle difference/equivalence UI






        run_btn.clicked.connect(_run)

        save_btn.clicked.connect(_ask_save)

        w._ask_refresh = _ask_refresh

        if spec is None:
            run_btn.setEnabled(False)
            status.setText("Load band results, then set groups in Explore.")

        _on_template()
        self.root = w


def build_ask_widget(ctx=None, *, _explore_source, _targeting_bridge, _targeting_shared, cfg, _label_css, _draw_diff_on, _gs_sig_mask, _draw_equiv_on=None):
    """Thin factory (roadmap: panel class-wrap). Builds the controller class and returns
    its assembled root widget, so the caller (the AnalysisPanel injection) is unchanged."""
    return _AskPanel(ctx, _explore_source=_explore_source, _targeting_bridge=_targeting_bridge, _targeting_shared=_targeting_shared, cfg=cfg, _label_css=_label_css, _draw_diff_on=_draw_diff_on, _gs_sig_mask=_gs_sig_mask, _draw_equiv_on=_draw_equiv_on).root
