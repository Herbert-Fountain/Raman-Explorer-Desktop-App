"""chem_priors — curated, cited chemical-prior assets for Raman analysis (ML-spec §6.5).

v1 ships Route A only: the literature band-assignment table (``band_assignments.json``) plus its
Qt-free loader/geometry helpers, used by the Results "Band Assignments" viewer and reusable by the
later ML chemical-prior work (identical schema). Route-B reference-spectrum decomposition and any
prediction are out of scope here.
"""
from raman.analysis.chem_priors.band_assignments import (  # noqa: F401
    SCHEMA_VERSION,
    REQUIRED_FIELDS,
    CONFIDENCE_TIERS,
    CLASS_ORDER,
    CLASS_COLORS,
    BandAssignment,
    BandAssignmentAsset,
    biomolecule_classes,
    range_sigma,
    range_to_region,
    confidence_to_opacity,
    confidence_kappa,
    grid_bin_edges,
    membership_kernel,
    assignments_in_window,
    parse_assignment_rows,
    compute_fingerprint,
    load_band_assignment_asset,
    load_band_assignments,
)
# NOTE: the ``band_scores`` FUNCTION is deliberately not re-exported here — that name would shadow
# the ``band_scores`` SUBMODULE on this package, which consumers import as
# ``from raman.analysis.chem_priors import band_scores as bs``. Reach it via the module.
from raman.analysis.chem_priors.band_scores import (  # noqa: F401
    SCORE_CLASSES,
    RATIO_EPS_FRAC,
    RATIO_KEY,
    ScoreMatrix,
    specific_bands,
    score_matrix,
    lipid_protein_ratio,
    score_labels,
    score_columns,
)
