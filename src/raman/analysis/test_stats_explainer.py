"""Content tests for the bench explainer — deliberately Qt-FREE.

The explainer exists so the operator can read what the studentized permutation test does while he
is looking at its plots. The thing that can go wrong is not the window; it is the TEXT going stale
or going vague — a correction renamed in the dropdown but not here, the measured calibration
figures softened into "more accurate", a citation dropped. So the wording is pinned here, against
the pure functions, with no widget in sight; the window itself is exercised from the two panel test
files that already own a QApplication.

The final test proves the separation is real rather than merely intended: importing this module and
rendering the whole page in a fresh interpreter must not pull Qt in at all.
"""
import os
import subprocess
import sys

import pytest

from raman.analysis import stats_explainer as sx


def _all_text():
    """Every string the operator can read, concatenated — headings, paragraphs, bullets."""
    chunks = []
    for sec in sx.explainer_sections():
        chunks.append(sec.heading)
        chunks.extend(sec.body)
        for lead, text in sec.bullets:
            chunks.append(lead)
            chunks.append(text)
    return "\n".join(chunks)


def test_every_section_has_a_heading_and_something_to_read():
    secs = sx.explainer_sections()
    assert len(secs) >= 5, "the explainer must cover more than a sentence"
    for sec in secs:
        assert sec.heading.strip(), f"section with empty heading: {sec}"
        assert sec.body or sec.bullets, f"section {sec.heading!r} has no content"
        for para in sec.body:
            assert para.strip(), f"empty paragraph in {sec.heading!r}"


def test_it_answers_the_five_questions_the_panel_raises():
    """The design brief: what the test asks, what studentized means, Δ vs t, what the correction
    controls, what the threshold means. Each is pinned by a phrase that cannot survive the topic
    being dropped."""
    text = _all_text().lower()
    for needle in ("shuffl",                     # the relabelling null — what the test asks
                   "standard error",             # studentized = divided by its own noise
                   "unitless",                   # the t axis has no units; Δ does
                   "false positive",             # what a family-wise correction controls
                   "threshold"):                 # what the guide lines mean
        assert needle in text, f"the explainer never mentions {needle!r}"


def test_the_studentized_formula_is_shown_not_just_named():
    """A scientist reading this at the bench should see the statistic, not a description of it."""
    text = _all_text()
    assert "mean B" in text and "mean A" in text
    assert "var B" in text and "var A" in text
    assert "n<sub>B</sub>" in text and "n<sub>A</sub>" in text


def test_delta_and_t_are_given_the_effect_versus_evidence_split():
    """The whole point of the two stacked axes. If a future edit collapses them back into one
    description, the operator can read a unitless threshold as a native-unit effect."""
    axes = [sec for sec in sx.explainer_sections() if "&Delta;" in sec.heading and "t" in sec.heading]
    assert len(axes) == 1, "exactly one section introduces the two axes"
    leads = [lead for lead, _ in axes[0].bullets]
    assert any("mean B" in lead for lead in leads), "the Δ bullet must define Δ"
    assert "t" in leads, "the t bullet must be labelled just 't' — it is the axis name"
    body = "\n".join(axes[0].body) + "\n".join(t for _, t in axes[0].bullets)
    assert "BIG" in body and "SURE" in body, "effect vs evidence must be stated in plain words"


def test_the_three_corrections_are_each_explained_by_their_dropdown_label():
    """The bullet LEADS are the literal dropdown entries, so the operator can map the text onto the
    control. `test_group_stats_panel` asserts the other direction (every combo entry is covered
    here), which together makes a rename on either side fail loudly."""
    leads = set()
    for sec in sx.explainer_sections():
        leads.update(lead for lead, _ in sec.bullets)
    for label in ("Max-stat FWER", "Permutation-FDR", "Raw p"):
        assert label in leads, f"no bullet explains the {label!r} option"


def test_max_stat_is_justified_by_the_l2_correlation_not_asserted():
    """Why max-stat and not Benjamini–Hochberg is the one methodological choice the operator is
    most likely to be asked about in review."""
    text = _all_text()
    assert "L2 normalisation" in text
    assert "Benjamini&ndash;Hochberg" in text
    assert "&sum;x&sup2; = 1" in text, "the shared constraint that correlates the wavenumbers"


def test_the_calibration_failure_is_quoted_with_its_measured_numbers():
    """0.108 vs a nominal 0.05, and 0.044 after studentizing (RESEARCH_NOTEBOOK 2026-07-21). These
    are measurements on this dataset; a future edit must not soften them into an adjective, and
    must not quietly substitute different figures."""
    text = _all_text()
    assert "10.8%" in text
    assert "4.4%" in text
    assert "5%" in text, "the nominal rate the 10.8% is being compared against"


def test_it_says_which_questions_it_does_and_does_not_describe():
    """The link sits on the Ask tab too, where three of the four questions run a DIFFERENT statistic
    (RESEARCH_NOTEBOOK 2026-07-21: the paired sign-flip, both TOSTs and Spearman were deliberately
    left unstudentized). Reading this page as though it covered them would be a real misreading, so
    the scope has to be stated on the page rather than assumed from where the link was clicked."""
    text = _all_text()
    assert "Group Stats" in text
    for other in ("equivalence", "correlation", "sign-flip"):
        assert other in text, f"the scope note never mentions {other}"
    assert "Spearman" in text


def test_the_three_citations_are_present_and_correctly_attributed():
    cits = {c.authors: c for c in sx.citations()}
    assert set(cits) == {"Janssen", "Chung &amp; Romano", "Westfall &amp; Young"}
    assert cits["Janssen"].year == 1997
    assert cits["Chung &amp; Romano"].year == 2013
    assert cits["Westfall &amp; Young"].year == 1993
    assert "36" in cits["Janssen"].source          # Stat. Prob. Lett. volume
    assert "41(2)" in cits["Chung &amp; Romano"].source
    assert "Resampling-Based Multiple Testing" in cits["Westfall &amp; Young"].source
    for cit in sx.citations():
        assert cit.note.strip(), f"{cit.authors} is cited with no reason given"


def test_citation_line_is_compact_and_carries_every_field():
    line = sx.citation_line(sx.citations()[0])
    assert line.startswith("Janssen (1997), ")
    assert "9&ndash;21" in line
    assert "Behrens&ndash;Fisher" in line
    assert "\n" not in line, "a reference is one line"


def test_html_renders_every_heading_bullet_and_citation():
    html = sx.explainer_html()
    assert html.startswith(f"<h2>{sx.EXPLAINER_TITLE}</h2>")
    for sec in sx.explainer_sections():
        assert f"<h3>{sec.heading}</h3>" in html
        for para in sec.body:
            assert f"<p>{para}</p>" in html
        for lead, text in sec.bullets:
            assert lead in html and text in html
    for cit in sx.citations():
        assert sx.citation_line(cit) in html


def test_html_has_no_unrendered_placeholders_and_no_ellipsis():
    """House dialog style is no '…'; and an f-string that lost its value leaves a brace behind."""
    html = sx.explainer_html()
    assert "…" not in html
    assert "{" not in html and "}" not in html


def test_the_link_and_title_follow_the_house_label_style():
    # Dialog titles are Title Case with no ellipsis (app/dialogs.py `_title_case`).
    assert sx.EXPLAINER_TITLE == "How This Test Works"
    for word in sx.EXPLAINER_TITLE.split(" "):
        assert word[0].isupper()
    # The affordance is a question, spelled out in full, first letter capitalised.
    assert sx.EXPLAINER_LINK_TEXT[0].isupper()
    assert sx.EXPLAINER_LINK_TEXT.endswith("?")
    assert sx.EXPLAINER_LINK_TOOLTIP[0].isupper()


def test_the_content_renders_with_no_qt_loaded_at_all():
    """The design requirement, proved rather than asserted: the whole page renders in a fresh
    interpreter that never imports Qt. If someone moves a widget import to module scope, this goes
    red — and with it the ability to unit-test the wording offscreen."""
    src_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = dict(os.environ)
    env["PYTHONPATH"] = src_dir + os.pathsep + env.get("PYTHONPATH", "")
    code = ("import sys\n"
            "from raman.analysis import stats_explainer as sx\n"
            "html = sx.explainer_html()\n"
            "assert len(html) > 500\n"
            "leaked = sorted(m for m in sys.modules if m.split('.')[0] in "
            "('qtpy', 'PySide6', 'PyQt5', 'PyQt6'))\n"
            "print('LEAKED=' + ','.join(leaked))\n")
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "LEAKED=\n" in out.stdout.replace("\r\n", "\n"), \
        f"stats_explainer pulled Qt in at import: {out.stdout!r}"
