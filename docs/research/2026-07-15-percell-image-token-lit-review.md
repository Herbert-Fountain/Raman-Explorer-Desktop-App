# Adding an Optional Per-Cell Brightfield Token to a Raman→Multi-Stain Model: Cited Design Report

*Generated 2026-07-15 via a multi-agent literature-research workflow (web + PubMed/bioRxiv/Consensus), for the ML-tab design. Scope: how to extract/standardize per-cell BF crops, encode morphology under small-data, fuse an optional BF token into a Raman→stain token model, achieve rotation/reflection invariance, and store the data. Prior-art performance numbers come from Cell Painting / histology, not Raman-registered BF+FL — the methods transfer, the numbers do not [1].*

---

## 1. Executive summary (actionable)

- **Cut crops on-the-fly from the stored full BF + mask, using a fixed *physical*-µm box, not a fixed-pixel box.** The field default is a fixed-pixel window sized to enclose ~95% of cells [4][5][6], but that only stays comparable across instruments/objectives if every image is first resampled to a common µm/px [2]. You already store the full BF + FL + label mask, so index the crop at train time — this is the recommended two-tier pattern and costs almost nothing at your ~2000-cell scale [4][53][55].
- **Center on the mask centroid, illumination-correct per channel on the full FOV *before* cropping, then percentile-normalize each crop per channel** [1][8][4]. Local rescaling of each crop beat preserving raw intensity in CNN training [10].
- **Keep surrounding context in the box but add a mask-derived channel (signed distance transform) that marks the target cell** — the mask-vs-context debate is genuinely unsettled (context won in DeepProfiler [4], but background cells provably confound single-cell embeddings by up to 15.8% [11]); the distance-transform channel is the middle path that Cytoself uses [5].
- **For the morphology encoder, use self-supervised ViT features (DINO-family / scDINO), pretrained on your own *unlabeled* BF crops, then frozen + linear-probed against your sparse stain labels.** This is exactly the regime where SSL dominates supervised training — Cell-DINO reports 70% gains over supervised at 1% labels [15]; scDINO is a maintained multi-channel single-cell pipeline that fits BF+FL crops off the shelf [16].
- **Do not scale-normalize cell size, and do not use random-resize augmentation** — cell size is real biological signal and random resize is often *detrimental* for cell images [1]. A fixed physical-µm box preserves size while keeping crops comparable.
- **Handle orientation with a rotation+reflection-invariant encoder (O2-VAE or a group-equivariant CNN), not PCA major-axis alignment.** Major-axis alignment is well-defined for spindly pHDFs but *degenerate* for round Huh7 [7][49][50] — a fatal mismatch for your two-morphology mix. G-CNNs also add sample efficiency in small data [49].
- **Make the BF token optional via modality-dropout training + a learnable "missing-BF" token/prompt**, so inference degrades cleanly to Raman-only and BF is a bonus when present [30][26][24]. Expect Raman to carry most of the signal: Raman2RNA found brightfield/morphology alone was a *weak* predictor (cosine < 0.15) [38] — design and evaluate BF as a complement, not a co-equal.
- **Two-tier storage: retain the full BF/FL/mask once (never per-cell crop copies), cut on-the-fly, and cache per-cell BF embeddings as `.npz` vectors** — this mirrors your existing per-point spectra/embedding storage and can reuse the same ingest choke-point [4][55][56].

---

## 2. Detailed report

### (a) Extracting and standardizing per-cell crops

**Canonical pipeline.** The settled template is: segment → take each object's centroid → cut a fixed window centered there → illumination/intensity-normalize → feed the encoder [1]. Segmentors of record for building masks are Cellpose [2], Mesmer/DeepCell [3], StarDist, or ilastik; you already have a label mask, so you are at the crop step.

**Box sizing — fixed pixel, sized to ~95% of cells [Consensus].** DeepProfiler uses 150×150 px nucleus-centered crops chosen to encapsulate 95% of cells [4]; Cytoself uses 100×100 px single-cell regions [5]; Perakis et al. use 96×96 px [6]; O2-VAE crops to 512 px to cover the largest object then resizes [7]. *Recommendation:* pick a physical box (a µm side length that covers ~95% of your largest pHDFs) and convert to pixels per image using its µm/px. Because pHDFs are large and spindly while Huh7 are small and round, size the box to the pHDF envelope so no cell is clipped, and let the mask channel tell the model which pixels are the target.

**Physical-size equivalence [Open/under-specified].** A crop should equal a fixed number of microns regardless of magnification; the field achieves this by **resampling all images to a common µm/px before cropping**, not by variable-size boxes [1]. Cellpose's scale step is the closest standardized analog — it rescales each image so median cell diameter matches a fixed training diameter [2]. Normalize µm/px first, then cut. There is no single agreed recipe, so document your chosen µm/px as a pipeline constant.

**Centering [Consensus].** Center on the centroid — nucleus centroid in profiling [4], object centroid for shape work [7]. Use the per-label centroid (nucleus centroid if a nuclear mask exists, which your notes indicate you have).

**Size normalization [contested — do NOT normalize].** Two schemes exist: rescale by a shape scalar (O2-VAE optionally scales by `regionprops.axis_major_length` [7]) or rescale to a fixed diameter (Cellpose [2]). But the 2025 review is explicit that **random-resize augmentation, standard for natural images, is often detrimental for cell images because scale encodes real phenotype** [1]. For stain prediction (not pure shape profiling) size is a genuine covariate — preserve it. A fixed physical-µm box does this automatically.

**Intensity normalization [Consensus that it's required and per-channel; scheme varies].** Two levels: (1) **illumination correction across the FOV before cropping** — retrospective per-channel flat-field, the CellProfiler/Cell Painting standard [8][9], applied in DeepProfiler [4]; (2) **per-crop, per-channel scaling** — percentile normalization (map ~0.1–99.9th percentile → [0,1], robust to outliers, the StarDist/CSBDeep convention) or per-channel z-score, processing channels independently (multiplex ≠ RGB) [1]. Empirically, **rescaling each crop to its own max outperformed preserving raw intensities** for CNN training [10]. *For you:* illumination-correct BF (and FL) per channel on the full FOV first, then percentile-normalize each crop's BF channel independently.

**Masking neighbors vs. keeping context [sharpest open debate].** Two schools with contradictory evidence: DeepProfiler found **unmasked context crops beat masked crops** (imperfect masks + informative intercellular signal) [4], and the review's independent comparison found cell-centered crops most stable [1]; but **background cells provably confound single-cell representations** — swapping the background of a fixed center cell shifted localization accuracy by up to 15.8%, and leading models lacked background-invariance [11]. The middle ground, given your clean label mask: **keep the context box but add a second channel = signed distance transform of the target cell's mask**, encoding which pixels belong to the central cell without hard-zeroing [5]. Gives context, marks the target, and hedges against mask imperfection.

**Aggregation caveat.** Single-cell DL features are noisy; profiling practice aggregates (median) per condition and applies robust normalization before downstream stats [1]. For a *predictive* per-cell model this matters less, but treat any single cell's BF embedding as noisy.

**Tooling to reuse:** DeepProfiler is a drop-in "centroid CSV → fixed crops → CNN embeddings" tool [4]; squidpy's `ImageContainer` (`crop_corner`, `generate_spot_crops`) does per-cell crops tied to spatial coordinates [12], which maps onto your Raman-point ↔ cell overlay.

### (b) Encoding cell morphology (self-supervised, for small data)

Your regime — ~2000 labeled cells, one batch — is exactly where self-supervised ViTs dominate. **Pretrain label-free on your own BF crops, then freeze and linear/k-NN-probe against the sparse stain labels** [1][18].

- **DINO-family on single cells** is the empirical front-runner. DINO4Cells learns a hierarchy of biological/technical factors unsupervised from the target images themselves [14]. Its journal successor **Cell-DINO (DINOv2)** reports **70% better than supervised and 24% better than another SSL baseline using only 1% of annotations** [15] — the single most on-point result for your label budget. On JUMP Cell Painting, DINO beat CellProfiler and generalized to an unseen perturbation dataset *without fine-tuning* [18].
- **scDINO** is the closest off-the-shelf tool: a maintained self-supervised ViT workflow purpose-built for **multi-channel single-cell crops**, matching your BF(+FL) data; it separated CD4/CD8 phenotypes from >30k crops [16]. Start here.
- **Masked autoencoders (MAE / CA-MAE)** outperform weakly-supervised classifiers by 11.5–28% and a channel-agnostic variant accepts arbitrary channel count/order at inference [17] — attractive for a variable-channel BF+FL setup, **but MAEs need millions–billions of crops**; use a released checkpoint, do not train from scratch at your scale [17].
- **Paired cell inpainting** (predict one cell's fluorescence from another in the same field) is a cheap pretext task that reached SOTA unsupervised single-cell benchmarks [19] — conceptually adjacent to your stain-prediction goal and trainable on your own images with zero labels.
- **Weak supervision** helps if cells carry cheap metadata labels (condition/batch): DeepProfiler (treatment-identity weak labels → 672-d embeddings, up to 30% over CellProfiler features) [4] and Set-DINO (uses replicate structure to suppress batch confounders) [20] are the templates — relevant given your documented batch concerns.
- **Pretraining resources to avoid training from zero:** CytoImageNet (890K images, 894 classes) yields microscopy-domain features complementary to ImageNet [21]; JUMP Cell Painting is the large public corpus underpinning several SSL checkpoints [22].

*Recommendation:* start from a released SSL checkpoint (DINOv2 or a Cell-Painting-pretrained DINO/MAE) **or** run scDINO on your unlabeled BF crops; emit either a pooled per-cell embedding (one BF token) or the ViT patch tokens (many BF tokens) into the fusion trunk; probe frozen features first before any fine-tuning [15][18].

### (c) Multimodal / missing-modality fusion + virtual-staining prior art

**Architecture template:** modality-specific encoder → modality-agnostic transformer trunk [1, 36]. For you: a 1-D Raman tokenizer (Fragment-Fusion Transformer discretizes a continuous spectrum into fragment tokens, 94.5% single-cell ID [40]) + the BF image encoder from (b) + optional scalar/morphology tokens, each with a modality-type embedding, fused via a shared trunk with fusion-bottleneck tokens (MBT [28]) or co-attention (MCAT's molecular-queries-guide-image [35]; SurvPath's per-modality tokenizer + bidirectional cross-attention [36]). Perceiver IO offers a modality-agnostic way to concatenate spectrum + image + scalars into one latent bottleneck [29].

**Making the BF token *optional* — three complementary mechanisms** (here the "missing modality" is the BF input, since FL is the prediction target):

1. **Modality dropout in training** — randomly zero the whole BF token stream so the trunk never depends on it and works Raman-only at test time. This is the provenance technique (ModDrop [30]) and how mmFormer achieves robustness to *any* combinatorial subset of modalities [26]. Simplest, strongly recommended as the baseline.
2. **Learnable missing/placeholder token or prompt** — substitute a small learned "missing-BF" prompt when BF is absent; Lee et al.'s missing-aware prompts do this on a frozen backbone with <1% trainable params [24], and Cross-Modal Proxy Tokens / MMP learn tokens that approximate the absent modality from the present one [31][32].
3. **Shared-latent reconstruction/imputation** — learn a shared space so Raman can regenerate BF-derived features when BF is missing (SMIL's feature-reconstruction [25]; ShaSpec's shared-vs-specific decomposition, a simple strong baseline [27]; BLEEP retrieves the molecular readout by k-NN in a joint CLIP-style embedding [34]).

Ma et al. established that plain multimodal transformers are *fragile* to missing modalities, motivating all of the above [23]; Wu et al. is the single survey citation for the taxonomy [33].

**Virtual-staining / label-free → stain prior art** validates your platform premise (predict many stains from a label-free input):
- **In Silico Labeling** predicts multiple fluorescent labels (nuclei, viability, cell type) from transmitted-light z-stacks — the canonical many-stains-from-one-label-free-input reference [41].
- **fnet** trains per-structure U-Net regressors from brightfield (model-per-target — contrast with a single multi-target head) [42].
- **Rivenson et al.** GAN-map autofluorescence → H&E-equivalent stain [43]; review umbrella in Light: Sci. Appl. [44].
- **Raman2RNA** predicts the full transcriptome from Raman via a shared-latent (adversarial autoencoder) between unpaired Raman and scRNA-seq, using **Raman only at inference** — the closest analog to your Raman→multi-readout goal [38]. **Critical caution it provides:** brightfield/morphology alone was a *weak* predictor (cosine < 0.15) versus Raman [38]. **Pic2Spec** (single-cell BF→Raman-spectrum generation) is corroborating evidence for — and a limit on — morphology↔spectrum coupling [39].

*Design implication:* the missing-modality transformer literature (CV/MRI) and the Raman-omics/virtual-staining literature are largely disjoint; a per-modality-token transformer fusing single-cell Raman + BF, trained with BF-token dropout + a learnable missing-BF token, predicting multiple stains, degrading to Raman-only — sits in a well-motivated but underexplored intersection. BLEEP and Raman2RNA are the nearest analogs, neither of which does token-level modality-dropout fusion [34][38].

### (d) Rotation / reflection invariance

Cells have no canonical orientation, so this *must* be handled; the method is not settled [1]. Three families, plus a decisive constraint from your morphology mix:

- **Learned invariant encoder — recommended anchor.** O2-VAE builds its encoder from O(2)-equivariant conv layers + spatial pooling, making the latent embedding invariant to arbitrary rotation *and* reflection; it targets segmented, centered single cells, adds <3% training overhead, and its authors show conventional autoencoders are orientation-sensitive in a way that hurts downstream tasks [7]. It explicitly argues an orientation-invariant architecture is preferable to hard PCA pre-alignment because alignment is unstable for near-symmetric shapes [7].
- **Group-equivariant CNNs (G-CNN).** Exact equivariance via weight-sharing; **sample efficiency improves without adding parameters, with the largest gains in small-data regimes** — directly relevant to your single-batch dataset [49]. The microscopy-specific CFNet (conic conv + 2D-DFT) beats a standard CNN on subcellular-localization [50]. Limited to the discretized group (C4/C8/D4) and higher per-layer compute; needs an equivariance framework (e.g. e2cnn) [49][50].
- **Interpretable invariant descriptors** if you want publishable shape metrics rather than a black box: **LOCO-EFA** (lobe-contribution elliptic Fourier; coefficients map to interpretable features, explicitly insensitive to orientation and imaging resolution; 2-D contour only) [45][46]; **Zernike moments** (magnitudes are exactly rotation-invariant, compact ~25 moments to degree 8, demonstrated separating invasive vs. less-invasive cancer-cell shape; magnitude-only discards phase) [47][48].
- **Spatial-transformer alignment (STN)** — weaker fallback. A learned warp to canonical pose gives invariance via alignment, but STNs reliably support invariance only when warping the *input image*, not feature maps, and alignment can be unstable and inexact [51][52].

**Decisive point for your data:** avoid PCA major-axis pre-alignment. It is well-defined for elongated pHDFs but **degenerate for round Huh7**, where the principal axis is ill-conditioned [7]. Prefer an invariant *architecture* (O2-VAE or G-CNN) or, at minimum, flip + 90° rotation augmentation — the safe, standard geometric augmentations [1][6]. This lets one encoder serve both morphologies without a per-type alignment hack.

### (e) Storage strategy

Three strategies, increasing thrift / decreasing convenience: **precomputed embeddings < pre-cut raw crops < cut-on-the-fly from full image + mask** [4][53].

- **Cut-on-the-fly from full image + mask — recommended.** Extract patches by direct indexing at train time; no pre-tiled files. Frameworks: Histo-fetch (on-the-fly patch prefetch from gigapixel WSIs, no pre-chopping) [53], Slideflow [54]. The consensus tradeoff: on-the-fly is "substantially less disk-intensive" and lets you change tiling/box size without re-extracting, **but trains slower** — a concern only at hundreds-of-thousands to millions of tiles [53]. **At your ~2000-cell, single-batch scale this cost is negligible**, so on-the-fly wins outright, and you keep the freedom to re-cut when you revise the physical box or add a channel. You already store full BF + FL + mask, so this needs no new pixel storage.
- **Precomputed embeddings — the caching tier.** DeepProfiler writes **one `.npz` per image holding an (n_cells × d) feature array plus crop coords/metadata** [4]. This is the same pattern you already use for per-point spectra/embeddings in `art["point_spectra"]` `.npz`, so a BF-embedding tier can reuse your session/ingest choke-point rather than storing raw crops. Tradeoff: embeddings are frozen to the encoder — **retain the full image + mask (not per-cell crop copies) so you can re-featurize when the encoder changes** [4].
- **Substrate for on-the-fly random reads: OME-Zarr / NGFF.** Chunked, compressed, multi-resolution arrays with lazy per-chunk loading — ideal for random per-cell patch reads and larger-than-RAM data; tune chunk shape to your patch size [55]. Many-small-files overhead is the main cost.
- **I/O accelerator:** scPortrait standardizes single-cell image datasets for fast random access, and reports **combining single-channel TIFFs into one multi-channel TIFF gave ~6× faster training** (I/O, not model, was the bottleneck) [56][18]. If you ever hit an I/O wall, pack BF+FL(+mask) into one multi-channel file.

*Net design:* keep the two-tier layout — full BF/FL/mask retained once (already done), crops cut on-the-fly with the fixed physical box, per-cell BF embeddings cached as `.npz` for routine work, reusing your existing ingest choke-point [4][55][56].

---

## 3. Open problems / cautions (for this project)

1. **Predicting a stain from label-free input can learn stain/fixation artifacts instead of biology.** The central scientific risk. The model may key on systematic fixation- or stain-protocol effects (cell shrinkage on death, autofluorescence bleed, stain leakage) rather than the underlying state. The live/dead ML baseline already showed the signal is real but modest and that dead-cell *size* is a confound the model can exploit — treat size as covariate, not free lunch. Validate that a predicted stain tracks true biology, not the acquisition protocol.
2. **Single batch = no generalization test.** Every SSL/profiling result relied on here emphasizes batch confounds (Set-DINO, DeepProfiler weak supervision, the background-cell confound of up to 15.8% [11][4][20]). With one batch you cannot separate biology from batch artifact; a held-out batch is required before claiming the BF token adds real signal.
3. **Morphology/brightfield is a weak standalone predictor** (Raman2RNA cosine < 0.15 [38]). Budget BF as a *complement* to Raman, ablate it explicitly (Raman-only vs. Raman+BF), and expect a small marginal gain — precisely why making the BF token optional is the right architecture.
4. **Mask/context tradeoff is unresolved and dataset-dependent** — context helped in DeepProfiler [4] but background cells demonstrably confound elsewhere [11]. The distance-transform channel [5] is a hedge, not a settled answer; verify on your own data.
5. **Orientation alignment is degenerate for round cells** — do not let a pHDF-tuned major-axis alignment silently corrupt Huh7 crops [7]. Prefer invariant architectures.
6. **STN invariance is not guaranteed** and can be unstable [51][52]; don't rely on it as your only invariance mechanism.
7. **No physical-µm-per-pixel harmonization standard exists** [1] — you must fix and document your resampling target; drift here silently breaks cross-session comparability of BF crops.
8. **Prior-art numbers do not transfer.** Every headline metric here is from Cell Painting / histology / MRI, not Raman-registered BF+FL [1]. Treat all quantitative claims as motivation, not expected performance.
9. **MAE foundation models need millions–billions of crops** [17] — infeasible to train from scratch at ~2000 cells; use released checkpoints and frozen-feature probing.

---

## 4. References

1. Serrano E, …, Caicedo JC, Way GP. *Progress and new challenges in image-based profiling.* 2025. arXiv:2508.05800. https://arxiv.org/abs/2508.05800
2. Stringer C, Wang T, Michaelos M, Pachitariu M. *Cellpose: a generalist algorithm for cellular segmentation.* Nature Methods 18:100–106, 2021. doi:10.1038/s41592-020-01018-x
3. Greenwald NF, Miller G, …, Van Valen D. *Whole-cell segmentation of tissue images with human-level performance (Mesmer/DeepCell).* Nature Biotechnology 40:555–565, 2022. doi:10.1038/s41587-021-01094-0
4. Moshkov N, …, Caicedo JC. *Learning representations for image-based profiling of perturbations (DeepProfiler).* Nature Communications 15:1594, 2024. doi:10.1038/s41467-024-45999-1
5. Kobayashi H, Cheveralls KC, Leonetti MD, Royer LA. *Self-supervised deep learning encodes high-resolution features of protein subcellular localization (Cytoself).* Nature Methods 19:995–1003, 2022. doi:10.1038/s41592-022-01541-z
6. Perakis A, et al. *Contrastive learning of single-cell phenotypic representations for treatment classification.* MICCAI-MLMI, 2021. arXiv:2103.16670
7. Burgess J, Nirschl JJ, Zanellati M-C, Lozano A, Cohen S, Yeung-Levy S. *Orientation-invariant autoencoders learn robust representations for shape profiling of cells and organelles (O2-VAE).* Nature Communications 15:1022, 2024. doi:10.1038/s41467-024-45362-4
8. Caicedo JC, et al. *Data-analysis strategies for image-based cell profiling.* Nature Methods 14:849–863, 2017. doi:10.1038/nmeth.4397
9. Bray MA, et al. *Cell Painting, a high-content image-based assay for morphological profiling.* Nature Protocols 11:1757–1774, 2016. doi:10.1038/nprot.2016.105
10. Caicedo JC, McQuin C, Goodman A, Singh S, Carpenter AE. *Weakly Supervised Learning of Single-Cell Feature Embeddings.* CVPR, 2018. doi:10.1109/CVPR.2018.00970
11. Gupta A, et al. *Representation Learning Methods for Single-Cell Microscopy are Confounded by Background Cells.* bioRxiv 2025.06.26.661577 / PMLR v311, 2025. doi:10.1101/2025.06.26.661577
12. Palla G, et al. *Squidpy: a scalable framework for spatial omics analysis.* Nature Methods 19:171–178, 2022. doi:10.1038/s41592-021-01358-2
13. Cross-Zamirski JO, et al. *Self-Supervised Learning of Phenotypic Representations from Cell Images with Weak Labels (WS-DINO).* 2022. arXiv:2206.14265
14. Doron M, Moutakanni T, Chen ZS, Moshkov N, Caron M, Touvron H, Bojanowski P, Pernice WM, Caicedo JC. *Unbiased single-cell morphology with self-supervised vision transformers (DINO4Cells).* bioRxiv, 2023. doi:10.1101/2023.06.16.545359
15. Moutakanni T, et al. *Cell-DINO: Self-supervised image-based embeddings for cell fluorescent microscopy.* PLOS Computational Biology, 2025. doi:10.1371/journal.pcbi.1013828
16. Pfaendler R, Hanimann J, et al. *Self-supervised vision transformers accurately decode cellular state heterogeneity (scDINO).* bioRxiv, 2023. doi:10.1101/2023.01.16.524226. Code: github.com/JacobHanimann/scDINO
17. Kraus O, et al. *Masked Autoencoders for Microscopy are Scalable Learners of Cellular Biology.* CVPR 2024, arXiv:2404.10242 (earlier: NeurIPS 2023 GenBio Workshop, arXiv:2309.16064)
18. Kim V, et al. *Self-supervision advances morphological profiling by unlocking powerful image representations.* Scientific Reports, 2025. doi:10.1038/s41598-025-88825-4
19. Lu AX, Kraus OZ, Cooper S, Moses AM. *Learning unsupervised feature representations for single cell microscopy images with paired cell inpainting.* PLOS Computational Biology, 2019. doi:10.1371/journal.pcbi.1007348
20. Yao H, et al. *Weakly Supervised Set-Consistency Learning Improves Morphological Profiling of Single-Cell Images (Set-DINO).* CVPR Workshops, 2024. arXiv:2406.05308
21. Hua SBZ, Lu AX, Moses AM. *CytoImageNet: A large-scale pretraining dataset for bioimage transfer learning.* NeurIPS 2021 LMRL Workshop. arXiv:2111.11646
22. Chandrasekaran SN, et al. *JUMP Cell Painting dataset.* bioRxiv, 2023. doi:10.1101/2023.03.23.534023
23. Ma M, Ren J, Zhao L, Testuggine D, Peng X. *Are Multimodal Transformers Robust to Missing Modality?* CVPR 2022, pp. 18177–18186.
24. Lee YL, Tsai YH, Chiu WC, Lee CY. *Multimodal Prompting with Missing Modalities for Visual Recognition.* CVPR 2023. arXiv:2303.03369
25. Ma M, Ren J, Zhao L, Tulyakov S, Wu C, Peng X. *SMIL: Multimodal Learning with Severely Missing Modality.* AAAI 2021, 35:2302–2310. arXiv:2103.05677
26. Zhang Y, He N, Chen J, et al. *mmFormer: Multimodal Medical Transformer for Incomplete Multimodal Learning of Brain Tumor Segmentation.* MICCAI 2022. arXiv:2206.02425
27. Wang H, Chen Y, Ma C, Verjans J, et al. *Multi-modal Learning with Missing Modality via Shared-Specific Feature Modelling (ShaSpec).* CVPR 2023.
28. Nagrani A, Yang S, Arnab A, Jansen A, Schmid C, Sun C. *Attention Bottlenecks for Multimodal Fusion (MBT).* NeurIPS 2021. arXiv:2107.00135
29. Jaegle A, Borgeaud S, Alayrac JB, et al. *Perceiver IO: A General Architecture for Structured Inputs & Outputs.* ICLR 2022. arXiv:2107.14795
30. Neverova N, Wolf C, Taylor G, Nebout F. *ModDrop: Adaptive Multi-Modal Gesture Recognition.* IEEE TPAMI 2016. arXiv:1501.00102
31. *Robust Multimodal Learning via Cross-Modal Proxy Tokens.* 2025. arXiv:2501.17823
32. *MMP: Robust Multi-Modal Learning with Masked Modality Projection.* 2024. arXiv:2410.03010
33. Wu R, et al. *Deep Multimodal Learning with Missing Modality: A Survey.* 2024. arXiv:2409.07825
34. Xie R, Huang J, Wang X, et al. *BLEEP: Spatially Resolved Gene Expression Prediction from H&E Histology Images via Bi-modal Contrastive Learning.* NeurIPS 2023. arXiv:2306.01859
35. Chen RJ, Lu MY, Weng WH, Chen TY, Williamson DFK, et al. *Multimodal Co-Attention Transformer for Survival Prediction in Gigapixel Whole Slide Images (MCAT).* ICCV 2021.
36. Jaume G, Vaidya A, Chen RJ, Williamson DFK, Liang PP, Mahmood F. *Modeling Dense Multimodal Interactions Between Biological Pathways and Histology for Survival Prediction (SurvPath).* CVPR 2024. arXiv:2304.06819
37. Chen RJ, et al. *Pan-cancer integrative histology-genomic analysis via multimodal deep learning (PORPOISE).* Cancer Cell, 2022.
38. Kobayashi-Kirschvink KJ, Comiter C, Gaddam S, …, Shu J, Regev A. *Prediction of single-cell RNA expression profiles in live cells by Raman microscopy (Raman2RNA).* Nature Biotechnology, 2024. doi:10.1038/s41587-023-02082-2
39. *Pic2Spec: Generative Modeling Reconstructs Single-Cell Raman Fingerprints from Brightfield Images.* 2026. arXiv:2607.07651 (preprint; unverified)
40. *Fragment-Fusion Transformer: Deep Learning-Based Discretization Method for Continuous Single-Cell Raman Spectral Analysis.* ACS Sensors, 2024. doi:10.1021/acssensors.4c00149
41. Christiansen EM, Yang SJ, Ando DM, et al. *In Silico Labeling: Predicting Fluorescent Labels in Unlabeled Images.* Cell 173(3):792–803, 2018. doi:10.1016/j.cell.2018.03.040
42. Ounkomol C, Seshamani S, Maleckar MM, Collman F, Johnson GR. *Label-free prediction of three-dimensional fluorescence images from transmitted-light microscopy (fnet).* Nature Methods 15:917–920, 2018. doi:10.1038/s41592-018-0111-2
43. Rivenson Y, Wang H, Wei Z, et al. *Virtual histological staining of unlabelled tissue-autofluorescence images via deep learning.* Nature Biomedical Engineering 3:466–477, 2019. doi:10.1038/s41551-019-0362-y
44. *Deep learning-enabled virtual histological staining of biological samples.* Light: Science & Applications, 2023. doi:10.1038/s41377-023-01104-7
45. Sánchez-Corrales YE, Hartley M, van Rooij J, Marée AFM, Grieneisen VA. *Morphometrics of complex cell shapes: lobe contribution elliptic Fourier analysis (LOCO-EFA).* Development 145(6):dev156778, 2018. doi:10.1242/dev.156778
46. Kuhl FP, Giardina CR. *Elliptic Fourier features of a closed contour.* Computer Graphics and Image Processing 18(3):236–258, 1982. doi:10.1016/0146-664X(82)90034-X
47. Alizadeh E, Lyons SM, Castle JM, Prasad A. *Measuring systematic changes in invasive cancer cell shape using Zernike moments.* Integrative Biology 8(11):1183–1193, 2016. doi:10.1039/c6ib00100a
48. Teague MR. *Image analysis via the general theory of moments.* JOSA 70(8):920–930, 1980. doi:10.1364/JOSA.70.000920
49. Cohen TS, Welling M. *Group Equivariant Convolutional Networks.* ICML 2016. arXiv:1602.07576
50. Chidester B, Zhou T, Do MN, Ma J. *Rotation equivariant and invariant neural networks for microscopy image analysis (CFNet).* Bioinformatics 35(14):i530–i537, 2019. doi:10.1093/bioinformatics/btz353
51. Jaderberg M, Simonyan K, Zisserman A, Kavukcuoglu K. *Spatial Transformer Networks.* NeurIPS 2015. arXiv:1506.02025
52. Finnveden L, et al. *Understanding when spatial transformer networks do not support invariance, and what to do about it.* 2020. arXiv:2004.11678
53. Lutnick B, Murali LK, Ginley B, Rosenberg AZ, Sarder P. *Histo-fetch: on-the-fly processing of gigapixel whole slide images simplifies and speeds neural network training.* Journal of Pathology Informatics 13, 2022. arXiv:2102.11433 (PMID 35136674)
54. Dolezal JM, et al. *Slideflow: deep learning for digital histopathology with real-time whole-slide visualization.* BMC Bioinformatics 25:134, 2024. doi:10.1186/s12859-024-05758-x
55. Moore J, et al. *OME-Zarr: a cloud-optimized bioimaging file format with international community support.* Histochemistry and Cell Biology 160(3):223–251, 2023. doi:10.1007/s00418-023-02209-1
56. *scPortrait: generating single-cell image datasets from raw microscopy.* bioRxiv, 2025. doi:10.1101/2025.09.22.677590

*Reference hygiene: de-duplicated across the four search packs. Entries with insufficient detail were dropped (ReScale4DL, Tang et al. 2024 Brief. Bioinform., scGT, a Raman+FTIR ResearchGate item). [37] and [40] lack a full DOI/author list from the sources; [39] (Pic2Spec) is a future-dated preprint that could not be verified — treat its claims as tentative.*
