"""Guard: every stochastic estimator in the analysis path is seeded from ONE shared constant.

`cluster_kmeans3` (a per-cell label exported to results.csv) is `KMeans.fit_predict` on PCA coordinates.
For a saved session to reproduce that label on reload, PCA/KMeans/UMAP/t-SNE must all be seeded — and
seeded with the SAME value across the three modules that host them (results_snapshot, embedding_cache,
napari_explorer's Results/Explore tabs). When each module carried its own literal `42`, nothing kept
them in sync but coincidence; a change to one would silently desynchronise the exported label from the
on-screen clustering. `analysis_seed.ANALYSIS_SEED` is the single source of truth.

These tests fail if any estimator is seeded with a bare numeric literal instead of the shared symbol.
"""
import ast
import os

import pytest

import glob as _glob

import raman as _raman
_RAMAN_ROOT = os.path.dirname(_raman.__file__)


def _locate(module):
    """Absolute path of a source module by basename — now under raman/<pkg>/."""
    hits = _glob.glob(os.path.join(_RAMAN_ROOT, "**", module), recursive=True)
    assert len(hits) == 1, f"expected exactly one {module}, found {hits}"
    return hits[0]

# Modules that construct stochastic estimators, and how each aliases the shared seed when it imports it.
# clustering_panel.py hosts the Results "Clustering" tab (PCA + KMeans, seeded with ANALYSIS_SEED as _seed),
# extracted from napari_explorer.main() in E13-B; the PCA/KMeans that produce the exported cluster_kmeans3
# label live here now, so it MUST be guarded. napari_explorer.py itself no longer constructs a seeded
# estimator (its import-check skips), but stays listed so a re-introduced literal there is still caught.
SEED_MODULES = ("results_snapshot.py", "embedding_cache.py", "napari_explorer.py", "clustering_panel.py")

# Names that resolve to analysis_seed.ANALYSIS_SEED (module-level aliases or local re-imports).
SEED_ALIASES = {"ANALYSIS_SEED", "_SEED", "_seed"}


def test_the_shared_seed_exists_and_is_42():
    from raman.core import analysis_seed
    assert analysis_seed.ANALYSIS_SEED == 42


def _random_state_values(path):
    """Every `random_state=<value>` keyword argument in the file, as AST nodes."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            for kw in n.keywords:
                if kw.arg == "random_state":
                    out.append((n.lineno, kw.value))
    return out


@pytest.mark.parametrize("module", SEED_MODULES)
def test_no_estimator_is_seeded_with_a_bare_literal(module):
    path = _locate(module)
    offenders = []
    for lineno, value in _random_state_values(path):
        # Acceptable: a Name that resolves to the shared seed (ANALYSIS_SEED / _SEED / _seed).
        if isinstance(value, ast.Name) and value.id in SEED_ALIASES:
            continue
        offenders.append((lineno, ast.dump(value)))
    assert not offenders, (
        f"{module}: random_state is set to a bare literal at {offenders}. "
        f"Import analysis_seed.ANALYSIS_SEED so the seed stays a single fact across modules."
    )


@pytest.mark.parametrize("module", SEED_MODULES)
def test_seed_module_imports_the_shared_constant(module):
    """A module that seeds anything must actually import the shared symbol (not define its own 42)."""
    path = _locate(module)
    src = open(path, encoding="utf-8").read()
    if not _random_state_values(path):
        pytest.skip(f"{module} constructs no seeded estimator")
    assert "from raman.core.analysis_seed import ANALYSIS_SEED" in src, (
        f"{module} seeds an estimator but does not import analysis_seed.ANALYSIS_SEED"
    )


def test_no_analysis_module_redefines_its_own_seed_literal():
    """Catch a regression that reintroduces a module-local `_SEED = 42` / `ANALYSIS_SEED = 42`."""
    for module in SEED_MODULES:
        tree = ast.parse(open(_locate(module), encoding="utf-8").read())
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if isinstance(t, ast.Name) and t.id in {"_SEED", "ANALYSIS_SEED"}:
                        # An assignment is only allowed if its RHS is the imported symbol, not a literal.
                        assert not isinstance(n.value, ast.Constant), (
                            f"{module}:{n.lineno} redefines {t.id} as a literal; import it instead"
                        )
