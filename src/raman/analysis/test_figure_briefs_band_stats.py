"""Guard: the band-table numbers printed in docs/figures/briefs/ must match the shipped asset.

``docs/figures/briefs/*.md`` are art-direction specs a human builds real slides from, so a stale
count there does not stay a documentation bug — it is printed on a figure. Prose cannot self-update,
and the 2026-07-21 curation pass (40 -> 41 rows, 4 -> 13 registry entries, new content fingerprint)
silently invalidated every derived statistic in six briefs at once.

This test parses the numbers back OUT of the briefs and compares them to values derived from the
shipped asset through the shipped parser, so the next curation pass fails loudly here instead of
shipping a wrong figure. It is deliberately a *comparison*, not a templating system: the briefs stay
hand-written prose, and each claim below names the file it lives in so two claims with identical
wording but different meanings (primary-class counts vs class-membership counts) cannot be confused.

**Scoped on purpose.** Only claims derived from the asset are guarded. The briefs also contain
numbers that merely *look* similar — ``04_Methods.md`` speaks of "all 40 landmarks" (TPS registration
landmarks, nothing to do with band rows) — and nothing here may key on a bare integer.

Kernel-*valued* quantities (the membership-kernel cosine overlaps) are NOT guarded: they depend on
the kernel implementation rather than on row bookkeeping, and the briefs mark them for re-derivation.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from raman.analysis.chem_priors.band_assignments import (
    CLASS_CARB, CLASS_LIPID, CLASS_NUCLEIC, CLASS_PROTEIN, load_band_assignment_asset)
from raman.analysis.chem_priors.band_scores import specific_bands

_BRIEFS = Path(__file__).resolve().parents[3] / "docs" / "figures" / "briefs"

#: The tested window and its width, exactly as the axis-coverage recipe in 05_Statistics states it.
_WINDOW = (370.0, 3100.0)


@lru_cache(maxsize=1)
def _facts() -> dict:
    """Every guarded quantity, derived from the shipped asset through the shipped parser."""
    asset = load_band_assignment_asset()
    rows = asset.assignments
    spec = specific_bands(rows)
    multi = [r for r in rows if len(r.classes) > 1]
    order = (CLASS_PROTEIN, CLASS_LIPID, CLASS_NUCLEIC, CLASS_CARB)
    member = {c: sum(1 for r in rows if c in r.classes) for c in order}
    primary = {c: sum(1 for r in rows if r.primary_class == c) for c in order}
    n_int, covered = _merged_coverage(rows)
    return {
        "rows": len(rows),
        "fp": asset.fingerprint,
        "fp8": asset.fingerprint[:8],
        "core": sum(1 for r in rows if r.source_confidence == "core"),
        "extended": sum(1 for r in rows if r.source_confidence == "extended"),
        "primary": tuple(primary[c] for c in order),
        "member": tuple(member[c] for c in order),
        "specific": tuple(len(spec.get(c) or ()) for c in order),
        "n_multi": len(multi),
        "n_single": len(rows) - len(multi),
        "n_sources": _sources_phrase(_hist(r.n_sources for r in rows)),
        "registry": len(asset.sources),
        "kinds": _kind_counts(asset.sources),
        "cov_intervals": n_int,
        "cov_span": f"{covered:g}",  # the briefs print a whole number of cm-1
        "cov_pct": f"{100.0 * covered / (_WINDOW[1] - _WINDOW[0]):.1f}",
    }


def _hist(values) -> tuple:
    """((n_sources, n_rows), ...) ascending — the corroboration histogram 06_ML prints."""
    counts: dict = {}
    for v in values:
        counts[int(v)] = counts.get(int(v), 0) + 1
    return tuple(sorted(counts.items()))


def _sources_phrase(hist) -> str:
    """The corroboration histogram exactly as 06_ML prints it: ``2 (31 rows) / 3 (8 rows) / …``."""
    return " / ".join(f"{k} ({v} row{'s' if v != 1 else ''})" for k, v in hist)


def _kind_counts(sources) -> tuple:
    """(review compilations, primary measurements, primary computations) in the source registry."""
    kinds = [str(v.get("source_kind", "")) for v in sources.values()]
    return tuple(sum(1 for k in kinds if k == want)
                 for want in ("review compilation", "primary measurement", "primary computation"))


def _merged_coverage(rows) -> tuple:
    """(n_disjoint_intervals, covered_cm1) by 05_Statistics' own recipe: clip each [lo, hi] to the
    tested window, merge overlaps, sum lengths."""
    lo_w, hi_w = _WINDOW
    clipped = sorted((max(lo_w, min(r.lo_cm1, r.hi_cm1)), min(hi_w, max(r.lo_cm1, r.hi_cm1)))
                     for r in rows if min(r.hi_cm1, hi_w) >= max(r.lo_cm1, lo_w))
    merged: list = []
    for lo, hi in clipped:
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return len(merged), sum(hi - lo for lo, hi in merged)


def _c(key, *idx):
    """Expected-value builder: read ``key`` from the facts, optionally indexing a tuple."""
    def build(f):
        v = f[key]
        return tuple(str(v[i]) for i in idx) if idx else (str(v),)
    return build


def _cat(*builders):
    """Concatenate several expected-value builders into one capture-group tuple."""
    return lambda f: tuple(x for b in builders for x in b(f))


_ALL4 = (0, 1, 2, 3)

# (brief file, what the claim is, regex whose capture groups are the printed numbers, expected)
CLAIMS = [
    ("01_Motivation.md", "F03 lede row count",
     r"(\d+) named, DOI-anchored vibrational assignments", _c("rows")),
    ("01_Motivation.md", "F03 takeaway row count",
     r"carrying (\d+) cited protein / lipid / nucleic-acid / carbohydrate bands", _c("rows")),
    ("01_Motivation.md", "F03 in-window count",
     r"All (\d+) assignments are in-window", _c("rows")),
    ("01_Motivation.md", "F03 rug heading",
     r"— (\d+) bands in 4 class lanes", _c("rows")),
    ("01_Motivation.md", "F03 primary-class counts",
     r"\*\*protein (\d+) · lipid (\d+) · nucleic acid (\d+) · carbohydrate (\d+)\*\* = (\d+)",
     _cat(_c("primary", *_ALL4), _c("rows"))),
    ("01_Motivation.md", "F03 confidence tiers",
     r"Confidence tiers: \*\*(\d+) core / (\d+) extended\*\*", _cat(_c("core"), _c("extended"))),
    ("01_Motivation.md", "F03 lane labels",
     r"`Protein \((\d+) bands\)` · `Lipid \((\d+)\)` · `Nucleic acid \((\d+)\)` · "
     r"`Carbohydrate \((\d+)\)`", _c("primary", *_ALL4)),
    ("01_Motivation.md", "F03 rug block count",
     r"Each of the (\d+) assignments is a rectangle", _c("rows")),
    ("01_Motivation.md", "F03 object tally",
     r"four-lane rug \((\d+) blocks\)", _c("rows")),
    ("01_Motivation.md", "F03 overlap callout",
     r"(\d+) of (\d+) bands name more than one class", _cat(_c("n_multi"), _c("rows"))),
    ("01_Motivation.md", "F03 full fingerprint",
     r"SHA-256 content fingerprint `([0-9a-f]{64})`", _c("fp")),
    ("01_Motivation.md", "F03 registry size and source kinds",
     r"The registry is \*\*(\d+) entries, not four reviews\*\*: \*\*(\d+) review compilations\*\* "
     r"\(.*?\), \*\*(\d+) primary measurements\*\* \(.*?\) and \*\*(\d+) primary computation\*\*",
     _cat(_c("registry"), _c("kinds", 0, 1, 2))),
    ("01_Motivation.md", "F03 data-assets row count",
     r"band_assignments\.json` \((\d+) rows; centres", _c("rows")),

    ("02_Experiment.md", "nucleic-acid-specific row count",
     r"the class has (\d+) class-specific rows", _c("specific", 2)),
    ("02_Experiment.md", "omitted-table row count + registry size",
     r"The (\d+)-row band-assignment table and its (\d+)-entry source registry",
     _cat(_c("rows"), _c("registry"))),

    ("04_Methods.md", "F36 in-window count",
     r"all \*\*(\d+)\*\* cited bands are in-window", _c("rows")),
    ("04_Methods.md", "F37 lede row count",
     r"The shipped (\d+)-row cited table", _c("rows")),
    ("04_Methods.md", "F37 verified counts",
     r"\*\*(\d+) rows, schema_version 1\*\*, all \*\*(\d+) in-window\*\*",
     _cat(_c("rows"), _c("rows"))),
    ("04_Methods.md", "F37 tiers + primary-class composition",
     r"\*\*(\d+) core / (\d+) extended\*\*; primary-class composition \*\*(\d+) protein / "
     r"(\d+) lipid / (\d+) nucleic acid / (\d+) carbohydrate\*\*",
     _cat(_c("core"), _c("extended"), _c("primary", *_ALL4))),
    ("04_Methods.md", "F37 nucleic-acid-specific set",
     r"`Nucleic acid \((\d+)\)` — 668", _c("specific", 2)),
    ("04_Methods.md", "F37 provenance line",
     r"\*\*Provenance\*\*: (\d+) rows, schema v1, stored SHA-256 `([0-9a-f]{8})…",
     _cat(_c("rows"), _c("fp8"))),
    ("04_Methods.md", "F37 registry size and source kinds",
     r"The registry is \*\*(\d+) cited sources, not \"four reviews\"\*\*: (\d+) review "
     r"compilations \(.*?\), (\d+) primary measurements \(.*?\) and (\d+) primary computation",
     _cat(_c("registry"), _c("kinds", 0, 1, 2))),
    ("04_Methods.md", "F37 lane names",
     r"`Protein \((\d+)\)` · `Lipid \((\d+)\)` · `Nucleic acid \((\d+)\)` · "
     r"`Carbohydrate \((\d+)\)` · `Shared \((\d+)\)`",
     _cat(_c("specific", *_ALL4), _c("n_multi"))),
    ("04_Methods.md", "F37 panel-A footer",
     r"(\d+) cited rows, schema v1, SHA-256 ([0-9a-f]{8})…", _cat(_c("rows"), _c("fp8"))),

    ("05_Statistics.md", "G06 rows + tiers",
     r"\*\*(\d+) rows\*\*, \*\*(\d+) `core` / (\d+) `extended`\*\*",
     _cat(_c("rows"), _c("core"), _c("extended"))),
    ("05_Statistics.md", "G06 class-specific counts",
     r"class-specific counts protein (\d+) / lipid (\d+) / nucleic acid (\d+) / carbohydrate (\d+)",
     _c("specific", *_ALL4)),
    ("05_Statistics.md", "G06 axis-coverage claim",
     r"merging the (\d+) rows' `\[lo, hi\]` intervals and clipping to the tested window gives "
     r"\*\*(\d+) disjoint intervals covering (\d+) of 2730 cm⁻¹ — ([\d.]+) %\*\*",
     _cat(_c("rows"), _c("cov_intervals"), _c("cov_span"), _c("cov_pct"))),
    ("05_Statistics.md", "G06 coverage label",
     r"Assigned ([\d.]+) % · Unassigned [\d.]+ % \((\d+) of 2730 cm⁻¹, (\d+) intervals\)",
     _cat(_c("cov_pct"), _c("cov_span"), _c("cov_intervals"))),
    ("05_Statistics.md", "G06 panel-C footnote",
     r"assignment table: (\d+) cited rows, (\d+) core / (\d+) extended, (\d+) multi-class",
     _cat(_c("rows"), _c("core"), _c("extended"), _c("n_multi"))),
    ("05_Statistics.md", "G06 registry size",
     r"The source registry is \*\*(\d+) cited entries", _c("registry")),
    ("05_Statistics.md", "G06 fingerprint",
     r"Asset fingerprint `([0-9a-f]{8})…`", _c("fp8")),

    ("06_ML.md", "F62 asset row count",
     r"`band_assignments\.json`: \*\*(\d+) rows\*\*", _c("rows")),
    ("06_ML.md", "F62 fingerprint",
     r"SHA-256 fingerprint `([0-9a-f]{8})…`", _c("fp8")),
    ("06_ML.md", "F62 tiers",
     r"\*\*(\d+) core / (\d+) extended\*\*, corroboration", _cat(_c("core"), _c("extended"))),
    ("06_ML.md", "F62 class membership + single/multi split",
     r"protein (\d+) · lipid (\d+) · nucleic acid (\d+) · carbohydrate (\d+); "
     r"\*\*(\d+) single-class rows, (\d+) multi-class rows\*\*",
     _cat(_c("member", *_ALL4), _c("n_single"), _c("n_multi"))),
    ("06_ML.md", "F62 corroboration histogram",
     r"corroboration `n_sources` = ((?:\d+ \(\d+ rows?\)(?: / )?)+)", _c("n_sources")),
    ("06_ML.md", "F62 registry size",
     r"\*\*(\d+) cited sources\*\* in the asset's `sources` block", _c("registry")),
    ("06_ML.md", "F62 Route-A sub-line",
     r"(\d+) cited bands, 480–3010 cm⁻¹ · (\d+) core / (\d+) extended",
     _cat(_c("rows"), _c("core"), _c("extended"))),

    ("09_Problems.md", "F100 rows + fingerprint",
     r"\((\d+) rows total, content fingerprint `([0-9a-f]{8})…`\)", _cat(_c("rows"), _c("fp8"))),
    ("09_Problems.md", "F100 partition",
     r"\*\*protein-specific (\d+) bands · lipid-specific (\d+) · nucleic-acid-specific (\d+) · "
     r"carbohydrate-specific (\d+) · shared \(multi-class\) (\d+)\*\*",
     _cat(_c("specific", *_ALL4), _c("n_multi"))),
    ("09_Problems.md", "F100 lane labels",
     r"`Protein-specific · (\d+) bands` / `Lipid-specific · (\d+) bands` / "
     r"`Nucleic-acid-specific · (\d+) bands`", _c("specific", 0, 1, 2)),
    ("09_Problems.md", "F101 nucleic-acid-only rows",
     r"\((\d+) rows total; (\d+) nucleic-acid-only rows", _cat(_c("rows"), _c("specific", 2))),
    ("09_Problems.md", "F100 registry size",
     r"The (\d+)-entry cited source registry", _c("registry")),
    ("09_Problems.md", "F100 data-assets line",
     r"tracked on `main`, (\d+) rows, fingerprint `([0-9a-f]{8})…`",
     _cat(_c("rows"), _c("fp8"))),
]


@pytest.mark.parametrize("name, what, pattern, expected", CLAIMS,
                         ids=[f"{c[0][:2]}-{c[1]}" for c in CLAIMS])
def test_brief_claim_matches_the_shipped_asset(name, what, pattern, expected):
    """Every printed band-table number in the briefs equals the value derived from the asset."""
    text = (_BRIEFS / name).read_text(encoding="utf-8")
    hits = re.findall(pattern, text)
    assert hits, (f"{name}: the claim {what!r} is gone — its wording changed, so this guard has "
                  f"stopped checking anything. Re-anchor the regex or drop the claim.\n"
                  f"pattern: {pattern}")
    want = expected(_facts())
    for hit in hits:
        got = (hit,) if isinstance(hit, str) else tuple(hit)
        assert got == want, (
            f"{name}: {what} is STALE. The brief prints {got}, the shipped asset says {want}.\n"
            f"Re-derive it (see docs/figures/briefs — these specs are built into real slides) "
            f"rather than editing this guard.")


def test_no_superseded_fingerprint_is_quoted_anywhere_in_the_briefs():
    """No brief may carry a content-hash-shaped token other than the asset's current fingerprint.

    Uses an 8+-lowercase-hex rule requiring at least one ``a-f`` letter, which is above the 7-char
    git short-SHAs the briefs legitimately cite, excludes long all-digit runs (DOI fragments,
    timings), and sits above the 4-char ``c668…`` shorthand a brief may use to *name* the
    superseded hash without reprinting it."""
    fp = _facts()["fp"]
    stale = {}
    hexish = re.compile(r"\b(?=[0-9a-f]{8,}\b)[0-9a-f]*[a-f][0-9a-f]*\b")
    for path in sorted(_BRIEFS.glob("*.md")):
        for tok in hexish.findall(path.read_text(encoding="utf-8")):
            if not fp.startswith(tok) and tok != fp:
                stale.setdefault(path.name, set()).add(tok)
    assert not stale, (f"superseded content fingerprint(s) still quoted in the briefs: {stale}. "
                       f"The asset's fingerprint is {fp}.")


def test_the_catalog_index_carries_the_same_band_count_as_the_briefs():
    """The figure catalog's F03 row repeats F03's takeaway verbatim, so it stales in lockstep.

    ``docs/figures/00_START_HERE.md`` sits one directory ABOVE the briefs, so the parametrized
    guard above -- which globs ``briefs/*.md`` -- never sees it. It went stale with everything
    else in the 2026-07-21 curation pass and was the last text site still printing 40 after the
    briefs were corrected. The index is the first thing a human opens, so a wrong count here is
    read before any brief is.
    """
    index = _BRIEFS.parent / "00_START_HERE.md"
    row = next((ln for ln in index.read_text(encoding="utf-8").splitlines()
                if ln.startswith("| F03 ")), None)
    assert row is not None, (f"{index.name}: the F03 catalog row is gone or no longer starts with "
                             "'| F03 ' -- re-anchor this guard or drop it.")
    n = _facts()["rows"]
    assert f"{n} cited" in row, (
        f"{index.name}: the F03 row does not say '{n} cited' -- the asset has {n} rows.\n"
        f"row: {row[:200]}")
