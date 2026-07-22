# Band-Score Axes Implementation Plan

> **STATUS: SHELVED (2026-07-19).** This was fully built on branch `feat/band-score-axes` and then
> **not merged**. The pre-registered biological gate failed (nucleic-acid-associated score came out
> LOWER in nuclear points), and the follow-up audit concluded the control was mis-specified rather
> than the code defective — "nucleic-acid-associated" bands report RNA as well as DNA, and cytoplasm
> is dense with ribosomal RNA. Herb's call was that the feature is not useful enough to pursue.
> **Do not execute this document.** See the 2026-07-19 entries in `RESEARCH_NOTEBOOK.md` for the
> measured results, the correction, and what would be needed to revisit it.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the Explore scatter plot, gate, colour and export cells by *relative* signal in curated,
cited protein- / lipid- / nucleic-acid-associated band sets, alongside fluorescence and cell area.

**Architecture:** One Qt-free pure module (`chem_priors/band_scores.py`) projects any `(n, n_wn)`
spectra matrix onto per-class soft-membership kernels built from the shipped, cited
`band_assignments.json`. Four thin consumers read it: the Explore scatter axes (gating comes free),
the BF heatmap, the Results/CSV export, and a new Ask template. Nothing is cached at ingest, so
re-curating the asset changes every surface immediately.

**Tech Stack:** Python 3.14, numpy, PySide6/qtpy, pyqtgraph, pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-07-19-band-score-axes-design.md` (decisions D1–D7 are
pre-registered — implement them, do not re-litigate).

**Framing (non-negotiable, D-spec §1):** these are *relative comparisons between cells* on
**protein-associated bands** — never "protein", never a quantity. Every user-visible string and every
export column carries the "associated bands" wording.

---

## File Structure

| File | Responsibility |
|---|---|
| `src/raman/analysis/chem_priors/band_scores.py` (create) | Pure: specific-band selection, kernel matrix + overlap, projection, ratio guard, label/column names. No Qt. |
| `src/raman/analysis/chem_priors/test_band_scores.py` (create) | Unit tests for the above. |
| `src/raman/analysis/chem_priors/__init__.py` (modify) | Re-export the new public names. |
| `src/raman/app/explore_window.py` (modify) | `_class_scores()` provider; 4 new `_AXIS_MENU` entries + `_axis_values` branches; heatmap "Colour by:" combo. |
| `src/raman/app/test_explore_window.py` (modify) | Axis + heatmap wiring tests. |
| `src/raman/analysis/results_snapshot.py` (modify) | Optional `scores` arg → 4 export columns. |
| `src/raman/analysis/test_results_snapshot.py` (modify) | Export column tests. |
| `src/raman/analysis/ask_panel.py` (modify) | "Nuclear Vs Cytoplasm — Band Scores" template. |
| `src/raman/analysis/test_ask_panel.py` (modify) | Template wiring test. |
| `src/raman/app/gui_capture.py` (modify) | `band_scores` scenario: real-session diagnostic (D7). The Explore `art` has no standalone loader, so validation runs through the capture harness. |
| `RESEARCH_NOTEBOOK.md` (modify) | Dated entry with the validation numbers. |

---

### Task 1: Pure layer — specific bands + kernel matrix with measured overlap

**Files:**
- Create: `src/raman/analysis/chem_priors/band_scores.py`
- Test: `src/raman/analysis/chem_priors/test_band_scores.py`

- [ ] **Step 1: Write the failing test**

Create `src/raman/analysis/chem_priors/test_band_scores.py`:

```python
"""Unit tests for the Qt-free per-cell band-score projection (spec 2026-07-19-band-score-axes)."""
import numpy as np
import pytest

from raman.analysis.chem_priors import band_assignments as ba
from raman.analysis.chem_priors import band_scores as bs


def _row(center, lo, hi, biomolecule, tier="core"):
    return ba.BandAssignment(center_cm1=center, lo_cm1=lo, hi_cm1=hi, biomolecule=biomolecule,
                             mode="m", source="Movasaghi 2007", source_confidence=tier, n_sources=1)


def test_specific_bands_excludes_multi_class_rows():
    table = [_row(1004, 1000, 1006, "protein (phenylalanine)"),
             _row(2850, 2840, 2860, "lipid"),
             _row(1450, 1440, 1460, "protein and lipid")]          # shared -> excluded
    spec = bs.specific_bands(table)
    assert [r.center_cm1 for r in spec["protein"]] == [1004]
    assert [r.center_cm1 for r in spec["lipid"]] == [2850]
    assert all(1450 not in [r.center_cm1 for r in rs] for rs in spec.values())


def test_shipped_asset_specific_band_counts():
    spec = bs.specific_bands(ba.load_band_assignments())
    assert len(spec["protein"]) == 14
    assert len(spec["lipid"]) == 9
    assert len(spec["nucleic acid"]) == 7
    assert len(spec.get("carbohydrate", [])) == 1      # why carbohydrate is not an axis (D2)


def test_score_matrix_reports_measured_overlap():
    """D1: coupling is COMPUTED, not asserted. Protein/lipid must be non-zero on the real asset
    (amide I 1655/1670 sits on the lipid C=C 1660); protein/nucleic must be ~0."""
    wn = np.linspace(370.0, 3100.0, 668)
    sm = bs.score_matrix(wn, ba.load_band_assignments())
    i = sm.classes.index("protein")
    j = sm.classes.index("lipid")
    k = sm.classes.index("nucleic acid")
    assert sm.overlap[i, j] == pytest.approx(0.1089, abs=0.001)   # was 0.251 pre-2026-07-21 kernel
    assert sm.overlap[i, k] == pytest.approx(0.0, abs=0.01)
    assert sm.overlap[i, i] == pytest.approx(1.0, abs=1e-6)


def test_score_matrix_omits_classes_with_no_specific_bands():
    table = [_row(1004, 1000, 1006, "protein (phenylalanine)")]
    sm = bs.score_matrix(np.linspace(900.0, 1100.0, 200), table)
    assert sm.classes == ("protein",)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/analysis/chem_priors/test_band_scores.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'raman.analysis.chem_priors.band_scores'`

- [ ] **Step 3: Write minimal implementation**

Create `src/raman/analysis/chem_priors/band_scores.py`:

```python
"""band_scores.py — Qt-free per-cell projection of spectra onto cited band sets (Route A).

Implements `chem_features_A` from ML-spec §6.5.2 as an interactive quantity: for each biomolecule
class, a confidence-weighted MEAN intensity over that class's CLASS-SPECIFIC cited bands.

These are RELATIVE comparisons between cells on protein-/lipid-/nucleic-acid-ASSOCIATED bands. They
are not concentrations and not quantities of the biomolecule. See
docs/superpowers/specs/2026-07-19-band-score-axes-design.md §1.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from raman.analysis.chem_priors import band_assignments as _ba

#: Classes offered as axes (D2). Carbohydrate is excluded: specific-only leaves it one `extended`
#: band at 480 cm-1, which cannot carry an axis.
SCORE_CLASSES = ("protein", "lipid", "nucleic acid")

#: Ratio denominator must exceed this fraction of the session's median positive protein score (D6).
RATIO_EPS_FRAC = 0.01

#: Key for the derived ratio quantity in the label/column maps.
RATIO_KEY = "lipid_protein_ratio"


@dataclass(frozen=True)
class ScoreMatrix:
    """``M`` (n_wn, n_class) soft-membership columns, their ``mass`` (column sums), the ``classes``
    actually present, and the pairwise kernel cosine ``overlap`` (D1 — measured, not asserted)."""
    M: np.ndarray
    mass: np.ndarray
    classes: tuple
    overlap: np.ndarray


def specific_bands(table) -> dict:
    """{class: [rows]} for rows belonging to EXACTLY ONE class (D1).

    Shared rows (e.g. 1450 CH2 = protein AND lipid) contribute to no class, so a gate on one axis
    does not silently gate another."""
    out = {}
    for r in table:
        classes = r.classes
        if len(classes) == 1:
            out.setdefault(classes[0], []).append(r)
    return out


def score_matrix(wn, table, classes=SCORE_CLASSES) -> ScoreMatrix:
    """Build the per-class membership columns over ``wn``, plus their pairwise cosine overlap.

    A class with no specific bands is OMITTED rather than offered as an empty axis."""
    w = np.asarray(wn, dtype=float)
    spec = specific_bands(table)
    cols, kept = [], []
    for c in classes:
        rows = spec.get(c) or []
        if not rows:
            continue
        col = np.zeros_like(w)
        for r in rows:
            col = col + _ba.membership_kernel(w, r)
        cols.append(col)
        kept.append(c)
    if not cols:
        return ScoreMatrix(np.zeros((w.size, 0)), np.zeros(0), (), np.zeros((0, 0)))
    M = np.column_stack(cols)
    norms = np.linalg.norm(M, axis=0)
    unit = M / np.where(norms > 0, norms, 1.0)
    return ScoreMatrix(M, M.sum(axis=0), tuple(kept), unit.T @ unit)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/analysis/chem_priors/test_band_scores.py -q`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/chem_priors/band_scores.py src/raman/analysis/chem_priors/test_band_scores.py
git commit -m "feat(chem_priors): specific-band selection + kernel matrix with measured class overlap"
```

---

### Task 2: Pure layer — the projection

**Files:**
- Modify: `src/raman/analysis/chem_priors/band_scores.py`
- Test: `src/raman/analysis/chem_priors/test_band_scores.py`

- [ ] **Step 1: Write the failing test**

Append to `src/raman/analysis/chem_priors/test_band_scores.py`:

```python
def test_boosted_class_scores_higher():
    wn = np.linspace(900.0, 1100.0, 400)
    table = [_row(1004, 1000, 1006, "protein (phenylalanine)"),
             _row(1094, 1088, 1100, "nucleic acid (DNA/RNA backbone)")]
    flat = np.ones((1, wn.size))
    boosted = flat.copy()
    boosted[0, np.abs(wn - 1004) < 3] += 5.0
    s_flat = bs.band_scores(wn, flat, table)
    s_boost = bs.band_scores(wn, boosted, table)
    assert s_boost["protein"][0] > s_flat["protein"][0]
    assert s_boost["nucleic acid"][0] == pytest.approx(s_flat["nucleic acid"][0], rel=1e-9)


def test_kernel_scale_invariance_but_not_band_addition(monkeypatch):
    """D3: the score is a weighted MEAN. Duplicating EVERY band of a class (a pure kernel rescale)
    leaves it unchanged; adding ONE band legitimately moves it (a new sample in the mean)."""
    wn = np.linspace(900.0, 1100.0, 400)
    rng = np.random.default_rng(0)
    X = rng.normal(size=(3, wn.size))
    one = [_row(1004, 1000, 1006, "protein (phenylalanine)")]
    doubled = one * 2                                    # every band duplicated -> kernel x2
    plus_other = one + [_row(1032, 1028, 1035, "protein (phenylalanine)")]
    base = bs.band_scores(wn, X, one)["protein"]
    assert bs.band_scores(wn, X, doubled)["protein"] == pytest.approx(base, rel=1e-9)
    assert not np.allclose(bs.band_scores(wn, X, plus_other)["protein"], base)


def test_cross_class_comparability_on_a_flat_spectrum():
    """D3: on a flat spectrum every class scores the same value regardless of band count."""
    wn = np.linspace(370.0, 3100.0, 668)
    flat = np.ones((1, wn.size))
    s = bs.band_scores(wn, flat, ba.load_band_assignments())
    vals = [s[c][0] for c in ("protein", "lipid", "nucleic acid")]
    assert vals[0] == pytest.approx(vals[1], rel=1e-6)
    assert vals[0] == pytest.approx(vals[2], rel=1e-6)


def test_extended_tier_contributes_half_of_core():
    wn = np.linspace(990.0, 1020.0, 400)
    core = bs.band_scores(wn, np.ones((1, wn.size)),
                          [_row(1004, 1000, 1006, "protein (x)", tier="core")])["protein"][0]
    ext = bs.band_scores(wn, np.ones((1, wn.size)),
                         [_row(1004, 1000, 1006, "protein (x)", tier="extended")])["protein"][0]
    assert ext == pytest.approx(core, rel=1e-9)   # a MEAN: kappa cancels for a single band


def test_zero_kernel_mass_gives_nan_not_inf():
    """A class whose bands all fall outside the measured window must not silently score 0."""
    wn = np.linspace(370.0, 500.0, 200)
    table = [_row(2850, 2840, 2860, "lipid")]          # entirely outside wn
    s = bs.band_scores(wn, np.ones((1, wn.size)), table)
    assert np.isnan(s["lipid"][0])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/analysis/chem_priors/test_band_scores.py -q -k "boosted or invariance or comparability or extended_tier or zero_kernel"`
Expected: FAIL — `AttributeError: module ... has no attribute 'band_scores'`

- [ ] **Step 3: Write minimal implementation**

Append to `src/raman/analysis/chem_priors/band_scores.py`:

```python
def band_scores(wn, X, table, classes=SCORE_CLASSES) -> dict:
    """{class: (n,) per-row score} for any ``(n, n_wn)`` spectra matrix.

        score_b = sum_w M[w,b] * s(w)  /  sum_w M[w,b]

    The denominator (D3) makes the score a confidence-weighted MEAN, so classes sit on one scale
    regardless of how many bands each has. ``X`` may be per-cell (Explore) or per-point (the Ask
    template) — the function does not care which."""
    sm = score_matrix(wn, table, classes)
    Xa = np.asarray(X, dtype=float)
    if not sm.classes or Xa.ndim != 2 or Xa.shape[1] != sm.M.shape[0]:
        return {}
    # Guarded divide: an all-out-of-window class has zero mass -> NaN, never inf or a silent 0.
    mass = np.where(sm.mass > 0, sm.mass, np.nan)
    scores = (Xa @ sm.M) / mass
    return {c: scores[:, i] for i, c in enumerate(sm.classes)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/analysis/chem_priors/test_band_scores.py -q`
Expected: PASS (9 passed)

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/chem_priors/band_scores.py src/raman/analysis/chem_priors/test_band_scores.py
git commit -m "feat(chem_priors): band_scores projection (confidence-weighted mean, guarded divide)"
```

---

### Task 3: Pure layer — ratio guard, labels, export names

**Files:**
- Modify: `src/raman/analysis/chem_priors/band_scores.py`, `src/raman/analysis/chem_priors/__init__.py`
- Test: `src/raman/analysis/chem_priors/test_band_scores.py`

- [ ] **Step 1: Write the failing test**

Append to `src/raman/analysis/chem_priors/test_band_scores.py`:

```python
def test_ratio_rejects_nonpositive_and_tiny_denominators():
    """D6: a sign-only guard is not enough — a denominator of 1e-9 is positive yet yields a ~1e9
    ratio that would collapse every other cell under pyqtgraph autorange."""
    scores = {"protein": np.array([1.0, 2.0, 0.0, -0.5, 1e-9]),
              "lipid":   np.array([2.0, 1.0, 1.0,  1.0, 1.0])}
    ratio, counts = bs.lipid_protein_ratio(scores)
    assert ratio[0] == pytest.approx(2.0)
    assert ratio[1] == pytest.approx(0.5)
    assert np.isnan(ratio[2]) and np.isnan(ratio[3]) and np.isnan(ratio[4])
    assert counts["n_nonpositive"] == 2          # 0.0 and -0.5
    assert counts["n_below_eps"] == 1            # 1e-9


def test_ratio_unavailable_when_no_positive_denominator():
    scores = {"protein": np.array([0.0, -1.0]), "lipid": np.array([1.0, 1.0])}
    ratio, counts = bs.lipid_protein_ratio(scores)
    assert ratio is None
    assert counts["n_nonpositive"] == 2


def test_labels_and_columns_say_associated_bands():
    """Spec §1: every user-visible string AND every export column says 'associated bands'."""
    for text in bs.score_labels().values():
        assert "associated bands" in text.lower() or "band ratio" in text.lower()
    cols = bs.score_columns()
    assert cols["protein"] == "protein_assoc_band_score"
    assert cols["nucleic acid"] == "nucleic_acid_assoc_band_score"
    assert cols[bs.RATIO_KEY] == "lipid_protein_band_ratio"
    assert set(bs.score_labels()) == set(cols)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/analysis/chem_priors/test_band_scores.py -q -k "ratio or labels_and_columns"`
Expected: FAIL — `AttributeError: module ... has no attribute 'lipid_protein_ratio'`

- [ ] **Step 3: Write minimal implementation**

Append to `src/raman/analysis/chem_priors/band_scores.py`:

```python
def lipid_protein_ratio(scores):
    """(ratio, counts) — lipid ÷ protein, NaN where the denominator is not SAFELY positive (D6).

    The threshold is RELATIVE (a fraction of the session's median positive protein score) because the
    score's scale is set by the L2 normalisation and is not knowable a priori. The two rejection
    causes are counted separately so a session failing for an unexpected reason is diagnosable.
    Returns ``(None, counts)`` when no cell has a positive denominator — the axis is then unavailable
    rather than an all-NaN plot with no explanation."""
    prot = np.asarray(scores.get("protein"), dtype=float)
    lip = np.asarray(scores.get("lipid"), dtype=float)
    finite = np.isfinite(prot)
    n_nonpositive = int(np.sum(finite & (prot <= 0)))
    positive = prot[finite & (prot > 0)]
    if positive.size == 0:
        return None, {"n_nonpositive": n_nonpositive, "n_below_eps": 0}
    eps = RATIO_EPS_FRAC * float(np.median(positive))
    ok = finite & np.isfinite(lip) & (prot > eps)
    ratio = np.full(prot.shape, np.nan, dtype=float)
    ratio[ok] = lip[ok] / prot[ok]
    n_below_eps = int(np.sum(finite & (prot > 0) & (prot <= eps)))
    return ratio, {"n_nonpositive": n_nonpositive, "n_below_eps": n_below_eps}


def score_labels() -> dict:
    """User-facing names. These appear on printed figure axes, so each carries its own
    'associated'/'relative' qualifier rather than relying on a caption (spec §4.3)."""
    return {
        "protein": "Protein-associated bands (relative)",
        "lipid": "Lipid-associated bands (relative)",
        "nucleic acid": "Nucleic-acid-associated bands (relative)",
        RATIO_KEY: "Lipid / Protein band ratio",
    }


def score_columns() -> dict:
    """Export column names — self-documenting, because a CSV outlives its provenance."""
    return {
        "protein": "protein_assoc_band_score",
        "lipid": "lipid_assoc_band_score",
        "nucleic acid": "nucleic_acid_assoc_band_score",
        RATIO_KEY: "lipid_protein_band_ratio",
    }
```

Then add to the import list in `src/raman/analysis/chem_priors/__init__.py` (after the existing
`band_assignments` import block):

```python
from raman.analysis.chem_priors.band_scores import (  # noqa: F401
    SCORE_CLASSES,
    RATIO_EPS_FRAC,
    RATIO_KEY,
    ScoreMatrix,
    specific_bands,
    score_matrix,
    band_scores,
    lipid_protein_ratio,
    score_labels,
    score_columns,
)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/analysis/chem_priors/ -q && ruff check src/raman/analysis/chem_priors/`
Expected: PASS (12 passed), ruff "All checks passed!"

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/chem_priors/
git commit -m "feat(chem_priors): relative-epsilon ratio guard + associated-band labels/columns"
```

---

### Task 4: Explore scatter axes + gating

**Files:**
- Modify: `src/raman/app/explore_window.py` (`_AXIS_MENU` ~:2249, `_axis_values` ~:757, new `_class_scores`)
- Test: `src/raman/app/test_explore_window.py`

- [ ] **Step 1: Write the failing test**

Append to `src/raman/app/test_explore_window.py`:

```python
def test_band_score_axes_are_offered_and_return_per_cell_values(_app):
    """The four score axes appear in the menu and yield one finite value per cell."""
    from raman.analysis.chem_priors import band_scores as _bs
    win = _build_explore_with_raman()          # existing helper in this file
    keys = [k for k, _label in win._AXIS_MENU]
    assert {"chem_protein", "chem_lipid", "chem_nucleic", "chem_lp_ratio"} <= set(keys)
    label, values = win._axis_values("chem_protein")
    assert label == _bs.score_labels()["protein"]
    assert values is not None and len(values) == len(win._art["ids"])


def test_ratio_axis_label_carries_the_undefined_count(_app):
    """Spec §4.3: the count lives in the AXIS LABEL, not the status line, because the status line is
    rewritten by the very action that loses those cells."""
    win = _build_explore_with_raman()
    win._art["spectra"] = win._art["spectra"] * 0.0      # every protein score -> 0 -> all undefined
    label, values = win._axis_values("chem_lp_ratio")
    assert "undefined" in label or values is None


def test_ratio_axis_is_not_display_shifted(_app):
    """D5: the display shift is a viewing convenience for the scores; applying it to a ratio would
    destroy its only interpretable landmarks (0 and 1)."""
    from raman.analysis.chem_priors import band_scores as _bs
    win = _build_explore_with_raman()
    scores = win._class_scores()
    expected, _counts = _bs.lipid_protein_ratio(scores)
    _label, values = win._axis_values("chem_lp_ratio")
    finite = np.isfinite(expected)
    assert np.allclose(np.asarray(values)[finite], expected[finite])
```

If `_build_explore_with_raman()` does not already exist in that test file, add this helper near the
top of the file (it mirrors the fixtures the file already uses):

```python
def _build_explore_with_raman():
    """An ExploreWindow whose art carries a real wavenumber axis + spectra, so the score axes have
    something to project. Uses the shipped asset's window so most bands are in range."""
    import numpy as _np
    win = _make_explore_window()               # existing factory in this file
    n_cells, wn = 6, _np.linspace(374.0, 3097.0, 600)
    rng = _np.random.default_rng(0)
    win._art["ids"] = _np.arange(1, n_cells + 1)
    win._art["wn"] = wn
    win._art["spectra"] = _np.abs(rng.normal(loc=1.0, scale=0.1, size=(n_cells, wn.size)))
    return win
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/app/test_explore_window.py -q -k "band_score_axes or ratio_axis"`
Expected: FAIL — `AssertionError` on the `_AXIS_MENU` membership check (keys absent)

- [ ] **Step 3: Write minimal implementation**

3a. Add the provider method to `ExploreWindow`, immediately after `_band_means` (~:548):

```python
    def _class_scores(self):
        """{class: per-cell band score} from the loaded spectra, or None when unavailable.

        Not memoised: this is one matmul over the same (n_cells x n_wn) matrix `_band_means` already
        sweeps per redraw. Recomputing also means re-curating band_assignments.json takes effect
        immediately, with no stale cache."""
        sp = self._art.get("spectra")
        wn = self._art.get("wn")
        if sp is None or wn is None or getattr(sp, "size", 0) == 0:
            return None
        try:
            from raman.analysis.chem_priors import band_assignments as _ba
            from raman.analysis.chem_priors import band_scores as _bs
            return _bs.band_scores(wn, sp, _ba.load_band_assignments())
        except Exception:
            _log.warning("band-score axes unavailable (assignment asset failed to load)",
                         exc_info=True)
            return None
```

3b. Extend `_AXIS_MENU` (~:2249) — keep the existing five entries and append:

```python
        _AXIS_MENU = [
            ("band_a", "Raman Band A"),
            ("band_b", "Raman Band B"),
            ("cell_area", "Cell Area"),
            ("cell_count", "Cell Count"),
            ("fluor", "Fluorescence Intensity"),
            ("chem_protein", "Protein-Associated Bands"),
            ("chem_lipid", "Lipid-Associated Bands"),
            ("chem_nucleic", "Nucleic-Acid-Associated Bands"),
            ("chem_lp_ratio", "Lipid / Protein Band Ratio"),
        ]
```

3c. Add the branches to `_axis_values`, immediately before its final `return (key, None)`:

```python
        _CHEM_AXIS = {"chem_protein": "protein", "chem_lipid": "lipid",
                      "chem_nucleic": "nucleic acid"}
        if key in _CHEM_AXIS or key == "chem_lp_ratio":
            from raman.analysis.chem_priors import band_scores as _bs
            labels = _bs.score_labels()
            scores = self._class_scores()
            if key in _CHEM_AXIS:
                cls = _CHEM_AXIS[key]
                vals = None if scores is None else scores.get(cls)
                # display shift applies to the three SCORES (D5), matching band_a/band_b
                return (labels[cls], self._display_floor(vals))
            label = labels[_bs.RATIO_KEY]
            if scores is None:
                return (label, None)
            ratio, counts = _bs.lipid_protein_ratio(scores)
            n_undef = counts["n_nonpositive"] + counts["n_below_eps"]
            if n_undef:
                label = f"{label} ({n_undef} cells undefined)"
            # NOT display-shifted: the ratio's 0 and 1 are both meaningful (D5)
            return (label, ratio)
```

3d. Add the discoverability tooltips (spec §4.3). Without these a first-time user has no way to know
these axes are curated literature band sets rather than measured quantities. Add this method beside
`_class_scores`:

```python
    def _chem_axis_tooltip(self, cls):
        """Tooltip naming the band set an axis is built from, and where to read the citations."""
        try:
            from raman.analysis.chem_priors import band_assignments as _ba
            from raman.analysis.chem_priors import band_scores as _bs
            rows = _bs.specific_bands(_ba.load_band_assignments()).get(cls) or []
            centres = ", ".join(str(int(r.center_cm1)) for r in rows[:5])
            return (f"Relative signal in {len(rows)} {cls}-specific cited bands "
                    f"({centres}{', …' if len(rows) > 5 else ''}). "
                    "A comparison BETWEEN cells, not an amount of "
                    f"{cls}. See the Band Assignments tab for the full cited table.")
        except Exception:
            return ("Relative signal in cited band sets — a comparison between cells, not an amount. "
                    "See the Band Assignments tab.")
```

and call it where the axis menu actions are built, setting the tooltip on each `chem_*` entry:

```python
                if _k in ("chem_protein", "chem_lipid", "chem_nucleic"):
                    _act.setToolTip(self._chem_axis_tooltip(
                        {"chem_protein": "protein", "chem_lipid": "lipid",
                         "chem_nucleic": "nucleic acid"}[_k]))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/app/test_explore_window.py -q`
Expected: PASS

- [ ] **Step 5: Verify the real app still builds (construction change)**

Run:
```bash
PYTHONPATH=src python src/raman/app/gui_capture.py \
  --session "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip" --out out/chem_axes
```
Expected: `4/4 captured`, with `OK Explore`. Open `out/chem_axes/explore.png` and confirm the tab
still renders. A green suite alone cannot catch a panel-build crash.

- [ ] **Step 6: Commit**

```bash
git add src/raman/app/explore_window.py src/raman/app/test_explore_window.py
git commit -m "feat(explore): protein/lipid/nucleic-acid band-score scatter axes + ratio"
```

---

### Task 5: BF heatmap "Colour by:" source

**Files:**
- Modify: `src/raman/app/explore_window.py` (heatmap widgets ~:1955, `_redraw_bf_fills` ~:685)
- Test: `src/raman/app/test_explore_window.py`

- [ ] **Step 1: Write the failing test**

Append to `src/raman/app/test_explore_window.py`:

```python
def test_heatmap_source_combo_defaults_to_band_a_and_lists_scores(_app):
    win = _build_explore_with_raman()
    assert win._heat_src_combo.currentData() == "band_a"        # unchanged default behaviour
    datas = [win._heat_src_combo.itemData(i) for i in range(win._heat_src_combo.count())]
    assert {"band_a", "band_b", "chem_protein", "chem_lipid",
            "chem_nucleic", "chem_lp_ratio"} <= set(datas)


def test_heatmap_button_text_follows_the_selected_source(_app):
    """Spec §4.2: the button text and the colorbar label are driven from the SAME string as the
    scatter axis, so the surfaces can never disagree about what is being shown."""
    win = _build_explore_with_raman()
    win._heat_src_combo.setCurrentIndex(
        [win._heat_src_combo.itemData(i) for i in range(win._heat_src_combo.count())]
        .index("chem_lipid"))
    assert "Lipid" in win._btn_heatmap.text()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/app/test_explore_window.py -q -k heatmap_source or heatmap_button`
Expected: FAIL — `AttributeError: 'ExploreWindow' object has no attribute '_heat_src_combo'`

- [ ] **Step 3: Write minimal implementation**

3a. Replace the heatmap widget block (~:1954-1966) with:

```python
        # Heatmap toggle + SOURCE + colormap. The source is independent of the scatter axes: tying it
        # to an axis would repaint the gigapixel BF on every axis change, and would forbid plotting
        # lipid vs protein while colouring the BF by nucleic acid.
        btn_heatmap = QPushButton("Heatmap: Band A")
        self._btn_heatmap = btn_heatmap   # Phase-B batch promotion
        btn_heatmap.setCheckable(True)
        btn_heatmap.setToolTip("Color the cells on the BF by the selected quantity "
                               "(a heat map), with a colorbar.")
        heat_src_combo = QComboBox()
        self._heat_src_combo = heat_src_combo
        for _k, _lbl in (("band_a", "Band A"), ("band_b", "Band B"),
                         ("chem_protein", "Protein-Associated Bands"),
                         ("chem_lipid", "Lipid-Associated Bands"),
                         ("chem_nucleic", "Nucleic-Acid-Associated Bands"),
                         ("chem_lp_ratio", "Lipid / Protein Band Ratio")):
            heat_src_combo.addItem(_lbl, _k)
        heat_src_combo.wheelEvent = lambda e: e.ignore()
        heat_src_combo.currentIndexChanged.connect(self._on_heat_source_changed)
        cmap_combo = QComboBox()
        self._cmap_combo = cmap_combo   # Phase-B batch promotion
        for _cn in ("magma", "inferno", "viridis", "plasma",
                    "cividis", "turbo", "gray"):
            cmap_combo.addItem(_cn)

        btn_heatmap.toggled.connect(self._on_heatmap_toggle)
        cmap_combo.currentTextChanged.connect(self._on_cmap_changed)

        _hdr_row = QWidget()
        _hdr_row_l = QHBoxLayout(_hdr_row)
        _hdr_row_l.setContentsMargins(0, 0, 0, 0)
        _hdr_row_l.addWidget(lbl_status, 1)
        _hdr_row_l.addWidget(btn_heatmap)
        _hdr_row_l.addWidget(heat_src_combo)
        _hdr_row_l.addWidget(cmap_combo)
        right_l.addWidget(_hdr_row)
```

3b. Add the handler + value source next to `_on_cmap_changed` (~:790):

```python
    def _heat_values(self):
        """(short_label, per-cell values, is_ratio) for the selected heatmap source."""
        key = self._heat_src_combo.currentData() if hasattr(self, "_heat_src_combo") else "band_a"
        if key in ("band_a", "band_b"):
            a, b = self._band_means()
            return ("Band A" if key == "band_a" else "Band B",
                    a if key == "band_a" else b, False)
        label, values = self._axis_values(key)
        return (label, values, key == "chem_lp_ratio")

    def _on_heat_source_changed(self, _=None):
        label, _values, _is_ratio = self._heat_values()
        self._btn_heatmap.setText(f"Heatmap: {label}")
        if self._heat["on"]:
            self._redraw_bf_fills()
```

3c. In `_redraw_bf_fills`, replace `a, _ = self._band_means()` (~:686) and the vmin block with:

```python
            _hlabel, a, _is_ratio = self._heat_values()
            lut = _np.zeros((maxL + 1, 4), dtype=_np.uint8)
            if a is not None and _np.asarray(a).size:
                a = _np.asarray(a, dtype=float)
                finite = a[_np.isfinite(a)]
                if _is_ratio:
                    # A ratio's reference is 1.0, not 0 — ground the scale symmetrically about 1 so
                    # lipid-poor cells stay distinguishable instead of being crushed to the floor.
                    _span = float(_np.max(_np.abs(finite - 1.0))) if finite.size else 1.0
                    _span = _span if _span > 0 else 1.0
                    vmin, vmax = 1.0 - _span, 1.0 + _span
                else:
                    # Ground the scale at 0 — negative means (baseline/L2 noise)
                    # aren't meaningful, so they map to the bottom color.
                    vmin = 0.0
                    vmax = float(finite.max()) if finite.size else 1.0
                if vmax <= vmin:
                    vmax = vmin + 1.0
```

3d. Point the colorbar label at the same string. Replace the `_cbar_label` assignment (~:1904):

```python
    _cbar_label = "Mean Intensity in Band A (a.u.)"     # replaced on every heatmap redraw
```

and inside `_redraw_bf_fills`, immediately after `self._heat["vmin"], self._heat["vmax"] = vmin, vmax`:

```python
                try:
                    self._cbar.setLabel(_hlabel)
                except Exception:
                    _log.debug("colorbar label update unavailable", exc_info=True)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/app/test_explore_window.py -q`
Expected: PASS

- [ ] **Step 5: Verify the real app renders the heatmap**

Run:
```bash
PYTHONPATH=src python src/raman/app/gui_capture.py \
  --session "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip" --out out/chem_heat
```
Expected: `4/4 captured`. Open `out/chem_heat/explore.png`, confirm the new "Colour by" combo is
present and the button still reads "Heatmap: Band A".

- [ ] **Step 6: Commit**

```bash
git add src/raman/app/explore_window.py src/raman/app/test_explore_window.py
git commit -m "feat(explore): heatmap Colour-by source incl. band scores, ratio-aware scaling"
```

---

### Task 6: Results snapshot / CSV export columns

**Files:**
- Modify: `src/raman/analysis/results_snapshot.py` (`compute_snapshot` ~:30)
- Modify: `src/raman/app/explore_window.py` (register `_explore_ops["class_scores"]` ~:2357)
- Modify: `src/raman/app/napari_explorer.py` (`_compute_results_snapshot`)
- Test: `src/raman/analysis/test_results_snapshot.py`

- [ ] **Step 1: Write the failing test**

Append to `src/raman/analysis/test_results_snapshot.py`:

```python
def test_snapshot_carries_band_score_columns():
    import numpy as np
    from raman.analysis import results_snapshot as rs
    from raman.analysis.chem_priors import band_scores as bs
    art = {"ids": np.array([1, 2, 3]),
           "spectra": np.abs(np.random.default_rng(0).normal(1.0, 0.1, size=(3, 40)))}
    scores = {"protein": np.array([1.0, 2.0, 3.0]),
              "lipid": np.array([2.0, 2.0, 2.0]),
              "nucleic acid": np.array([0.5, 0.5, 0.5])}
    snap = rs.compute_snapshot(art, band_ab=None, groups=None, scores=scores)
    cols = bs.score_columns()
    assert snap[cols["protein"]].tolist() == [1.0, 2.0, 3.0]
    assert cols[bs.RATIO_KEY] in snap            # ratio derived, not passed in


def test_snapshot_without_scores_is_unchanged():
    import numpy as np
    from raman.analysis import results_snapshot as rs
    from raman.analysis.chem_priors import band_scores as bs
    art = {"ids": np.array([1, 2]),
           "spectra": np.abs(np.random.default_rng(1).normal(1.0, 0.1, size=(2, 40)))}
    snap = rs.compute_snapshot(art)
    assert bs.score_columns()["protein"] not in snap
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/analysis/test_results_snapshot.py -q -k band_score`
Expected: FAIL — `TypeError: compute_snapshot() got an unexpected keyword argument 'scores'`

- [ ] **Step 3: Write minimal implementation**

3a. Change the signature and docstring line in `results_snapshot.py`:

```python
def compute_snapshot(art, band_ab=None, groups=None, scores=None):
```

Add to the docstring, after the ``band_ab`` line:

```
    ``scores``  : ``{class: per-cell array}`` from chem_priors.band_scores, or None.
```

3b. Insert immediately after the existing `if band_ab is not None:` block:

```python
    if scores is not None:
        try:
            from raman.analysis.chem_priors import band_scores as _bs
            cols = _bs.score_columns()
            for _cls, _vals in scores.items():
                if _cls in cols and np.asarray(_vals).shape[0] == finite.shape[0]:
                    snap[cols[_cls]] = np.asarray(_vals, dtype=float)[finite]
            _ratio, _counts = _bs.lipid_protein_ratio(scores)
            if _ratio is not None and np.asarray(_ratio).shape[0] == finite.shape[0]:
                snap[cols[_bs.RATIO_KEY]] = np.asarray(_ratio, dtype=float)[finite]
        except Exception as _se:
            # Same contract as the band_a/band_b path: still return the snapshot, but say what is
            # missing rather than silently shipping a CSV without the chemistry columns.
            _logger.warning(f"[results] band-score columns omitted from the snapshot: {_se}")
```

3c. In `explore_window.py`, beside the existing `band_means` registration (~:2357):

```python
        _explore_ops["class_scores"] = self._class_scores
```

3d. In `napari_explorer.py`, inside `_compute_results_snapshot`, replace the final return:

```python
        groups = _explore_source.get_groups()
        _scores = None
        try:
            _scores = _explore_source.class_scores()
        except Exception:
            _logger.debug("band scores unavailable for the results snapshot", exc_info=True)
        return _rs.compute_snapshot(art, band_ab, groups, scores=_scores)
```

3e. Add the accessor to `ExploreDataSource` in `src/raman/app/bridges.py`, beside `band_means`:

```python
    def class_scores(self):
        """Per-cell band scores from the Explore art, or None when unavailable."""
        op = self._ops.get("class_scores")
        return op() if callable(op) else None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/analysis/test_results_snapshot.py src/raman/app/test_bridges.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/results_snapshot.py src/raman/analysis/test_results_snapshot.py \
        src/raman/app/explore_window.py src/raman/app/napari_explorer.py src/raman/app/bridges.py
git commit -m "feat(results): export protein/lipid/nucleic-acid band-score columns"
```

---

### Task 7: Ask template — Nuclear vs Cytoplasm band scores

**Files:**
- Modify: `src/raman/analysis/ask_panel.py` (template combo ~:1186, `_run` ~:852)
- Test: `src/raman/analysis/test_ask_panel.py`

- [ ] **Step 1: Write the failing test**

Append to `src/raman/analysis/test_ask_panel.py`:

```python
def test_band_score_template_is_offered(_app):
    panel = _make_ask_panel()                     # existing helper in this file
    datas = [panel.tmpl_combo.itemData(i) for i in range(panel.tmpl_combo.count())]
    assert "nuc_cyt_scores" in datas


def test_score_deltas_pair_per_cell_without_new_pairing_code():
    """paired_cell_deltas is dimension-generic: 3-element score vectors pair exactly like spectra."""
    import numpy as np
    from raman.imaging import nucleus_points as ncp
    point_scores = {1: {0: np.array([2.0, 1.0, 3.0]), 1: np.array([0.0, 1.0, 1.0])},
                    2: {0: np.array([4.0, 2.0, 2.0]), 1: np.array([2.0, 2.0, 0.0])}}
    labels = {(1, 0): "nuclear", (1, 1): "cytoplasm",
              (2, 0): "nuclear", (2, 1): "cytoplasm"}
    deltas, ids, counts = ncp.paired_cell_deltas(point_scores, labels)
    assert deltas.shape == (2, 3)
    assert ids == [1, 2]
    assert deltas[0].tolist() == [2.0, 0.0, 2.0]
    assert counts["n_paired_cells"] == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/analysis/test_ask_panel.py -q -k band_score_template`
Expected: FAIL — `AssertionError: 'nuc_cyt_scores' not in [...]`

- [ ] **Step 3: Write minimal implementation**

3a. Add the template entry after the existing three (~:1188):

```python
        tmpl_combo.addItem("Nuclear Vs Cytoplasm — Band Scores", "nuc_cyt_scores")
```

3b. Add the run method to `_AskPanel`, next to `_ask_run_nuc_cyt`:

```python
    def _ask_run_nuc_cyt_scores(self, *_a):
        """Paired nuclear-vs-cytoplasm comparison of the per-class BAND SCORES.

        Reuses the spectral template's data prep verbatim; the only change is that each point is
        reduced to its 3 class scores BEFORE pairing. paired_cell_deltas is dimension-generic, so no
        new pairing code is needed, and the existing paired permutation test then tests per CLASS
        (3 columns) instead of per wavenumber."""
        import numpy as _np
        from raman.imaging import nucleus_points as _ncp
        from raman.analysis.chem_priors import band_assignments as _bap
        from raman.analysis.chem_priors import band_scores as _bs
        st = self._targeting_bridge.state or {}
        mask = st.get("nucleus_mask")
        if mask is None:
            self.status.setText("Segment nuclei first (Targeting Setup → Segment nuclei), then Run.")
            return
        psp = self._explore_source.get_point_spectra() or {}
        if not psp:
            self.status.setText("No per-point spectra — import banded results first.")
            return
        art = self._explore_source.get_art() or {}
        wn = _np.asarray(art.get("wn"), dtype=float)
        cells = st.get("mosaic_cells") or []
        cells_by_id = {int(c["id"]): c for c in cells
                       if c.get("id") is not None and not c.get("excluded")}
        positions = _ncp.reconstruct_point_positions(cells_by_id, psp)
        labels = _ncp.label_points(positions, mask)
        table = _bap.load_band_assignments()
        classes = _bs.SCORE_CLASSES
        # per POINT: spectrum -> 3 class scores
        point_scores = {}
        for cid, subs in psp.items():
            keys = list(subs.keys())
            if not keys:
                continue
            X = _np.asarray([subs[k] for k in keys], dtype=float)
            sc = _bs.band_scores(wn, X, table, classes)
            if not sc:
                continue
            point_scores[cid] = {
                k: _np.array([sc[c][i] for c in classes]) for i, k in enumerate(keys)}
        deltas, cell_ids, counts = _ncp.paired_cell_deltas(point_scores, labels)
        if len(cell_ids) < 2:
            self.status.setText("Not enough cells with BOTH a nuclear and a cytoplasm point "
                                f"(need ≥2; have {len(cell_ids)}).")
            return
        n_perm = int(self.nperm_spin.value())
        alpha = float(self.alpha_spin.value())

        def _compute():
            return self._gsx.paired_permutation_test(deltas, n_perm=n_perm, alpha=alpha, seed=0)

        def _disp(res):
            names = ", ".join(
                f"{c}: Δ={res.delta[i]:+.3g}" for i, c in enumerate(classes))
            self.header.setText(
                f"Nuclear vs cytoplasm band scores — {len(cell_ids)} cells paired. {names}. "
                "Positive Δ = higher in nuclear. Scores are RELATIVE signal in associated bands, "
                "not amounts.")
            self.status.setText(
                f"{counts['n_paired_cells']} cells paired · "
                f"{counts['n_nuclear_points']} nuclear pts · "
                f"{counts['n_cytoplasm_points']} cytoplasm pts.")

        _qw.run_task(_compute, on_done=_disp,
                     on_error=lambda e: self.status.setText(f"Error: {e}"),
                     group="ask", name="ask-nuc-cyt-scores",
                     busy=(self.run_btn, self.status,
                           f"Running {n_perm} permutations over {len(classes)} band scores…"))
```

3c. Dispatch it from `_run` — add before the final `else:` branch:

```python
        elif _m == "nuc_cyt_scores":
            self._ask_run_nuc_cyt_scores()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/analysis/test_ask_panel.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/ask_panel.py src/raman/analysis/test_ask_panel.py
git commit -m "feat(ask): nuclear-vs-cytoplasm band-score template"
```

---

### Task 8: Real-data validation — the gate (D7)

**Files:**
- Modify: `src/raman/app/gui_capture.py` (new `band_scores` scenario)
- Modify: `src/raman/app/test_gui_capture_scenarios.py` (registry bit-rot guard)
- Modify: `RESEARCH_NOTEBOOK.md`

**This task decides whether the feature ships.** Spec §6: if the positive control fails, the axes ship
disabled or not at all rather than shipping a labelled artefact.

- [ ] **Step 1: Add the diagnostic as a gui_capture scenario**

There is **no standalone loader for the Explore `art`** — it is assembled by `analysis_ingest` inside
the running app, so a bare script cannot reconstruct it. Use the harness the codebase already uses to
run real analysis on a real session headlessly: a `gui_capture` scenario, which boots the app and hands
the callback the live objects (see `_scenario_sensor_placement` for the pattern).

Add to `src/raman/app/gui_capture.py`, immediately before the `_SCENARIOS` dict:

```python
def _scenario_band_scores(objs, out_dir, settle_ms, cap):
    """Explore -> compute the band-score DIAGNOSTIC on the real session (spec §6).

    Reports the measured kernel overlap AND the empirical cell-score correlation, specific-only vs
    all-bands. Both belong in the record: a low empirical correlation in one session is a property of
    those cells, not structural independence."""
    import json
    import numpy as _np
    from raman.app import gui_probe as gp
    from raman.analysis.chem_priors import band_assignments as _ba
    from raman.analysis.chem_priors import band_scores as _bs
    router = objs["mode_router"]
    explore = objs["explore_source"]

    def _do(rec):
        router.switch("Explore")
        gp.settle(settle_ms)
        art = explore.get_art() or {}
        wn = _np.asarray(art.get("wn"), dtype=float)
        X = _np.asarray(art.get("spectra"), dtype=float)
        if wn.size == 0 or X.size == 0:
            raise RuntimeError("session has no Raman spectra — cannot validate the band scores")
        table = _ba.load_band_assignments()
        sm = _bs.score_matrix(wn, table)
        i, j = sm.classes.index("protein"), sm.classes.index("lipid")
        scores = _bs.band_scores(wn, X, table)
        r = float(_np.corrcoef(scores["protein"], scores["lipid"])[0, 1])
        ratio, counts = _bs.lipid_protein_ratio(scores)
        out = {"n_cells": int(X.shape[0]),
               "kernel_overlap_protein_lipid": round(float(sm.overlap[i, j]), 4),
               "empirical_corr_protein_lipid": round(r, 4),
               "ratio_undefined": counts,
               "classes": list(sm.classes)}
        with open(os.path.join(out_dir, "band_scores_diagnostic.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)
        rec["diagnostic"] = out
        _grab_and_tree(gp, objs["viewer"].window._qt_window.centralWidget(),
                       os.path.join(out_dir, "explore_band_scores"), rec)

    cap("explore_band_scores", "scenario", _do)
```

and register it in `_SCENARIOS`:

```python
    "band_scores": _scenario_band_scores,
```

Add the bit-rot guard to `src/raman/app/test_gui_capture_scenarios.py`:

```python
def test_band_scores_scenario_is_registered():
    assert "band_scores" in gui_capture._SCENARIOS
    assert gui_capture._SCENARIOS["band_scores"] is gui_capture._scenario_band_scores
```

If `objs` does not expose `explore_source`, add it where the other objects are published in
`napari_explorer.main()`'s `_CAPTURE_READY` payload (it already exposes `mode_router` and `viewer`).

- [ ] **Step 2: Run the diagnostic on the real session**

Run:
```bash
PYTHONPATH=src python src/raman/app/gui_capture.py \
  --session "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip" \
  --out out/band_scores --scenario band_scores
```
Expected: `1/1 captured`, and `out/band_scores/band_scores_diagnostic.json` containing the kernel
overlap (0.1089 since the 2026-07-21/22 kernel + closed-form changes; ~0.251 when this plan was written), the empirical correlation, and the undefined-cell counts.

- [ ] **Step 3: Run the positive control in the app**

Open the app, load the session, segment nuclei, then Results → Ask → "Nuclear Vs Cytoplasm — Band
Scores" → Run. Record: Δ per class, n paired cells, and the p-values.

- [ ] **Step 4: Decide the gate**

- Nucleic-acid Δ **positive** (higher in nuclear) and significant → the axes are meaningful; proceed.
- Δ null or **negative** → STOP. Do not ship the axes as-is. Record the result, and treat it as
  evidence the projection or the point→cell registration needs work before these axes are trustworthy.

- [ ] **Step 5: Write the notebook entry**

Append a dated entry to `RESEARCH_NOTEBOOK.md` (newest first) covering: motivation; what was built;
the methodological decisions D1–D7 with the **measured** protein/lipid overlap of 0.1089 (0.251 when this plan was written; superseded 2026-07-22) and the named
amide-I/C=C collision; the framing (relative, associated bands, never a quantity); the acquisition
confounds not corrected for; and the validation numbers from Steps 2–3 including the gate decision.

- [ ] **Step 6: Full suite + commit**

```bash
python -m pytest src -q
git add src/raman/app/gui_capture.py src/raman/app/test_gui_capture_scenarios.py RESEARCH_NOTEBOOK.md
git commit -m "docs(explore): band-score validation results + notebook entry"
```
Expected: full suite green before committing.

---

## Final verification

- [ ] `python -m pytest src -q` — full fast suite green, including `test_codebase_metrics`,
      `test_no_dangling_globals`, `test_self_attrs_exist`, `test_ui_titlecase`.
- [ ] `ruff check src/raman/analysis/chem_priors/ src/raman/app/explore_window.py` — clean.
- [ ] `gui_capture` static tour renders all four modes, and Explore shows the new axes + Colour-by combo.
- [ ] Every user-visible string and export column says "associated bands" / "relative" — never
      "protein" as a quantity (spec §1).
