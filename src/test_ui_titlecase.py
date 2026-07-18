"""Guard: user-facing ``QPushButton`` / ``QGroupBox`` labels are Title Case — the first letter of
every word capitalized (operator preference, 2026-07-17: "Add landmark" -> "Add Landmark",
"Clear all" -> "Clear All", panel titles likewise).

This is enforced as a lint-style guard rather than a runtime text transform because Qt stylesheets
have no ``text-transform`` and a blind capitaliser would mangle the acronyms/units the UI relies on
(``WITec``, ``FL``, ``BF``, ``µm``, ``t-SNE``, ``cm⁻¹``, the ``aiSEGcell`` tool name). The guard keeps
NEW buttons/panels consistent automatically; genuinely lowercase-leading proper nouns/units go in
:data:`ALLOW`.
"""
import os
import re

SRC = os.path.join(os.path.dirname(__file__), "raman")

# Single-line ``QPushButton("…")`` / ``QGroupBox("…")`` string literals. Dynamic labels (f-strings,
# concatenations) carry a ``{`` or ``+`` and are skipped — they cannot be statically checked.
_LIT = re.compile(r'Q(?:PushButton|GroupBox)\(\s*(["\'])([^"\']*)\1')

#: Tokens that may legitimately start lowercase — proper nouns + units. Extend deliberately.
ALLOW = ("aiSEGcell", "cm⁻¹", "t-SNE", "µm")

#: Minor words (articles, short prepositions, conjunctions) that real Title Case leaves lowercase when
#: they are NOT the first word — "Coordinates (in µm)", not "(In µm)". The first word is always
#: capitalised, so this only applies at index > 0.
MINOR = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "vs"}


def _is_title_case(text: str) -> bool:
    words = text.split(" ")
    for idx, word in enumerate(words):
        if any(tok in word for tok in ALLOW):
            continue
        # A minor word (past the first) may stay lowercase; strip surrounding punctuation like "(in"
        # so a parenthesised preposition is still recognised.
        if idx > 0 and "".join(ch for ch in word if ch.isalpha()).lower() in MINOR:
            continue
        for ch in word:
            if ch.isalpha():                 # only the FIRST alpha char of each word matters
                return_early = not ch.isupper()
                if return_early:
                    return False
                break
    return True


def _offenders():
    bad = []
    for root, _dirs, files in os.walk(SRC):
        for fn in files:
            if not fn.endswith(".py") or fn.startswith("test_"):
                continue
            path = os.path.join(root, fn)
            with open(path, encoding="utf-8") as fh:
                for i, line in enumerate(fh, 1):
                    for m in _LIT.finditer(line):
                        text = m.group(2)
                        if text and not _is_title_case(text):
                            bad.append(f"{os.path.relpath(path, SRC)}:{i}  {text!r}")
    return bad


def test_buttons_and_panels_are_title_case():
    bad = _offenders()
    assert not bad, (
        "These QPushButton/QGroupBox labels are not Title Case (capitalize the first letter of each "
        "word). Fix the label, or add a proper-noun/unit token to ALLOW in this file:\n  "
        + "\n  ".join(bad))


def test_is_title_case_logic():
    # The checker itself — so a future edit can't quietly weaken it.
    assert _is_title_case("Add Landmark")
    assert _is_title_case("Export WITec Coordinates")     # WITec starts uppercase
    assert _is_title_case("Bands (cm⁻¹)")                 # unit token allowed
    assert _is_title_case("Segment Nuclei (Brightfield, aiSEGcell)")   # proper noun allowed
    assert _is_title_case("Rotate FL 90°")                # digits/symbols carry no alpha
    assert _is_title_case("Landmarks: Pixel ↔ WITec Stage Coordinates (in µm)")  # 'in' minor word
    assert _is_title_case("Rounds in View")               # minor word lowercase mid-title
    assert not _is_title_case("in View")                  # ...but never as the FIRST word
    assert not _is_title_case("Add landmark")             # 'landmark' lowercase
    assert not _is_title_case("Load band results")        # 'band'/'results' lowercase
