#!/usr/bin/env python3
"""Regenerate the table of contents in ``RESEARCH_NOTEBOOK.md``, in place.

Why this exists
---------------
The notebook is a **scientific record** — its entries are reused verbatim when writing
methods sections — and it grows by several dated entries a day. At ~12,900 lines / 263
entries it stopped being navigable, so it now carries a table of contents. A *hand-kept*
TOC in a file that gains entries daily rots within a week, so the TOC is **generated**:

    python tools/notebook_toc.py            # rewrite the TOC in place
    python tools/notebook_toc.py --check    # exit 1 if it is stale (no writes)

The generator only ever rewrites the region between ``<!-- TOC:BEGIN -->`` and
``<!-- TOC:END -->``. **It never reads, reflows, reorders or rewrites entry prose.** The
only inputs it takes from an entry are its heading line's date and title.

Anchors
-------
GitHub builds a heading anchor by lowercasing the heading's rendered text, deleting every
character outside a "word-ish" set, mapping spaces to hyphens, and disambiguating repeats
with ``-1``, ``-2``, ... The canonical implementation is ``github-slugger``; this module
reimplements it as a Unicode-category rule (see ``_keep``) rather than transcribing its
8 KB generated character class.

That reimplementation was **checked against the real thing**, not assumed: every codepoint
in ``VERIFIED_RANGES`` below was compared one-by-one against the character class in
``github-slugger@2.0.0``'s ``regex.js``, and the two agree on all 3,503 of them — the whole
of ASCII, Latin-1, Latin Extended-A/B, IPA, spacing modifiers, combining diacritics, Greek,
Cyrillic and Arabic, plus general punctuation, super/subscripts, currency, letterlike forms,
number forms, arrows, math operators, misc technical, geometric shapes and misc symbols.
That covers every character this notebook uses (89 distinct ones in its headings, including
``— – ` ± → ↔ ° § µ ρ``) and everything a Raman/fluorescence write-up plausibly reaches for.

Outside those ranges the rule is a *model*, not a proof, so ``unverified_characters()``
reports any heading character that falls outside them and the guard test fails on it. The
fix is to re-run the comparison for the new character and widen ``VERIFIED_RANGES`` — this
fails loudly rather than shipping an anchor that silently does not resolve.

Two further correctness details the naive approach gets wrong:

* **Anchors are numbered over every heading in the document, not just the entries.**
  ``github-slugger`` keeps one occurrence counter for the whole page, so an ``###``
  sub-heading inside an entry participates in the ``-1``/``-2`` numbering of the ``##``
  entries. The heading stream here therefore includes H1/H3/H4 headings *and* the TOC's own
  headings (whose text depends only on dates and counts, never on anchors — so there is no
  circularity).
* **Fenced code blocks are skipped.** This notebook quotes a great deal of Python, and a
  ``# comment`` line inside a ``` fence is not a heading to GitHub. Counting it as one would
  shift every subsequent occurrence counter.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
from collections import Counter

BEGIN_MARKER = "<!-- TOC:BEGIN -->"
END_MARKER = "<!-- TOC:END -->"

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOTEBOOK_PATH = os.path.join(REPO_ROOT, "RESEARCH_NOTEBOOK.md")

#: ``## YYYY-MM-DD — Title`` — the notebook's one entry-heading form (CLAUDE.md mandates it).
ENTRY_RE = re.compile(r"^## (\d{4}-\d{2}-\d{2}) — (.+?)\s*$")
_ATX_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_LINK_RE = re.compile(r"\]\(#([^)]*)\)")

#: Codepoint ranges over which ``_keep`` was proved identical to ``github-slugger@2.0.0``.
#: See the module docstring. Widen only after re-running that comparison for the new range.
VERIFIED_RANGES = ((0x21, 0x86F), (0x2000, 0x23FF), (0x25A0, 0x26FF))

#: Heading constructs whose *rendered* text differs from the raw source in a way that changes
#: the slug, so slugging the raw line would produce an anchor that does not resolve. Inline
#: code spans and ``**strong**`` are safe (their delimiters are stripped by the slug rule
#: anyway); ``_emphasis_`` and inline links are not, because ``_`` is a KEPT character and a
#: link's target never appears in the rendered text. None occur today; this is a tripwire.
_RISKY_RE = (
    (re.compile(r"\[[^\]]*\]\([^)]*\)"), "an inline [link](target)"),
    (re.compile(r"(?<![\w`])_(?!_)[^_`]+_(?![\w`])"), "_emphasis_ (the underscores vanish when rendered)"),
)


class Entry:
    """One dated notebook entry, as seen from its heading line alone."""

    __slots__ = ("line_no", "date", "title", "heading", "anchor", "stream_index")

    def __init__(self, line_no, date, title, heading, stream_index):
        self.line_no = line_no
        self.date = date
        self.title = title
        self.heading = heading      # heading text without the leading "## "
        self.stream_index = stream_index   # position among ALL headings (slug de-dup order)
        self.anchor = None          # filled in by _assign_anchors

    @property
    def month(self):
        return self.date[:7]

    def __repr__(self):  # pragma: no cover - debugging aid
        return f"<Entry {self.date} line {self.line_no} #{self.anchor}>"


# --------------------------------------------------------------------------------------
# GitHub anchor slugs
# --------------------------------------------------------------------------------------
def _keep(ch):
    """True if GitHub keeps ``ch`` in an anchor slug (spaces are handled by the caller).

    Kept: Unicode letters and marks, decimal and letter numbers, connector punctuation
    (which is where ``_`` lives) and the ASCII hyphen. Everything else — every other
    punctuation mark and every symbol, so ``—``, ``±``, ``→``, ``°``, ``(``, ``` ` ```,
    ``.``, ``:`` — is deleted outright, not replaced.
    """
    if ch == "-":
        return True
    cat = unicodedata.category(ch)
    return cat[0] in ("L", "M") or cat in ("Nd", "Nl", "Pc")


def slugify(text):
    """The GitHub anchor for a heading whose rendered text is ``text`` (before de-duping)."""
    return "".join("-" if ch == " " else ch
                   for ch in text.lower() if ch == " " or _keep(ch))


class Slugger:
    """``github-slugger``'s de-duplicating counter, reimplemented exactly.

    A repeated slug gets ``-1``, then ``-2``, ...; and because each generated variant is
    itself recorded, a heading that literally reads like a generated variant cannot collide
    with one. The counter spans the *whole document*, which is why callers must feed it
    every heading in order, not just the ones being linked.
    """

    def __init__(self):
        self._seen = {}

    def slug(self, text):
        base = slugify(text)
        result = base
        while result in self._seen:
            self._seen[base] += 1
            result = f"{base}-{self._seen[base]}"
        self._seen[result] = 0
        return result


def unverified_characters(headings):
    """Characters in ``headings`` outside ``VERIFIED_RANGES`` — anchors we cannot vouch for."""
    bad = Counter()
    for text in headings:
        for ch in text:
            cp = ord(ch)
            if ch != " " and not any(lo <= cp <= hi for lo, hi in VERIFIED_RANGES):
                bad[ch] += 1
    return bad


def risky_headings(headings):
    """(heading, why) for headings whose rendered text would not match their raw text."""
    out = []
    for text in headings:
        bare = re.sub(r"`[^`]*`", "", text)      # inline code is literal; look outside it
        for pattern, why in _RISKY_RE:
            if pattern.search(bare):
                out.append((text, why))
                break
    return out


# --------------------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------------------
def split_lines(text):
    return re.split(r"\r\n|\n", text)


def strip_toc_block(text):
    """``text`` with the TOC block (and its one trailing blank line) removed.

    This is the inverse of what :func:`rebuild` inserts, and it is what proves the
    generator touched nothing else: ``strip_toc_block(rebuild(t)) == t``.
    """
    span = toc_span(text)
    if span is None:
        return text
    start, end = span
    return text[:start] + text[end:]


def toc_span(text):
    """``(start, end)`` byte offsets of the whole TOC block, or ``None``.

    ``end`` is past the END marker's newline *and* past one blank line following it, so the
    span is exactly what :func:`rebuild` inserts into a notebook that has no TOC yet.
    """
    start = text.find(BEGIN_MARKER)
    if start < 0:
        return None
    if text.find(BEGIN_MARKER, start + 1) >= 0:
        raise ValueError(f"{BEGIN_MARKER} appears more than once")
    end = text.find(END_MARKER, start)
    if end < 0:
        raise ValueError(f"{BEGIN_MARKER} with no matching {END_MARKER}")
    if text.find(END_MARKER, end + 1) >= 0:
        raise ValueError(f"{END_MARKER} appears more than once")
    end += len(END_MARKER)
    for suffix in ("\r\n\r\n", "\n\n", "\r\n", "\n"):
        if text.startswith(suffix, end):
            return start, end + len(suffix)
    return start, end


def iter_headings(text):
    """``(line_no, level, heading_text)`` for every ATX heading, fenced code excluded.

    Line numbers are 1-based and refer to ``text``.
    """
    fence = None
    for i, line in enumerate(split_lines(text), start=1):
        m = _FENCE_RE.match(line)
        if m:
            char, run = m.group(1)[0], len(m.group(1))
            if fence is None:
                # An opening fence's info string may not contain a backtick.
                if char == "~" or "`" not in m.group(2):
                    fence = (char, run)
                continue
            if char == fence[0] and run >= fence[1] and not m.group(2).strip():
                fence = None
            continue
        if fence is not None:
            continue
        m = _ATX_RE.match(line)
        if m:
            yield i, len(m.group(1)), m.group(2).strip()


def parse_entries(text):
    """Every dated entry, in file order, with GitHub-correct anchors assigned.

    Raises ``ValueError`` if an ``##`` heading outside the TOC block is not a dated entry —
    that heading would be invisible in the TOC, and silence there is how a TOC rots.
    """
    # Walk the FULL text and skip the block's own lines, rather than walking a block-stripped
    # copy: line numbers in a diagnostic must point at the real file, and the block is 279 lines.
    span = toc_span(text)
    if span is None:
        block_lines = range(0, 0)
    else:
        block_lines = range(text.count("\n", 0, span[0]) + 1,
                            text.count("\n", 0, span[1]) + 1)

    entries, stream, malformed = [], [], []
    for line_no, level, heading in iter_headings(text):
        if line_no in block_lines:
            continue
        stream.append(heading)
        if level != 2:
            continue
        m = ENTRY_RE.match("## " + heading)
        if m is None:
            malformed.append((line_no, heading))
            continue
        entries.append(Entry(line_no, m.group(1), m.group(2), heading, len(stream) - 1))
    if malformed:
        shown = "; ".join(f"line {n}: {h!r}" for n, h in malformed[:5])
        raise ValueError(
            f"{len(malformed)} '## ' heading(s) are not '## YYYY-MM-DD — Title' and would be "
            f"missing from the TOC: {shown}")
    _assign_anchors(entries, stream)
    return entries


def _assign_anchors(entries, stream):
    """Run the document's whole heading stream through one Slugger, TOC headings included."""
    if not entries:
        return
    first = entries[0].stream_index
    slugger = Slugger()
    for heading in stream[:first]:          # headings above the TOC (the H1 title)
        slugger.slug(heading)
    for heading in _toc_headings(entries):  # the TOC's own headings, which sit next
        slugger.slug(heading)
    slugs = {}
    for index in range(first, len(stream)):
        slugs[index] = slugger.slug(stream[index])
    for entry in entries:
        entry.anchor = slugs[entry.stream_index]


def toc_links(text):
    """Anchors referenced by the TOC block, in order (``[]`` if there is no block)."""
    span = toc_span(text)
    if span is None:
        return []
    return _LINK_RE.findall(text[span[0]:span[1]])


# --------------------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------------------
def _months(entries):
    """``[(month, [entry, ...]), ...]`` as consecutive runs, preserving the file's order.

    Runs, not a sort: the TOC must mirror the notebook, so if an entry is ever filed out of
    date order the TOC shows that rather than quietly tidying it away.
    """
    runs = []
    for entry in entries:
        if not runs or runs[-1][0] != entry.month:
            runs.append((entry.month, []))
        runs[-1][1].append(entry)
    return runs


def _toc_headings(entries):
    """The headings the TOC block itself contributes, in order — text only, no anchors."""
    out = ["Contents"]
    for month, group in _months(entries):
        out.append(f"{month} — {_count(len(group))}")
    return out


def _count(n):
    return f"{n} entry" if n == 1 else f"{n} entries"


def render_toc(entries):
    """The TOC block's lines, markers included, without line endings."""
    runs = _months(entries)
    plural = "s" if len(runs) != 1 else ""
    lines = [
        BEGIN_MARKER,
        "<!-- Generated by tools/notebook_toc.py. Do not edit by hand: your changes will be",
        "     overwritten. Run `python tools/notebook_toc.py` after adding an entry. -->",
        "",
        "## Contents",
        "",
        f"{_count(len(entries))} across {len(runs)} month{plural}, newest first — the same order "
        "as the notebook itself.",
        "",
    ]
    for month, group in runs:
        lines.append(f"### {month} — {_count(len(group))}")
        lines.append("")
        for entry in group:
            lines.append(f"- {entry.date} — [{entry.title}](#{entry.anchor})")
        lines.append("")
    lines.append(END_MARKER)
    return lines


# --------------------------------------------------------------------------------------
# Rewriting
# --------------------------------------------------------------------------------------
def rebuild(text, newline="\n"):
    """``text`` with a freshly generated TOC block. Everything outside the block is untouched.

    Idempotent by construction: the block is regenerated from the entry headings alone, and
    ``parse_entries`` skips the block's own lines, so the output never depends on what the
    previous block said.
    """
    entries = parse_entries(text)
    if not entries:
        raise ValueError("no dated entries found - refusing to write an empty TOC")
    # The block always ends END_MARKER + newline + one blank line, and toc_span() always
    # consumes that blank line, so replacing is byte-for-byte the same shape as inserting.
    block = newline.join(render_toc(entries)) + newline + newline

    span = toc_span(text)
    if span is not None:
        start, end = span
        return text[:start] + block + text[end:]

    # No block yet: insert immediately above the first dated entry, i.e. after the header and
    # conventions preamble. Entry line numbers always index `text`, so the offset is exact.
    lines = split_lines(text)
    offset = sum(len(lines[i]) + len(newline) for i in range(entries[0].line_no - 1))
    return text[:offset] + block + text[offset:]


def read_notebook(path=NOTEBOOK_PATH):
    """``(text, newline)`` with line endings left exactly as they are on disk.

    The working tree is CRLF on Windows and LF on the Linux CI box (``.gitattributes``:
    ``* text=auto``). Reading or writing in Python's default text mode would translate them
    and rewrite all ~12,900 lines, so both ends are explicit here.
    """
    with open(path, encoding="utf-8", newline="") as fh:
        text = fh.read()
    return text, ("\r\n" if "\r\n" in text else "\n")


def write_notebook(text, path=NOTEBOOK_PATH):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if the TOC is stale; write nothing")
    ap.add_argument("--path", default=NOTEBOOK_PATH, help="notebook to process")
    args = ap.parse_args(argv)

    text, newline = read_notebook(args.path)
    updated = rebuild(text, newline)
    entries = parse_entries(text)

    for heading, why in risky_headings([e.heading for e in entries]):
        print(f"warning: heading uses {why}; its anchor may not resolve:\n  {heading}",
              file=sys.stderr)
    for ch, n in sorted(unverified_characters([e.heading for e in entries]).items()):
        print(f"warning: U+{ord(ch):04X} {unicodedata.name(ch, '?')} appears {n}x in headings but "
              f"is outside VERIFIED_RANGES; its slug behaviour is unproven.", file=sys.stderr)

    if args.check:
        if updated != text:
            print(f"{os.path.basename(args.path)}: TOC is stale. "
                  f"Run `python tools/notebook_toc.py`.", file=sys.stderr)
            return 1
        print(f"{os.path.basename(args.path)}: TOC is current "
              f"({len(entries)} entries, {len(_months(entries))} months).")
        return 0

    if updated == text:
        print(f"{os.path.basename(args.path)}: TOC already current "
              f"({len(entries)} entries, {len(_months(entries))} months).")
        return 0
    write_notebook(updated, args.path)
    print(f"{os.path.basename(args.path)}: TOC rewritten "
          f"({len(entries)} entries, {len(_months(entries))} months).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
