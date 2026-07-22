"""substrate.py — a substrate-VARIANCE projection, its measured reference, and its policy identity.

.. warning::

   **THIS DOES NOT REMOVE THE SUBSTRATE. It removes the substrate's dominant linear DIRECTION.**
   Adversarial review, 2026-07-22, re-run on session 23 — read this before quoting any number here.

   The acceptance test was a **linear ridge** probing for the glass amplitude, and the correction is
   a **linear rank-1 projection**. Removing a linear direction makes that direction linearly
   unreadable: the test is defeated *by construction*, and it measures the probe rather than the
   representation. Swap in the model class that actually produces this project's headline ML numbers
   (HistGradientBoosting), identical folds, out-of-fold, target = RAW h(1097):

   =============================  ============  ==============
   probe                          shipped L2    corrected
   =============================  ============  ==============
   linear ridge (what is tested)  +0.924        -0.104
   **HGB, identical folds**       **+0.937**    **+0.755**
   =============================  ============  ==============

   The glass amplitude remains recoverable at **6.5x the geometry floor (0.116) and 81% of the
   shipped arm's level**, by the exact estimator used for the live/dead result. Seeds 1234/7 give
   +0.755/+0.769; permuted-label null -0.021; h(570) +0.775; raw h(CH) alone only +0.163, so it is
   not cell amount. **Deleting the substrate windows from the corrected arm and renormalising still
   gives +0.756** — the leak is spread across every remaining channel, which is exactly the failure
   mode that killed window exclusion.

   Two further corrections to how this was reported:

   * **Recoverability is |rho|.** The honest fold-refit figure is **|rho| = 0.308** against a 0.116
     floor (2.6x), not the "-0.103 / -0.281" quoted from a signed correlation.
   * **The residual 1097 band is NOT cell.** Corrected pooled mean FWHM **121.4** against the
     measured blank carried through the same stages at **121.0** and the shipped arm at 117.0 — the
     residual is *wider* than before correction and equal to the substrate's own width, while PO2- is
     ~20-30 cm-1. A least-squares fit of the measured glass shape to the corrected mean over
     1000-1200 gives **R^2 = 0.993**.

   **Consequences.** This arm is OFF BY DEFAULT and must stay so. Do not re-run headline results
   under it and call them substrate-free. It is honestly described as *a projection that removes the
   substrate's leading variance direction* — useful, and not the thing the name suggests.

WHY THIS EXISTS
---------------
Every cell spectrum in this project is *cell + coverslip glass*. That is measured, not inferred:
the dominant band at ~1097 cm-1 has FWHM 117 against a 13.8 cm-1 instrument response, and two
independently measured substrates agree on it (645 off-cell area-scan pixels from 2026-05-26, and
5 clean ``blank_*`` columns acquired 2026-06-02). See
``docs/evidence/substrate-2026-07-21/{README,MEASURED-BLANK}.md``.

The pipeline then L2-normalises, and that is what turns a shared additive offset into science:
the 1050-1150 window is 22 of 668 channels but carries a median 32.3% of the squared norm (both
broad bands together 74.3%; amide I 0.09%). Consequences, all measured on session 23:

* **L2 manufactures group differences.** Raw h(1097) between the FL groups differs at p = 0.613 —
  no difference at all — and after L2 at p = 2.6e-09. CH / 1450 / amide I move +0.26...+0.28 while
  1097 / 570 move -0.27...-0.31: one dilution axis, not chemistry.
* **PC1 IS the contamination.** Spearman(PC1, raw h(CH)/h(1097)) = +0.976.
* **Phenylalanine 1004 is present but buried** — recovered at 1004.16 cm-1 once the broad
  component is cancelled, undetectable (44/2051 against a 42/2051 null) as processed.

WHAT THIS MODULE IMPLEMENTS
---------------------------
The corrected representation is: *fit the substrate direction WITHIN the session as the first
principal component of the substrate windows (470-680 and 1000-1200 cm-1), extended over the full
axis; subtract each spectrum's projection onto it; then L2-normalise.*

Measured against the alternatives on 2,045 cells (glass-recovery rho, in-fold ridge, floor 0.116):

===========================================  ======  ===================================
arm                                          T1 rho  verdict
===========================================  ======  ===================================
shipped L2                                    1.000  the contamination is fully readable
naive window exclusion + L2                   0.948  reproduces the trap exactly
WIDE window exclusion + L2                    0.910  deletes Phe 1004 AND still fails
measured-blank subtraction + L2               0.929  right idea, wrong-day SHAPE
**session rank-1 projection + L2**            **0.456**  this module
===========================================  ======  ===================================

Region exclusion is *structurally* incapable of working: L2 divides every surviving channel by a
glass-dominated norm and puts the glass fraction straight back into all of them. Endmember
subtraction on a blank acquired on another day fails on shape transfer — cos(blank, this session's
substrate direction) = 0.980, and that 2% leaves a mis-fit residual proportional to the glass
amplitude.

WHY THE MEASURED REFERENCE IS STILL REQUIRED
--------------------------------------------
The direction is fitted in-session, but a fitted direction is only a *number*; the measured
substrate is what makes it a substrate direction. The reference is load-bearing twice:

1. **Sign.** A principal component has no intrinsic sign. Oriented against a measured substrate,
   the projection subtracts; oriented the other way it would ADD glass, silently.
2. **Identification.** The fit is gated on cos(direction, measured substrate) >= 0.90. On real
   data three independent constructions of the direction (fitted to h1097, to h569, and to nothing
   at all) agree to cosine 0.99859-0.99992 and all three match the measured substrates at
   0.980-0.987 — so the gate passes on a real well and fails on a cohort whose leading
   substrate-window variance is something else.

If no measured substrate is available the arm is **unavailable**, never approximated: without a
reference there is nothing to distinguish "the glass direction" from "PC1 of whatever varies most".

The two references shipped here were both acquired on days OTHER than the sessions they will be
applied to, which is a real limitation and the reason the reference only orients and gates the fit
rather than being subtracted (a fixed-shape subtraction of a wrong-day blank leaves a residual
proportional to the glass amplitude — measured, glass recovery 0.929 against the shipped 1.000,
i.e. essentially no improvement). The strictly better source is a session's OWN acquired blanks:
``imaging.background.mean_blank_spectrum`` already derives them, and the moment a session carries
blanks that should become a resolvable reference id here. No session does today (blanks were
acquired exactly once, 2026-06-02, and never merged into the analysis path).

WHAT IT COSTS, HONESTLY
-----------------------
* ~20% of the fitted direction is not substrate. ``E - (E.g)g`` has norm 0.198 and is 87.4% CH
  energy, because glass and cell anti-correlate (rho(a, hCH) = -0.333), so the axis of glass
  variation is partly a cell-amount axis. Measured cost: ML rho 0.419 vs 0.430 (CIs overlap).
* It does not reach the floor: glass recovery 0.253 (honest, direction refitted inside every
  training fold) against a 0.116 geometry floor. No arm tested does.
* A residual manufactured 1097 group difference survives (rank-biserial -0.16 against a raw
  -0.026), because a mean-centred direction removes variance, not the common mode.

The remaining band at 1097 after correction is *cell*, not glass: its per-cell height correlates
+0.016 with the glass amplitude, +0.674 with h(CH) and +0.802 with h(1450) — the inverse of the
raw band's signature (+0.975 / -0.239 / +0.131).

This module is pure (numpy only, no Qt, no app state). ``imaging.preprocess`` applies it as a
pipeline stage between denoise and normalize; ``analysis.build_recipe`` folds its policy token
into the build signature so a corrected art can never be mistaken for a legacy one.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass

import numpy as np

# Identifier of the correction POLICY implemented here. It rides in the preprocessor's params, in
# every saved result's provenance stamp, and (via BuildRecipe) in the art's staleness signature.
# BUMP IT whenever the CONSTRUCTION changes shape — a different window set, a different rank, a
# different normaliser order. The reference identity is carried separately (see `token`).
SUBSTRATE_POLICY_ID = "substrate-pc1-projection-v1"

# The windows the direction is fitted in. Both measured substrate bands, generously bracketed:
# 1097 has FWHM 117 and 569 has FWHM 93, so these hold the bands plus their wings. They are used
# ONLY to find the direction — the direction is then extended over the FULL axis and the
# projection is applied everywhere, which is exactly why this is not window exclusion.
SUBSTRATE_WINDOWS = ((470.0, 680.0), (1000.0, 1200.0))

# Identification gate: how well the fitted direction must match the measured substrate. Real data
# gives 0.980-0.987 across three independent constructions; 0.90 refuses a cohort whose leading
# substrate-window variance is not the substrate, while leaving generous room for the shape
# difference between acquisitions (the two measured substrates themselves differ in the Si-O-Si
# bending region — see MEASURED-BLANK.md section 4).
MIN_REFERENCE_COSINE = 0.90

# A rank-1 direction is a statement about covariance ACROSS spectra. Below this many it is a
# statement about a handful of rows; refuse rather than fit noise and call it glass.
MIN_FIT_SPECTRA = 25

# Minimum channels inside the substrate windows. A cropped axis that does not cover them cannot
# carry this correction.
MIN_WINDOW_CHANNELS = 8

# The shipped measured substrates. Both live on one wavenumber axis (they agree to 2e-6 cm-1) in
# `docs/evidence/substrate-2026-07-21/measured_substrates.npz`; the provenance of each is written
# up in MEASURED-BLANK.md alongside.
_REFERENCE_RELPATH = os.path.join("docs", "evidence", "substrate-2026-07-21",
                                  "measured_substrates.npz")
REFERENCE_METADATA = {
    "blanks-2026-06-02": dict(
        acquisition="WITEC scan.csv, 2026-06-02 (Third/Fourth Save Session.zip)",
        n_spectra=5,
        notes="mean of the 5 clean blank_* columns of 10 acquired; the other 5 landed on cells "
              "or debris. Selection used the CH region ONLY, never the bands under test. "
              "h(1097) 108.73 +/- 1.41, FWHM 117.2 +/- 1.3; h(CH) -0.46 +/- 0.68."),
    "areascan-offcell-2026-05-26": dict(
        acquisition="area scan huh7_singlecell_5_26_26, 2026-05-26",
        n_spectra=645,
        notes="mean of the 645 raster pixels lying >=8 um from any segmented cell. "
              "h(1097) 139.49 +/- 0.50, FWHM 117.6 +/- 0.2; h(CH) +0.33 +/- 0.20 against "
              "181.86 on-cell. Invariant to registration error 3.5x the registration's own RMS."),
}


class SubstrateUnavailable(RuntimeError):
    """The corrected representation cannot be built. Raised rather than approximated: every
    fallback available here (a nearby blank, a fitted direction with no reference to orient it,
    a window-exclusion stand-in) is measurably worse than the shipped arm at the one thing the
    correction exists to do."""


class RepresentationMismatch(RuntimeError):
    """Two artifacts built under different representations were about to be compared."""


# --------------------------------------------------------------------------- the reference
@dataclass(frozen=True, eq=False)
class SubstrateReference:
    """One MEASURED substrate spectrum, with the acquisition it came from.

    ``eq=False`` deliberately: the fields are arrays, so a generated ``__eq__`` would raise on the
    ambiguous truth value of an array comparison. Identity comparison is what callers want anyway;
    content comparison is what ``digest`` is for.
    """
    reference_id: str
    acquisition: str
    n_spectra: int
    wavenumbers: np.ndarray
    spectrum: np.ndarray
    notes: str = ""

    @property
    def digest(self) -> str:
        """Content fingerprint (16 hex) over the id, the axis and the spectrum. It rides in the
        policy token, so replacing the FILE behind a reference id — a re-derived blank mean, say —
        moves every signature that used it instead of silently redefining the representation."""
        h = hashlib.sha256(self.reference_id.encode())
        for a in (self.wavenumbers, self.spectrum):
            h.update(np.ascontiguousarray(a, dtype=np.float64).tobytes())
        return h.hexdigest()[:16]

    def on_axis(self, wavenumbers) -> np.ndarray:
        """The reference carried onto ``wavenumbers`` by linear interpolation.

        Interpolation, not index alignment. The two axes involved on real data differ by a
        constant -4.0638 cm-1 (two laser constants on one spectrometer setting), which index
        alignment would silently ignore. A 4 cm-1 carry moves a FWHM-117 band by 3% of its width,
        so the choice barely changes the cosine — but it is the physically defensible one, and the
        cosine gate catches the case where it is not.

        ``np.interp`` holds the end values outside the reference's own range, so a target axis
        that extends past it is padded rather than extrapolated. That is the right behaviour for
        the few-channel overhang a laser-constant difference produces; a reference from a
        genuinely different spectrometer setting would be padded over a wide span instead, and
        that case is caught downstream by the cosine gate in ``fit_direction``, not here.
        """
        wn = np.asarray(wavenumbers, dtype=float)
        return np.interp(wn, self.wavenumbers, self.spectrum)


def _reference_npz_path() -> str:
    # src/raman/core/substrate.py -> src/raman/core -> src/raman -> src -> repo root
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))
    return os.path.join(root, _REFERENCE_RELPATH)


def available_references() -> tuple:
    """The reference ids this build can resolve. Empty when the measured-substrate file is absent
    (an installed package without ``docs/``): the arm is then unavailable, which is the point."""
    if not os.path.exists(_reference_npz_path()):
        return ()
    return tuple(sorted(REFERENCE_METADATA))


def load_reference(reference_id: str) -> SubstrateReference:
    """Resolve a shipped measured substrate by id, or refuse."""
    meta = REFERENCE_METADATA.get(str(reference_id))
    path = _reference_npz_path()
    if meta is None:
        raise SubstrateUnavailable(
            f"unknown substrate reference {reference_id!r}; known: "
            f"{', '.join(sorted(REFERENCE_METADATA)) or '(none)'}")
    if not os.path.exists(path):
        raise SubstrateUnavailable(
            f"the measured substrate file {_REFERENCE_RELPATH} is not present in this "
            "installation, so the substrate-corrected representation is unavailable")
    with np.load(path) as z:
        if reference_id not in z.files:
            raise SubstrateUnavailable(
                f"{_REFERENCE_RELPATH} holds no array named {reference_id!r}")
        spectrum = np.asarray(z[reference_id], dtype=float)
        wn = np.asarray(z["wavenumbers"], dtype=float)
    return SubstrateReference(reference_id=str(reference_id), wavenumbers=wn, spectrum=spectrum,
                              acquisition=meta["acquisition"], n_spectra=int(meta["n_spectra"]),
                              notes=meta.get("notes", ""))


# --------------------------------------------------------------------------- the policy
@dataclass(frozen=True, eq=False)
class SubstrateCorrection:
    """The complete, explicit configuration of the correction — everything that changes the
    resulting spectra, so ``token()`` is a complete identity for the representation."""
    reference: SubstrateReference
    windows: tuple = SUBSTRATE_WINDOWS
    min_cosine: float = MIN_REFERENCE_COSINE
    min_spectra: int = MIN_FIT_SPECTRA
    policy_id: str = SUBSTRATE_POLICY_ID

    def token(self) -> str:
        """``<policy>|ref=<id>@<digest>|win=...|cos>=...|n>=...`` — the representation id.

        Both halves matter. The policy id says HOW the direction is built; the reference id and
        digest say WHICH measured substrate oriented and gated it. Substrate shape is not
        perfectly reproducible between acquisitions (the two measured substrates disagree in the
        Si-O-Si bending region), so two runs that differ only in the reference are two different
        representations and must not be pooled.
        """
        wins = ",".join(f"{lo:g}-{hi:g}" for lo, hi in self.windows)
        return (f"{self.policy_id}|ref={self.reference.reference_id}@{self.reference.digest}"
                f"|win={wins}|cos>={self.min_cosine:g}|n>={int(self.min_spectra)}")


def correction_from_config(block):
    """Build the correction from a ``cfg['preprocess']['substrate_correction']`` block, or None.

    Shape::

        substrate_correction:
          enabled: true
          reference: "blanks-2026-06-02"

    Absent / ``enabled: false`` -> ``None`` -> the shipped representation, unchanged. Enabled
    without a resolvable reference -> ``SubstrateUnavailable``: the whole point is that the arm is
    unavailable rather than silently approximated.
    """
    if not block:
        return None
    if not block.get("enabled", False):
        return None
    ref_id = block.get("reference")
    if not ref_id:
        raise SubstrateUnavailable(
            "preprocess.substrate_correction is enabled but names no `reference`; the corrected "
            "representation requires a MEASURED substrate and will not approximate one")
    kw = {}
    if block.get("min_cosine") is not None:
        kw["min_cosine"] = float(block["min_cosine"])
    if block.get("min_spectra") is not None:
        kw["min_spectra"] = int(block["min_spectra"])
    return SubstrateCorrection(reference=load_reference(ref_id), **kw)


# --------------------------------------------------------------------------- the maths
def window_mask(wavenumbers, windows=SUBSTRATE_WINDOWS) -> np.ndarray:
    wn = np.asarray(wavenumbers, dtype=float)
    m = np.zeros(wn.shape, dtype=bool)
    for lo, hi in windows:
        m |= (wn >= float(lo)) & (wn <= float(hi))
    return m


def fit_direction(X, wavenumbers, reference, *, windows=SUBSTRATE_WINDOWS,
                  min_cosine=MIN_REFERENCE_COSINE, min_spectra=MIN_FIT_SPECTRA):
    """THE substrate direction, fitted within one session. Returns ``(direction, diagnostics)``.

    ``X`` is the cohort AFTER baseline removal and denoising and BEFORE normalisation — the stage
    the whole design study calls Z. ``reference`` is a measured substrate carried through the
    identical stages onto the same axis.

    Construction, in three steps, none of which sees a band height, a label, or the reference:

    1. the first principal component of the SUBSTRATE WINDOWS' covariance (mean-centred),
    2. extended over the FULL axis by regressing every channel on that PC score,
    3. unit-normalised.

    Then, and only then, the measured reference is used to orient the sign and to gate the fit.
    Step 2 is what makes this a correction rather than an excision: the direction covers all 668
    channels, so the projection removes the substrate's contribution to the CH region and to
    amide I as well, not only where it is obvious.

    Rank 1 is not a tuning choice. The substrate-window covariance is 98.0% rank-1 on real data,
    and PC2 has 75.7% of its energy in the CH band — it is a CELL direction. Rank 2 and 3 cost
    real signal (ML rho 0.401 and 0.393 against 0.419) and destroy the phenylalanine test.
    """
    X = np.asarray(X, dtype=np.float64)
    wn = np.asarray(wavenumbers, dtype=float)
    if X.ndim != 2 or X.shape[1] != wn.size:
        raise ValueError(f"X {X.shape} does not match a {wn.size}-channel axis")
    if X.shape[0] < int(min_spectra):
        raise SubstrateUnavailable(
            f"a rank-1 substrate direction needs at least {int(min_spectra)} spectra to be "
            f"identifiable; this cohort has {X.shape[0]}")
    mask = window_mask(wn, windows)
    if int(mask.sum()) < MIN_WINDOW_CHANNELS:
        raise SubstrateUnavailable(
            f"the analysis axis covers only {int(mask.sum())} of the substrate windows' channels "
            f"(need {MIN_WINDOW_CHANNELS}); the substrate direction cannot be fitted")

    A = X[:, mask] - X[:, mask].mean(0)
    u, s, _vt = np.linalg.svd(A, full_matrices=False)
    score = u[:, 0]
    Xc = X - X.mean(0)
    E = Xc.T @ score / float(score @ score)
    nrm = float(np.linalg.norm(E))
    if not np.isfinite(nrm) or nrm == 0.0:
        raise SubstrateUnavailable("the fitted substrate direction is degenerate (zero norm)")
    E = E / nrm

    g = np.asarray(reference, dtype=float)
    gn = float(np.linalg.norm(g))
    if not np.isfinite(gn) or gn == 0.0:
        raise SubstrateUnavailable("the measured substrate reference is empty or non-finite")
    g = g / gn
    signed = float(E @ g)
    if signed < 0:                      # a PC has no intrinsic sign; the measurement fixes it
        E = -E
        signed = -signed
    if signed < float(min_cosine):
        raise SubstrateUnavailable(
            f"the fitted substrate direction matches the measured substrate at cosine "
            f"{signed:.3f}, below the {float(min_cosine):.2f} identification gate — the leading "
            "variance in the substrate windows of this cohort is not the substrate")
    var = s ** 2
    diagnostics = {
        "reference_cosine": signed,
        "window_pc1_share": float(var[0] / var.sum()) if var.sum() > 0 else float("nan"),
        "n_spectra": int(X.shape[0]),
        "n_window_channels": int(mask.sum()),
    }
    return E, diagnostics


def project_out(X, direction) -> np.ndarray:
    """Remove each row's component along ``direction`` (a unit vector).

    Applied to the UNCENTRED rows on purpose: the substrate's contribution to a spectrum is its
    own amplitude times the shape, not its deviation from the cohort mean. (The consequence — a
    mean-centred *direction* removes variance but not the common mode — is why a residual
    manufactured 1097 difference survives; see the module docstring.)
    """
    X = np.asarray(X, dtype=np.float64)
    E = np.asarray(direction, dtype=np.float64).reshape(-1)
    return X - np.outer(X @ E, E)


# --------------------------------------------------------------------------- refuse to mix
def representation_id(stamp) -> str:
    """The representation a saved artifact was built under, from its preprocessing stamp.

    ABSENCE MEANS LEGACY. Every result saved before this feature existed carries no such key, and
    must read as the uncorrected representation rather than as "unknown" — that is what keeps old
    artifacts distinguishable instead of merely stale.
    """
    if not stamp:
        return ""
    if isinstance(stamp, str):
        return stamp
    return str((stamp or {}).get("substrate_correction") or "")


def current_representation(cfg) -> str:
    """The representation the app is configured to build right now — ``""`` for the shipped one.

    Loud, not defensive: a config that asks for a correction whose measured substrate cannot be
    resolved raises. Falling back to the shipped representation there would be the single worst
    behaviour available, because every downstream stamp would then say "corrected".
    """
    from raman.imaging.preprocess import preprocessor_from_config
    return preprocessor_from_config(cfg or {}).substrate_policy_token()


def _saved_representation(result) -> str:
    """The representation a persisted analysis result was computed under, from its provenance
    stamp (``params.preprocessing``, written by ``core.provenance.preprocessing_params``)."""
    if not isinstance(result, dict):
        return ""
    return representation_id(((result.get("params") or {}).get("preprocessing")) or {})


def drop_foreign_representation(value, current, *, what, warn=None):
    """Load-time refusal: drop any saved analysis result built under another representation.

    ``value`` is a persisted result (a dict) or a list of them; the return is the same shape with
    foreign entries removed (``None`` / a shorter list). Every refusal is reported through
    ``warn`` (the app passes the logger).

    WHY DROP RATHER THAN RAISE. Refusing the whole session load would make an otherwise valid
    session unopenable the moment the operator changes representation, which is a worse failure
    than losing a re-runnable derived result — and the result IS re-runnable; the spectra it came
    from are still in the session. What must never happen is the middle option: restoring it, so
    that a per-wavenumber delta or significance mask computed under one representation sits in the
    same window as spectra built under another and gets read as comparable. There is deliberately
    no migration path, because there is no arithmetic that converts one into the other.
    """
    if not value:
        return value
    if isinstance(value, list):
        kept = []
        for item in value:
            if _saved_representation(item) == representation_id(current):
                kept.append(item)
            elif warn is not None:
                warn(_refusal_message(what, _saved_representation(item), current))
        return kept
    if _saved_representation(value) == representation_id(current):
        return value
    if warn is not None:
        warn(_refusal_message(what, _saved_representation(value), current))
    return None


def _refusal_message(what, saved, current) -> str:
    return (f"refusing to restore {what}: it was computed under spectral representation "
            f"{saved or '(legacy, uncorrected)'} but this analysis builds "
            f"{representation_id(current) or '(legacy, uncorrected)'}. The two are not "
            "comparable and there is no migration — re-run it under one representation.")


def refuse_if_mixed(saved, current, *, what) -> None:
    """Refuse to let an artifact from one representation be compared with another.

    There is no migration path and there should not be one: the two representations differ in the
    spectra themselves, so a saved per-wavenumber delta, significance mask or embedding computed
    under one is not a measurement of the other. Re-run it.
    """
    a, b = representation_id(saved), representation_id(current)
    if a == b:
        return
    raise RepresentationMismatch(
        f"{what} was built under a different spectral representation and cannot be compared with "
        f"the current one: saved={a or '(legacy, uncorrected)'} vs "
        f"current={b or '(legacy, uncorrected)'}. There is no migration — re-run the analysis "
        "under one representation.")
