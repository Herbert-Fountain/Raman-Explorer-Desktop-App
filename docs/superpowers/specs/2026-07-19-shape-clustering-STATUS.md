# Shape clustering — build status & resume note

**Last worked:** 2026-07-20 · **Paused deliberately at a phase boundary**, `main` green.

**One-line summary:** the Shape Clusters tab is live as a **viewer** — you can look at the shape
classes in a well, but you cannot yet run a statistic against them. That was the stopping point Herb
chose: "right now it's just nice to be able to eyeball the shapes." Everything below is so a future
session can pick it up cleanly if the statistical use is ever wanted.

Design record: [`2026-07-19-shape-clustering-design.md`](2026-07-19-shape-clustering-design.md).
Methodology (for paper methods) is in `RESEARCH_NOTEBOOK.md`, entries dated 2026-07-20.

---

## What is built and on `main` (phases 0–2)

- **`raman/imaging/shape_descriptors.py`** — outline → dimensionless shape feature vector (elliptic
  Fourier invariants + 5 interpretable scalars), with two build-gates (repeatability, ±1 px ICC).
- **`raman/analysis/shape_clustering.py`** — scaling → PCA → **structure gate** → k selection →
  bootstrap stability → descriptive naming. The structure gate is a *conjunction* (gap test **and**
  a pairwise-separation test) because the gap test alone passes a continuum. `shape_confounds.py`
  holds the inferential confound tests (not yet wired to a UI).
- **`raman/analysis/shape_clusters_panel.py`** — the **Results → Shape Clusters** tab: prototype-glyph
  legend, embedding scatter, k-sweep, cluster-profile table, member montage, threaded compute,
  outline-signature cache, amber stale-bar. **View only.**
- ~150 tests. Full fast suite green; boot check green.

## What is deliberately NOT built (phases 3–5)

These are the remaining work if the feature is resumed, smallest-effort first is **not** the order —
Phase 4 is both the largest and the whole point.

| Phase | What | Effort | Why it matters |
|---|---|---|---|
| **3 — persistence** | Save/load the computed classes with the session (`AppState["shape_clusters"]` manifest sub-block + `fitted_transform` for cross-well assignment). | small–medium | So a labelling survives reopening the well. Spec §7 + §11 has the full design. |
| **4 — grouping variable + confounds** | Wire shape class into Group Stats / Ask as a grouping source, and build the **confound panel** (cell-area / FL / covariate / multiplicity checks). | **large — the real payoff** | This is what lets you ask "does shape class A differ from B in Raman or FL?" **The confound panel is the guardrail that stops a confident-but-wrong finding** (is the class really just size, focus, or hand-editing?). Spec §10 has the design and the hard `feature_provenance` rule. |
| **5 — Explore polish** | "Colour cells by → Shape class" combo on the Explore BF + a discoverability info-bar. | small | Convenience only. |

**Nothing can produce a wrong statistic today**, because the promote-to-grouping-variable path is not
wired — the "Use as Group Variable" button explains that it lands with Phase 4. That is why pausing
here is safe: the tab is a viewer, not a statistics engine.

## The single most important thing a resumer must not skip

**Phase 4 must ship the confound panel and the `feature_provenance` run-path assertion *at the same
time* as the grouping-variable wiring — never after.** The design spec's hazard table (H13) documents
this. During this build I repeatedly wrote docs claiming that guard existed before it did; the guard
is the difference between a valid tool and one that produces circular findings (clustering on
geometry, then testing spectra, is *valid inference but confounded interpretation* — see spec §6.3).

## Gotchas the resumer will hit (all learned the hard way here)

- **The gap/structure test alone passes a continuum.** Keep the pairwise-separation second leg. A
  monoculture is *expected* to have no classes; "none" is a first-class result.
- **The prescribed EFD phase invariant `cos(φ_n − n·φ_1)` is NOT rotation-invariant.** The shipped
  code uses the complex phasor formulation instead. Don't "simplify" it back.
- **Stale-warning wiring:** the panel instance outlives a segmentation edit because
  `_switch_to_results` reuses the Results widget on a token that hashes cell id + FL but **never the
  outline**. The stale check must be driven from `showEvent`; a test that calls `_check_stale()`
  directly is vacuous.
- **Offscreen panel tests:** use `isHidden()`, not `isVisible()` (the latter is False for any widget
  whose window was never shown).
- **`qt_worker` `busy=` re-enables the widget but does not restore the status label** — write your own
  terminal message in `on_done`.
- **Reuse, don't reinvent:** `embedding_scatter.scatter_widget` for the selection spine,
  `sample_pts_cache.seg_signature` for any geometry/staleness hash (a second hash re-opens a ~19 %/cell
  disagreement bug).

## Process note (this is the real lesson)

Every one of six adversarial-review rounds found a genuine bug, and **three of them were bugs the
previous round's fix introduced.** Twice the defect was a false claim in a docstring or the notebook
that would have reached a methods section, and one calibration table turned out to describe a test
fixture rather than the code. **If this is resumed, keep the two-persona adversarial review on every
phase — it is not optional here, and "I'm confident this time" was wrong repeatedly.**

## Bugs found in passing (already merged to `main`, independent of this feature)

- **Stale label-mask on re-segmentation** + **blank spectra placeable on real cells** + **forged
  nucleus provenance** — data-integrity fixes. Notebook 2026-07-20.
- **Block-seam duplicate cells** — a cell over ~2× the halo straddling a segmenter tile seam was
  counted twice with wrong areas. Now it is *reported, not reconstructed* (cross-block instance
  matching proved too hard to do safely; the follow-on idea — re-segment a crop centred on the
  fragment — is written up in the notebook). Round Huh7 unaffected; long spindly pHDFs were the risk.
