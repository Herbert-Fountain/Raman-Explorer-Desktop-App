"""band_assignments.py — Qt-free loader + pure helpers for the curated Raman band-assignment table.

Route A of the chemical prior (ML-spec §6.5): a literature ``wavenumber -> {biomolecule}`` membership
table. This module reads/validates the curated, cited asset ``band_assignments.json`` (this directory,
schema §6.5.2) and exposes the pure geometry the Results "Band Assignments" viewer draws — window
partition, the Gaussian membership kernel, and confidence/colour mappings. It has **no Qt and no app
state**; the same functions are the reusable prior for the later ML work (identical schema).

Two widths are kept distinct (§6.5.4): ``lo_cm1..hi_cm1`` is the *assignment range* — the cross-study
reporting spread of the band CENTER (epistemic) — and is what the kernel width ``sigma=(hi-lo)/4``
encodes. It is **not** the intrinsic peak lineshape (a narrower Voigt). Overlap is preserved: a row's
``biomolecule`` may name several contributors, and several rows may cover one region — nothing is
collapsed to a single label.

Because that range is epistemic, it sets only the SPREAD of a row's influence: ``membership_kernel``
integrates the Gaussian over each measurement bin and normalises each row to unit mass before its
confidence weight ``kappa``, so neither the detector grid nor the literature's degree of
disagreement changes how loudly a row votes (2026-07-21 — see that function).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.special import ndtr as _ndtr

SCHEMA_VERSION = 1
_ASSET_PATH = Path(__file__).with_name("band_assignments.json")

# The exact per-row schema (§6.5.2). A row is rejected if it is MISSING any of these or carries ANY
# field outside this set — the asset is a controlled scientific artifact, not a free-form dict.
REQUIRED_FIELDS = ("center_cm1", "lo_cm1", "hi_cm1", "biomolecule", "mode",
                   "source", "source_confidence", "n_sources")
CONFIDENCE_TIERS = ("core", "extended")

# Biomolecule classes (filtering + colour). Order = canonical display order.
CLASS_PROTEIN = "protein"
CLASS_LIPID = "lipid"
CLASS_NUCLEIC = "nucleic acid"
CLASS_CARB = "carbohydrate"
CLASS_OTHER = "other"
CLASS_ORDER = (CLASS_PROTEIN, CLASS_LIPID, CLASS_NUCLEIC, CLASS_CARB, CLASS_OTHER)

# Okabe & Ito (2008) colour-blind-safe qualitative palette — one hue per biomolecule class, chosen so
# the classes stay distinguishable under deuteranopia/protanopia/tritanopia.
CLASS_COLORS = {
    CLASS_PROTEIN: (0, 114, 178),     # blue
    CLASS_LIPID:   (213, 94, 0),      # vermillion
    CLASS_NUCLEIC: (0, 158, 115),     # bluish green
    CLASS_CARB:    (204, 121, 167),   # reddish purple
    CLASS_OTHER:   (230, 159, 0),     # orange
}

# Keyword -> class. Scanned by earliest position in the (lowercased) biomolecule string, so a
# multi-contributor label like "protein (amide III); also nucleic acid (PO2-)" keeps BOTH classes in
# reported order. "=c-h" is matched (unsaturated lipid) without matching plain "c-h" (protein).
_CLASS_KEYWORDS = (
    (CLASS_NUCLEIC, ("nucleic", "dna", "rna", "adenine", "guanine", "cytosine", "thymine",
                     "uracil", "purine", "pyrimidine", "phosphodiester", "po2", "o-p-o", "phosphate")),
    (CLASS_LIPID, ("lipid", "fatty", "acyl", "choline", "ester", "phospholipid", "cholesterol",
                   "triglyceride", "=c-h")),
    (CLASS_CARB, ("carbohydrate", "glycogen", "glucose", "saccharide", "glycosidic")),
    # NB: no bare "backbone" — it collides with the nucleic-acid phosphodiester "DNA/RNA backbone"
    # (bands 785/1094), which would spuriously tag those pure nucleic-acid rows as protein. The two
    # genuine protein-backbone rows (936, 940) already carry the literal "protein" token.
    (CLASS_PROTEIN, ("protein", "amide", "phenylalanine", "tyrosine", "tryptophan", "proline",
                     "cystine", "cysteine", "c-n")),
)

# Confidence-tier -> membership weight kappa in (0, 1] (§6.5.4/§6.5.5): an uncertain assignment
# contributes less even at its centre. Distinct from DISPLAY opacity below.
_KAPPA = {"core": 1.0, "extended": 0.5}

# Confidence-tier -> shaded-region opacity (fraction of full alpha) for the plot overlay.
_OPACITY = {"core": 0.30, "extended": 0.15}


@dataclass(frozen=True)
class BandAssignment:
    """One literature band assignment (a validated row of the §6.5.2 schema)."""
    center_cm1: float
    lo_cm1: float
    hi_cm1: float
    biomolecule: str
    mode: str
    source: str
    source_confidence: str
    n_sources: int

    @property
    def classes(self) -> list:
        """Biomolecule classes present, in reported order (overlap preserved)."""
        return biomolecule_classes(self.biomolecule)

    @property
    def primary_class(self) -> str:
        """The first-reported class — used for the row's single overlay colour."""
        cs = self.classes
        return cs[0] if cs else CLASS_OTHER

    @property
    def color(self) -> tuple:
        """Okabe-Ito RGB for the primary class."""
        return CLASS_COLORS[self.primary_class]

    @property
    def sigma(self) -> float:
        """Gaussian kernel width sigma = (hi - lo)/4 (§6.5.4). Range, not lineshape."""
        return range_sigma(self.lo_cm1, self.hi_cm1)

    @property
    def kappa(self) -> float:
        """Confidence weight kappa in (0, 1] for the membership kernel."""
        return confidence_kappa(self.source_confidence)


@dataclass(frozen=True)
class BandAssignmentAsset:
    """The full parsed asset: validated rows plus their provenance metadata."""
    assignments: list
    sources: dict
    provenance_caveats: list
    description: str
    schema_version: int
    fingerprint: str


def biomolecule_classes(text) -> list:
    """Return the biomolecule classes named in ``text`` (lowercased keyword scan), ordered by first
    appearance so overlap is preserved. Empty/unrecognized -> ``[CLASS_OTHER]``."""
    s = (text or "").lower()
    hits = []
    for cls, kws in _CLASS_KEYWORDS:
        pos = min((s.find(k) for k in kws if k in s), default=-1)
        if pos >= 0:
            hits.append((pos, cls))
    if not hits:
        return [CLASS_OTHER]
    hits.sort()
    out = []
    for _pos, cls in hits:
        if cls not in out:
            out.append(cls)
    return out


def range_sigma(lo, hi) -> float:
    """Kernel width sigma = (hi - lo)/4 so the reported range is ~+-2 sigma (~95% mass, §6.5.4).
    Non-positive for a degenerate (point) range; the kernel treats sigma<=0 as a delta at the centre."""
    return (float(hi) - float(lo)) / 4.0


def range_to_region(row) -> tuple:
    """The [lo, hi] shaded region for a band, ordered low-high (the plot's LinearRegionItem span)."""
    lo, hi = float(row.lo_cm1), float(row.hi_cm1)
    return (lo, hi) if lo <= hi else (hi, lo)


def confidence_to_opacity(tier, *, default=0.10) -> float:
    """Shaded-region opacity (fraction of full alpha) for a confidence tier: core denser, extended
    fainter. Unknown tiers get a faint ``default`` rather than raising (display must never crash)."""
    return float(_OPACITY.get(tier, default))


def confidence_kappa(tier, *, default=0.25) -> float:
    """Membership weight kappa in (0, 1] for a confidence tier (§6.5.4). Distinct from opacity: this
    scales the kernel amplitude in the reusable ML prior, not the plot alpha."""
    return float(_KAPPA.get(tier, default))


def grid_bin_edges(wn) -> np.ndarray:
    """Bin edges of a measurement axis: the midpoints between neighbouring samples, with the two
    outer bins closed by half of their own end spacing. Returns ``n+1`` edges for ``n`` samples.

    Each sample therefore owns its Voronoi cell, and the cells tile the axis with no gap and no
    overlap **on a non-uniform grid too** — the app's real WITec axis is ~4.80 cm-1 per channel at
    370 and ~3.47 at 3100, so a constant-step assumption would be wrong by ~38% across the window.

    The outer edges are deliberately FINITE rather than +-inf: an infinite end bin would collect the
    whole tail of a band centred OUTSIDE the measured window and present it as measured signal.

    Raises ``ValueError`` on a non-monotonic axis — midpoint edges are only meaningful when the
    samples are ordered, and on a scrambled axis they silently produce negative bin widths (hence
    negative membership mass). Same contract ``RamanPreprocessor.fit`` already enforces upstream.
    Equal neighbours are allowed: they give a zero-width bin, which is harmless."""
    w = np.asarray(wn, dtype=float)
    if w.size < 2:
        raise ValueError(f"grid_bin_edges needs at least 2 samples to define a bin width, got {w.size}")
    bad = np.flatnonzero(~(np.diff(w) >= 0.0))
    if bad.size:
        i = int(bad[0]) + 1
        raise ValueError(f"wavenumber axis must be non-decreasing to derive bin edges: index {i} "
                         f"({w[i]:g}) is not >= index {i - 1} ({w[i - 1]:g})")
    mid = 0.5 * (w[:-1] + w[1:])
    e = np.empty(w.size + 1, dtype=float)
    e[1:-1] = mid
    e[0] = w[0] - (mid[0] - w[0])            # = w[0] - (w[1] - w[0])/2
    e[-1] = w[-1] + (w[-1] - mid[-1])        # = w[-1] + (w[-1] - w[-2])/2
    return e


def _gaussian_bin_mass(edges, c, sigma) -> np.ndarray:
    """Fraction of a unit-mass Gaussian N(c, sigma^2) falling in each bin — the erf/Phi difference
    between consecutive edges. Bins lying entirely above the centre are MIRRORED below it before the
    subtraction so both terms are evaluated in the lower tail, where ``ndtr`` neither cancels
    catastrophically nor saturates at 1.0."""
    a = (np.asarray(edges, dtype=float) - float(c)) / float(sigma)
    lo, hi = a[:-1], a[1:]
    flip = lo >= 0.0
    return _ndtr(np.where(flip, -lo, hi)) - _ndtr(np.where(flip, -hi, lo))


def membership_kernel(wn, row) -> np.ndarray:
    """Soft-membership mass per measurement bin for one assignment row: the Gaussian
    N(c, sigma^2) with sigma = (hi-lo)/4 (§6.5.4) and centre c = the row's curated ``center_cm1``,
    INTEGRATED over each bin of ``wn`` and scaled by the row's confidence weight ``kappa``.

    Deliberate refinement of §6.5.4's literal ``c=(lo+hi)/2``: that formula assumes the reported centre
    IS the midpoint, which holds only for symmetric ranges. This schema carries an explicit, cited
    ``center_cm1`` (e.g. amide I is reported at 1655 within 1650-1680), so the curated peak wins — it
    is the literature position, and it keeps the kernel consistent with the centre line the viewer
    draws and the Center the table lists. The width still comes from the range, per §6.5.4.

    **Integrated, not point-sampled (2026-07-21).** Evaluating a continuous density at the grid
    points is the wrong operation once sigma approaches the bin width: the answer then depends on
    where the detector's channels happen to fall relative to c. On the app's own cropped grid
    (~4.09 cm-1) the shipped 1004 phenylalanine row (sigma 1.5, a textbook-solid CORE band) sampled
    anywhere between 0.39 and 0.96 of nominal depending on that phase, and the 811 RNA row
    (sigma 0.5) varied by a factor of 2153 — so the same curated table produced different band
    scores on two instruments whose grids differed only in phase. Integrating over the bin makes the
    total an erf difference between the OUTER window edges alone, so the interior partition — phase,
    density, uniformity — cancels identically. See :func:`grid_bin_edges`.

    **Unit mass per row, then kappa (2026-07-21).** The row is normalised so its TOTAL contribution
    is ``kappa`` — the range controls the SPREAD of a row's influence, never its total. ``lo..hi`` is
    the cross-study spread of the reported CENTRE, i.e. how much the literature DISAGREES about where
    the band sits; letting it set the total mass turned epistemic uncertainty into a weighting, so
    the least-constrained assignments voted loudest. (Same error ``band_interpretation._rank`` was
    corrected for one module over.) It also inverted this module's own ``confidence_kappa``: the
    extended 1265 row carried ~3x the mass of the CORE 1004 phenylalanine row (3.1x on a uniform
    4.09 cm-1 grid, 3.0x on the real WITec axis). Normalising does not
    double-count with kappa — it de-conflates, leaving kappa as the single per-row weight it claims
    to be. Cost: a row whose literature consensus is tight spans only ~1-2 measurement channels and
    now carries its FULL tier weight there — row 811 has an effective width of 1.2 bins at kappa
    0.5, where point sampling gave it 1.0 bins at an effective weight of 0.002. The narrowness is
    not new (integrating slightly widens it); what is new is that such a row now votes at all, so
    the prior is more exposed to single-channel noise than the accidentally width-suppressed version
    was. The app's Savitzky-Golay stage (9 channels, ~36 cm-1) already smooths across that scale; a
    lineshape floor would be a CURATION decision (the table carries no physical band width) and is
    deliberately not invented here.

    Mass is kappa times the fraction of the row's Gaussian the window actually MEASURES — a band
    centred outside the window keeps ~nothing, so ``band_scores`` can report NaN instead of a
    fabricated number. It is deliberately NOT re-normalised back to kappa after truncation.

    A degenerate range (sigma<=0) gives a delta of mass kappa in the bin holding c; that is exactly
    the sigma->0 limit of the integral, not a special case bolted on the side — including the
    window rule, so a lo==hi row centred outside the measured span contributes nothing rather than
    dropping its whole weight on the nearest edge sample. Fewer than two samples has no spacing,
    hence no bin width and no defensible mass: zeros, and ``band_scores`` reports NaN."""
    w = np.asarray(wn, dtype=float)
    c = float(row.center_cm1)
    sigma = range_sigma(row.lo_cm1, row.hi_cm1)
    kappa = confidence_kappa(row.source_confidence)
    if w.size == 0:
        return np.zeros_like(w)          # no axis, no question asked -- nothing to refuse
    if w.size < 2:
        # REFUSE rather than return zeros. This used to answer `membership_kernel([1660.0], row)`
        # with `[0.]`, which reads as "this band has no membership at 1660" -- a wrong scientific
        # answer wearing the costume of a value. A committed figure brief (04_Methods.md) documents
        # exactly that call and expects the old point-sampled 0.8007, so the silent zero would have
        # been transcribed onto a slide. The kernel is now a per-BIN MASS, and one sample defines no
        # bin, so there is no defensible number to return. Consistent with grid_bin_edges, which
        # already raises on the same input.
        raise ValueError(
            f"membership_kernel needs at least 2 wavenumber samples to define bin widths, got "
            f"{w.size}. Since 2026-07-21 this returns a per-bin MASS integrated over each bin of "
            f"the measurement axis, not a density sampled at a point, so a single wavenumber has "
            f"no defensible value. For the peak density at a point, evaluate the Gaussian directly: "
            f"kappa * exp(-0.5*((x - center)/sigma)**2) with sigma = range_sigma(lo, hi).")
    edges = grid_bin_edges(w)
    if sigma <= 0:
        g = np.zeros_like(w)
        if edges[0] <= c <= edges[-1]:   # ... but only if the window actually measures c
            g[int(np.argmin(np.abs(w - c)))] = 1.0
        return kappa * g
    return kappa * _gaussian_bin_mass(edges, c, sigma)


def assignments_in_window(rows, wn):
    """Partition ``rows`` into (inside, outside) by whether each band's ``center_cm1`` falls within the
    measured/cropped wavenumber range [min(wn), max(wn)] (inclusive).

    Windowing honesty (pre-registered decision 5): out-of-window assignments are RETURNED, not dropped,
    so the caller can list them greyed-out. Overlap/multi-membership is preserved — every row is an
    independent element and none is merged. Order is preserved within each partition. An empty/None
    ``wn`` puts everything in ``outside`` (nothing can be overlaid)."""
    rows = list(rows)
    w = np.asarray(wn, dtype=float) if wn is not None else np.asarray([], dtype=float)
    w = w[np.isfinite(w)] if w.size else w
    if not w.size:
        return [], rows
    lo, hi = float(w.min()), float(w.max())
    inside, outside = [], []
    for r in rows:
        (inside if lo <= float(r.center_cm1) <= hi else outside).append(r)
    return inside, outside


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def parse_assignment_rows(raw_rows, *, sources=None) -> list:
    """Validate raw dict rows against the §6.5.2 schema and return ``BandAssignment`` objects sorted by
    centre. Raises ``ValueError`` on the FIRST offending row (unknown/missing field, bad type, empty
    string, ``lo<=center<=hi`` violated, bad confidence tier, ``n_sources`` not a positive int, or —
    when ``sources`` is given — a ``source`` absent from the source registry). Never silently drops or
    coerces: a malformed asset is a hard error, not a quietly-shrunken table."""
    if not isinstance(raw_rows, list):
        raise ValueError(f"assignments must be a list, got {type(raw_rows).__name__}")
    out = []
    allowed = set(REQUIRED_FIELDS)
    for i, row in enumerate(raw_rows):
        where = f"assignment[{i}]"
        if not isinstance(row, dict):
            raise ValueError(f"{where}: expected an object, got {type(row).__name__}")
        keys = set(row)
        missing = allowed - keys
        extra = keys - allowed
        if missing:
            raise ValueError(f"{where}: missing field(s) {sorted(missing)}")
        if extra:
            raise ValueError(f"{where}: unknown field(s) {sorted(extra)} (schema is {REQUIRED_FIELDS})")
        for k in ("center_cm1", "lo_cm1", "hi_cm1"):
            if not _is_number(row[k]) or not np.isfinite(row[k]):
                raise ValueError(f"{where}: {k} must be a finite number, got {row[k]!r}")
        lo, center, hi = float(row["lo_cm1"]), float(row["center_cm1"]), float(row["hi_cm1"])
        if not (lo <= center <= hi):
            raise ValueError(f"{where}: require lo_cm1 <= center_cm1 <= hi_cm1, got {lo}, {center}, {hi}")
        for k in ("biomolecule", "mode", "source"):
            if not isinstance(row[k], str) or not row[k].strip():
                raise ValueError(f"{where}: {k} must be a non-empty string, got {row[k]!r}")
        if row["source_confidence"] not in CONFIDENCE_TIERS:
            raise ValueError(f"{where}: source_confidence must be one of {CONFIDENCE_TIERS}, "
                             f"got {row['source_confidence']!r}")
        if not (isinstance(row["n_sources"], int) and not isinstance(row["n_sources"], bool)
                and row["n_sources"] >= 1):
            raise ValueError(f"{where}: n_sources must be an int >= 1, got {row['n_sources']!r}")
        if sources is not None and row["source"] not in sources:
            raise ValueError(f"{where}: source {row['source']!r} is not in the asset's source "
                             f"registry {sorted(sources)}")
        out.append(BandAssignment(
            center_cm1=center, lo_cm1=lo, hi_cm1=hi, biomolecule=row["biomolecule"],
            mode=row["mode"], source=row["source"], source_confidence=row["source_confidence"],
            n_sources=int(row["n_sources"])))
    out.sort(key=lambda r: r.center_cm1)
    return out


def compute_fingerprint(raw_rows) -> str:
    """Deterministic SHA-256 of the assignment rows (§6.5.2 content fingerprint). Canonicalizes each
    row to sorted keys so key ORDER never changes the hash; a value edit does."""
    canon = [{k: r[k] for k in sorted(r)} for r in raw_rows]
    blob = json.dumps(canon, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def load_band_assignment_asset(path=None, *, verify_fingerprint=True) -> BandAssignmentAsset:
    """Load + validate the full asset (rows + provenance). Raises ``ValueError`` on a schema-version
    mismatch, a malformed row, or (when ``verify_fingerprint`` and a fingerprint is stored) a content
    hash that does not match — so a silent edit to the scientific table is caught."""
    p = Path(path) if path is not None else _ASSET_PATH
    doc = json.loads(p.read_text(encoding="utf-8"))
    ver = doc.get("schema_version")
    if ver != SCHEMA_VERSION:
        raise ValueError(f"band_assignments.json schema_version {ver!r} != expected {SCHEMA_VERSION}")
    raw = doc.get("assignments")
    sources = doc.get("sources") or {}
    rows = parse_assignment_rows(raw, sources=sources)
    stored_fp = doc.get("fingerprint") or ""
    if verify_fingerprint and stored_fp:
        actual = compute_fingerprint(raw)
        if actual != stored_fp:
            raise ValueError(f"band_assignments.json fingerprint mismatch: stored {stored_fp[:12]}… "
                             f"!= actual {actual[:12]}… (the table was edited without re-stamping)")
    return BandAssignmentAsset(
        assignments=rows, sources=sources, provenance_caveats=list(doc.get("provenance_caveats") or []),
        description=str(doc.get("description") or ""), schema_version=ver, fingerprint=stored_fp)


def load_band_assignments(path=None, *, verify_fingerprint=True) -> list:
    """Convenience: the validated ``BandAssignment`` list from the shipped (or given) asset."""
    return load_band_assignment_asset(path, verify_fingerprint=verify_fingerprint).assignments
