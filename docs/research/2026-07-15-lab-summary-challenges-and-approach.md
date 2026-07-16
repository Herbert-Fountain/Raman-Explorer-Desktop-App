# Single-cell Raman platform: key methodological challenges and our approach

*Lab-group-meeting summary. 2026-07-15.*

This note summarizes the most important methodological challenges surfaced while designing the
platform, how we plan to overcome them, and why the chosen approaches are defensible, with
references to the primary literature. Full detail lives in the design specs and implementation plan:

- ML tab design, including the stain-artifact and masked-input contract:
  [`specs/2026-07-15-ml-tab-design.md`](../superpowers/specs/2026-07-15-ml-tab-design.md) (§10.1)
- Experiment/plate + ML program plan:
  [`plans/2026-07-15-experiment-plate-ml-program-plan.md`](../superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md)
- Cross-session re-acquisition design:
  [`specs/2026-07-15-cross-session-reacquisition-design.md`](../superpowers/specs/2026-07-15-cross-session-reacquisition-design.md)

---

## Key methodological challenges and our approach

**Virtual staining and the contamination risk.** A central goal of the platform is *virtual
staining*: predicting fluorescent stain readouts (live/dead, proliferation, senescence, marker
intensities) directly from a cell's label-free Raman spectrum, so that a single Raman measurement
yields a multiplexed readout without physically running every stain. Deep-learning virtual staining
is well precedented for other label-free modalities, for example predicting histological stains from
tissue autofluorescence (Rivenson et al., 2019). The central risk we identified is *stain-artifact
contamination*. Because models are trained on stained cells, a model could learn the dye's or
fixative's own spectral footprint rather than the underlying biology. Those features will be absent
when the model is deployed on unstained cells, silently inflating apparent performance.

**Detecting and, crucially, certifying the absence of artifacts.** Every stain is screened with a
two-part statistical gate, run at each wavenumber across the whole spectrum. First, a permutation
test compares stained against matched unstained-control cells with rigorous control of the
multiple-comparison problem over the roughly one thousand wavenumbers (Nichols & Holmes, 2002).
Second, and this was an important refinement from our discussions, we add an *equivalence test* (the
two-one-sided-tests procedure; Lakens, 2017), because a non-significant difference cannot by itself
establish that no artifact exists; it may merely reflect low power. The equivalence test lets us
positively certify that any stain-induced change is smaller than a pre-registered, biologically
negligible margin. Only when the permutation test flags a real, reproducible artifact do we
intervene. Otherwise the stain ships with documented evidence of cleanliness rather than an
assumption.

**Removing an artifact without leaking or discarding biology.** When an artifact must be removed,
the key hazard is *information leakage*. Choosing which spectral regions to remove using the stain
labels is a form of supervised feature selection, and doing so on the full dataset before validation
produces severely optimistic, biased performance estimates, a well-documented failure mode in
high-dimensional biology (Ambroise & McLachlan, 2002). We therefore derive any such mask strictly
inside each cross-validation fold, from training cells only, and use SHAP attribution (Lundberg &
Lee, 2017) to *verify*, not to *decide*, which regions the model relies on. Preprocessing order is
handled carefully: because baseline correction (Baek et al., 2015) and normalization are global
per-spectrum operations, the mask is applied before renormalization so the artifact cannot leak back
in through the normalization denominator. For the deep-learning models, an appealing alternative to
deleting spectral regions is domain-adversarial training (Ganin et al., 2016), which learns a
representation invariant to the stain while retaining all wavenumbers.

**Honest validation on small, single-batch data.** Technical and batch-level effects are routinely
confounded with biological signal and, if left uncontrolled, lead to conclusions that do not
replicate (Leek et al., 2010). Treating the hundreds of cells from one preparation as independent
replicates is pseudoreplication that inflates the apparent evidence (Lazic et al., 2018). Our
approach makes the *batch* the unit of generalization: cross-validation is grouped so that no batch
spans the training and test folds (leave-one-batch-out), and the pipeline refuses to report a
"generalizes to new samples" metric until at least two independent batches exist. Every per-cell
prediction also ships with a distribution-free uncertainty interval via conformal prediction (Shafer
& Vovk, 2008), plus an out-of-distribution check that abstains rather than confidently mis-predicting
on unfamiliar cells.

**Returning to a sample over time.** Finally, we designed a workflow to revisit the same coverslip on
later dates, to collect additional cells and to track how storage changes the Raman spectrum. The
obstacle is that the microscope stage is re-mounted each visit, so the coordinate calibration drifts.
The insight that makes this tractable is that the brightfield image is a fixed reference frame: cell
identities and outlines live in image coordinates and never change, so only the image-to-stage
coordinate mapping (and the focus surface) must be re-fit per visit, while previously-measured cells
are automatically excluded from re-measurement. Because different cells are measured at different
times within one physical sample, storage-time is a *within-sample* quality-control comparison.
Consistent with the replication principle above (Lazic et al., 2018), we treat the sample as the unit
and use its own contemporaneous background measurement as the drift reference, so instrument drift is
not mistaken for a change in the sample.

---

## References

1. Ambroise C, McLachlan GJ. "Selection bias in gene extraction on the basis of microarray
   gene-expression data." *PNAS* 99(10):6562-6566 (2002).
   DOI: [10.1073/pnas.102102699](https://doi.org/10.1073/pnas.102102699)
2. Baek SJ, Park A, Ahn YJ, Choo J. "Baseline correction using asymmetrically reweighted penalized
   least squares smoothing." *Analyst* 140(1):250-257 (2015).
   DOI: [10.1039/C4AN01061B](https://doi.org/10.1039/C4AN01061B)
3. Ganin Y, Ustinova E, Ajakan H, et al. "Domain-adversarial training of neural networks." *Journal
   of Machine Learning Research* 17(59):1-35 (2016).
   DOI: [10.5555/2946645.2946704](https://doi.org/10.5555/2946645.2946704)
4. Lakens D. "Equivalence tests: a practical primer for t tests, correlations, and meta-analyses."
   *Social Psychological and Personality Science* 8(4):355-362 (2017).
   DOI: [10.1177/1948550617697177](https://doi.org/10.1177/1948550617697177)
5. Lazic SE, Clarke-Williams CJ, Munafò MR. "What exactly is 'N' in cell culture and animal
   experiments?" *PLoS Biology* 16(4):e2005282 (2018).
   DOI: [10.1371/journal.pbio.2005282](https://doi.org/10.1371/journal.pbio.2005282)
6. Leek JT, Scharpf RB, Bravo HC, et al. "Tackling the widespread and critical impact of batch
   effects in high-throughput data." *Nature Reviews Genetics* 11(10):733-739 (2010).
   DOI: [10.1038/nrg2825](https://doi.org/10.1038/nrg2825)
7. Lundberg SM, Lee SI. "A unified approach to interpreting model predictions." *Advances in Neural
   Information Processing Systems (NeurIPS)* 30 (2017); arXiv preprint (NeurIPS proceedings assign no
   DOI). DOI: [10.48550/arXiv.1705.07874](https://doi.org/10.48550/arXiv.1705.07874)
8. Nichols TE, Holmes AP. "Nonparametric permutation tests for functional neuroimaging: a primer
   with examples." *Human Brain Mapping* 15(1):1-25 (2002).
   DOI: [10.1002/hbm.1058](https://doi.org/10.1002/hbm.1058)
9. Rivenson Y, Wang H, Wei Z, et al. "Virtual histological staining of unlabelled
   tissue-autofluorescence images via deep learning." *Nature Biomedical Engineering* 3(6):466-477
   (2019). DOI: [10.1038/s41551-019-0362-y](https://doi.org/10.1038/s41551-019-0362-y)
10. Shafer G, Vovk V. "A tutorial on conformal prediction." *Journal of Machine Learning Research*
    9:371-421 (2008); arXiv preprint (JMLR assigns no DOI).
    DOI: [10.48550/arXiv.0706.3188](https://doi.org/10.48550/arXiv.0706.3188)
