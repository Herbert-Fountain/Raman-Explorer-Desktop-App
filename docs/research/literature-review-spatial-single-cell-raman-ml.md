# Spatially-Resolved Single-Cell Raman Spectroscopy: Feature Representation and Machine-Learning Architecture

*A literature review prepared 2026-07-09 to orient the design of a single-cell Raman + fluorescence
analysis platform. Structured and cited for later adaptation into a dissertation chapter. Reference
identifiers (DOIs / arXiv IDs) are given so full metadata can be imported into a reference manager; a few
sources behind paywalls are cited by title, venue, year, and identifier.*

---

## 1. Introduction

Single-cell Raman microspectroscopy measures a label-free biochemical fingerprint from individual cells,
increasingly as several discrete points *within* each cell rather than a single whole-cell average. This
raises two coupled representational questions for downstream machine learning (ML). First, **where inside
a cell** a measurement was taken carries biological meaning — nuclear versus cytoplasmic chemistry,
position along a chemical gradient — yet the raw stage coordinates of that measurement are arbitrary and
vary batch to batch, so they cannot be used as model inputs directly. A spatial representation is needed
that is invariant to absolute position, rotation, and cell size, expressed in each cell's *own* frame.
Second, the same platform must remain useful when only the spectrum is available, while being able to
incorporate spatial, morphological, and fluorescence context when it helps. This review surveys how the
single-cell imaging, spatial-omics, and vibrational-spectroscopy literatures address these questions, and
distils an actionable representation and architecture.

## 2. Cell-relative encoding of subcellular position

### 2.1 Normalized radial coordinates

The dominant solution to size- and shape-invariance is a **normalized radial coordinate anchored between
the nuclear centre and the cell boundary**. ELLA, a recent framework for subcellular gene-expression
variation in high-resolution spatial transcriptomics, defines a cellular radius that runs from the centre
of the nucleus (value 0) to the cell boundary (value 1); formally, for a measurement it computes
*d′₁ = d₁ / (d₁ + d₂)*, where *d₁* is the distance to the nuclear centre and *d₂* the distance to the
boundary in the opposite direction [2]. Because the normalization is intrinsic to the coordinate, a single
model can be fit jointly across many cells "regardless of their individual sizes or shapes" [2]. The same
principle appears earlier in PSICIC, which "establishes an internal coordinate system for each individual
cell that can be readily superimposed to facilitate comparisons among cells" [3]. The practical
implication for provenance is direct: store *d₁* and *d₂* per measured point, from which the invariant
radius follows, with nucleus-interior points handled automatically (they fall below the nuclear-edge
radius).

### 2.2 The directional-ambiguity problem

A radius alone is **not** a complete positional encoding: two points on opposite poles of a cell at equal
distance from the nucleus collapse to the same radial value despite occupying biologically distinct
locations. Resolving this requires an angular or **medial-axis (skeleton) coordinate**. PSICIC supplies
exactly such a frame — a pole-to-pole midline defines a long-axis (axial) position and non-intersecting
width lines through the midline define a lateral position — yielding a pseudo-Cartesian intrinsic frame
that preserves direction as well as radial distance [3]. This axial/lateral parameterization is inherited
by widely used cell-analysis tools and is the standard way the "opposite poles" ambiguity is broken.

### 2.3 Morphology-adaptive encoding across cell geometries

A crucial caveat governs which directional frame is trustworthy. PSICIC's midline frame is designed for
elongated cells, and "would require modification for round cells lacking a clear major axis" [3]. For a
platform imaging *both* roughly-round cells (e.g. hepatocyte lines) and long, spindly primary fibroblasts,
no single fixed convention suffices. The robust resolution is **morphology-adaptive**: compute the
always-valid radial coordinate *d′₁* for every cell, additionally compute the medial-axis axial/lateral
coordinates, and retain a per-cell shape descriptor (elongation / aspect ratio) as a *trust signal* that
indicates how much the axial frame means for that cell — meaningful for spindly cells, degenerate for
round ones. Orientation- and reflection-invariance for the shape itself can be obtained either by learned
equivariant models — the O2-VAE autoencoder uses O(2)-equivariant layers so that "if the input image is
rotated or reflected, then the output of the encoder does not change" [4] — or by engineered rotation- and
resolution-invariant contour descriptors such as LOCO-EFA, which additionally maps its coefficients onto
interpretable morphological features [5]. Retaining the raw geometric landmarks (nuclear and cell
centroids, major/medial axis) alongside the derived coordinates keeps any future directional encoding —
including data-driven ones such as direction along a fluorescence gradient — recoverable without
re-acquisition.

## 3. Morphology as features

Cell size and shape are, by convention, encoded as **separate engineered scalar descriptors stored
alongside position rather than baked into a single representation**. The de-facto toolkit is
CellProfiler-style morphometrics — size, shape, intensity, and texture measurements (including Zernike
shape and Haralick/Gabor texture features) computed per object [6] — complemented by classical contour
descriptors: geometric scalars (axis ratio, solidity, circularity, roundness), curvature, centroid-to-
boundary radii, elliptical Fourier descriptors, and Zernike moments [8]. Such engineered descriptors are
independently discriminative — shape features alone have separated cancer from non-cancer cell lines with
high accuracy across many pairwise comparisons [8] — which is precisely why they are kept as their own
feature block: a model can use, weight, or ignore them, and they remain human-interpretable.

## 4. Machine-learning architectures

### 4.1 Spectrum-only baselines

For classification and regression from single-cell Raman spectra alone, **tree ensembles (random forests,
gradient boosting) on minimally-preprocessed spectra are a strong, interpretable small-data baseline**. A
random-forest classifier discriminated six phylogenetically diverse prokaryotes from single-cell Raman
fingerprints at 98.8 ± 1.9% accuracy with minimal preprocessing, and — critically — the model exposed
per-wavenumber feature-importance scores that directly identified the carotenoid and membrane-lipid bands
responsible for the discrimination, i.e. interpretable spectral markers without post-hoc attribution [1].
Deep 1-D convolutional networks are competitive but require data augmentation to survive small per-class
datasets; hybrid convolutional-transformer models also classify from 1-D spectra. The design implication
is to *begin* with an interpretable tree-ensemble baseline.

### 4.2 Multimodal fusion with graceful degradation

To let a single system predict from spectra alone *or* from spectra plus spatial, morphological, and
fluorescence context, the appropriate design is **multimodal learning that is explicitly robust to missing
modalities**. A recent survey of multimodal learning with missing modality catalogues methods whose goal
is to "ensure model robustness even when some modalities are unavailable" [7]. In practice, transformer
fusion architectures that summarize each modality as one or more *tokens* handle absent modalities
natively and, in the single-modality limit, reduce to a unimodal model directly comparable to unimodal
benchmarks [7, 10]. This yields a clean growth path: begin with a spectrum token; add spatial,
morphological, and fluorescence tokens later as optional inputs, without rearchitecting, and with the
model degrading gracefully to spectrum-only whenever context is absent.

### 4.3 Validation and the batch-effect guard

Whether added spatial/fluorescence context *helps* is an empirical question dominated by data structure,
not architecture. On small, single-batch single-cell Raman datasets, batch effects and cell-to-cell
biological variability can rival or exceed the biological signal of interest; standard k-fold
cross-validation overstates accuracy and conceals batch overfitting, so **leave-one-batch-out
cross-validation is the honest validator** [9]. The corollary is a concrete gating rule for the platform:
admit spatial/fluorescence context into the model only if it improves leave-one-batch-out performance,
and prefer robust, regularized models over architecture tuning — algorithm choice has repeatedly been
found secondary to data quality and batch structure [9].

## 5. Synthesis: implications for platform and provenance design

The literature converges on a design that is capable of the complex multimodal case yet not over-built:

- **Store, per measured point:** the actual measured position (as provenance only, never a model input);
  *d₁* and *d₂* → the ELLA normalized radius *d′₁* [2]; medial-axis axial/lateral coordinates for
  direction [3]; a nucleus/cytoplasm region label and signed distance to the nuclear edge; the local
  fluorescence value(s) at the point; and acquisition metadata (focal depth, sampling role).
- **Store, per cell:** the traced number of points contributing to its mean spectrum; per-channel
  whole-cell fluorescence; and separate engineered morphometrics — elongation, solidity, circularity,
  area, and extensible EFD/Zernike descriptors [5, 6, 8] — with elongation doubling as the trust signal
  for the axial frame [3, 4].
- **Plan the model** as spectrum-first: an interpretable tree-ensemble baseline [1] evolving into a
  token-fusion architecture in which spatial/morphological/fluorescence tokens are optional and degrade
  gracefully to spectrum-only [7, 10], validated by leave-one-batch-out cross-validation with context
  admitted only on demonstrated improvement [9].

Because every model feature above is *derivable from stored provenance*, the representation can be
captured once, at acquisition, and never re-plumbed — the design principle that lets the dataset and the
analysis grow without a redesign.

---

## References

1. Kanno N, *et al.* Machine learning-assisted single-cell Raman fingerprinting for *in situ* and
   nondestructive classification of prokaryotes. *iScience*. 2021;24(9). Article S2589-0042(21)00943-3.
   https://www.cell.com/iscience/fulltext/S2589-0042(21)00943-3
2. ELLA: modeling subcellular spatial variation of gene expression within cells in high-resolution
   spatial transcriptomics. *Nature Communications*. 2025. DOI 10.1038/s41467-025-64867-0. (PubMed 41219206;
   preprint bioRxiv 10.1101/2024.09.23.614515.)
3. Guberman JM, Fay A, Dworkin J, Wingreen NS, Gitai Z. PSICIC: Noise and asymmetry in bacterial division
   revealed by computational image analysis at sub-pixel resolution. *PLoS Computational Biology*.
   2008;4(11):e1000233. DOI 10.1371/journal.pcbi.1000233
4. Burgess J, Nirschl JJ, Zanellati M-C, Lozano A, Cohen S, Yeung-Levy S. Orientation-invariant
   autoencoders learn robust representations for shape profiling of cells and organelles. *Nature
   Communications*. 2024;15:1022. DOI 10.1038/s41467-024-45362-4
5. Sánchez-Corrales YE, Hartley M, van Rooij J, Marée AFM, Grieneisen VA. Morphometrics of complex cell
   shapes: lobe contribution elliptic Fourier analysis (LOCO-EFA). *Development*. 2018;145(6):dev156778.
   DOI 10.1242/dev.156778
6. Carpenter AE, Jones TR, Lamprecht MR, Clarke C, Kang IH, Friman O, Guertin DA, Chang JH, Lindquist RA,
   Moffat J, Golland P, Sabatini DM. CellProfiler: image analysis software for identifying and quantifying
   cell phenotypes. *Genome Biology*. 2006;7(10):R100. DOI 10.1186/gb-2006-7-10-r100
7. Wu R, Wang H, Chen H-T, Carneiro G. Deep Multimodal Learning with Missing Modality: A Survey.
   *arXiv*:2409.07825. 2024. https://arxiv.org/abs/2409.07825
8. Cell shape / contour descriptors for morphological classification. *arXiv*:2411.00561. 2024.
   https://arxiv.org/html/2411.00561v1
9. Batch effects in single-cell Raman spectroscopy and the case for leave-one-batch-out cross-validation.
   bioRxiv 2026 (DOI 10.64898/2026.02.26.708284); see also "Negative data: Raman batch effects,"
   thestacks.org/publications/negative-data-raman-batch-effects-yeast
10. Multimodal fusion for incomplete inputs (missing-modality clinical/biomedical fusion). *Journal of
    Biomedical Informatics*. Article S1532046423001879.
    https://www.sciencedirect.com/science/article/pii/S1532046423001879

*Note on citations: entries 2, 8, 9, and 10 are behind paywalls or preprint servers and are cited by
title/venue/identifier — import the DOI/arXiv ID into a reference manager for complete author metadata
before dissertation use. Entries 1, 3–7 were verified against the source pages.*
