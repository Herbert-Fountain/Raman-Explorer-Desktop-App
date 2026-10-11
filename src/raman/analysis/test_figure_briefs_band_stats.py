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

Kernel-*valued* quantities (the membership-kernel cosine overlaps, and the amide-I peak density the
collision inset prints) ARE guarded, as of 2026-07-22. They were originally excluded on the grounds
that they "depend on the kernel implementation rather than on row bookkeeping" — which turned out to
be the exact reason they needed guarding. Two kernel changes in two days (bin integration + unit mass
on 07-21, closed-form cosine on 07-22) moved protein↔lipid from 0.251 to 0.108909 and left fourteen
committed sites printing the old number, plus one instructing an artist to run a call that now
raises. Row bookkeeping is not the only thing that stales; the implementation-dependence is what
makes a printed constant dangerous, not what makes it unguardable.

Both are now derived from the shipped code on every run:

* the overlaps come from ``ScoreMatrix.overlap`` (closed form — exact and grid-independent, which
  :func:`test_the_kernel_overlap_is_grid_independent` re-proves so a revert to a sampled cosine is
  caught here and not on a slide);
* the 0.80 comes from ``confidence_kappa`` × ``range_sigma``, the route the ``membership_kernel``
  ValueError names, because ``membership_kernel`` at a single wavenumber now REFUSES.

There is also a negative guard, :func:`test_no_superseded_overlap_value_is_quoted_unlabelled`: a
brief may still *name* a superseded number, but only on a line that says so.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest

from raman.analysis.chem_priors.band_assignments import (
    CLASS_CARB, CLASS_LIPID, CLASS_NUCLEIC, CLASS_PROTEIN, confidence_kappa,
    load_band_assignment_asset, membership_kernel, range_sigma)
from raman.analysis.chem_priors.band_scores import score_matrix, specific_bands

_BRIEFS = Path(__file__).resolve().parents[3] / "docs" / "figures" / "briefs"

#: The tested window and its width, exactly as the axis-coverage recipe in 05_Statistics states it.
_WINDOW = (370.0, 3100.0)

#: The app's canonical cropped analysis axis. The overlap is grid-INDEPENDENT (closed form), so this
#: choice cannot change a guarded value -- test_the_kernel_overlap_is_grid_independent proves it.
_N_CHANNELS = 668

#: The collision the F37 zoom inset is built around: the amide-I alpha-helix row, read at the lipid
#: C=C centre. Curated centres, not magic numbers -- both rows are looked up in the asset.
_AMIDE_I_CENTER, _LIPID_CC_CENTER, _AMIDE_I_BETA = 1655.0, 1660.0, 1670.0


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
    ov = _overlaps(rows)
    dens = _peak_density(rows, _AMIDE_I_CENTER, _LIPID_CC_CENTER)
    dens_beta = _peak_density(rows, _AMIDE_I_BETA, _LIPID_CC_CENTER)
    return {
        # --- kernel-valued (see the module docstring) -------------------------------------------
        #: 4 dp is what every brief prints for protein<->lipid; the other two need 6 to be non-zero.
        "ov_pl": f"{ov['protein-lipid']:.4f}",
        "ov_pn": f"{ov['protein-nucleic']:.6f}",
        "ov_ln": f"{ov['lipid-nucleic']:.6f}",
        #: Full precision, as the copy-paste reproduction snippet in 04_Methods prints it.
        "ov_pl_full": repr(ov["protein-lipid"]),
        "ov_pn_full": repr(ov["protein-nucleic"]),
        "ov_ln_full": repr(ov["lipid-nucleic"]),
        "dens2": f"{dens:.2f}",
        "dens4": f"{dens:.4f}",
        "dens_full": repr(dens),
        "dens_beta2": f"{dens_beta:.2f}",
        "dens_beta4": f"{dens_beta:.4f}",
        # --- row bookkeeping ---------------------------------------------------------------------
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


def _overlaps(rows, n=_N_CHANNELS) -> dict:
    """The three pairwise kernel cosines, read off the shipped ``ScoreMatrix.overlap``.

    Not recomputed here from a formula of our own: a guard that re-implements the thing it guards
    agrees with itself while both drift away from the briefs."""
    sm = score_matrix(np.linspace(_WINDOW[0], _WINDOW[1], n), rows)
    idx = {c: i for i, c in enumerate(sm.classes)}
    p, l, k = idx[CLASS_PROTEIN], idx[CLASS_LIPID], idx[CLASS_NUCLEIC]
    return {"protein-lipid": float(sm.overlap[p, l]),
            "protein-nucleic": float(sm.overlap[p, k]),
            "lipid-nucleic": float(sm.overlap[l, k])}


def _peak_density(rows, center, at) -> float:
    """The row centred at ``center``, evaluated as a point DENSITY at ``at`` — the quantity the F37
    collision inset means by "0.80 of peak".

    Deliberately NOT ``membership_kernel(at, row)``: since 2026-07-21 the kernel returns a per-BIN
    MASS and raises on a single wavenumber. This is the route its ValueError names, so if that route
    ever stops reproducing the printed 0.80 the error message is lying too."""
    row = next(r for r in rows if r.center_cm1 == center)
    sigma = range_sigma(row.lo_cm1, row.hi_cm1)
    return float(confidence_kappa(row.source_confidence)
                 * np.exp(-0.5 * ((at - row.center_cm1) / sigma) ** 2))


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

    # ---- kernel-valued claims (added 2026-07-22, see the module docstring) ----------------------
    ("02_Experiment.md", "F-shelved D1 overlap",
     r"kernel cosine overlap \*\*([\d.]+)\*\*", _c("ov_pl")),
    ("02_Experiment.md", "F-shelved footer overlap",
     r"r = \+0\.9275, kernel cosine overlap ([\d.]+)\.", _c("ov_pl")),

    ("04_Methods.md", "F37 three overlaps, prose",
     r"protein↔lipid \*\*([\d.]+)\*\*, protein↔nucleic acid \*\*([\d.]+)\*\*, "
     r"lipid↔nucleic acid \*\*([\d.]+)\*\*",
     _cat(_c("ov_pl"), _c("ov_pn"), _c("ov_ln"))),
    ("04_Methods.md", "F37 overlap reproduction snippet (full precision)",
     r"# protein<->lipid\s+(\S+)\s*\n\s*# protein<->nucleic acid\s+(\S+)\s*\n"
     r"\s*# lipid<->nucleic acid\s+(\S+)",
     _cat(_c("ov_pl_full"), _c("ov_pn_full"), _c("ov_ln_full"))),
    ("04_Methods.md", "F37 ledger overlaps",
     r"`protein ↔ lipid  ([\d.]+)` · `protein ↔ nucleic acid  ([\d.]+)` · "
     r"`lipid ↔ nucleic acid  ([\d.]+)`",
     _cat(_c("ov_pl"), _c("ov_pn"), _c("ov_ln"))),
    ("04_Methods.md", "F37 graphics-prompt overlaps",
     r"`protein ↔ lipid ([\d.]+)`, `protein ↔ nucleic acid ([\d.]+)`, "
     r"`lipid ↔ nucleic acid ([\d.]+)`",
     _cat(_c("ov_pl"), _c("ov_pn"), _c("ov_ln"))),
    ("04_Methods.md", "F37 data-assets overlap list",
     r"the ([\d.]+) / ([\d.]+) / ([\d.]+) overlaps",
     _cat(_c("ov_pl"), _c("ov_pn"), _c("ov_ln"))),
    ("04_Methods.md", "F37 amide-I peak density",
     r"density\*\* is \*\*([\d.]+) of peak\*\* \(recomputed: \*\*([\d.]+)\*\*",
     _cat(_c("dens2"), _c("dens4"))),
    ("04_Methods.md", "F37 amide-I density snippet result",
     r"# -> (\S+)\s+\(kappa", _c("dens_full")),
    ("04_Methods.md", "F37 beta-sheet density at 1660",
     r"The 1670 density at 1660 is \*\*([\d.]+)\*\* \(([\d.]+)\)",
     _cat(_c("dens_beta2"), _c("dens_beta4"))),
    ("04_Methods.md", "F37 zoom-inset density callout",
     r"the 1655 band is still ([\d.]+) of peak", _c("dens2")),
    ("04_Methods.md", "F37 graphics-prompt density callout",
     r"`1655 band = ([\d.]+) of peak at 1660", _c("dens2")),

    ("06_ML.md", "F62 standing honesty caveat overlap",
     r"specific-only kernel cosine overlap = \*\*([\d.]+)\*\*", _c("ov_pl")),
    ("06_ML.md", "F62 panel-B caveat overlap",
     r"kernel overlap = ([\d.]+) \(amide I", _c("ov_pl")),

    ("09_Problems.md", "F100 structural coupling overlap",
     r"kernel cosine overlap protein↔lipid = ([\d.]+)\*\*", _c("ov_pl")),
    ("09_Problems.md", "F100 under-axis overlap",
     r"kernel cosine overlap ([\d.]+) \(exact", _c("ov_pl")),
    ("09_Problems.md", "F101 excluded-numbers overlap",
     r"\(kernel overlap ([\d.]+); per-cell r", _c("ov_pl")),

    ("10_Planning.md", "Return-2 structural overlap",
     r"structural kernel overlap of \*\*([\d.]+)\*\*", _c("ov_pl")),
    ("10_Planning.md", "Return-2 caption overlap",
     r"kernel overlap \(([\d.]+)\) rather than assert", _c("ov_pl")),

    ("11_Open_Questions.md", "excluded D1 numbers overlap",
     r"\(([\d.]+), −0\.2493, \+0\.9275\)", _c("ov_pl")),
]

#: Values these briefs printed as CURRENT before the 2026-07-21/22 kernel changes. A brief may still
#: name one (to tell a reader not to use it), but only on a line that labels it as superseded.
_SUPERSEDED_OVERLAPS = ("0.251102", "0.2511", "0.251", "0.2536", "0.2534", "0.254",
                        "0.1387", "0.1174", "0.117")

#: Any one of these on the same line makes a superseded number a labelled historical mention.
_SUPERSESSION_MARKERS = ("supersed", "do not print", "do not quote", "never 0.251",
                         "recorded at the time", "recorded as", "when this plan was written")


def _same_number(printed: str, derived: str) -> bool:
    """Is the number a brief prints the same as the one derived from the asset?

    Compared AS A NUMBER when both sides parse as one, to a relative 1e-9. One claim (04_Methods'
    copy-paste reproduction snippet) pins ``repr`` of a float — all seventeen digits — and the last
    bits of a float computed through numpy are NOT a cross-platform contract: that claim matched on the
    developer's Windows box and differed in the final digit on the Linux CI runner, so the guard failed
    for the platform rather than for a stale brief. 1e-9 is far tighter than any staling this guard
    exists to catch (the real event moved protein-lipid from 0.251 to 0.108909) and far looser than a
    last-bit difference. Anything that does not parse as a number is compared exactly, as before.
    """
    try:
        return float(printed) == pytest.approx(float(derived), rel=1e-9, abs=1e-12)
    except (TypeError, ValueError):
        return printed == derived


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
        assert len(got) == len(want) and all(_same_number(g, w) for g, w in zip(got, want)), (
            f"{name}: {what} is STALE. The brief prints {got}, the shipped asset says {want}.\n"
            f"Re-derive it (see docs/figures/briefs — these specs are built into real slides) "
            f"rather than editing this guard.")


def test_no_superseded_overlap_value_is_quoted_unlabelled():
    """A brief may name a superseded overlap only on a line that says it is superseded.

    The positive claims above pin the value where a brief prints one. They cannot catch the other
    failure mode, which is what actually happened: the number surviving in *prose* somewhere the
    regexes do not look ("quote the spec's 0.251", "as recorded on the then-40-row asset"). A human
    building a slide reads the prose. So a bare 0.251 anywhere in the briefs is an error, while a
    0.251 on a line that also says "superseded" / "do not print" is the correction itself."""
    offenders = {}
    for path in sorted(_BRIEFS.glob("*.md")):
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            low = line.lower()
            if any(m in low for m in _SUPERSESSION_MARKERS):
                continue
            for tok in _SUPERSEDED_OVERLAPS:
                if re.search(rf"(?<![\d.]){re.escape(tok)}(?![\d])", line):
                    offenders.setdefault(f"{path.name}:{i}", set()).add(tok)
                    break
    assert not offenders, (
        f"superseded kernel-overlap value(s) printed as current: {offenders}.\n"
        f"The kernel became bin-integrated + unit-mass (2026-07-21) and the cosine closed-form "
        f"(2026-07-22). Current protein↔lipid is {_facts()['ov_pl']}. Either update the number or, "
        f"if the mention is deliberately historical, say so on the same line (one of "
        f"{_SUPERSESSION_MARKERS}).")


def test_the_kernel_overlap_is_grid_independent():
    """The briefs now print the overlap WITHOUT a grid qualifier, which is only honest in closed form.

    Until 2026-07-22 the cosine was computed from sampled columns and moved with the measurement
    axis (0.1387 / 0.1174 / 0.1089 at 334 / 668 / infinity). The briefs used to carry a "mildly
    grid-dependent" hedge for exactly that reason, and this sweep deleted the hedge. If anyone
    reverts the cosine to a sampled one, the hedge becomes necessary again and the printed constant
    becomes instrument-dependent -- so the deletion of the hedge is what this test protects."""
    rows = load_band_assignment_asset().assignments
    ref = _overlaps(rows, _N_CHANNELS)
    for n in (334, 2000):
        other = _overlaps(rows, n)
        for key, want in ref.items():
            assert other[key] == pytest.approx(want, abs=1e-12), (
                f"{key} kernel overlap changed with the measurement grid: {want!r} at "
                f"{_N_CHANNELS} channels vs {other[key]!r} at {n}. The briefs print this as an "
                f"exact, grid-independent constant with no qualifier -- it is not one any more.")


def test_the_documented_route_to_the_printed_peak_density_still_works():
    """04_Methods tells an artist NOT to call ``membership_kernel`` at a point, and gives a route.

    Both halves are load-bearing and both are checked here: the call really does refuse (otherwise
    the brief's warning is scaremongering an artist into extra work), and the substitute route really
    does reproduce the 0.80 the inset prints (otherwise the brief sends them somewhere wrong)."""
    rows = load_band_assignment_asset().assignments
    row = next(r for r in rows if r.center_cm1 == _AMIDE_I_CENTER)
    with pytest.raises(ValueError):
        membership_kernel([_LIPID_CC_CENTER], row)
    assert _facts()["dens2"] == "0.80", (
        "the amide-I density at the lipid C=C centre is no longer 0.80 of peak -- the F37 zoom "
        "inset and its graphics prompt both print that number.")


def test_no_superseded_fingerprint_is_quoted_anywhere_in_the_briefs():
    """No brief may carry a content-hash-shaped token other than the asset's current fingerprint.

    Uses an 8+-lowercase-hex rule requiring at least one ``a-f`` letter, which is above the 7-char
    git short-SHAs the briefs legitimately cite, excludes long all-digit runs (DOI fragments,
    timings), and sits above the 4-char ``c668…`` shorthand a brief may use to *name* the
    superseded hash without reprinting it.

    The ``(?<![\\w.])`` lookbehind keeps it out of the MIDDLE of a decimal number: ``\\b`` alone fires
    just after the point in ``1.748835450840849e-05`` (the protein↔nucleic overlap, printed in full
    precision by 04_Methods' reproduction snippet), whose mantissa tail reads as 16 hex digits with
    an ``e``. Any float with a long enough mantissa would have tripped it; a real fingerprint is
    always delimited by a backtick or space, never by a digit or a decimal point."""
    fp = _facts()["fp"]
    stale = {}
    hexish = re.compile(r"(?<![\w.])\b(?=[0-9a-f]{8,}\b)[0-9a-f]*[a-f][0-9a-f]*\b")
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


def test_the_number_comparison_still_catches_a_stale_brief():
    """The loosening in :func:`_same_number` must not blunt the guard.

    It exists so a last-bit float difference between the developer's Windows box and the Linux CI runner
    is not reported as a stale brief. Every staling this guard has ever caught is orders of magnitude
    larger than that, and must still fail — including the real one (protein-lipid 0.251 -> 0.108909) and
    a row count off by one.
    """
    assert _same_number("0.108909", "0.108909")
    assert _same_number("0.10890900000000001", "0.108909"), "a last-bit difference is not staleness"
    assert not _same_number("0.251", "0.108909"), "the 2026-07-22 kernel change must still fail"
    assert not _same_number("0.1089", "0.108909"), "a rounded stand-in is not the full-precision value"
    assert not _same_number("41", "40"), "a row count off by one must still fail"
    assert _same_number("not a number", "not a number")
    assert not _same_number("not a number", "0.108909")
