# Comparing two groups of very different size: why we studentize the permutation test

**Status:** current method, as shipped. Implemented in
[`src/raman/analysis/group_stats.py`](../../src/raman/analysis/group_stats.py) (`permutation_test`);
used by the **Group Stats** tab and the Ask tab's **Compare two groups** template.
**Adopted:** 2026-07-21. **Narrative record of the change:** `RESEARCH_NOTEBOOK.md`, entry
*"Group comparison: the permutation test is now STUDENTIZED"*.

This is a permanent methods reference, not a change log. It exists to answer one question in a form
that can be pasted into a methods section and defended: **how does this pipeline handle a comparison
between 1,900-odd live cells and 136 dead ones without lying about its error rate?**

It is written for a scientist, not a statistician. Every claim that can be checked is marked with
where the number came from, because two different kinds of number appear below and only one of them
is caveat-free — see [§8, Provenance](#8-provenance-which-numbers-you-can-lean-on).

---

## 1. The short version

We test each wavenumber for a difference between two named groups of cells by shuffling the group
labels and seeing how often chance produces a difference as large as the real one. That is a
permutation test, and it is normally the safest thing you can do — it assumes nothing about the shape
of the data.

It has one failure mode, and this project sits in it. When the two groups are **both** very different
in size **and** different in spread, the shuffled comparisons are not like the real comparison, and
the test reports more "significant" findings than it should. Our groups are ~14:1 in size and ~1.23:1
in standard deviation. Measured true error rate at a nominal 5%: **10.8%** on the raw arm.

The fix is not to throw away cells and it is not to transform the data. It is to change *what gets
shuffled* — from a raw difference of means to that difference **divided by its own standard error**
(a Welch, or Behrens–Fisher, statistic). This is called *studentizing*. It costs no data, it is
provably the right fix rather than a patch, and after it the measured error rate is **4.4%** — against
5.1% measured on the same machinery where the test is exact by construction, i.e. indistinguishable
from a correctly calibrated 5% (see §6).

The rest of this document explains why, in the order the argument actually runs.

---

## 2. Why unequal group sizes are a problem at all

The usual intuition — "with only 136 dead cells I have less power, but the test is still honest" — is
**wrong here**, and it is worth being precise about why, because the intuition is correct in most
other settings.

A permutation test does not estimate a standard error and look it up in a table. It manufactures its
own yardstick: it repeatedly reassigns the labels at random and asks how big the difference usually
gets. That yardstick is only the right length if a *shuffled* pair of groups resembles the *real*
pair of groups.

Here is where it breaks. Every shuffled "dead" group of 136 cells is a random draw from all ~2,044
cells, so it carries the **pooled** variance of the whole population. The real dead group carries the
**dead** variance. If the two groups genuinely differ in spread, the shuffled groups systematically
misrepresent the real ones, and the yardstick is systematically the wrong length.

The crucial consequence, and the one that separates this from ordinary small-*n* worry:

> **This is not a small-sample problem. It does not go away with more cells.**
> The error rate converges to ~10%, not to 5%. Measuring twice as many cells at the same 14:1 ratio
> makes the wrong answer *more* reliable, not less.

### The algebra, in three lines

Write $p = n_B/N$ for the fraction of cells in the small group, $\sigma_A^2$ and $\sigma_B^2$ for the
two within-group variances, $N = n_A + n_B$.

The **true** sampling variance of the mean difference is the familiar one:

$$\operatorname{Var}(\bar x_B - \bar x_A) \;=\; \frac{\sigma_A^2}{n_A} + \frac{\sigma_B^2}{n_B}
\;=\; \frac{1}{N}\left[\frac{\sigma_A^2}{1-p} + \frac{\sigma_B^2}{p}\right]$$

The **permutation null's** variance is the same expression with *both* variances replaced by the
pooled mixture $\bar\sigma^2 = (1-p)\sigma_A^2 + p\,\sigma_B^2$, because that is what a shuffled group
has:

$$\frac{1}{N}\cdot\frac{\bar\sigma^2}{p(1-p)}
\;=\; \frac{1}{N}\left[\frac{\sigma_A^2}{p} + \frac{\sigma_B^2}{1-p}\right]$$

Note that the two bracketed expressions are the *same two terms with $p$ and $1-p$ swapped*. Subtract:

$$\text{true} - \text{permutation} \;=\; \frac{1}{N}\,(\sigma_A^2 - \sigma_B^2)\left[\frac{1}{1-p} - \frac{1}{p}\right]$$

That is a **product of two factors**, and it vanishes exactly when either one does:

$$\boxed{\;\sigma_A^2 = \sigma_B^2 \quad\textbf{or}\quad p = \tfrac12\;}$$

This is the condition. It is Example 2.1 of Chung & Romano (2013) — see §7 — stated there as an
if-and-only-if for the difference of sample means.

### Instantiated at our numbers

$n_A = 1908$, $n_B = 136$ ($p = 0.0665$), $\sigma_B/\sigma_A = 1.2278$:

| quantity | value |
|---|---|
| permutation-null SD ÷ true SD | **0.8375** |
| a "1.96" threshold is really at | 1.641 |
| true two-sided level at a nominal 0.05 | $2\left[1-\Phi(1.96\times0.8375)\right] = $ **0.1007** |

The permutation null is **16% too narrow**, so a test you believe is 5% is really ~10%. That closed
form is reproduced numerically in `test_group_stats.py`'s calibration-test docstring and independently
re-derived here; both give 0.837 and 0.1007.

### The direction matters, and ours is the bad one

The sign of $(\sigma_A^2 - \sigma_B^2)$ decides which way you are wrong:

- **Small group noisier than the big one** (our case: dying cells are heterogeneous — a cell can be
  dead in many ways and alive in essentially one) → permutation null **too narrow** → **false
  positives**. You publish bands that are not there.
- **Small group quieter than the big one** → permutation null **too wide** → **lost power**. You miss
  bands that are there.

Both are errors. Only one of them ends up in a paper.

---

## 3. Unequal sizes *alone* are survivable. Unequal sizes *plus* unequal variance are not

This is the part that is most often got wrong, and getting it wrong leads to the wrong fix.

| group sizes | group variances | permutation test on the mean difference |
|---|---|---|
| balanced ($p=\tfrac12$) | **unequal** | **valid** — the $p=\tfrac12$ factor kills the error |
| **imbalanced** | equal | **valid** — the $\sigma_A^2=\sigma_B^2$ factor kills the error |
| **imbalanced** | **unequal** | **INVALID** — this is us |

Why the distinction is not pedantry — each wrong diagnosis buys a different wrong fix:

- *"The problem is the imbalance."* → Subsample the live group down to 136 to balance it. This throws
  away **93% of the data** and all the power that came with it, to fix something a change of statistic
  fixes for free.
- *"The problem is the unequal variance."* → Reach for a variance-stabilising transform, or a
  homogeneity-of-variance pre-test. Transforming changes what "difference in mean intensity" means,
  and pre-testing for variance equality then conditioning on the result is a known way to *break* the
  error rate of the second test.
- *"The problem is the two together, and the statistic is the thing that is wrong."* → Studentize.
  Costs no cells, changes no units of the reported effect, and is what the theory actually says.

And note that neither factor is fixable by better experimental design here. The dead fraction is
whatever the biology gives us on the day; and unequal spread between live and dead populations is not
a nuisance to be engineered away, it is a real biological feature of the comparison. **We are
permanently in the failure regime.** That is why this is a structural decision about the pipeline and
not a one-off correction to one figure.

---

## 4. What studentizing does

For each wavenumber $j$ independently, the statistic the test is built on changed from a difference
to a ratio:

$$t_j \;=\; \frac{\bar x_{B,j} - \bar x_{A,j}}{\sqrt{\dfrac{s^2_{B,j}}{n_B} + \dfrac{s^2_{A,j}}{n_A}}}$$

Every term, in words:

| term | what it is |
|---|---|
| $j$ | the wavenumber index. The test runs once per wavenumber (~668 of them after the 370–3100 cm⁻¹ crop). |
| $\bar x_{B,j}$, $\bar x_{A,j}$ | the mean intensity at wavenumber $j$ in group B and in group A. |
| $\bar x_{B,j} - \bar x_{A,j}$ | the **effect** — the raw difference in average intensity, in native units. This is `delta`, and it is still what the app reports and plots. |
| $s^2_{A,j}$, $s^2_{B,j}$ | the **within-group** sample variances at wavenumber $j$, each computed from its own group with $\text{ddof}=1$ (divide by $n-1$, the unbiased estimator). |
| $s^2_{B,j}/n_B + s^2_{A,j}/n_A$ | the squared **standard error** of that difference. Each group contributes *its own* variance divided by *its own* size. Nothing is pooled — that is what makes it a Welch (Behrens–Fisher) standard error rather than a Student one. |
| the square root | turns it into a standard error, so $t_j$ reads as "how many standard errors is this difference". |

The two ddof-1 variances are exactly the $S_X^2, S_Y^2$ of Chung & Romano's Example 2.1 (Continued),
and they match the unbiased variance this module already uses for Cohen's *d*, so one convention runs
through the file.

**Why this fixes it.** Go back to §2. The mean difference has a variance that depends on
$\sigma_A, \sigma_B, p$ — which is why the shuffled version and the real version can disagree.
Dividing by an estimate of *that same variance*, computed from whatever sample is in front of you,
cancels the dependence: $t$ has (asymptotically) a standard normal distribution **no matter what**
$\sigma_A, \sigma_B, p$ are. A statistic with that property is called **pivotal**, and "use a
statistic that is asymptotically pivotal" is precisely the guiding principle Chung & Romano state in
their conclusion. Because the yardstick now travels with the data, the shuffled statistic and the real
statistic are on the same scale *by construction*.

**Two things studentizing does not cost us.**

1. **Exactness under the strict null is retained.** If the two groups really are drawn from the same
   distribution, the permutation test on $t$ is still *exactly* level $\alpha$ in finite samples — not
   just asymptotically. This is the specific advantage of the permutation route over a bootstrap or a
   parametric Welch test, and it is the headline claim of Chung & Romano's title ("exact **and**
   asymptotically robust").

   Two qualifications, because that sentence is easy to over-read as covering the coloured dots on
   screen, and it does not:

   - **Which null.** Exactness holds under the *complete* (global) null — every wavenumber's two
     distributions identical. What the panel reports is per-wavenumber significance *while real
     effects are present at other wavenumbers*. That is **strong** FWER control, and for maxT it
     rests on **subset pivotality** (Westfall & Young 1993, pp. 42–43), which is an assumption about
     the problem, not a theorem. §7a's strong-FWER measurement is one simulation configuration
     supporting it, not a proof of it.
   - **Which quantity.** The exactly-level-$\alpha$ object is `p_raw`, whose $(k+1)/(N+1)$ form is
     the textbook exact randomization p-value. The FWER decision the dots are drawn from is
     `abs(t) > np.quantile(null_max, 1-alpha)` — a linearly interpolated empirical quantile, with
     the observed maximum not included in the null, and a strict `>`. That is an **approximate**
     randomization threshold: accurate to $O(1/\sqrt N)$ at $N=5000$ and measured against §6's
     reference, but not exact in the finite-sample sense above.

   Neither qualification weakens the case for studentizing — both apply identically to the old
   statistic. They are here so the word "exact" is not quoted further than it reaches.
2. **The reported effect size is unchanged.** `delta` is still $\bar x_B - \bar x_A$ in native units,
   with its Cohen's *d* and its optional bootstrap CI. The two roles are now cleanly separated:
   **`delta` answers "how big", `t_stat` answers "how sure".** The result field carrying the FWER
   threshold was renamed `fwer_threshold` → `fwer_threshold_t` so that a unitless threshold can never
   silently be drawn on a native-unit axis.

### Studentizing is also what makes our multiple-comparison correction legitimate

This is a second, independent reason, and it is easy to miss.

Across ~668 wavenumbers we control the family-wise error with the **max-statistic** procedure of
Westfall & Young (1993): within each relabelling, take the largest statistic over *all* wavenumbers,
and use the 95th percentile of those maxima as a single threshold for every wavenumber.

A maximum over channels is only a fair contest if the channels are on the same scale. On raw counts
they are not — the CH-stretch band near 2936 cm⁻¹ and the phosphate band near 1093 cm⁻¹ are
numerically enormous compared with the quiet fingerprint region. So the maximum was essentially always
one of those two bands, and the threshold they set was then imposed on every quiet wavenumber, which
could never clear it. Westfall & Young (1993, p. 50) state the requirement directly: when the
per-hypothesis statistics are not identically distributed they do not contribute equally to the maxT
adjustment, producing *unbalanced* adjustments (see also Ge, Dudoit & Speed 2003, §3.1 point 5).

Studentizing puts all ~668 channels on a common, unitless scale, which is the condition under which
maxT is balanced. So the change repairs the *per-wavenumber calibration* and the *multiplicity
correction* at the same time, for the same reason.

---

## 5. Why the permutation null must recompute the variances on every relabelling

There is an obvious-looking shortcut: compute the denominator once from the observed data, then only
reshuffle the numerator. It would remove the measured **2.39×** slowdown at a stroke.

**It does not work, and the way it fails is instructive.**

For a **single wavenumber**, freezing the denominator makes it a positive constant. Dividing every
permuted difference by the same constant is a monotone rescaling, so it preserves *ranks* — and a
permutation p-value is a rank. The p-value comes back **bit-identical to the unstudentized test**. You
have not fixed anything; you have relabelled the old, miscalibrated test as a *t*.

For the **max-statistic threshold** across wavenumbers it is worse than a no-op, because it is not
obviously a no-op. Dividing each channel by its own frozen constant *does* rescale the channels
relative to one another, so the maximum genuinely spreads out and the multiplicity symptom appears to
improve — but each channel's own null is still exactly the wrong width, so the calibration failure
survives underneath. Measured in the repository's CI-sized calibration simulation: freezing the
observed variances gives **FWER 0.12**, essentially the unfixed rate.

The theoretical reason is that Chung & Romano's Theorem 2.2 requires the variance estimator to be
*consistent under the permutation distribution* — the denominator must be a function of the **permuted
sample**. A frozen denominator is a function of the *original* labelling, so under relabelling the
ratio is no longer pivotal and the theorem does not apply.

So: **every relabelling recomputes both means and both variances**, and the observed denominator is
never reused. This is verified by mutation, not by inspection — reverting to a frozen denominator
turns the test suite red at `assert 2.1264 == 2.5216` and at `studentized FWER 0.12`.

### The one thing that is legitimately frozen

Two numerical guards *are* computed once, from **label-blind** quantities, and applied identically to
the observed statistic and to every permuted one — which is what keeps the null exchangeable:

- a floor on the squared standard error at $10^{-12}\times$ the median pooled variance $\times(1/n_A+1/n_B)$,
  purely to stop an underflowed denominator producing NaN (one NaN in `max|t|` blanks the entire FWER
  mask);
- a separate detector for wavenumbers with **exactly zero** within-group variance in either group,
  which are untestable and are excluded from the statistic, the null, and both masks.

The second is not redundant with the first: a floor bounds the *denominator*, not the *statistic*, so
a band that is constant within each group but differs between them still studentizes to a floored
$|t|\approx10^6$ and would be a guaranteed false positive. Both guards are proven inert on real
spectra (`test_studentized_guards_are_inert_on_real_shaped_data`).

---

## 6. The calibration reference: what a measured 0.05 should be compared against

When you measure a test's true error rate by simulation, the measurement is not the design level.
Three things sit between them — and only one of them can push a measurement *above* nominal:

1. **Monte-Carlo error in the outer loop.** With $R$ replicates, the measured rejection rate has
   standard error $\approx\sqrt{0.05\times0.95/R}$. At $R=2000$ that is 0.0049 — so ±0.010 at two SEs,
   in *either* direction. This is the only one of the three that can put a measurement above 0.05.
2. **Discreteness of the permutation p-value**, and 3. **the max-statistic threshold being a sampled
   order statistic**, both act in the **conservative** direction, and both are negligible at
   $N=5000$: the largest achievable level not exceeding 0.05 is $250/5001 = 0.049990$, a 0.02%
   shortfall. They are recorded for completeness. **They cannot account for a measurement above
   nominal**, so they are not available as an explanation for one.

None of these are bugs. They are properties of *running a permutation test at finite $N$ and finite
$R$*, and they apply to any statistic you plug in.

So the honest reference point is not a bare 0.05 but a **measured calibration reference**: the
rejection rate the *identical machinery* produces when exchangeability holds **exactly** — same $N$
permutations, same $\alpha$, same max-statistic rule, same number of replicates, but on data where
the two groups genuinely come from one distribution so that the test is exact by construction.
Whatever comes back is pure procedure-plus-Monte-Carlo.

**Measured reference levels: 0.051 (raw arm), 0.053 (preprocessed arm). Monte-Carlo SE ≈ 0.005.**

Read those first: at 0.2 and 0.6 SE from 0.050, both are **statistically indistinguishable from the
nominal 0.05**, which is exactly what "exact by construction" should give. An independent
re-measurement of the same code (200 vs 40 cells, 6 wavenumbers, 500 permutations, $R=800$, exact
exchangeability) returned max-stat FWER **0.0450 ± 0.0077**, agreeing. There is no structural excess
here.

This changes how the results in §7 read, in both directions:

- The studentized test's **0.044** is not evidence that the new test is *conservative* — it is within
  one Monte-Carlo SE of nominal, i.e. neither liberal nor conservative.
- The old test's **0.108** is **2.1× the same reference on the same machinery**, far outside anything
  Monte-Carlo error at this $R$ can produce. There is nowhere left to attribute it except the
  statistic.

> **This is a reference, not a floor.** An earlier draft of this document called 0.051/0.053 a
> "control floor". That was wrong twice over: a *floor* implies a lower bound the procedure cannot
> beat, which would license any future measurement in [0.05, 0.053] as "at the floor"; and the two
> mechanisms offered to justify a floor (items 2 and 3 above) are both **conservative**, so they
> could never have produced a number *above* 0.05 in the first place. A future measurement materially
> above 0.05 on this harness is a **defect to investigate**, not a procedural cost to absorb.

---

## 7. Measured before and after

### 7a. Calibration — design properties (no reconstruction caveat; see §8)

Family-wise error rate at nominal $\alpha=0.05$, measured under a true null on the two co-primary arms:

| arm | old: difference of means | new: studentized $|t|$ | calibration reference (§6) |
|---|---|---|---|
| raw | **0.108** | **0.044** | 0.051 |
| preprocessed | **0.061** | **0.049** | 0.053 |

H0-true simulation at the *real* group sizes (1908 vs 136) and the *real* SD ratio (1.2278), with
every wavenumber null — only the sizes and the variance ratio are taken from the data:

| statistic | 1 wavenumber (2000 reps × 500 perms) | 8 independent wavenumbers (600 reps × 500 perms) |
|---|---|---|
| difference of means | **0.1050** | **0.1617** |
| studentized (Welch) | **0.0575** | **0.0483** |

The one-wavenumber column is the regime real Raman data occupies, because ~668 strongly correlated
wavenumbers behave like a small number of independent ones and the family-wise rate collapses toward
the per-test rate. It agrees with the closed form derived in §2 (0.1007) to within Monte-Carlo error.
A CI-sized version of this simulation is pinned as a test
(`test_studentized_fwer_is_near_nominal_where_the_mean_difference_is_liberal`, measuring 0.113 vs
0.040), so the claim is re-checked on every run of the suite.

**Strong FWER** — the regime that actually applies, because real effects are present at *many*
wavenumbers at once rather than none. How many is not known: 616 of 668 came back significant under
$|t|$ on the real data, but that is a Class B count (§8) and an estimate of *discoveries*, not of
true non-nulls. The simulation below therefore does not try to match it — it injects effects at
**234 of 668 wavenumbers (35%)** and measures the error rate among the remaining **434 true nulls**:

| statistic | error rate among true nulls |
|---|---|
| difference of means | **0.0000** — structurally degenerate: the loud bands set a threshold no quiet null could ever cross, so the entire error budget was spent nowhere |
| studentized $|t|$ | **0.0467** |

A test scoring 0.0000 is not a good test. It means the procedure had stopped discriminating.

### 7b. Effect on the real spectra — *carries the reconstruction caveat of §8*

Where the per-permutation maximum lands, over the 668 tested wavenumbers:

| statistic | wavenumbers ever attaining the max |
|---|---|
| $\max_j|\delta_j|$ (old) | **~92 of 668** — concentrated on CH-stretch ~2936 cm⁻¹ and phosphate ~1093 cm⁻¹ |
| $\max_j|t_j|$ (new) | **~473–490 of 668** |

And what that does to the threshold and the counts:

| statistic | threshold | significant |
|---|---|---|
| $|\delta|$ (old) | **30.67 counts** — which even the loudest genuine band (**26.40**) fails | **0 of 668** |
| $|t|$ (new) | **2.72** | **616 of 668** |

Read these two rows together with §6. The old test was **anti-conservative in aggregate** (0.108) and
**structurally blind in the quiet fingerprint region** at the same time. Those are not in tension:
its single unnormalised threshold was the loud bands' bar, imposed on everything. The extra
significant wavenumbers under $|t|$ are therefore **power that was structurally unavailable**,
recovered at a threshold that is now correctly calibrated — not a threshold that was relaxed.

**"Zero previously-significant wavenumbers were lost"** — true on this run, but note that it is
*trivially* true, because the old count was 0. The substantive no-loss check is the one recorded in
the notebook entry for the same day, where the raw arm went 599 → 617 and the preprocessed arm 77 →
235 with no wavenumber lost. Those two records are from **different runs** — see §8.

---

## 8. Provenance: which numbers you can lean on

The numbers above fall into two classes, and they are not equally solid.

### Class A — design properties. Safe.

Everything in **§7a**, plus the closed form in §2.

These come from H0-true resampling and simulation, in which the labels are **assigned at random by
construction**. The only real inputs are (i) the group *sizes* and (ii) the variance structure of real
spectra. Which particular cell is Dead and which is Live is irrelevant to them — under a true null the
labels are arbitrary by definition, which is the whole point of the exercise. So no question about how
the groups were identified can touch these figures. They are reproducible today from the code alone,
and one of them is pinned in a CI test.

### Class B — real-data counts. Indicative, not yet publication-grade.

Everything in **§7b**: the significant-wavenumber counts (0 and 616 of 668), the thresholds (30.67,
26.40, 2.72), and the max-location spread (~92 → ~473–490).

These depend on *which cells are Dead*. **The session bundle does not persist the named Dead/Live
group map** — it persists the fluorescence gate that was used to create it. The split behind these
numbers was therefore **reconstructed by re-applying the stored FL gate**. If the gate threshold moved
after the groups were named, or the groups were hand-edited, or cells were excluded between naming and
saving, the reconstructed split is not identical to the one that produced the original figures.

**This is not hypothetical.** Two runs in this repository's own record report the large group at
different sizes against the same 136:

| record | large group | total |
|---|---|---|
| calibration simulation, pinned in `test_group_stats.py` and the notebook entry | **1908** | 2044 |
| the reconstructed split behind §7b | **1914** | 2050 |

Six cells. Small enough not to move any conclusion (the imbalance is ~14:1 either way and every
statement above is scale-free in it), but it is direct evidence that the split is being *re-derived*
rather than *read*, and different derivations do not land in the same place. The §7b counts are
additionally sensitive to whether the same-day point-level cosmic-ray exclusion was applied to the raw
arm, which is what separates the "0 of 668" figure here from the "599 of 668" figure in the notebook.
I have not been able to reconcile them from this worktree, which tracks code only.

**What follows.**

- The *direction, mechanism and magnitude* of the calibration failure and its repair rest entirely on
  Class A and on the synthetic loud-channel demonstration. Those are safe to state in a paper.
- The *specific counts and thresholds* in §7b are indicative. **Re-measure them from a single pinned
  pipeline, on one explicitly recorded split, before they go into a figure or a methods section.**
- **Recommended fix, not yet made:** persist the named group map in the session bundle alongside the
  gate, so that a reported count is reproducible from the artefact rather than reconstructed from a
  rule. Until then, any real-data count should be reported with the split's *n* stated next to it.

---

## 9. What we did *not* change, and why

- **The paired nuclear-vs-cytoplasm test.** Its exchangeability structure is sign-flipping within a
  cell, not relabelling between groups; the imbalance argument above does not apply to it.
- **The equivalence (TOST) templates.** Their margin is pre-registered in *raw units*. Switching to a
  unitless statistic would silently redefine the margin.
- **The Spearman correlation template.** Not a two-group comparison.
- **The corrections themselves.** Max-statistic FWER and permutation-FDR were always the right
  dependence-agnostic choices under L2 normalisation, whose $\sum x^2 = 1$ constraint breaks
  Benjamini–Hochberg's PRDS assumption. The defect was never in the correction — it was in the
  statistic being permuted.

A group of **exactly one cell** has no within-group variance, so a Welch statistic is undefined and
every wavenumber comes back untestable, with nothing significant. That is the honest answer, and it is
visible to the caller in `degenerate_wn` rather than silent. The old mean-difference test would
cheerfully have reported significance there.

---

## 10. Cost

The permutation loop now computes both group variances per relabelling: **2.39× slower** on
real-shaped data (2044 × 668: 0.19 s → 0.44 s per 50 permutations; ~19 s → ~44 s at the app's default
$N=5000$, per arm). It runs on a worker thread, so it is a longer wait, not a frozen UI. Accepted —
25 seconds is not a reason to keep a test that rejects at twice its stated rate.

---

## 11. References

All three primary references below were checked against the publisher record and, for Chung & Romano,
against the paper text itself; the specific claims attributed to each are the claims those sources
actually make.

**[1] Chung, E. & Romano, J. P. (2013).** *Exact and asymptotically robust permutation tests.*
The Annals of Statistics **41**(2), 484–507. DOI [10.1214/13-AOS1090](https://doi.org/10.1214/13-AOS1090).
Preprint: [arXiv:1304.5939](https://arxiv.org/abs/1304.5939).
→ **Establishes the condition in §2 as an if-and-only-if.** Example 2.1 ("Difference of means") states
that, under the null of equal means, the permutation distribution's asymptotic variance equals the
true sampling variance *if and only if* $p=\frac12$ or $\sigma^2(P)=\sigma^2(Q)$, where $p$ is the
limiting size fraction of one group. Theorem 2.2 and Example 2.1 (Continued) then establish that the
permutation test on the **studentized** statistic attains asymptotic level $\alpha$ when the
distributions differ, while *retaining exact level $\alpha$ in finite samples* when they do not. Their
Conclusion states the general principle: use a statistic that is asymptotically pivotal. The
studentized form given in Example 2.1 (Continued) is exactly the statistic in §4, with $\text{ddof}=1$
variances.

**[2] Janssen, A. (1997).** *Studentized permutation tests for non-i.i.d. hypotheses and the
generalized Behrens–Fisher problem.* Statistics & Probability Letters **36**(1), 9–21.
DOI [10.1016/S0167-7152(97)00043-6](https://doi.org/10.1016/S0167-7152(97)00043-6).
→ **The original result, and the direct source for our statistic.** Shows that permutation tests based
on studentized statistics remain asymptotically exact of size $\alpha$ under extended, non-i.i.d.
nulls, and applies this to the generalized two-sample Behrens–Fisher problem — testing equality of
means under heterogeneous, non-parametric error distributions. What it proposes is, in its own terms, a
**permutation version of the Welch test**, extending Pitman's two-sample permutation test. That is
precisely what `permutation_test` computes. Chung & Romano attribute exactly this result to Janssen in
Example 2.1 (Continued), citing it as their reference [9].

**[3] Westfall, P. H. & Young, S. S. (1993).** *Resampling-Based Multiple Testing: Examples and
Methods for p-Value Adjustment.* Wiley, New York. ISBN 0-471-55761-7.
→ **The multiplicity correction used here.** Defines the resampling max-statistic ("maxT") and
minimum-p-value ("minP") adjusted p-values, and establishes **strong** FWER control under arbitrary
dependence given the *subset pivotality* condition (p. 42). Page 50 gives the balance requirement
relied on in §4: when the per-hypothesis statistics are not identically distributed, they do not
contribute equally to the maxT adjustment.

> **Correction to a claim that has circulated in this project's internal notes.** It has been stated
> that maxT is "*defined* on studentized statistics, precisely so one high-variance channel cannot set
> the threshold for every other". That overstates it. Westfall & Young define maxT on **arbitrary**
> test statistics — minP is their scale-invariant alternative — and maxT does not stop being a valid
> *weak* FWER procedure on unstudentized statistics. The accurate statement is the one used in §4:
> maxT is **balanced only when the per-hypothesis statistics are identically distributed**; when they
> are not, the largest-scale channels dominate the maximum and the adjustment becomes unbalanced.
> Studentizing is what makes our ~668 Raman channels approximately identically distributed, and hence
> what makes maxT the appropriate choice *here*. The distinction matters because the real reason to
> studentize is [1] and [2] (calibration); the maxT balance benefit in §4 is a genuine second reason,
> but it is a consequence of the change, not its justification.

**[4] Ge, Y., Dudoit, S. & Speed, T. P. (2003).** *Resampling-based multiple testing for microarray
data analysis.* TEST **12**(1), 1–77. DOI [10.1007/BF02595811](https://doi.org/10.1007/BF02595811).
*(supporting)*
→ States the maxT balance point explicitly (§3.1, point 5): maxT adjusted p-values equal minP adjusted
p-values when the test statistics are identically distributed; when they are not — their example is
*t*-statistics with differing degrees of freedom — not all tests contribute equally to the maxT
adjustment, which "can lead to unbalanced adjustments", citing Beran (1988) and Westfall & Young
(1993, p. 50). This is the published statement of the mechanism behind our measured concentration of
$\max|\delta|$ onto ~92 of 668 wavenumbers.

**[5] Beran, R. (1988).** *Balanced simultaneous confidence sets.* Journal of the American Statistical
Association **83**(403), 679–686. *(supporting)*
→ The origin of the "balance" criterion for simultaneous procedures that [4] and [3, p. 50] invoke.

**[6] Benjamini, Y. & Hochberg, Y. (1995).** *Controlling the false discovery rate.* JRSS-B **57**(1),
289–300. *(context only)*
→ Cited here only to record why it is **not** used directly: its control proof needs independence or
PRDS, which L2 normalisation's $\sum x^2 = 1$ constraint breaks. The FDR reported by this pipeline is a
permutation-FDR computed from the same null, not BH.

---

## 12. How to check any of this yourself

```
python -m pytest src/raman/analysis/test_group_stats.py -q
```

The relevant tests, and what each pins:

| test | pins |
|---|---|
| `test_t_stat_is_the_welch_statistic_and_delta_keeps_native_units` | the formula in §4, against an independent implementation, with deliberately distinct per-band scales so a `delta`/`t` mix-up cannot pass on equal values |
| `test_inference_derives_from_the_t_null_not_the_delta_null` | that `p_raw`, `fwer_sig` and `fwer_threshold_t` come from the max-$|t|$ null |
| `test_studentized_fwer_is_near_nominal_where_the_mean_difference_is_liberal` | the §7a calibration, CI-sized (0.113 vs 0.040); the full-size runs are recorded in its docstring |
| `test_se2_floor_keeps_the_statistic_finite_and_bounded` | the first guard in §5 |
| `test_degenerate_column_is_untestable_not_significant` | the second guard in §5 |
| `test_studentized_guards_are_inert_on_real_shaped_data` | that neither guard fires on real spectra |
| `test_fwer_threshold_old_name_is_refused_on_a_studentized_result` | that the renamed threshold field cannot be read under its old name |

Each production change behind this document was **mutation-verified separately** — one revert at a
time, with the exact failing message recorded in the notebook entry — because a green suite can
certify a wrong fix.
