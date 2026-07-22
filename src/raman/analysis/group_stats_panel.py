"""group_stats_panel.py — the Results/Analysis "Group Stats" tab, extracted verbatim from napari_explorer.main()'s _build_group_stats_widget (roadmap E13 stage B). main()-local deps (_explore_source, _targeting_bridge, cfg, _label_css) and the two module-level stats helpers (_draw_diff_on, _gs_sig_mask) are injected as keyword-only params with their original names, so the builder body moved unchanged; Qt/pyqtgraph/numpy/logger are module-level here. main() keeps a thin delegator so the AnalysisPanel injection is unchanged."""

from qtpy.QtCore import Qt
import pyqtgraph as pg
import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.core import qt_worker as _qw

_logger = _get_logger("group_stats")

# --- stacked result plots: a scroll area, and an identity that cannot truncate --------------------
# Shared with the Ask tab (ask_panel imports these), which stacks the SAME five X-linked plots — the
# treatment belongs in one place.
#
# Each panel has to say WHICH ARM it is (preprocessed vs raw, Δ vs t) — that distinction is the whole
# reason the stack exists. It must not be carried by a ROTATED LEFT-AXIS LABEL: pyqtgraph centres
# that label on the axis and lets the view clip whatever overflows (AxisItem.resizeEvent), so a
# vertically clipped panel renders a PLAUSIBLE shorter string — "Δ" is what survives of
# "Δ preprocessed = B − A" — and a reader cannot tell that they are seeing a remnant.
#
# Reserving enough height for the label was the earlier fix, and it cannot work: the Ask tab rewrites
# these identities at runtime, per template and per Run, interpolating USER-TYPED group names
# (f"Δ = {nameB} − {nameA}"). MEASURED in the running app: the build-time minimum reserved room for a
# 169.8 px label and a template then installed a 233.7 px one on a panel whose minimum never moved.
# No constant can bound a string the user types.
#
# So the identity is a HORIZONTAL TITLE above the plotted data (stack_panel_title). Vertical clipping
# removes it whole — an obvious absence you fix by scrolling — instead of shortening it into
# something that still reads as a label. Horizontal text also survives the only clip a full-width
# panel can suffer: the longest identity is ~234 px against the ~796 px the panels actually get.
_MIN_PLOT_HEIGHT_PX = 233   # readability floor for ONE panel of the stacked figure: the title band
                            # (~19 px), the bottom axis with its tick numbers (MEASURED 44 px at the
                            # app's 11 pt CSS) and a data area tall enough to read a difference
                            # spectrum against zero. Also the height the stack has rendered at since
                            # the labels drove it, so this change is a labelling change and not a
                            # resize of the figure.
_PLOT_STACK_SPACING_PX = 6  # gap between stacked panels, so five X-linked axes read as five panels
                            # of one figure rather than one block.


def stack_panel_title(plot, text, label_css=None):
    """Give one stacked panel its identity as a HORIZONTAL title above the plotted data.

    The single place either tab names a panel — see the module note for why this is never a rotated
    left-axis label. ``label_css`` is the app's axis-label CSS (``{"font-size": …, "color": …}``);
    pyqtgraph's title takes the size under a different key (``size``), so it is translated once here
    rather than at all 27 call sites, and every identity stays matched to the axis text around it.
    """
    css = dict(label_css or {})
    opts = {}
    if css.get("color") is not None:
        opts["color"] = css["color"]
    _size = css.get("size") or css.get("font-size")
    if _size:
        opts["size"] = _size
    try:
        plot.setTitle(text, **opts)
    except Exception:          # a plot Qt has already torn down must not break a template switch
        _logger.debug("could not set a stacked panel title", exc_info=True)


def label_bottom_axis_of_stack(plots, text, label_css=None):
    """Put the shared x-axis caption on the LAST VISIBLE plot of an X-linked stack, and nowhere else.

    The panels share ONE wavenumber axis, so five copies of "Raman Shift (cm⁻¹)" are five captions
    for one axis. MEASURED: the caption costs 20.8 px of the ~41 px bottom-axis chrome per panel, in
    a stack that already needed a scroll area because it ran out of height. The tick NUMBERS stay on
    every panel — those are read across panels when comparing a band between arms; the caption is
    read once.

    "Last VISIBLE" rather than "last", because the Ask tab hides panels per template (the
    correlation and equivalence questions drop the two ``t`` panels and sometimes the raw arm), so a
    caption pinned to the bottom panel of the FULL stack would vanish with it. Callers whose stack
    changes visibility must call this again afterwards.

    CALL THIS AFTER THE PLOTS ARE IN A LAYOUT: an unparented widget reports ``isHidden() == True``,
    so on a freshly-built, not-yet-parented stack EVERY panel looks hidden. That case falls back to
    the last plot in the list — captioning the wrong panel is cosmetic, captioning none of them
    silently drops the stack's only x-axis label.
    """
    css = dict(label_css or {})
    last = None
    for _p in plots:
        if not _p.isHidden():
            last = _p
    if last is None and plots:
        last = plots[-1]
    for _p in plots:
        _p.setLabel("bottom", text if _p is last else "", **css)


def _take_the_mouse_off_the_plot(plot, area):
    """Make one stacked plot inert to the mouse, and hand its WHEEL to the surrounding scroller.

    MEASURED on this stack: three wheel notches over the top panel left the scroll position at 0 and
    instead rescaled the shared x-axis from [0, 1] to [−0.71, 1.79] on ALL FIVE panels (``setXLink``
    propagates it), plus the y-axis of the panel under the pointer. On real spectra that silently
    crops the 370–3100 cm⁻¹ window to a plausible-looking sub-range with nothing on screen saying it
    is no longer the full tested window — an operator can read "nothing significant above
    2000 cm⁻¹" off an axis that merely stops there. pyqtgraph's recovery affordance is a hover-only
    ~10 px "A" button in one corner, which nothing announces.

    Two separate things are needed, and the obvious one-liner is not enough:

    * ``setMouseEnabled(x=False, y=False)`` stops drag-pan and drag-zoom, but pyqtgraph's
      ``ViewBox.wheelEvent`` calls ``ev.accept()`` even when scaling is disabled, so the wheel is
      still swallowed.
    * Ignoring the wheel instead does NOT make it fall through: measured here, a wheel event left
      unaccepted on the plot does not propagate up to the QScrollArea (0 → 0 on the scrollbar). So
      the event is FORWARDED explicitly rather than dropped and hoped for.

    The override goes on the PlotWidget (a pyqtgraph ``GraphicsView``), not on the ViewBox, so it
    also covers the axes and the plot margins — every pixel of the panel behaves the same way.

    Losing interactive zoom on these five panels is the intended trade: they are a stacked FIGURE
    read as one comparison, and exploration belongs in the Explore tab.

    The forwarded wheel is handed to the scroll area's own vertical scrollbar — exactly where
    ``QAbstractScrollArea.wheelEvent`` would have sent it — so a notch over a plot moves the stack by
    the same amount as a notch anywhere else in the app, and the reader's offset is never rewritten
    under them. (An earlier version snapped to whole panels here; MEASURED, that made the wheel the
    only gesture with that granularity — the scrollbar arrow moved 20 px and a dragged handle landed
    mid-panel — so touching any other gesture and returning to a plot jumped the stack. It also did
    not deliver what it promised: three of the four ways to scroll never went through it.)
    """
    from qtpy.QtWidgets import QApplication
    try:
        plot.getViewBox().setMouseEnabled(x=False, y=False)
    except Exception:          # a plot without a ViewBox still gets the wheel treatment below
        _logger.debug("could not disable mouse interaction on a stacked plot", exc_info=True)

    def _wheel(ev, _area=area, _send=QApplication.sendEvent):
        _send(_area.verticalScrollBar(), ev)
        ev.accept()            # accepted either way: at the end of the range the stack simply stops
    plot.wheelEvent = _wheel


def scrollable_plot_stack(plots, footer=None):
    """Stack `plots` vertically inside a QScrollArea, each at least _MIN_PLOT_HEIGHT_PX tall.

    ONE floor for the whole stack rather than a per-plot one: the panels are X-linked and read as a
    single stacked figure, so unequal heights would distort the visual comparison between them. It is
    a MINIMUM, not a fixed height — in a tall window the panels expand and the scrollbar disappears.

    ``footer`` (optional) is one widget appended BELOW the last plot, INSIDE the same scroll area —
    the chemical interpretation of the result (see make_interpretation_box), which the operator asked
    to reach by scrolling down past the plots. It is added at stretch 0 so it takes only the height
    its text needs and the plots keep the spare vertical space; a hidden footer (the state before a
    Run) contributes nothing to the layout at all.

    Putting text inside the same scroller is only safe because the wheel is no longer intercepted.
    An earlier version SNAPPED the wheel to whole-panel offsets over a plot while the footer scrolled
    natively, so crossing the plot/text boundary changed granularity mid-gesture. `_take_the_mouse_off
    _the_plot` now forwards a notch to this area's own scrollbar, so a notch moves the same distance
    everywhere in the region and the seam is not observable. See its docstring for why snapping went.
    """
    from qtpy.QtWidgets import QScrollArea, QVBoxLayout, QWidget
    inner = QWidget(); inner_lay = QVBoxLayout(inner)
    inner_lay.setContentsMargins(0, 0, 0, 0)
    inner_lay.setSpacing(_PLOT_STACK_SPACING_PX)
    area = QScrollArea()
    area.setWidgetResizable(True)    # the stack tracks the viewport width, and grows past its height
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    for _p in plots:
        _p.setMinimumHeight(_MIN_PLOT_HEIGHT_PX)
        _take_the_mouse_off_the_plot(_p, area)
        inner_lay.addWidget(_p, 1)      # stretch 1 — with room to spare the plots still EXPAND
    if footer is not None:
        inner_lay.addWidget(footer, 0)
    area.setWidget(inner)
    return area


# --- the chemical interpretation under the plots ------------------------------------------------
# "IF there is a change and WHERE in the spectrum" is what the plots above say; this box adds WHAT —
# which vibrational modes and biomolecules the changed bands are consistent with. The reading itself
# is computed by the Qt-free band_interpretation module; everything here is a label.

INTERPRETATION_TITLE = ("Interpretation — Which Vibrational Modes Are Consistent With The "
                        "Changed Bands")


def interpretation_pointer(interp) -> str:
    """One sentence for the ALWAYS-VISIBLE "What this means" box, naming what waits below the plots.

    MEASURED on the real panel: the interpretation box starts ~2440 px into a ~3500 px stack shown in
    a ~780 px viewport — about three viewport-heights below the fold, at 79% of the scroll range — and
    it appears silently at the same instant the summary box ABOVE the fold fills. The operator gets
    his prose summary in view and has no reason to suspect a much richer block three screens down."""
    if interp is None or not interp.runs:
        return ""
    first = interp.runs[0]
    # No parentheses around the biomolecule: the curated labels already carry their own
    # ("protein (phenylalanine)"), and nesting them reads as a typo.
    what = (f" — {first.candidates[0].biomolecule}" if first.candidates else "")
    n = interp.n_runs
    return (f"Band-by-band chemical reading below the plots: {n} spectral "
            f"{'region' if n == 1 else 'regions'}, largest change at "
            f"{first.peak_cm1:.0f} cm⁻¹{what}.")


def make_interpretation_box():
    """The collapsible interpretation box, as ``(box, label)``.

    Built here rather than in each panel so the Group Stats and Ask stacks cannot drift apart (the
    same reason ``scrollable_plot_stack`` is shared). Starts HIDDEN — there is nothing to interpret
    until a test has run — and is filled by :func:`fill_interpretation`.

    Carries a PERMANENT one-line hedge above the reading. The full standing caveat sits at the bottom
    of the block, after up to a dozen stanzas; an operator who scrolls to his band of interest and
    stops never reaches "It does not establish which molecule changed", so the short form rides at
    the top where it cannot be scrolled past."""
    from qtpy.QtWidgets import QGroupBox, QVBoxLayout, QLabel
    from raman.analysis import band_interpretation as _bi
    box = QGroupBox(INTERPRETATION_TITLE)
    box.setCheckable(True); box.setChecked(True)
    _l = QVBoxLayout(box); _l.setContentsMargins(8, 4, 8, 6)
    lede = QLabel(_bi.INTERPRETATION_LEDE); lede.setWordWrap(True)
    # NO foreground colour anywhere in this box. The app pins napari's LIGHT theme
    # (napari_explorer.main: `viewer.theme = "light"`, palette window #efebe9 / windowText #3b3a39),
    # but the theme is a one-line change and the console can flip it at runtime, so a fixed
    # "color:#222" like the sibling labels use would be a latent grey-on-grey defect rather than a
    # present one. Inheriting the widget palette is correct under either theme.
    # (The earlier note here claimed the app runs the DARK theme — it does not. The palette-inheriting
    # choice is still right; only the stated reason was wrong. Do not "fix" it back to #222.)
    lede.setStyleSheet("font-size:11px; font-style:italic;")
    _l.addWidget(lede)
    lbl = QLabel(""); lbl.setWordWrap(True)
    lbl.setTextFormat(Qt.TextFormat.RichText)
    lbl.setStyleSheet("font-size:12px;")
    _l.addWidget(lbl)
    for _w in (lede, lbl):
        box.toggled.connect(_w.setVisible)  # uncheck → collapse the content, keep the header
    box.setVisible(False)
    return box, lbl


def clear_interpretation(box, lbl):
    """Hide + blank the interpretation (a template switch, or a run that produced no result)."""
    lbl.setText("")
    box.setVisible(False)


_ASSIGNMENT_ROWS = {"rows": None}       # process-wide cache; see _assignment_rows


def _assignment_rows():
    """The curated table, loaded + validated + fingerprinted ONCE per process.

    ``load_band_assignments`` re-reads the JSON, re-validates every row and re-computes a SHA-256
    content fingerprint. That is the right thing to do once; doing it on every Run is pure waste, and
    the asset cannot change under a running app (it ships inside the package)."""
    if _ASSIGNMENT_ROWS["rows"] is None:
        from raman.analysis.chem_priors import band_assignments as _ba
        _ASSIGNMENT_ROWS["rows"] = _ba.load_band_assignments()
    return _ASSIGNMENT_ROWS["rows"]


def fill_interpretation(box, lbl, wn, effect, sig, positive_label, negative_label, *,
                        arm_label="", correction_label="", alpha=None, arm_note="",
                        template_note="", sig_raw=None, peak_phrase="largest change"):
    """Render the interpretation of one finished result into ``lbl`` and reveal ``box``.

    ``effect`` is the SIGNED native-unit effect the Δ plot draws (never the studentized t — the
    reading is about the direction and size of the change, not the test statistic) and ``sig`` the
    significance mask of the selected correction, so the text and the coloured dots above it are
    always the same decision. ``positive_label`` / ``negative_label`` are the operator's own group
    names, matching the sign convention of ``effect``.

    ``arm_label`` / ``correction_label`` / ``alpha`` / ``arm_note`` / ``sig_raw`` say WHICH of the
    co-primary arms was read and under which decision rule. These panels stack a raw and a
    preprocessed difference plot; without this the block silently summarises one arm of a two-arm
    result. ``sig_raw`` must be on the same wavenumber axis as ``sig`` — pass None when it is not.

    A failure anywhere in the reading is REPORTED IN THE BOX, not swallowed into an empty one and not
    allowed to escape: "no curated assignment" must never be indistinguishable from "the curated
    table did not load", and the chemistry is an ADD-ON to a finished statistical result — a defect
    here must not take the result's own summary and plots down with it. The exception is logged with
    a traceback (RAMAN_LOG_LEVEL=DEBUG is not needed for a warning), so it is not lost either.

    Returns the :class:`band_interpretation.Interpretation`, or None if the reading failed — callers
    pass that straight to :func:`interpretation_pointer`, which renders nothing for None."""
    from raman.analysis import band_interpretation as _bi
    try:
        interp = _bi.interpret(
            wn, effect, sig, positive_label=positive_label, negative_label=negative_label,
            assignments=_assignment_rows(), sig_raw=sig_raw, arm_label=arm_label,
            correction_label=correction_label, alpha=alpha, arm_note=arm_note,
            template_note=template_note, peak_phrase=peak_phrase)
        html = _bi.interpretation_html(interp)
    except Exception as _e:
        _logger.warning("the band-by-band chemical reading could not be produced", exc_info=True)
        lbl.setText("This result could not be read chemically — the curated band-assignment table "
                    f"did not load, or the reading failed ({_e}). The statistics above are "
                    "unaffected.")
        box.setVisible(True)
        return None
    lbl.setText(html)
    box.setVisible(True)
    return interp


def build_group_stats_widget(ctx=None, *, _explore_source, _targeting_bridge, cfg, _label_css, _draw_diff_on, _gs_sig_mask):
    """Results tab: compare two groups of per-cell spectra with a per-wavenumber
    two-tailed PERMUTATION test (group_stats.permutation_test) + FWER/FDR
    correction + a preprocessing-sensitivity check. ctx=None (legacy Analysis)
    uses the area-scan artifacts + A/B groups; Results uses ctx (acquisition FL
    gate or A/B). Reports the permutation test on the PREPROCESSED and the truly-RAW
    spectra as CO-PRIMARY (stacked difference plots), plus the preprocessing-
    sensitivity check — the Fixable Blue stain is UV-excited, so raw carries no
    532 nm stain-fluorescence artifact and is a valid headline result."""
    from raman.analysis import group_stats as _gsx
    # These Qt widgets are NOT in this nested scope by default (siblings import
    # them locally, e.g. the flat-field method combo) — import them here so the
    # Group Stats tab actually builds. (Was a latent NameError masked until the
    # analysis panel built far enough to reach this third tab.)
    from qtpy.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QSpinBox,
        QDoubleSpinBox, QCheckBox, QPushButton)
    w = QWidget(); lay = QVBoxLayout(w)
    _gg = None if ctx is None else getattr(ctx, "gate_group", None)

    row1 = QWidget(); r1 = QHBoxLayout(row1); r1.setContentsMargins(0, 0, 0, 0)
    grp_combo = QComboBox()
    if _gg:
        grp_combo.addItem("Fluorescence Gate", "gate")
    grp_combo.addItem("Named groups", "ab")
    ref_combo = QComboBox(); oth_combo = QComboBox()
    corr_combo = QComboBox()
    for _cn, _cd in (("Max-stat FWER", "fwer"), ("Permutation-FDR", "fdr"),
                     ("Raw p", "raw")):
        corr_combo.addItem(_cn, _cd)
    nperm_spin = QSpinBox(); nperm_spin.setRange(200, 500000)
    nperm_spin.setSingleStep(1000); nperm_spin.setValue(5000); nperm_spin.setPrefix("N=")
    alpha_spin = QDoubleSpinBox(); alpha_spin.setRange(0.001, 0.5)
    alpha_spin.setDecimals(3); alpha_spin.setSingleStep(0.01); alpha_spin.setValue(0.05)
    alpha_spin.setPrefix("α=")
    # "What does this test do?" — a link sitting immediately right of the correction dropdown, the
    # control whose three entries are hardest to read cold. Opens the MODELESS explainer window
    # (stats_explainer), so the operator can keep the plots in view while reading about them. A link
    # rather than a button on purpose: it is a hint, and one more push-button in this row would read
    # as another action next to Run.
    from raman.analysis import stats_explainer as _sx_gs
    explain_lbl = QLabel(f'<a href="#stats-explainer" style="color:#2f6fdb;">'
                         f'{_sx_gs.EXPLAINER_LINK_TEXT}</a>')
    explain_lbl.setToolTip(_sx_gs.EXPLAINER_LINK_TOOLTIP)
    explain_lbl.setTextFormat(Qt.TextFormat.RichText)
    explain_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                        | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
    explain_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
    for _wd in (QLabel("Group by:"), grp_combo, QLabel("A (ref):"), ref_combo,
                QLabel("B:"), oth_combo):
        r1.addWidget(_wd)
    r1.addStretch(1); lay.addWidget(row1)

    # The test SETTINGS get their own row: row 1 answers "what am I comparing", this one answers
    # "how is it tested". Measured, not cosmetic — the Results pane is 798 px wide on the operator's
    # window, and the single combined row needed 807 px BEFORE the explainer link and 956 px with
    # it, so Qt was silently shrinking the correction dropdown and both spin boxes below the text
    # they have to show ("Max-sta", "N=5"). Same class of defect as the clipped studentized-t axis
    # labels fixed in 912183c. Split, this row needs 484 px of the 798 and nothing is cut.
    rowt = QWidget(); rt = QHBoxLayout(rowt); rt.setContentsMargins(0, 0, 0, 0)
    for _wd in (corr_combo, explain_lbl, nperm_spin, alpha_spin):
        rt.addWidget(_wd)
    rt.addStretch(1); lay.addWidget(rowt)

    row2 = QWidget(); r2 = QHBoxLayout(row2); r2.setContentsMargins(0, 0, 0, 0)
    sens_chk = QCheckBox("Sensitivity across preprocessing variants")
    run_btn = QPushButton("Run Permutation Test")
    save_btn = QPushButton("Save Result → Session"); save_btn.setEnabled(False)
    for _wd in (sens_chk, run_btn, save_btn):
        r2.addWidget(_wd)
    r2.addStretch(1); lay.addWidget(row2)

    # ONE x-axis caption for the whole X-linked stack, applied by label_bottom_axis_of_stack below.
    # Each panel's IDENTITY is a horizontal title (stack_panel_title), never a rotated left-axis
    # label — see the module note: a clipped rotated label reads as a shorter, plausible identity.
    mean_plot = pg.PlotWidget()
    stack_panel_title(mean_plot, "Group mean ± std", _label_css)
    mean_plot.addLegend()
    diff_plot = pg.PlotWidget()
    stack_panel_title(diff_plot, "Δ preprocessed = B − A", _label_css)
    diff_plot.setXLink(mean_plot)
    # EFFECT and INFERENCE are drawn on SEPARATE axes: Δ (native units, above) is the
    # interpretable size of the difference; the studentized t (unitless, here) is what the
    # p-values and the significance threshold are actually computed from. The FWER threshold
    # belongs on THIS axis only — drawing it over Δ would compare a t to native units.
    # The title SPELLS THE STATISTIC OUT ("= Δ / SE"): "t preprocessed" alone names the panel
    # without saying what a t is, and the Δ panel directly above it carries both its units and its
    # sign convention — so the two axes read as comparable quantities when they are not.
    t_plot = pg.PlotWidget()
    stack_panel_title(t_plot, "t preprocessed = Δ / SE", _label_css)
    t_plot.setXLink(mean_plot)
    # Co-primary RAW difference spectrum, stacked below the preprocessed one and
    # X-linked. Raw and preprocessed are reported side by side (the Fixable Blue
    # stain is UV-excited, so raw carries no 532 nm stain-fluorescence artifact).
    raw_diff_plot = pg.PlotWidget()
    stack_panel_title(raw_diff_plot, "Δ raw = B − A", _label_css)
    raw_diff_plot.setXLink(mean_plot)
    raw_t_plot = pg.PlotWidget()
    stack_panel_title(raw_t_plot, "t raw = Δ / SE", _label_css)
    raw_t_plot.setXLink(mean_plot)
    _stack = [mean_plot, diff_plot, t_plot, raw_diff_plot, raw_t_plot]
    # The chemical reading rides INSIDE the plot scroll area, below the last panel: the operator
    # scrolls down past the results to read what the changed bands are.
    interp_box, interp_lbl = make_interpretation_box()
    lay.addWidget(scrollable_plot_stack(_stack, footer=interp_box), 1)
    label_bottom_axis_of_stack(_stack, "Raman Shift (cm⁻¹)", _label_css)   # after they are parented
    from raman.analysis import diff_display as _dd_gs
    _diff_legend = QLabel(_dd_gs.legend_html())
    _diff_legend.setStyleSheet("padding:2px 0 4px 2px; color:#333;")
    lay.addWidget(_diff_legend)
    status = QLabel("Pick two groups and press Run.")
    status.setWordWrap(True); status.setStyleSheet("color:#333;")
    lay.addWidget(status)

    # Collapsible plain-language interpretation (filled on Run).
    from qtpy.QtWidgets import QGroupBox as _QGB_gs
    means_box = _QGB_gs("What this means")
    means_box.setCheckable(True); means_box.setChecked(True)
    _mbg_l = QVBoxLayout(means_box); _mbg_l.setContentsMargins(8, 4, 8, 6)
    means_lbl = QLabel(""); means_lbl.setWordWrap(True)
    means_lbl.setStyleSheet("color:#222; font-size:12px;")
    _mbg_l.addWidget(means_lbl)
    means_box.toggled.connect(means_lbl.setVisible)
    means_box.setVisible(False)
    lay.addWidget(means_box)

    _last = {"payload": None}
    # One explainer window per panel, handed back to show_explainer so repeated clicks re-raise it
    # instead of stacking copies (and so a window Qt has destroyed is rebuilt, not resurrected).
    _explainer = {"dlg": None}

    def _show_explainer(*_a):
        _explainer["dlg"] = _sx_gs.show_explainer(owner=w, parent=w,
                                                  existing=_explainer["dlg"])
    explain_lbl.linkActivated.connect(_show_explainer)

    def _spec_ids_wn():
        spec, ids = ctx.get_data(); wn = ctx.wavenumbers
        return spec, ids, wn

    def _populate_groups(*_a):
        ref_combo.clear(); oth_combo.clear()
        if grp_combo.currentData() == "gate" and _gg:
            for _L in sorted({str(v) for v in _gg.values()}):
                ref_combo.addItem(_L, _L); oth_combo.addItem(_L, _L)
            if oth_combo.count() > 1:
                oth_combo.setCurrentIndex(1)
        else:
            _grp = _explore_source.get_groups() or {}
            _names = sorted({str(v) for v in _grp.values()})
            for _n in _names:
                ref_combo.addItem(_n, _n); oth_combo.addItem(_n, _n)
            if oth_combo.count() > 1:
                oth_combo.setCurrentIndex(1)   # default B to a different name
    grp_combo.currentIndexChanged.connect(_populate_groups); _populate_groups()

    def _group_sets(ids):
        """(a_set, b_set) of cell ids for the chosen grouping, or (None, msg)."""
        if grp_combo.currentData() == "gate" and _gg:
            a_lab = ref_combo.currentData(); b_lab = oth_combo.currentData()
            if a_lab == b_lab:
                return None, "Pick two DIFFERENT gate groups for A and B."
            a = {int(c) for c, L in _gg.items() if str(L) == a_lab}
            b = {int(c) for c, L in _gg.items() if str(L) == b_lab}
        else:  # named groups (Results): distinct user-typed names in _groups
            _grp = _explore_source.get_groups() or {}
            a_lab = ref_combo.currentData() or ref_combo.currentText()
            b_lab = oth_combo.currentData() or oth_combo.currentText()
            if a_lab == b_lab:
                return None, "Pick two DIFFERENT groups."
            a = {int(c) for c, L in _grp.items() if str(L) == str(a_lab)}
            b = {int(c) for c, L in _grp.items() if str(L) == str(b_lab)}
        return a, b

    def _variant_factories():
        from raman.imaging.preprocess import RamanPreprocessor, preprocessor_from_config
        base = preprocessor_from_config(cfg)

        def mk(bm, nz):
            def _f(_bm=bm, _nz=nz):
                return RamanPreprocessor(
                    despike_enabled=base.despike_enabled,
                    despike_threshold=base.despike_threshold,
                    despike_window=base.despike_window,
                    crop_enabled=base.crop_enabled, crop_range=base.crop_range,
                    baseline_enabled=True, baseline_method=_bm,
                    baseline_lam=base.baseline_lam,
                    baseline_poly_order=base.baseline_poly_order,
                    baseline_asls_p=base.baseline_asls_p,
                    denoise_enabled=base.denoise_enabled,
                    sg_window=base.sg_window, sg_polyorder=base.sg_polyorder,
                    normalize_enabled=_nz, norm_method="l2",
                    # The variants probe BASELINE and NORMALISATION sensitivity, so every one of
                    # them must sit in the SAME spectral representation as the primary arm. Drop
                    # the substrate correction here and the "sensitivity across preprocessing
                    # variants" panel would silently be a comparison across representations —
                    # which is the one comparison the whole policy-id machinery exists to stop.
                    substrate_correction=base.substrate_correction)
            return _f
        cand = [("arpls+L2", mk("arpls", True)), ("arpls, no-L2", mk("arpls", False)),
                ("imodpoly+L2", mk("imodpoly", True))]   # was "poly" (unsupported → silently dropped)
        ok = []
        for nm, f in cand:                     # keep only variants that construct
            try:
                f()
                ok.append((nm, f))
            except Exception:
                _logger.warning("preprocessing sensitivity-analysis variant silently dropped", exc_info=True)
        return ok

    def _stale_guard():
        """Invalidate everything that belongs to the PREVIOUS result. Called on every path that
        leaves without producing a new one.

        The plots go stale too, but they carry no group names; the interpretation prints "Higher in
        Dead" in bold, so a run abandoned after the operator re-pointed B at a different group would
        leave a named chemical claim about a comparison that was never made. Same reasoning as the
        stale-Save guard it sits next to."""
        save_btn.setEnabled(False)
        clear_interpretation(interp_box, interp_lbl)

    def _run(*_a):
        spec, ids, wn = _spec_ids_wn()
        if spec is None or len(spec) == 0:
            status.setText("No spectra loaded (load band results, then open Results).")
            _stale_guard(); return
        gs_ = _group_sets(ids)
        if gs_[0] is None:
            status.setText(gs_[1]); _stale_guard(); return
        a_set, b_set = gs_
        # Labels for the status line + plot legend. Gate/named branches carry
        # real names in the combos; the legacy ctx=None A/B path has none.
        if ctx is None and grp_combo.currentData() == "ab":
            a_lab, b_lab = "A", "B"
        else:
            a_lab = ref_combo.currentData() or ref_combo.currentText() or "A"
            b_lab = oth_combo.currentData() or oth_combo.currentText() or "B"
        ids = np.asarray(ids)
        in_a = np.array([int(c) in a_set for c in ids])
        in_b = np.array([int(c) in b_set for c in ids])
        keep = in_a | in_b
        if in_a.sum() < 1 or in_b.sum() < 1:
            status.setText("Each group needs ≥1 cell with spectra "
                           "(freeze A/B in Explore, or check the gate labels).")
            _stale_guard(); return
        X = np.asarray(spec)[keep]; mask_b = in_b[keep]; wn = np.asarray(wn)
        n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
        corr = corr_combo.currentData()
        # Snapshot every shared-state / widget input on the MAIN thread before scheduling; the compute
        # runs on a worker thread and must touch NO Qt and no live state (see qt_worker.run_task).
        st = _targeting_bridge.state or {}
        br = st.get("band_results")
        _bgv = st.get("background_spectrum")
        _ctx_is_not_none = ctx is not None
        _sens_on = sens_chk.isChecked()
        _grouping = grp_combo.currentText()   # snapshot: read here, not in _display (a later turn)
        # Stale-result guard: the previous result's Save AND its chemical reading are invalidated the
        # moment a new run starts, so a click during the async recompute can't persist the old
        # payload and the old band names can't be read as this run's. _display refills both.
        _stale_guard()

        def _compute():
            # Qt-FREE heavy half — pure numpy/stats on the snapshotted locals. seed=0 is unchanged, so
            # every number is identical to the old inline path; only WHERE it runs changed.
            res = _gsx.permutation_test(X, mask_b, n_perm=n_perm, alpha=alpha, seed=0)
            # CO-PRIMARY raw test: truly-raw per-cell spectra for the SAME cells
            # (from band_results), same labels. Always run when raw is available so
            # raw and preprocessed are reported side by side.
            res_raw = None; raw_X = None; raw_wn = None
            _raw_full = None; _raw_wn_full = None
            # Only join raw from band_results on the band-results Results path
            # (ctx is not None). The legacy ctx=None Analysis tab uses a SEPARATE
            # area-scan pipeline whose ids must not be mapped onto band_results (a
            # different segmentation source) — that could mispair cells.
            if _ctx_is_not_none and br is not None:
                # ONE pure join (coprimary.raw_coprimary_matrix): id->row join
                # (None if any id missing), background subtraction, and a
                # searchsorted crop to the SAME wavenumber window the preprocessed
                # test uses (identical across Group-Stats / Ask). The FULL raw is
                # retained for the sensitivity analysis (which crops its own
                # variants); the CROPPED arm is None on an empty/degenerate window
                # (the canonical no-uncropped-fallback behavior).
                from raman.analysis import coprimary as _cop
                _rc = _cop.raw_coprimary_matrix(br, ids[keep], wn, _bgv)
                if _rc is not None:
                    _raw_full, _raw_wn_full = _rc.full_X, _rc.full_wn
                    if _rc.X is not None:
                        raw_X, raw_wn = _rc.X, _rc.wn
                        res_raw = _gsx.permutation_test(raw_X, mask_b, n_perm=n_perm,
                                                        alpha=alpha, seed=0)
            sens = None
            if _sens_on and _raw_full is not None:
                # Sensitivity gets the FULL raw (its variants do their own crop).
                sens = _gsx.sensitivity(
                    _raw_full, _raw_wn_full, mask_b, _variant_factories(),
                    n_perm=n_perm, alpha=alpha, seed=0, correction=corr)
            return {"res": res, "res_raw": res_raw, "raw_X": raw_X,
                    "raw_wn": raw_wn, "sens": sens}

        def _error(_e):
            # busy re-enables run_btn on this terminal callback.
            status.setText(f"Error: {_e}")
            _stale_guard()      # a failed run must not leave the last run's chemistry on screen

        def _display(_bundle):
            # Runs on the MAIN thread (qt_worker delivers on_done there) — verbatim post-compute block.
            res = _bundle["res"]; res_raw = _bundle["res_raw"]
            raw_X = _bundle["raw_X"]; raw_wn = _bundle["raw_wn"]; sens = _bundle["sens"]
            _draw(X, mask_b, wn, res, corr, raw_X, raw_wn, res_raw,
                  a_name=a_lab, b_name=b_lab)
            sig = _sig_mask(res, corr)
            msg = (f"{a_lab} (n={res.n_a}) vs {b_lab} (n={res.n_b}) · N={n_perm} · "
                   f"{corr.upper()} @ α={alpha}  —  Preprocessed: {int(np.sum(sig))} sig")
            if res_raw is not None:
                sig_r = _sig_mask(res_raw, corr)
                msg += f" · Raw: {int(np.sum(sig_r))} sig"
                _wn_a = np.asarray(wn)
                if (raw_wn.shape == _wn_a.shape and np.allclose(raw_wn, _wn_a)):
                    msg += f" · agree on {int(np.sum(sig & sig_r))}"
                else:
                    msg += " (raw/preproc wavenumber axes differ — not per-wn comparable)"
            else:
                msg += " · Raw: n/a (no band_results loaded)"
            if sens is not None:
                msg += (f"  ·  robust across {len(sens['variants'])} preproc "
                        f"variants: {int(np.sum(sens['agreement']))}")
            status.setText(msg)

            # "What this means" — raw vs preprocessed + sensitivity robustness (neutral).
            from raman.analysis import ask_summary as _asg
            _n_pre = int(np.sum(sig))
            _sig_rg = None; _al = False
            if res_raw is not None:
                _sig_rg = _sig_mask(res_raw, corr); _wn_g = np.asarray(wn)
                _al = bool(raw_wn.shape == _wn_g.shape and np.allclose(raw_wn, _wn_g))
                _n_raw = int(np.sum(_sig_rg))
                _n_agree = int(np.sum(sig & _sig_rg)) if _al else 0
            else:
                _n_raw = 0; _n_agree = 0
            _rvpg = _asg.raw_vs_preprocessed(_n_pre, _n_raw, _n_agree, np.asarray(wn).size)
            _gp = [f"Comparing {a_lab} (n={res.n_a}) and {b_lab} (n={res.n_b}).",
                   f"Preprocessed (shape / composition): {_rvpg['n_pre']} significant.",
                   (f"Raw (amplitude and shape): {_rvpg['n_raw']}"
                    + (f"; {_rvpg['n_agree']} agree." if res_raw is not None else "."))]
            if _rvpg["raw_broad"]:
                _gp.append("The raw difference is broad — an overall-amplitude effect, "
                           "not band-specific; preprocessed isolates the composition "
                           "bands.")
            _hg = _asg.compare_highlights(res.delta, sig, np.asarray(wn), res.p_raw)
            if _hg is not None:
                _gp.append(f"Largest preprocessed change: ~{_hg['wn']:.0f} cm⁻¹ "
                           f"({a_lab}→{b_lab} the signal "
                           f"{'rises' if _hg['rises'] else 'falls'} there).")
            if sens is not None:
                _rb = _asg.robustness(int(np.sum(sens['agreement'])), _n_pre,
                                      len(sens['variants']))
                _extra = (" The finding depends on the preprocessing choice; interpret "
                          "cautiously." if _rb['label'] == 'not robust'
                          else (" Stable regardless of preprocessing."
                                if _rb['label'] == 'robust' else ""))
                _gp.append(f"Robustness: {_rb['n_agree']} of {_rb['n_pre']} significant "
                           f"bands hold under all {_rb['n_variants']} preprocessing "
                           f"variants — {_rb['label']}." + _extra)
            # WHAT the changed bands are: the preprocessed Δ (native units, the panel the operator
            # reads for direction) with the SAME significance mask the dots above are coloured by.
            # b_lab is the positive direction because delta = mean_B − mean_A. The RAW co-primary
            # mask rides along ONLY when the two arms share a wavenumber axis (_al above) — this
            # panel is deliberately co-primary and an unlabelled reading of one arm renders a
            # preprocessed-only, composition-under-L2 finding identically to one significant in both.
            _cname = {"fwer": "Max-stat FWER", "fdr": "Permutation-FDR",
                      "raw": "Raw p (uncorrected)"}.get(corr, str(corr))
            _interp = fill_interpretation(
                interp_box, interp_lbl, np.asarray(wn), res.delta, sig, b_lab, a_lab,
                arm_label="Preprocessed arm", correction_label=_cname, alpha=alpha,
                arm_note=("Read from the preprocessed Δ (baseline-corrected, L2-normalised) and its "
                          f"significance mask. Because the spectra are L2-normalised, “higher in "
                          f"{b_lab}” means a larger share of that cell's total Raman signal at this "
                          "shift, not a higher absolute amount."),
                sig_raw=(_sig_rg if (res_raw is not None and _al) else None))
            # ...and SAY SO in the always-visible box, which is the only part of this the operator
            # can see without scrolling three screens.
            _ptr = interpretation_pointer(_interp)
            if _ptr:
                _gp.append(_ptr)
            means_lbl.setText("  ".join(_gp))
            means_box.setVisible(True)

            _last["payload"] = {"res": res, "res_raw": res_raw, "raw_wn": raw_wn,
                                "wn": wn, "corr": corr, "alpha": alpha,
                                "n_perm": n_perm, "grouping": _grouping,
                                "group_a": a_lab, "group_b": b_lab, "sens": sens}
            save_btn.setEnabled(True)   # run_btn is re-enabled by the busy convention

        # Off-thread: the per-wavenumber permutation test(s) + sensitivity run on a worker; the display
        # block above draws on the main thread via on_done. group="group-stats" auto-cancels a superseded
        # re-run (and suppresses its stale on_done). busy disables Run + paints the status while it runs.
        _qw.run_task(
            _compute, on_done=_display, on_error=_error, group="group-stats",
            name="group-stats",
            busy=(run_btn, status,
                  f"Running {n_perm} permutations over {X.shape[1]} wavenumbers…"))
    run_btn.clicked.connect(_run)

    def _sig_mask(res, corr):
        """Thin wrapper over the panel-scope shared helper (see _gs_sig_mask)."""
        return _gs_sig_mask(res, corr)

    def _draw_diff(plot, wn, res, corr):
        """Draw one difference spectrum (Δ = B − A, NATIVE units) via the shared
        _draw_diff_on helper. Deliberately NO threshold guides: since 2026-07-21 the
        significance threshold is on the studentized |t| scale — see _draw_t."""
        _draw_diff_on(plot, wn, res.delta, _gs_sig_mask(res, corr), Qt=Qt)

    def _draw_t(plot, wn, res, corr):
        """Draw the studentized statistic — the quantity the p-values and both
        significance masks come from; FWER draws its ±threshold guide lines here."""
        _draw_diff_on(plot, wn, res.t_stat, _gs_sig_mask(res, corr),
                      fwer_threshold=(res.fwer_threshold_t if corr == "fwer" else None),
                      Qt=Qt)

    def _draw(X, mask_b, wn, res, corr, raw_X=None, raw_wn=None, res_raw=None,
              a_name="A", b_name="B"):
        # Group mean±std uses the PREPROCESSED spectra (the interpretable, baseline-
        # removed picture); the two difference spectra below it are the co-primary
        # statistical result — preprocessed and raw, each with its own significance.
        mean_plot.clear()
        for _mask, _name, _col in ((~mask_b, a_name, (31, 119, 180)),
                                   (mask_b, b_name, (214, 39, 40))):
            m = X[_mask].mean(0); s = X[_mask].std(0)
            up = mean_plot.plot(wn, m + s, pen=None)
            lo = mean_plot.plot(wn, m - s, pen=None)
            mean_plot.addItem(pg.FillBetweenItem(up, lo, brush=(*_col, 40)))
            mean_plot.plot(wn, m, pen=pg.mkPen(_col, width=2), name=_name)
        _draw_diff(diff_plot, wn, res, corr)
        _draw_t(t_plot, wn, res, corr)
        raw_diff_plot.clear(); raw_t_plot.clear()
        if res_raw is not None and raw_wn is not None:
            _draw_diff(raw_diff_plot, raw_wn, res_raw, corr)
            _draw_t(raw_t_plot, raw_wn, res_raw, corr)

    def _save(*_a):
        import datetime as _dt, os as _os_gs
        from raman.core import provenance as _prov
        pay = _last["payload"]
        if pay is None:
            return
        res = pay["res"]
        # Provenance stamp: params + git commit + timestamp.
        _commit = "unknown"
        try:
            import subprocess as _sp
            _commit = _sp.check_output(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=_os_gs.path.dirname(_os_gs.path.abspath(__file__)),
                stderr=_sp.DEVNULL).decode().strip() or "unknown"
        except Exception:
            _logger.debug("git commit provenance stamp left as unknown", exc_info=True)
        payload = {
            "wavenumbers": np.asarray(pay["wn"]).tolist(),
            "delta": np.asarray(res.delta).tolist(),
            # The studentized statistic the p-values and both masks are computed from — persisted
            # alongside `delta` (the native-unit effect) so a saved result can be re-read without
            # guessing which quantity was tested.
            "t_stat": _prov.jsonsafe_list(res.t_stat),
            "stat_kind": res.stat_kind,
            "p_raw": np.asarray(res.p_raw).tolist(),
            "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
            "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
            # Wavenumbers excluded as UNTESTABLE (no within-group dispersion), so a "N significant
            # of M" figure is read against the number actually testable.
            "degenerate_wn": np.asarray(res.degenerate_wn).astype(int).tolist(),
            # Standardized per-wavenumber effect size (Cohen's d) — additive reporting so a saved
            # significant band records its MAGNITUDE, not just its p-value (the p-values are unchanged).
            # jsonsafe_list maps any undefined (NaN) band to None so the persisted result is valid JSON.
            "effect_size": _prov.jsonsafe_list(res.effect_size),
            "effect_kind": res.effect_kind,
            "params": {"preprocessing": _prov.preprocessing_params(cfg),
                       "grouping": pay["grouping"], "group_a": pay["group_a"],
                       "group_b": pay["group_b"], "correction": pay["corr"],
                       "n_perm": pay["n_perm"], "alpha": pay["alpha"],
                       "n_a": res.n_a, "n_b": res.n_b,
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
                               "CO-PRIMARY: preprocessed here + raw in the 'raw' block",
                       "git_commit": _commit,
                       "saved_at": _dt.datetime.now().isoformat(timespec="seconds")},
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
        if pay["sens"] is not None:
            payload["sensitivity_agreement"] = \
                np.asarray(pay["sens"]["agreement"]).astype(int).tolist()
            # Per-variant preprocessing behind the sensitivity agreement (arpls+L2 / arpls no-L2 /
            # poly+L2 that construct), so the sensitivity arm is reproducible too.
            payload["sensitivity_variants"] = _prov.variant_preprocessing(_variant_factories)
        _st = _targeting_bridge.state
        if _st is not None:
            _st["group_stats_result"] = payload   # bundled into the next session save
        status.setText(status.text() + "  ✓ saved to session (and stamped with "
                       f"commit {_commit}).")
    save_btn.clicked.connect(_save)
    return w
