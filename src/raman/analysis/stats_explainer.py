"""stats_explainer.py — the bench-side explanation of the two-group permutation test.

Why this module exists. On 2026-07-21 the two-group comparison behind the Group Stats tab and
the Ask tab's Compare template moved from a plain difference of means to the STUDENTIZED (Welch)
statistic, and the significance threshold moved with it onto a separate, unitless ``t`` axis (see
``group_stats.py`` and the RESEARCH_NOTEBOOK entry of that date). The operator reading those
plots at the microscope is a scientist, not a statistician: the panels now show two axes per arm,
a threshold that lives on only one of them, and a correction dropdown whose three entries control
three genuinely different things. None of that is self-explanatory, and a wrong reading of it is
a wrong result in a paper.

So the content lives HERE, as a pure function of nothing — no Qt, no state, no dependence on the
current run. ``explainer_sections()`` returns the structure, ``explainer_html()`` renders it, and
both are unit-testable without ever constructing a widget (test_stats_explainer.py). The dialog
builder at the bottom is a thin shell around that text; it borrows the app's shared chrome from
``raman.app.dialogs`` (themed look + the ``hide_in_capture`` flag transient windows need so they
do not flash on the operator's screen during an offscreen capture) rather than inventing its own.

The window is deliberately MODELESS: the operator reads it WHILE looking at the plots it
describes, so it must not trap the workflow. The caller owns the returned window and passes it
back as ``existing`` on the next click, so repeated clicks re-raise one window instead of
stacking copies.

Every number quoted in the text is measured and is traceable to the RESEARCH_NOTEBOOK entry for
2026-07-21 (the 0.108-vs-0.05 calibration failure, the ~92-of-668 max-statistic concentration)
or to ``group_stats.py`` itself (the formula, the degenerate-column exclusion). Nothing here is
illustrative or invented — if a figure in this file cannot be pointed at a measurement, it does
not belong in front of the operator.

AND IT MUST SAY WHAT KIND OF MEASUREMENT IT IS. The 10.8% / 4.4% / 5.1% error rates come from an
H0-TRUE SIMULATION at the real group sizes and SD ratio, not from the operator's own cells — a
false-positive rate cannot be measured on real data, which has no ground truth about which
wavenumbers differ. An earlier draft called them "measured on this dataset", which tells a bench
scientist the opposite of the truth about a figure he would repeat in a methods section. Keep the
provenance attached to the number (see test_stats_explainer.py).
"""
from __future__ import annotations

from collections import namedtuple

#: One block of the explainer. ``body`` is a tuple of paragraph strings; ``bullets`` is a tuple of
#: ``(lead, text)`` pairs rendered as a definition-ish list (``lead`` is bolded, may be "").
Section = namedtuple("Section", "heading body bullets")

#: A literature reference, kept split so a renderer can style the parts (and so a test can assert
#: on the year / source without regexing prose).
Citation = namedtuple("Citation", "authors year source note")

#: Window title — Title Case, no ellipsis (house dialog style, see app/dialogs.py).
EXPLAINER_TITLE = "How This Test Works"

#: Label of the affordance that opens it. Spelled out fully, first letter capitalised.
EXPLAINER_LINK_TEXT = "What does this test do?"

#: Tooltip on that affordance — one line, says what opens.
EXPLAINER_LINK_TOOLTIP = ("Open a plain-language explanation of the permutation test, the "
                          "correction options, and the two plot axes")


def _sections():
    """The section list, built once by :func:`explainer_sections` (which hands out a copy-safe
    tuple). Split out only to keep the public function a one-liner that is obviously pure."""
    return (
        Section(
            heading="What the test asks",
            body=(
                "For each wavenumber on its own: is the average signal in group B different from "
                "the average in group A by more than the cell-to-cell scatter would produce by "
                "chance?",
                "It answers by relabelling rather than by assuming a bell curve. The A/B labels "
                "are shuffled N times (the N= box), keeping the group sizes fixed. Each shuffle "
                "is one fake experiment in which the labels carry no meaning. The p-value is the "
                "share of shuffles whose statistic is at least as extreme as the real one, so a "
                "wavenumber where the labels tell you nothing simply looks like one more shuffle.",
            ),
            bullets=(),
        ),
        Section(
            heading="Studentized: the difference divided by its own noise",
            body=(
                "The quantity being shuffled is not the raw gap between the two group means. It "
                "is that gap divided by its standard error, t = (mean B &minus; mean A) / "
                "&radic;(var B / n<sub>B</sub> + var A / n<sub>A</sub>). Both variances are "
                "recomputed inside every shuffle, so the whole statistic is rebuilt each time.",
                "This is not decoration. Shuffling labels is a fair null only if the two groups "
                "are interchangeable in every respect, not just in their means. Ours are not: the "
                "live/dead comparison is about 1900 cells against 136, and the smaller group is "
                "roughly 1.2&times; more spread out. With the sizes unequal AND the spreads "
                "unequal, the shuffled null of a raw mean difference comes out too narrow and the "
                "test calls significance too often. Simulated at this experiment's group sizes and "
                "spread ratio, with no real difference present anywhere, it fired on 10.8% of runs "
                "at a setting of 5%. Dividing by the standard error makes the statistic scale-free, "
                "which restores the calibration: 4.4% in the same simulation, against 5.1% for a "
                "test that is exact by construction.",
                "That 10.8% is a SIMULATED false-positive rate, not a count of anything on your "
                "cells. It cannot be measured on the real data at all: there is no ground truth "
                "there about which wavenumbers really differ, so the labels have to be randomised "
                "by construction for the question to have an answer.",
            ),
            bullets=(),
        ),
        Section(
            heading="The two axes: &Delta; is the effect, t is the evidence",
            body=(
                "Each arm of the result is drawn twice, on purpose, because the two questions have "
                "different answers.",
            ),
            bullets=(
                ("&Delta; = mean B &minus; mean A",
                 "in the spectrum's own units. How BIG the difference is. This is what you read "
                 "to decide whether a difference is worth anything biologically."),
                ("t",
                 "the same difference divided by its noise, and therefore unitless. How SURE we "
                 "are that it is not chance. Every p-value, both significance masks and the "
                 "threshold line come from this axis and from nothing else."),
            ),
        ),
        Section(
            heading="What the correction controls",
            body=(
                "About 668 wavenumbers are tested at once, so at &alpha; = 0.05 with no correction "
                "roughly 33 of them would look significant on pure noise. The dropdown chooses "
                "what is being held to &alpha;.",
            ),
            bullets=(
                ("Max-stat FWER",
                 "the chance that ANY wavenumber in the whole spectrum is a false positive. Each "
                 "shuffle contributes the single largest |t| across all wavenumbers; the threshold "
                 "is the (1 &minus; &alpha;) quantile of those maxima. Because the maxima come off "
                 "the same shuffled spectra, the correction inherits however much the wavenumbers "
                 "actually move together instead of assuming they are independent. That matters "
                 "here: L2 normalisation puts every wavenumber under one shared constraint "
                 "(&sum;x&sup2; = 1), so they are strongly correlated and the independence-flavoured "
                 "assumption behind Benjamini&ndash;Hochberg does not hold."),
                ("Permutation-FDR",
                 "the expected FRACTION of the reported bands that are false. More bands survive, "
                 "with a weaker promise about each one. Use it to build a shortlist to follow up, "
                 "not to claim a specific wavenumber."),
                ("Raw p",
                 "no correction at all. Exploratory reading only."),
            ),
        ),
        Section(
            heading="Why the max-statistic needs t as well",
            body=(
                "A maximum taken over unnormalised differences is dominated by whichever bands "
                "have the largest absolute scale &mdash; here the CH-stretch near 2936 cm&#8315;&sup1; "
                "and phosphate near 1093 cm&#8315;&sup1;. Those loud bands then set one bar that "
                "every quiet fingerprint band has to clear, which is why the older statistic's "
                "per-shuffle maximum landed on only about 92 of the 668 wavenumbers. On |t| every "
                "wavenumber is on a common scale, the maximum spreads across most of the spectrum, "
                "and quiet bands compete on their own evidence.",
            ),
            bullets=(),
        ),
        Section(
            heading="What the threshold line means",
            body=(
                "With Max-stat FWER selected, the &plusmn; guides drawn on the t axes are that one "
                "threshold. A wavenumber is called significant when its |t| crosses them. Read it "
                "as: if there were no real difference anywhere in the spectrum, only &alpha; of "
                "repeats of this experiment would push even one wavenumber past the line.",
                "It is a single number for the entire spectrum, not a per-wavenumber cutoff, and "
                "it belongs on the t axis only &mdash; drawing a unitless threshold across the "
                "&Delta; axis would be comparing two different things. Permutation-FDR and Raw p "
                "draw no line, because their cutoffs are on p rather than on t.",
                "Note the shape of that promise. It is exact when NOTHING in the spectrum really "
                "differs. When real differences are present elsewhere &mdash; the normal case here "
                "&mdash; the same guarantee for the remaining wavenumbers rests on a standard "
                "assumption about how this correction behaves on a subset, not on a proof, and the "
                "line itself is a quantile estimated from the shuffles rather than an exact one. "
                "Both are ordinary and both are small here, but they are why the whole-spectrum "
                "sentence above is the honest one to quote.",
            ),
            bullets=(),
        ),
        Section(
            heading="Which questions this describes",
            body=(
                "The studentized statistic above is the two-group DIFFERENCE test: the Group Stats "
                "tab, and the Ask tab's \"Compare two groups\" when the question is set to test for "
                "a difference. The Ask tab's other questions were deliberately left on their own "
                "statistics &mdash; equivalence uses a bootstrap interval on &Delta; in raw units, "
                "correlation uses Spearman's &rho;, and nuclear-versus-cytoplasm uses a paired "
                "sign-flip, because those have a different exchangeability structure.",
                "Everything above about the correction and the threshold still applies to all of "
                "them: each is corrected from its own permutation null in exactly the same way.",
            ),
            bullets=(),
        ),
        Section(
            heading="Wavenumbers that cannot be tested",
            body=(
                "A wavenumber with zero spread within a group has no noise to divide by, so it is "
                "untestable. Those are excluded from the statistic, from the shuffled null and "
                "from both significance masks, and are reported separately as degenerate. Real "
                "spectra have none, so a count of N significant is normally out of the full "
                "tested set.",
            ),
            bullets=(),
        ),
    )


def _citations():
    """The three references the method rests on. See :func:`citations`."""
    return (
        Citation(
            authors="Janssen",
            year=1997,
            source="Statistics &amp; Probability Letters 36, 9&ndash;21",
            note="the studentized permutation test for the Behrens&ndash;Fisher problem "
                 "(two groups, unequal variances)",
        ),
        Citation(
            authors="Chung &amp; Romano",
            year=2013,
            source="Annals of Statistics 41(2), 484&ndash;507",
            note="a permutation test keeps its error rate under unequal group sizes and unequal "
                 "variances only if the statistic is studentized",
        ),
        Citation(
            authors="Westfall &amp; Young",
            year=1993,
            source="Resampling-Based Multiple Testing (Wiley)",
            # NOT "defined on studentized statistics". W&Y define maxT on ARBITRARY statistics
            # (minP is their scale-invariant alternative), and maxT stays a valid weak-FWER
            # procedure unstudentized. What p. 50 actually gives is the BALANCE requirement: when
            # the per-hypothesis statistics are not identically distributed they do not contribute
            # equally and the adjustment is unbalanced. Studentizing is the consequence being
            # justified here, not the definition. See docs/methods/…-studentized-permutation.md §11.
            note="the max-statistic (maxT) resampling correction; it is balanced only when the "
                 "per-hypothesis statistics are on a common scale, which is why it is used here "
                 "on |t| rather than on raw differences",
        ),
    )


def explainer_sections():
    """The explainer content as an ordered tuple of :class:`Section`.

    Pure: no Qt, no arguments, no run state. The dialog is a renderer of THIS; tests assert on
    this structure rather than on a widget, so the wording is covered offscreen."""
    return _sections()


def citations():
    """The three literature references as an ordered tuple of :class:`Citation`. Pure."""
    return _citations()


def citation_line(cit):
    """One compact reference line: ``Authors (year), Source — note``. Pure string formatting."""
    return f"{cit.authors} ({cit.year}), {cit.source} &mdash; {cit.note}"


def explainer_html():
    """The whole explainer as one rich-text fragment (headings, paragraphs, bullets, references).

    Pure: a deterministic function of :func:`explainer_sections` and :func:`citations`, so a test
    can assert that every heading and every citation actually reaches the rendered page."""
    parts = [f"<h2>{EXPLAINER_TITLE}</h2>"]
    for sec in explainer_sections():
        parts.append(f"<h3>{sec.heading}</h3>")
        for para in sec.body:
            parts.append(f"<p>{para}</p>")
        if sec.bullets:
            parts.append("<ul>")
            for lead, text in sec.bullets:
                parts.append(f"<li><b>{lead}</b> &mdash; {text}</li>" if lead
                             else f"<li>{text}</li>")
            parts.append("</ul>")
    parts.append("<h3>Where this comes from</h3>")
    parts.append("<ul>")
    for cit in citations():
        parts.append(f"<li>{citation_line(cit)}</li>")
    parts.append("</ul>")
    return "\n".join(parts)


# --------------------------------------------------------------------------------------------------
# The window. Qt is imported INSIDE the builders so importing this module for its text costs nothing
# and works in a Qt-free unit test.
# --------------------------------------------------------------------------------------------------
def build_explainer_dialog(owner=None, parent=None):
    """Build (but do NOT show) the modeless explainer window over :func:`explainer_html`.

    ``owner`` is the panel object, used only to resolve the popup's parent window the way every
    other dialog in the app does; ``parent`` overrides it directly. Routed through
    ``dialogs.style_dialog`` for the shared themed look AND for ``hide_in_capture``, without which
    a transient top-level window flashes on the operator's real screen during offscreen captures.
    """
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                                QVBoxLayout)
    from raman.app import dialogs as _dialogs

    if parent is None:
        parent = _dialogs.main_parent(owner)
    dlg = QDialog(parent)
    dlg.setObjectName("statsExplainerDialog")
    dlg.setWindowTitle(EXPLAINER_TITLE)
    # Modeless: the operator reads this WHILE looking at the plots it describes. Set both the flag
    # and the modality — a QDialog defaults to modal the moment it is exec_()'d, and setModal(False)
    # alone does not survive a caller that reaches for exec_().
    dlg.setModal(False)
    dlg.setWindowModality(Qt.WindowModality.NonModal)

    text = QLabel(explainer_html())
    text.setWordWrap(True)
    text.setTextFormat(Qt.TextFormat.RichText)
    text.setAlignment(Qt.AlignmentFlag.AlignTop)
    text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    text.setStyleSheet("padding: 14px; background: white; color:#1f2937; font-size: 12px;")

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(text)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)

    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(scroll, 1)
    btn_row = QHBoxLayout()
    btn_row.setContentsMargins(10, 6, 10, 10)
    btn_row.addStretch(1)
    close_btn = QPushButton("Close")
    close_btn.clicked.connect(dlg.close)
    btn_row.addWidget(close_btn)
    lay.addLayout(btn_row)

    _dialogs.style_dialog(dlg, owner)     # shared themed look + capture-hiding
    dlg.resize(620, 660)
    return dlg


def show_explainer(owner=None, parent=None, existing=None):
    """Show the explainer MODELESSLY and return the window, for the caller to hand back next time.

    Pass the previously-returned window as ``existing`` so a second click re-raises the one window
    instead of stacking copies. A window the operator closed is simply re-shown; one Qt has already
    destroyed (the panel was torn down and rebuilt) is detected and replaced, so the affordance can
    never end up pointing at a dead C++ object.
    """
    dlg = existing
    if dlg is not None:
        try:
            dlg.isVisible()          # touches the C++ side: raises once the object is gone
        except Exception:
            dlg = None
    if dlg is None:
        dlg = build_explainer_dialog(owner=owner, parent=parent)
    dlg.show()                       # show(), never exec_() — exec_() would block the workflow
    dlg.raise_()
    try:
        dlg.activateWindow()
    except Exception:                # pragma: no cover - platform-dependent, never fatal
        pass
    return dlg
