"""analysis_seed.py — the one random seed for every stochastic estimator in the analysis path.

PCA (which uses a *randomized* truncated SVD at the shapes this app produces), KMeans, UMAP and t-SNE
all draw from a PRNG. They are seeded so that a saved session's Results snapshot — including the
per-cell `cluster_kmeans3` label exported to `results.csv` — reproduces when the session is reopened.

Kept in ONE place because those estimators live in three modules: `results_snapshot` (the persisted
snapshot's PCA + KMeans), `embedding_cache` (the UMAP/t-SNE coordinate cache), and the
`napari_explorer` Results/Explore tabs (the live PCA + the cluster overlay's KMeans). When each module
carried its own literal `42`, the only thing keeping the exported labels reproducible across those
paths was that the four literals happened to match; a future change to one would have silently
desynchronised the exported labels from what the user sees on screen. Importing this symbol makes the
seed a single fact, and `test_analysis_seed.py` fails if any estimator is seeded with a bare literal
instead.

The residual ~1e-15 difference between runs is BLAS reduction order, not the seed — see the
2026-07-10 research-notebook entry. Seeding removes the run-to-run *solver* nondeterminism; it does
not make results bit-identical across machines with different BLAS thread counts.
"""

# Changing this value re-labels every clustering and moves every embedding; it does not corrupt
# anything (the on-disk caches are fingerprinted and would simply miss and recompute), but it is a
# deliberate, notebook-worthy change, not a tweak.
ANALYSIS_SEED = 42
