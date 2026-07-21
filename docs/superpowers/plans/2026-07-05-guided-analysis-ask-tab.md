# Guided Analysis (named groups + "Ask" tab) Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Results statistics self-explanatory: any cell grouping carries a
user-given name (live/dead/…) used everywhere, and a new "Ask" tab lets the user state a
plain-language question and auto-runs the right test (compare two named groups, or
correlate the Raman spectrum with a continuous variable).

**Architecture:** A new pure module `src/correlation.py` (Spearman-ρ + permutation,
mirroring `src/group_stats.py`) provides the only new statistics. Everything else is
wiring in `src/napari_explorer.py`: generalize the group labels from "A"/"B" to
user-typed names, and add `_build_ask_widget(ctx)` as the first tab of the shared
`_make_analysis_panel`, reusing the existing co-primary permutation machinery for compare
and `correlation.py` for correlate. Phase 1 (naming + compare) ships before Phase 2
(correlation).

**Tech Stack:** Python, numpy, scipy (spearman reference in tests only), PySide6/qtpy,
pyqtgraph, pytest. Preprocessing via `src/preprocess.py`; band results via
`src/pointlist_results.py`; existing stats via `src/group_stats.py`.

**Spec:** `docs/superpowers/specs/2026-07-05-guided-analysis-ask-tab-design.md`

## File Structure

- **Create** `src/correlation.py` — pure per-wavenumber Spearman-ρ + permutation test with
  direction-aware tails and max-stat FWER / permutation-FDR. One responsibility; no Qt.
- **Create** `src/test_correlation.py` — unit tests for the above.
- **Modify** `src/napari_explorer.py`:
  - `_build_group_stats_widget` region: factor the difference-spectrum + mean±std drawing
    and the co-primary run into panel-scope helpers so the Ask tab reuses them (avoid
    duplicating the plotting/stat logic).
  - `_set_group` + the "Set Group A/B" buttons → "Name this group…" (typed name).
  - FL-gate finalize (`_apply_threshold(finalize=True)` / `_finish_gate`) → write
    `_groups` with the negative/positive names.
  - `_make_analysis_panel` → add `_build_ask_widget(ctx)` as the FIRST tab.
  - New `_build_ask_widget(ctx)` — the Ask tab (groups strip, Compare + Correlate
    templates, results, save/restore).
  - Session display-manifest save/restore of `ask_results`.
- **Modify** `RESEARCH_NOTEBOOK.md` — a dated entry per phase.

Conventions: commit messages end with the `Co-Authored-By: Claude Opus 4.8
<noreply@anthropic.com>` trailer. Run tests with `python -m pytest src/<file> -q` from the
repo root. The GUI cannot be run headlessly (napari needs OpenGL); GUI changes are verified
with `python -m py_compile src/napari_explorer.py` plus, where feasible, an offscreen
`QT_QPA_PLATFORM=offscreen` widget smoke.

---

# PHASE 1 — Named groups + Compare template

### Task 1: Factor shared plot/stat helpers out of Group Stats

Goal: the Ask tab must reuse the difference-spectrum drawing and the co-primary compare run
without duplicating them. Extract them from inside `_build_group_stats_widget` up to the
enclosing panel scope (the `main()`/builder scope where `_make_analysis_panel` and
`_build_group_stats_widget` are defined).

**Files:**
- Modify: `src/napari_explorer.py` (`_build_group_stats_widget` region, ~lines 3179–3470,
  and the enclosing scope just before `_make_analysis_panel` at ~line 3645)

- [ ] **Step 1: Add two panel-scope pure-ish helpers before `_make_analysis_panel`**

Add near the other analysis helpers (just above `def _make_analysis_panel`):

```python
    def _gs_sig_mask(res, corr):
        """Significant-wavenumber bool for a group_stats.PermResult under `corr`."""
        return ((res.p_raw < res.alpha) if corr == "raw"
                else (res.fdr_sig if corr == "fdr" else res.fwer_sig))

    def _draw_diff_on(plot, wn, delta, sig, fwer_threshold=None, Qt=None):
        """Draw one difference/correlation curve (`delta` vs `wn`) with significant
        points (`sig` bool) marked; optional ±threshold guide lines. `plot` is a
        pyqtgraph PlotWidget. `Qt` is qtpy.QtCore.Qt (passed in to keep this scope-free)."""
        import numpy as _np
        import pyqtgraph as _pg
        plot.clear()
        _dash = Qt.PenStyle.DashLine if Qt is not None else None
        plot.addLine(y=0, pen=_pg.mkPen((150, 150, 150), style=_dash))
        plot.plot(wn, delta, pen=_pg.mkPen((30, 30, 30), width=1))
        if fwer_threshold is not None:
            _dot = Qt.PenStyle.DotLine if Qt is not None else None
            for _y in (fwer_threshold, -fwer_threshold):
                plot.addLine(y=_y, pen=_pg.mkPen((180, 120, 30), style=_dot))
        s = _np.asarray(sig, dtype=bool)
        if s.any():
            plot.plot(_np.asarray(wn)[s], _np.asarray(delta)[s], pen=None,
                      symbol="o", symbolSize=6, symbolBrush=(214, 39, 40), symbolPen=None)
```

- [ ] **Step 2: Point `_build_group_stats_widget` at the shared helpers**

In `_build_group_stats_widget`, replace the local `_sig_mask`/`_draw_diff` definitions with
calls to `_gs_sig_mask` / `_draw_diff_on(..., Qt=Qt)` (the widget already has `Qt` in scope).
Keep `_draw` (mean±std + both diffs) but have it call `_draw_diff_on` for each diff plot.
Behavior must be byte-for-byte identical (same colors, same significance rule).

- [ ] **Step 3: Verify no behavior change**

Run: `python -m py_compile src/napari_explorer.py`
Expected: `COMPILE OK`. Then `python -m pytest src/test_group_stats.py -q` → 9 passed
(pure stats untouched). Manually confirm the Group Stats tab diff logic is unchanged by
reading the diff.

- [ ] **Step 4: Commit**

```bash
git add src/napari_explorer.py
git commit -m "refactor(results): extract shared diff-plot helpers for the Ask tab"
```

### Task 2: Rename Raman-scatter groups (typed names, not A/B)

**Files:**
- Modify: `src/napari_explorer.py` (`_set_group` ~line 10996; the "Set Group A" / "Set
  Group B" buttons and their `.clicked.connect` in the Explore panel builder)

- [ ] **Step 1: Add a name field + single "Name this group" button**

In the Explore panel button row where `Set Group A` / `Set Group B` are created, replace the
two buttons with a `QLineEdit` (`grp_name_edit`, placeholder "group name e.g. live") and one
`QPushButton("Name this group")`. Keep `Reset groups` and `Clear selection`.

```python
        from qtpy.QtWidgets import QLineEdit as _QLineEdit_g
        grp_name_edit = _QLineEdit_g(); grp_name_edit.setPlaceholderText("group name e.g. live")
        btn_name_group = QPushButton("Name this group")
```

- [ ] **Step 2: Generalize `_set_group` to take a name**

```python
        def _set_group(name):
            name = (name or "").strip()
            if not name:
                lbl_status.setText("Type a group name first."); return
            if not _gated:
                lbl_status.setText("Gate some cells, then name the group."); return
            for cid in _gated:
                _groups[int(cid)] = name
            _redraw_bf_fills(); _recompute_scatter()
            _msg = f"Assigned {len(_gated)} cells to group '{name}'."
            _fls = _group_fl_summary()          # existing exploratory Live/Dead readout
            if _fls:
                _msg += "  " + _fls
            lbl_status.setText(_msg); lbl_status.setStyleSheet("color: black;")
        btn_name_group.clicked.connect(lambda: _set_group(grp_name_edit.text()))
```

- [ ] **Step 3: Make `_redraw_bf_fills` color arbitrary names**

`_redraw_bf_fills` currently maps `g == "A"` → red, else blue. Change it to assign a stable
color per distinct name: build `sorted(set(_groups.values()))`, map index → a palette
color (reuse `_cluster_palette` or a small fixed list), so any number of named groups render
distinctly. Cells not in `_groups` stay the default measured/green.

- [ ] **Step 4: Verify**

Run: `python -m py_compile src/napari_explorer.py` → `COMPILE OK`.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(explore): name Raman-scatter groups instead of fixed A/B"
```

### Task 3: FL threshold writes named groups

**Files:**
- Modify: `src/napari_explorer.py` (`_apply_threshold(finalize=True)` ~line 11088; the
  neg/pos name fields `neg_name_w` / `pos_name_w`)

- [ ] **Step 1: On finalize, populate `_groups` from the gate split using the typed names**

In `_apply_threshold`, when `finalize` is True and `art["ids"]` + the FL values are present,
set `_groups` for the gated-in cells to the negative/positive names:

```python
                _neg = (neg_name_w.text().strip() or "negative")
                _pos = (pos_name_w.text().strip() or "positive")
                _groups.clear()
                for c in ids[finite & ~pos]:
                    _groups[int(c)] = _neg
                for c in ids[pos]:
                    _groups[int(c)] = _pos
                _redraw_bf_fills()
```

(Place after the existing `pos`/`finite` computation; `ids`, `pos`, `finite` already exist
in `_apply_threshold`.)

- [ ] **Step 2: Verify**

Run: `python -m py_compile src/napari_explorer.py` → `COMPILE OK`.

- [ ] **Step 3: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(explore): FL threshold assigns named groups (neg/pos names)"
```

### Task 4: Group Stats uses the group names on the A/B path

**Files:**
- Modify: `src/napari_explorer.py` (`_build_group_stats_widget`: `_populate_groups`,
  `_group_sets`, ~lines 3236–3259)

- [ ] **Step 1: List distinct group names in the A/B combos**

Change the non-gate branch of `_populate_groups` to enumerate `sorted(set(_groups.values()))`
(from `_explore_ops['get_groups']()`), adding each name to `ref_combo` and `oth_combo`
(default the second combo to a different name). If fewer than two names exist, fall back to
the current placeholder and disable Run with a hint.

- [ ] **Step 2: `_group_sets` resolves names to cell-id sets**

```python
            else:  # named groups (was fixed A/B)
                _grp = _explore_ops.get("get_groups", lambda: {})() or {}
                a_lab = ref_combo.currentData() or ref_combo.currentText()
                b_lab = oth_combo.currentData() or oth_combo.currentText()
                if a_lab == b_lab:
                    return None, "Pick two DIFFERENT groups."
                a = {int(c) for c, L in _grp.items() if str(L) == str(a_lab)}
                b = {int(c) for c, L in _grp.items() if str(L) == str(b_lab)}
```

- [ ] **Step 3: Status/plot legends show the names**

In the Group Stats `_run` status string and the mean±std legend, use the chosen names
instead of literal "A"/"B" (the plot's `_draw` legend labels `_name` become the chosen
names).

- [ ] **Step 4: Verify**

Run: `python -m py_compile src/napari_explorer.py` → `COMPILE OK`;
`python -m pytest src/test_group_stats.py -q` → 9 passed.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(results): Group Stats compares named groups, not A/B"
```

### Task 5: Ask tab scaffold + Compare template

**Files:**
- Modify: `src/napari_explorer.py` (`_make_analysis_panel` ~line 3669; add
  `_build_ask_widget` just before it)

- [ ] **Step 1: Add the Ask tab first**

In `_make_analysis_panel`, before the Clustering tab:

```python
        tabs.addTab(_build_ask_widget(ctx), "Ask")
        tabs.addTab(_build_clustering_widget(ctx), "Clustering")
```

- [ ] **Step 2: Implement `_build_ask_widget(ctx)` — groups strip + Compare**

Add `def _build_ask_widget(ctx=None):` next to the other builders. It must:
- import the Qt widgets locally (mirror the fix in `_build_group_stats_widget`:
  `from qtpy.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel,
  QPushButton, QSpinBox, QDoubleSpinBox)`),
- read data via ctx: `spec, ids = ctx.get_data()`, `wn = ctx.wavenumbers`,
  `groups = _explore_ops.get("get_groups", lambda: {})()`,
- build a "Your groups" `QLabel` line: `", ".join(f"{name} ({n})")` per distinct name,
- build a template `QComboBox` with "Compare two groups" / "Correlate with a variable"
  (Correlate disabled until Phase 2),
- build the Compare row: two `QComboBox` (group A, group B) populated from the distinct
  names, `N=` `QSpinBox` (default 5000), `α=` `QDoubleSpinBox` (default 0.05), correction
  `QComboBox` (Max-stat FWER / Permutation-FDR / Raw p), a `Run` button, a `Save → session`
  button, `status` `QLabel`,
- three stacked pyqtgraph `PlotWidget`s: mean±std (labeled with the two names), Δ preprocessed,
  Δ raw (X-linked),
- an `_ask_run_compare()` that mirrors Group Stats `_run` but reads the two chosen names:
  resolve the two name→id sets, `keep = a|b`, build `X`, `mask_b`, run
  `group_stats.permutation_test` on preprocessed and (co-primary) on the raw band-results
  spectra restricted to the preprocessed wavenumber window (copy the exact raw-window logic
  from `_build_group_stats_widget._run`), draw via `_draw_diff_on(..., Qt=Qt)`, and set
  status `"<A> vs <B>: Preprocessed N sig · Raw M sig · agree K"`.

Return the container `QWidget`. Keep the no-data guard: if `spec is None`, disable Run and
show "Load band results, then set groups."

- [ ] **Step 3: Verify build**

Run: `python -m py_compile src/napari_explorer.py` → `COMPILE OK`. Offscreen smoke (best
effort): `QT_QPA_PLATFORM=offscreen python -c "import napari_explorer"` compiles/imports.

- [ ] **Step 4: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(results): Ask tab — Compare-two-named-groups template"
```

### Task 6: Persist Ask results in the session

**Files:**
- Modify: `src/napari_explorer.py` (display-manifest save ~line 8533; restore ~line 9048
  near `group_stats_result`; `_build_ask_widget` save button)

- [ ] **Step 1: Save button appends a provenance-stamped record to `_state['ask_results']`**

In `_build_ask_widget`, the `Save → session` button builds a JSON-friendly dict (question
text, template="compare", group_a, group_b, wavenumbers, delta, p_raw, fwer_sig, fdr_sig,
raw block, params incl. n_perm/alpha/correction/n_a/n_b, git commit, timestamp — mirror
`_build_group_stats_widget._save`) and appends it to
`_targeting_shared['state'].setdefault('ask_results', []).append(payload)`.

- [ ] **Step 2: Save `ask_results` in the display manifest**

Next to `"group_stats_result"` in the display_manifest dict, add:
```python
                "ask_results": list(_state.get("ask_results") or []),
```

- [ ] **Step 3: Restore `ask_results`**

Next to the `group_stats_result` restore:
```python
            _ar = _disp.get("ask_results")
            if _ar:
                _state["ask_results"] = list(_ar)
```

- [ ] **Step 4: Verify**

Run: `python -m py_compile src/napari_explorer.py` → `COMPILE OK`.

- [ ] **Step 5: Notebook + commit**

Add a dated `RESEARCH_NOTEBOOK.md` entry (Phase 1: named groups + Ask/Compare, how names
flow, no new statistics). Then:
```bash
git add src/napari_explorer.py RESEARCH_NOTEBOOK.md
git commit -m "feat(results): persist Ask-tab compare results in the session"
```

---

# PHASE 2 — Correlate template (Spearman + permutation)

### Task 7: `correlation.py` pure module (TDD)

**Files:**
- Create: `src/correlation.py`
- Test: `src/test_correlation.py`

- [ ] **Step 1: Write the failing tests**

```python
import numpy as np
import pytest
from scipy.stats import spearmanr
import correlation as corr


def test_rho_matches_scipy():
    rng = np.random.default_rng(0)
    x = rng.normal(size=40)
    spectra = np.stack([2 * x + rng.normal(scale=0.1, size=40),   # strong +
                        -x + rng.normal(scale=0.1, size=40),      # strong -
                        rng.normal(size=40)], axis=1)             # none
    r = corr.spearman_perm(spectra, x, n_perm=200, seed=0)
    for w in range(3):
        assert abs(r.rho[w] - spearmanr(x, spectra[:, w]).correlation) < 1e-9


def test_permutation_p_small_for_strong_and_large_for_none():
    rng = np.random.default_rng(1)
    x = rng.normal(size=60)
    strong = 3 * x + rng.normal(scale=0.05, size=60)
    none = rng.normal(size=60)
    r = corr.spearman_perm(np.stack([strong, none], axis=1), x, n_perm=1000, seed=0)
    assert r.p_raw[0] < 0.01
    assert r.p_raw[1] > 0.1


def test_direction_tails():
    rng = np.random.default_rng(2)
    x = rng.normal(size=50)
    pos = 3 * x + rng.normal(scale=0.05, size=50)
    up = corr.spearman_perm(pos[:, None], x, direction="increase", n_perm=500, seed=0)
    dn = corr.spearman_perm(pos[:, None], x, direction="decrease", n_perm=500, seed=0)
    assert up.fwer_sig[0]         # positive relationship: significant under "increase"
    assert not dn.fwer_sig[0]     # ...not under "decrease"


def test_nonfinite_rows_dropped():
    x = np.array([np.nan, 1.0, 2.0, 3.0, 4.0])
    spectra = np.array([[9.0], [1.0], [2.0], [3.0], [4.0]])   # row0 has nan x
    r = corr.spearman_perm(spectra, x, n_perm=100, seed=0)
    assert r.n == 4                                            # nan-x row dropped


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        corr.spearman_perm(np.zeros((3, 2)), np.zeros(4))


def test_deterministic():
    rng = np.random.default_rng(3); x = rng.normal(size=30)
    s = (2 * x + rng.normal(scale=0.2, size=30))[:, None]
    a = corr.spearman_perm(s, x, n_perm=300, seed=7)
    b = corr.spearman_perm(s, x, n_perm=300, seed=7)
    assert np.array_equal(a.p_raw, b.p_raw) and a.fwer_threshold == b.fwer_threshold


def test_needs_three_cells():
    with pytest.raises(ValueError):
        corr.spearman_perm(np.zeros((2, 3)), np.zeros(2))
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest src/test_correlation.py -q`
Expected: FAIL (`ModuleNotFoundError: No module named 'correlation'`).

- [ ] **Step 3: Implement `src/correlation.py`**

```python
"""correlation.py — per-wavenumber Spearman-ρ vs a continuous variable, inference by
PERMUTATION only (no analytic Spearman/t/Fisher-z p). Pure numpy; unit-testable.

For each wavenumber the statistic is Spearman's rho (Pearson on ranks). The null breaks
the x<->spectrum pairing by permuting the cell order of x's ranks WITHOUT replacement and
recomputing all per-wavenumber rho, n_perm times. Empirical p uses (count+1)/(N+1). The
direction selects the tail. Multiple comparisons use the SAME permutation null (so they
stay valid under L2's negative dependence): max-statistic FWER + permutation-FDR — the
exact analog of group_stats.py.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np


@dataclass
class CorrResult:
    rho: np.ndarray            # (n_wn,) observed Spearman rho
    p_raw: np.ndarray          # (n_wn,) empirical permutation p (tail per `direction`)
    fwer_sig: np.ndarray       # (n_wn,) bool — passes max-statistic FWER @ alpha
    fwer_threshold: float      # rho threshold from the max-null (tail-appropriate)
    fdr_sig: np.ndarray        # (n_wn,) bool — passes permutation-FDR @ alpha
    n: int
    n_perm: int
    alpha: float
    direction: str


def _rankdata(a):
    """Average ranks along axis 0 (ties -> mean rank), vectorized over columns."""
    a = np.asarray(a, dtype=float)
    order = a.argsort(axis=0, kind="mergesort")
    ranks = np.empty_like(order, dtype=float)
    n = a.shape[0]
    rows = np.arange(1, n + 1, dtype=float)
    cols = np.arange(a.shape[1]) if a.ndim == 2 else None
    if a.ndim == 1:
        ranks[order] = rows
        # average ties
        _avg_ties(a, ranks)
        return ranks
    for j in range(a.shape[1]):
        ranks[order[:, j], j] = rows
        _avg_ties(a[:, j], ranks[:, j])
    return ranks


def _avg_ties(vals, ranks):
    s = np.argsort(vals, kind="mergesort")
    sv = vals[s]
    i = 0
    n = len(sv)
    while i < n:
        j = i
        while j + 1 < n and sv[j + 1] == sv[i]:
            j += 1
        if j > i:
            ranks[s[i:j + 1]] = ranks[s[i:j + 1]].mean()
        i = j + 1


def _corr_cols(xr, Sr):
    """Pearson correlation of a rank vector xr (n,) with each rank column of Sr (n,k)."""
    xc = xr - xr.mean()
    Sc = Sr - Sr.mean(0)
    num = Sc.T @ xc
    den = np.sqrt((Sc ** 2).sum(0) * (xc ** 2).sum())
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num / den
    return np.where(np.isfinite(out), out, 0.0)


def spearman_perm(spectra, x, direction="either", n_perm: int = 10000,
                  alpha: float = 0.05, seed: int = 0) -> CorrResult:
    spectra = np.asarray(spectra, dtype=float)
    x = np.asarray(x, dtype=float).reshape(-1)
    if spectra.ndim != 2 or spectra.shape[0] != x.shape[0]:
        raise ValueError("spectra must be (n_cells, n_wn) aligned with x")
    finite = np.isfinite(x) & np.isfinite(spectra).all(axis=1)
    spectra = spectra[finite]; x = x[finite]
    n = x.shape[0]
    if n < 3:
        raise ValueError("need >= 3 cells with finite x and spectra")
    n_wn = spectra.shape[1]

    xr = _rankdata(x)
    Sr = _rankdata(spectra)                      # rank each column once
    obs = _corr_cols(xr, Sr)                     # (n_wn,) observed rho

    if direction == "increase":
        def stat(r): return r                    # positive tail
        obs_stat = obs
    elif direction == "decrease":
        def stat(r): return -r                   # negative tail
        obs_stat = -obs
    else:                                        # "either"
        def stat(r): return np.abs(r)
        obs_stat = np.abs(obs)

    rng = np.random.default_rng(seed)
    thr = np.unique(obs_stat)
    count_ge = np.zeros(n_wn)
    null_max = np.empty(int(n_perm))
    null_exceed = np.zeros(thr.size)
    for i in range(int(n_perm)):
        xp = xr[rng.permutation(n)]
        r = _corr_cols(xp, Sr)
        st = stat(r)
        count_ge += st >= obs_stat
        null_max[i] = st.max()
        ss = np.sort(st)
        null_exceed += n_wn - np.searchsorted(ss, thr, side="left")

    p_raw = (count_ge + 1.0) / (n_perm + 1.0)
    fwer_threshold = float(np.quantile(null_max, 1.0 - alpha))
    fwer_sig = obs_stat > fwer_threshold

    exp_v = null_exceed / float(n_perm)
    sorted_stat = np.sort(obs_stat)
    r_obs = n_wn - np.searchsorted(sorted_stat, thr, side="left")
    fdr = np.minimum(1.0, exp_v / np.maximum(r_obs, 1))
    ok = np.where(fdr <= alpha)[0]
    fdr_sig = (obs_stat >= thr[ok[0]]) if ok.size else np.zeros(n_wn, dtype=bool)

    # sign-restrict the one-tailed masks to the requested direction
    if direction == "increase":
        fwer_sig &= obs > 0; fdr_sig &= obs > 0
        fwer_threshold = float(fwer_threshold)
    elif direction == "decrease":
        fwer_sig &= obs < 0; fdr_sig &= obs < 0
        fwer_threshold = float(-fwer_threshold)   # report on the rho scale

    return CorrResult(rho=obs, p_raw=p_raw, fwer_sig=fwer_sig,
                      fwer_threshold=fwer_threshold, fdr_sig=fdr_sig,
                      n=int(n), n_perm=int(n_perm), alpha=float(alpha),
                      direction=direction)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest src/test_correlation.py -q`
Expected: PASS (all). If `test_rho_matches_scipy` fails, fix `_rankdata`/`_corr_cols` (the
rho must equal `scipy.stats.spearmanr`).

- [ ] **Step 5: Commit**

```bash
git add src/correlation.py src/test_correlation.py
git commit -m "feat(stats): pure per-wavenumber Spearman + permutation module"
```

### Task 8: Correlate template UI

**Files:**
- Modify: `src/napari_explorer.py` (`_build_ask_widget`)

- [ ] **Step 1: Enable the Correlate template + build its row**

When the template combo is "Correlate with a variable", show a Correlate row: a `variable`
`QComboBox` populated from the available continuous quantities — for each FL channel in
`art['fl']` add `"Fluorescence: <ch>"`; add `"Cell Area"`; add `"Band A mean"`,
`"Band B mean"`; a `direction` `QComboBox` ("increases" / "decreases" / "changes either
way"); reuse the same `N=`, `α=`, correction controls, `Run`, and the (existing) stacked
plots relabeled "ρ preprocessed" / "ρ raw".

- [ ] **Step 2: A getter that returns the chosen variable's per-cell values aligned to ids**

```python
        def _ask_variable_values(label, ids):
            art = _explore_ops.get("get_art", lambda: None)() or {}
            if label == "Cell Area":
                return np.asarray(art.get("area"), dtype=float)
            if label in ("Band A mean", "Band B mean"):
                a, b = _explore_ops.get("band_means", lambda: (None, None))()
                return np.asarray(a if label == "Band A mean" else b, dtype=float)
            if label.startswith("Fluorescence: "):
                ch = label.split(": ", 1)[1]
                return np.asarray((art.get("fl") or {}).get(ch), dtype=float)
            return None
```
(All of these are already aligned to `art['ids']`; the Ask tab's `ids` come from the same
`ctx.get_data()`, so ordering matches. `band_means` must be exposed via `_explore_ops` — add
`_explore_ops["band_means"] = _band_means` in the Explore panel if not already present; it is
per the existing code.)

- [ ] **Step 3: Verify**

Run: `python -m py_compile src/napari_explorer.py` → `COMPILE OK`.

- [ ] **Step 4: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(results): Ask tab — Correlate template UI + variable getter"
```

### Task 9: Correlate Run + render (co-primary)

**Files:**
- Modify: `src/napari_explorer.py` (`_build_ask_widget`)

- [ ] **Step 1: `_ask_run_correlate()`**

```python
        def _ask_run_correlate():
            import correlation as _corr
            spec, ids, wn = _ask_spec_ids_wn()   # preprocessed, like Group Stats
            dir_map = {"increases": "increase", "decreases": "decrease",
                       "changes either way": "either"}
            d = dir_map[dir_combo.currentText()]
            xv = _ask_variable_values(var_combo.currentText(), ids)
            if spec is None or xv is None:
                status.setText("Pick a variable with values (load band results + FL)."); return
            n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
            corr = corr_combo.currentData()
            res = _corr.spearman_perm(np.asarray(spec), xv, direction=d,
                                      n_perm=n_perm, alpha=alpha, seed=0)
            # co-primary raw: band_results spectra for these cells, restricted to the
            # preprocessed wn window (copy the raw-window logic from Group Stats _run)
            res_raw = None; raw_wn = None
            # ... build raw_X, raw_wn (crop to wn), xv aligned; then:
            #     res_raw = _corr.spearman_perm(raw_X, xv, direction=d, n_perm=n_perm,
            #                                   alpha=alpha, seed=0)
            def _sig(r): return (r.p_raw < alpha) if corr == "raw" else \
                (r.fdr_sig if corr == "fdr" else r.fwer_sig)
            _draw_diff_on(mean_plot_placeholder, wn, res.rho, _sig(res),
                          fwer_threshold=(res.fwer_threshold if corr == "fwer" else None),
                          Qt=Qt)  # ρ preprocessed
            if res_raw is not None:
                _draw_diff_on(raw_plot, raw_wn, res_raw.rho, _sig(res_raw),
                              fwer_threshold=(res_raw.fwer_threshold if corr == "fwer" else None),
                              Qt=Qt)
            _last["payload"] = {"template": "correlate", "variable": var_combo.currentText(),
                                "direction": d, "res": res, "res_raw": res_raw,
                                "wn": wn, "raw_wn": raw_wn, "corr": corr, "alpha": alpha,
                                "n_perm": n_perm}
            _msg = f"{var_combo.currentText()} vs Raman ({d}): {int(_sig(res).sum())} sig"
            if res_raw is not None:
                _msg += f" · Raw: {int(_sig(res_raw).sum())} sig"
            status.setText(_msg); save_btn.setEnabled(True)
```

For a correlate result the middle plot shows the ρ curve (there is no A/B mean±std); label
the plots "ρ preprocessed = Spearman" / "ρ raw". Reuse the compare template's raw-window
crop code verbatim so both templates handle the raw axis identically.

- [ ] **Step 2: Route Run to the active template**

The single `Run` button calls `_ask_run_compare()` or `_ask_run_correlate()` based on the
template combo. Show/hide the Compare vs Correlate rows on template change.

- [ ] **Step 3: Verify**

Run: `python -m py_compile src/napari_explorer.py` → `COMPILE OK`. If a small offscreen
smoke is feasible, build `_build_ask_widget(None)` under `QT_QPA_PLATFORM=offscreen` and
assert it returns a QWidget.

- [ ] **Step 4: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(results): Ask tab — Correlate run + correlation-spectrum render"
```

### Task 10: Persist correlate results + notebook

**Files:**
- Modify: `src/napari_explorer.py` (`_build_ask_widget` save), `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Extend the Ask save to serialize a correlate payload**

The `Save → session` handler must also handle `template == "correlate"`: serialize
`variable`, `direction`, `wavenumbers`, `rho`, `p_raw`, `fwer_sig`, `fdr_sig`, the raw block,
params (n_perm/alpha/correction/n), and a provenance stamp
(`"test": "per-wavenumber Spearman rho; permutation p (count+1)/(N+1); tail per direction;
max-stat FWER / permutation-FDR; co-primary raw+preprocessed"` + git commit + timestamp),
append to `_state['ask_results']` (already saved/restored from Task 6).

- [ ] **Step 2: Verify**

Run: `python -m py_compile src/napari_explorer.py` → `COMPILE OK`;
`python -m pytest src/test_correlation.py src/test_group_stats.py -q` → all pass.

- [ ] **Step 3: Notebook + commit**

Add a dated `RESEARCH_NOTEBOOK.md` entry (Phase 2: correlation module + Correlate template;
state clearly that ρ is Spearman but inference is permutation-only, co-primary raw+preproc,
same FWER/FDR). Then:
```bash
git add src/napari_explorer.py src/correlation.py RESEARCH_NOTEBOOK.md
git commit -m "feat(results): persist Ask-tab correlate results + notebook"
```

### Task 11: Final review

- [ ] **Step 1:** Dispatch a code-reviewer over the whole feature diff (naming flow, the
  id↔variable alignment in correlate, the raw-window crop reused in both templates, the
  direction/tail correctness vs the pure tests, session round-trip). Fix confirmed findings.
- [ ] **Step 2:** `python -m pytest src/ -q` (accept the pre-existing OpenGL errors in
  `test_targeting_docks.py`); confirm `test_correlation.py` + `test_group_stats.py` +
  `test_group_fl.py` pass. Commit any fixes.

---

## Self-review notes (author)

- **Spec coverage:** §1 named groups → Tasks 2,3,4; §2 Ask tab compare → Tasks 5,6;
  §2 correlate + §3 correlation test → Tasks 7,8,9,10; testing §6 → Tasks 7,11. All covered.
- **Shared drawing** (spec "reuse the plotting helpers") → Task 1 factors them out first so
  Tasks 5/9 don't duplicate.
- **Raw-window crop** is defined once (Group Stats `_run`) and explicitly reused verbatim in
  both Ask templates (Tasks 5, 9) — do not re-derive it.
- **Type consistency:** `CorrResult` fields (`rho`, `p_raw`, `fwer_sig`, `fwer_threshold`,
  `fdr_sig`, `n`, `n_perm`, `alpha`, `direction`) are used identically in the tests (Task 7)
  and the render/save (Tasks 9,10). `spearman_perm(spectra, x, direction, n_perm, alpha,
  seed)` signature matches every call site. `_groups` is `{int: str}` in Tasks 2,3,4,5.
