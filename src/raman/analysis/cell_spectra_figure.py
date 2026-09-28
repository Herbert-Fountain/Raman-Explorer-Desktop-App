"""cell_spectra_figure.py — the model behind the Cell Spectra Figure: one cell's bright field beside
its measured spectra, stacked in the order they sit along the cell.

Pure: no Qt, no ``pyplot``, no I/O. The Qt panel owns the widgets and the worker; everything that
decides a NUMBER lives here so it can be tested without a display.

Why this module exists rather than the prototype it replaces
-----------------------------------------------------------
The prototype (``cell_and_spectra.py``) subtracted ONE STRAIGHT CHORD through the mean of the first and
last 3 % of the plotted window. The real background under these spectra is not a chord: it is a flat
electronic pedestal (~688 counts on the A5 bundle), a broad coverslip hump at the low-wavenumber end
(the bundle's own mean blank reads 864.4 counts over 430–470 against 736.7 over 1900–2000, so ~128
counts of that hump is substrate and not cell), and a slow curved rise toward the C-H end. A chord
pinned at the two ends of the window cannot follow a curve, so what survives it is the curvature — the
residual dips negative in the middle and climbs back, which is the incline visible between ~1700 and
~2900 cm⁻¹ in the prototype's figure.

Measured, three real cells of the A5 bundle (790 / 994 / 737, 10 measured points each), identical
parameters per cell: the chord leaves a climb of +53.9 / +49.4 / +49.4 counts between the 1900–2000 and
2650–2750 window means, with the worst trace tilting 87 counts per 1000 cm⁻¹ over the band-free
1750–2750. For scale, cell 790's C-H heights run 37.5–269.1 counts and the prototype's own stacking
step is 203.8 counts, so the artefact is half a stacking step and larger than the weakest real trace in
the figure. It is not cosmetic.

:data:`DEFAULT_BASELINE_METHOD` at :data:`DEFAULT_STIFFNESS_EXPONENT` (arPLS, λ = 1e6) flattens that
climb by 130–280x (53.9 → 0.19 counts on cell 790) while keeping 96–98 % of every band's raw height.

Flatness is NOT the only acceptance criterion
---------------------------------------------
asPLS at λ = 1e4 is the flattest baseline measured here and it removes 42–53 % of the C-H band,
inflating the across-trace amplitude ratio the figure exists to show from 4.67 to 26.3 on cell 737. A
stiffness control that reaches 1e4 lets an operator produce a flat, beautiful and WRONG figure. So the
exposed stiffness is floored at :data:`STIFFNESS_EXPONENTS` ``[0]`` (1e5) and asPLS harder at
:data:`ASPLS_MIN_EXPONENT` (1e6) inside :func:`sanitize`.

**The second half of that criterion is** :data:`STRONG_SLOPE_MIN`, **not the amplitude ratio** — the
2026-09-24 review measured that the ratio cannot do the job. It is a ``max/min``, so the weakest trace
sets it, while the pipeline costs each trace a roughly CONSTANT ~2.4 counts of apparent height: over all
97 ten-point cells of the A5 bundle the shipped default moves the ratio by a median 22.6 % (88 of 97
cells past the old 5 % tolerance), and asPLS at λ = 1e3, which leaves the strong traces a quarter of
their band, moves it by +1.0 % on the synthetic fixture. The criterion is now the least-squares slope,
through the origin, of the processed C-H heights on the raw ones over the STRONG half of the traces:
0.961 at the default against 0.833 (asPLS 1e4) and 0.263 (asPLS 1e3). :func:`band_cost_warning` is the
one predicate that reads it, for the panel's live note and the exported caption alike.

**A flatter setting can be the worse figure, and the panel says so.** The exposed floor (arPLS 1e5) is
one spin-box click below the default and reads FLATTER — a median 1.09 counts across the silent region
against 2.27 — while costing the worst trace 55 % of its band against the default's 75 %, with 39 of 97
cells carrying a trace under 50 % against the default's 11. So :meth:`Flatness.note` leads with the
distortion and labels the ratio as description, and the stiffness control's own tooltip says what the
floor costs.

L2 normalisation is off and stays off. It rescales each trace by its own norm, which is most of what
this figure measures: it cuts the amplitude ratio from 7.22 to 4.68 on cell 790 and a third of the
along-axis slope. ``normalize_enabled=False`` is therefore not a default that may be flipped; the
per-trace C-H division remains available as the explicitly labelled
``scale_traces_to_ch`` mode, which re-titles the figure to say the traces are shapes and not amplitudes.

Two crops, and only one of them is the baseline's
-------------------------------------------------
:data:`ANALYSIS_WINDOW` is what the baseline is fitted on and is not exposed. The operator's "crop the
spectra to focus on a region" is a DISPLAY range applied after the fit. Measured on cell 790, refitting
arPLS inside a narrow window instead of restricting the full-window fit to the same channels moves the
baseline by up to 53.96 counts — 61.4 % of the plotted amplitude — and the 1450 band height by −11.42
counts; a 900–1200 crop moves glass 1097 by −57.46 counts. Wiring the display crop into ``crop_range``
would therefore change the data the figure argues about, which is what
``test_display_crop_does_not_change_the_baseline`` exists to prevent.

What the figure no longer shows
-------------------------------
:func:`caption_lines` says it on the figure itself: the pedestal is gone, so zero on the y axis is
"background removed" and no absolute count level can be read off the page; and arPLS absorbs broad
substrate/fluorescence structure along with the rest of the curved background, so the figure can argue
about bands and not about broad background.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("cell_spectra_figure")

#: The window the baseline is FITTED on — the project's analysis crop, not the operator's display crop.
#: 370–3100 cm⁻¹ is 668 channels of the 1024 recorded (see the wavenumber-coverage note in the repo).
ANALYSIS_WINDOW = (370.0, 3100.0)

#: The band-free window the flatness diagnostic is read in. 1900–2200 is the project's clean null
#: window: 1800–2700 reaches into the C-H foot, and a "flat" number measured across a band is not a
#: statement about the baseline.
SILENT_WINDOW = (1900.0, 2200.0)

#: The two band-free windows whose mean difference is the CLIMB — the quantity measured on the
#: prototype (+53.9 counts on cell 790) and on every candidate baseline.
CLIMB_WINDOWS = ((1900.0, 2000.0), (2650.0, 2750.0))

#: The band-free span the worst-trace tilt is fitted over, in cm⁻¹ per 1000 cm⁻¹.
TILT_WINDOW = (1750.0, 2750.0)

#: The C-H stretch peak-search window and its two local flanks, as
#: :func:`raman.analysis.substrate_confound.band_height` wants them. That estimator is a local
#: two-flank height, so it is baseline-INDEPENDENT and can compare a processed trace against the raw
#: one it came from.
CH_BAND = (2884.0, 2984.0)
CH_FLANKS = ((2700.0, 2750.0), (3050.0, 3097.0))

#: The baseline methods ``RamanPreprocessor`` supports. There is no "none" member, which is why the
#: panel's off switch is ``baseline_enabled`` and not a sentinel method string.
BASELINE_METHODS = ("arpls", "airpls", "asls", "aspls", "imodpoly", "modpoly")
#: The methods whose stiffness is a polynomial ORDER rather than a λ.
POLYNOMIAL_METHODS = ("imodpoly", "modpoly")
DEFAULT_BASELINE_METHOD = "arpls"

#: The exponent range the stiffness control may reach, ``λ = 10 ** exponent``. Floored at 5 on purpose:
#: 1e4 inflates cell 737's across-trace C-H ratio by 30 % (4.67 → 6.06) and 1e3 by 5x, because a limp
#: baseline follows the bands themselves.
STIFFNESS_EXPONENTS = (5, 7)
DEFAULT_STIFFNESS_EXPONENT = 6
#: asPLS is floored harder than the rest: at 1e4 it removes 42–53 % of the C-H band.
ASPLS_MIN_EXPONENT = 6

#: The acceptance floor on :attr:`Flatness.strong_height_slope` — the least-squares slope, through the
#: origin, of the processed C-H heights on the raw ones over the STRONG half of the traces (those at or
#: above this cell's median raw height). 1.0 is "the band came through untouched".
#:
#: This replaced an across-trace max/min RATIO tolerance, which could not do the job it was written for
#: (2026-09-24 review). Measured over all 97 ten-point cells of the A5 bundle and over the 20 real
#: spectra in ``docs/reference-data``: the pipeline costs each trace a roughly CONSTANT ~2.4 counts of
#: apparent C-H height rather than a constant fraction, so a max/min ratio measures how small the
#: weakest trace is and not how much band was removed. At the shipped default the ratio moves by a
#: median 22.6 % (88 of 97 cells past a 5 % tolerance) while asPLS at λ = 1e3 — which removes three
#: quarters of even the strong traces' band — moves it by only +1.0 % on the synthetic fixture. The
#: ratio stays on the figure as DESCRIPTION; it is not the criterion.
#:
#: The slope is the criterion because it is set by the traces that have signal. Measured medians:
#: arPLS 1e6 (the default) 0.961, arPLS 1e5 0.946, arPLS 1e7 0.966, airPLS 1e6 0.967, asPLS 1e6 0.945 —
#: against asPLS 1e4 at 0.833 and asPLS 1e3 at 0.263. At this floor 2 of 97 real cells trip the warning
#: under the shipped default (their weakest-but-strong traces really do lose that much, which is a fact
#: about those cells, not about arPLS), 61 of 97 trip it under asPLS 1e4 and 97 of 97 under asPLS 1e3.
STRONG_SLOPE_MIN = 0.85

#: Below this signal-to-noise ratio a trace's C-H band is not a band, and "Scale Each Trace To Its Own
#: C-H Height" turns it into a full-amplitude shape made of noise. 3 sigma, measured against the noise in
#: :data:`SILENT_WINDOW` on the same processed trace. Measured over the 97 ten-point cells of the A5
#: bundle: the WEAKEST trace of a cell has a median C-H SNR of 12.8, a 5th percentile of 2.2 and a minimum
#: of 1.3, and 12 of the 97 cells carry a trace under 3 sigma — where the divisor is 1.4-2.5 counts and the
#: mode multiplies that trace up to 105x more than the strongest one in the same figure. ``assemble``
#: refused the mode only on a NON-POSITIVE height, which never happens: 0 of the 97 were refused.
CH_NORM_MIN_SNR = 3.0

#: Savitzky-Golay polynomial orders offered, as PAIRS. ``savgol_coeffs`` for symmetric smoothing is
#: identical for order 2 and 3 (max difference 4e-16) and for 4 and 5, so a 2-vs-3 control would be a
#: no-op dressed as a choice.
SG_POLYORDERS = (3, 5)

#: How the vertically stacked traces may be ordered along the cell.
ORDER_LONG_AXIS = "long_axis"
ORDER_RADIAL = "radial"
ORDERING_MODES = (ORDER_LONG_AXIS, ORDER_RADIAL)

#: How each ordering names its coordinate on the figure. The radial label states the cohort gradient's
#: coordinate out loud: the −2.5 to −2.8 %/µm within-cell finding is defined against RADIUS from the
#: centroid, while the long axis's sign varies by cell (+1.00 / −0.97 / +2.87 %/µm on the three cells
#: measured), so a reader must be able to see which coordinate a slope is in.
ORDERING_WORDS = {
    ORDER_LONG_AXIS: "distance along the cell's long axis",
    ORDER_RADIAL: ("distance from the cell centroid (the coordinate the cohort's "
                   "−2.5 to −2.8 %/µm gradient is defined in)"),
}

#: Position provenance this figure will draw. See :data:`REFUSED_POSITION_SOURCES` for the one it will
#: not: on A5 an inferred points-per-cell put 194 of 302 cells more than 1 px from the exported point
#: list, up to 176 px (267 µm — outside the cell), while feeding the manifest's RECORDED count made all
#: 2116 points agree to 0.0000 px.
ACCEPTED_POSITION_SOURCES = ("recorded", "exported_point_list", "replayed_with_recorded_count")
REFUSED_POSITION_SOURCES = ("replayed_with_observed_count", "replayed_with_default_count")

#: What the circle around each measured spot is allowed to CLAIM, and what each claim means. The
#: default is the same radius Targeting draws for its error circle — the worst in-sample landmark
#: residual — because two parts of one app must not state two different position accuracies.
CIRCLE_FIT_ACCURACY = "fit_accuracy"
CIRCLE_LASER_SPOT = "laser_spot"
CIRCLE_MARKER_ONLY = "marker_only"
CIRCLE_MEANINGS = (CIRCLE_FIT_ACCURACY, CIRCLE_LASER_SPOT, CIRCLE_MARKER_ONLY)

#: The trace colour maps offered. Viridis is the prototype's and the default.
TRACE_COLORMAPS = ("viridis", "plasma", "cividis", "coolwarm")

#: What may sit in the second box beside the bright field.
SECOND_IMAGES = ("blue_fl", "green_fl", "red_fl", "gradient")

#: The narrowest display window that may be asked for, in cm⁻¹ — below this the axis has no room for a
#: tick and the pooled span it scales the stack by is read off a handful of channels.
MIN_DISPLAY_SPAN = 20.0

#: Annotation-line kinds. The distinction is the prototype's and it is scientific, not decorative: a
#: glass band cannot change chemically, so it is the figure's "this must not move" control.
ANNOTATION_CELL = "cell"
ANNOTATION_SUBSTRATE = "substrate"
ANNOTATION_KINDS = (ANNOTATION_CELL, ANNOTATION_SUBSTRATE)
ANNOTATION_STYLES = ("solid", "dashed")

CELL_MARK_COLOR = "#595959"
SUBSTRATE_MARK_COLOR = "#B03060"
#: The prototype's outline colour. Kept because the operator liked that figure; every colour is editable.
DEFAULT_OUTLINE_COLOR = "#FFB000"


class CellFigureRefusal(ValueError):
    """The figure cannot be drawn from what was supplied, and says why rather than guessing.

    Raised — never swallowed into a blank panel — for an unrecorded points-per-cell, a point with no
    position, or a cell with no measured spectra. Each of those has a wrong-but-plausible answer
    available (replay from an observed count, draw at the cell mean, draw nothing) and the wrong answer
    puts a point outside the cell it is labelled with.
    """


# --------------------------------------------------------------------------------------------------
# Annotation lines
# --------------------------------------------------------------------------------------------------
def default_annotation_lines():
    """The prototype's seven marks — five cell bands and the two glass bands.

    Seeded rather than derived: these are the marks on the figure the operator approved. Every field is
    editable and every line removable, and the panel may attach a citation from
    ``band_interpretation.load_band_assignment_asset`` where the asset has one, but the seeded SET does
    not change with the asset.
    """
    def _mark(wavenumber, label, kind):
        cell = kind == ANNOTATION_CELL
        return {
            "wavenumber": float(wavenumber),
            "label": str(label),
            "kind": kind,
            "color": CELL_MARK_COLOR if cell else SUBSTRATE_MARK_COLOR,
            "thickness": 0.8,
            "opacity": 40,
            "style": "solid" if cell else "dashed",
            "font_pt": 8,
            "show_label": True,
        }
    return [
        _mark(2934, "C-H stretch", ANNOTATION_CELL),
        _mark(2850, "CH₂ stretch", ANNOTATION_CELL),
        _mark(1655, "Amide I", ANNOTATION_CELL),
        _mark(1450, "CH₂ bend", ANNOTATION_CELL),
        _mark(1300, "Amide III", ANNOTATION_CELL),
        _mark(1097, "Glass", ANNOTATION_SUBSTRATE),
        _mark(569, "Glass", ANNOTATION_SUBSTRATE),
    ]


_LINE_FIELDS = {
    # Deliberately NOT clamped to ANALYSIS_WINDOW: a mark at 40 cm-1 must be dropped by
    # `sanitize_annotation_lines`, not slid onto 370 where it would annotate a band it is not.
    "wavenumber": ("float", 0.0, (0.0, 1.0e6)),
    "label": ("text", "", None),
    "kind": ("choice", ANNOTATION_CELL, ANNOTATION_KINDS),
    "color": ("color", CELL_MARK_COLOR, None),
    "thickness": ("float", 0.8, (0.1, 10.0)),
    "opacity": ("int", 40, (0, 100)),
    "style": ("choice", "solid", ANNOTATION_STYLES),
    "font_pt": ("int", 8, (4, 96)),
    "show_label": ("bool", True, None),
}


def sanitize_annotation_lines(lines):
    """Every supplied line coerced onto the record shape, out-of-range numbers clamped, unknown fields
    dropped, and a line whose wavenumber is off the analysis window dropped entirely.

    A dropped line is a line the figure would have drawn outside the data it is annotating. ``None``
    and a non-list both give the seeded set back, because a settings file with the key missing means
    "the defaults", not "no marks".
    """
    if lines is None:
        return default_annotation_lines()
    if not isinstance(lines, (list, tuple)):
        _logger.warning("annotation_lines is %s, not a list; seeding the defaults", type(lines).__name__)
        return default_annotation_lines()
    out = []
    lo, hi = ANALYSIS_WINDOW
    for raw in lines:
        if not isinstance(raw, dict):
            continue
        rec = {}
        for name, (kind, dflt, extra) in _LINE_FIELDS.items():
            rec[name] = _coerce(raw.get(name, dflt), kind, dflt, extra)
        wn = rec["wavenumber"]
        if not (lo <= wn <= hi):
            _logger.warning("dropping an annotation line at %.1f cm-1: outside the analysis window", wn)
            continue
        out.append(rec)
    return out


# --------------------------------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------------------------------
#: ``name -> (kind, default, extra)``. One table, so :func:`default_settings`, :func:`sanitize` and the
#: panel's own house-style test all read the same list of fields instead of three hand-kept copies.
#: ``extra`` is the ``(lo, hi)`` clamp for a number and the allowed tuple for a choice.
#: How the vertical offsets are chosen. ``SPACING_UNIFORM`` is the default and is what the figure
#: should normally be drawn with: equal offsets are what let a reader compare one pair of traces with
#: another, and the rule only ever RAISES the operator's multiple, never lowers it. ``SPACING_PER_GAP``
#: sizes each gap to its own pair — a shorter stack, at the price of a vertical axis whose spacing
#: means something different at every height, which the page then has to say. ``SPACING_TYPED`` draws
#: the multiple exactly as typed, overlaps included, and reports them.
SPACING_UNIFORM = "uniform"
SPACING_PER_GAP = "per_gap"
SPACING_TYPED = "typed"
SPACING_MODES = (SPACING_UNIFORM, SPACING_PER_GAP, SPACING_TYPED)
#: Slack, in counts, on every gap-versus-clearance comparison. Floating-point only: the smallest real
#: quantity on these figures is the noise band, about 5.6 counts, so nothing physical hides under it.
GAP_TOLERANCE = 1e-6


FIELDS = {
    # --- which cell, and in what order the traces are stacked -------------------------------------
    "ordering": ("choice", ORDER_LONG_AXIS, ORDERING_MODES),
    # --- spectrum processing: one set of parameters, applied to every trace of the cell ------------
    "baseline_enabled": ("bool", True, None),
    "baseline_method": ("choice", DEFAULT_BASELINE_METHOD, BASELINE_METHODS),
    "baseline_lam_exponent": ("int", DEFAULT_STIFFNESS_EXPONENT, STIFFNESS_EXPONENTS),
    "baseline_poly_order": ("int", 5, (3, 7)),
    "baseline_asls_p": ("float", 0.01, (0.001, 0.100)),
    "denoise_enabled": ("bool", True, None),
    "sg_window": ("odd", 9, (5, 21)),
    "sg_polyorder": ("choice", 3, SG_POLYORDERS),
    "despike_enabled": ("bool", True, None),
    "despike_threshold": ("float", 7.0, (4.0, 10.0)),
    # OFF, on the operator's instruction: "I dont want you performing spectra subtraction by default
    # for these figures." The control stays, because a figure of the cell over its own coverslip is a
    # legitimate thing to ask for, and the cost of each choice is quoted beside it — MEASURED on cells
    # 550 and 860 of A5 and printed in the panel's tooltip, not asserted.
    "subtract_blank": ("bool", False, None),
    "scale_traces_to_ch": ("bool", False, None),
    # --- the stacked spectra ----------------------------------------------------------------------
    "display_from": ("float", 400.0, ANALYSIS_WINDOW),
    "display_to": ("float", 3100.0, ANALYSIS_WINDOW),
    # HOW the offsets are chosen, and the multiple the two typed-value rules read. Automatic (uniform)
    # is the default because a stacking step computed from a pooled percentile span cannot see the top
    # 1 % of the values — which is exactly where the C-H and glass peaks live — so a trace whose peak
    # stands above its own bulk punched into the trace above it: measured on cell 860 of A5 at the
    # shipped 0.62, two of nine adjacent pairs crossed, the worst by 37.1 counts. The three rules are
    # described once, beside :data:`SPACING_UNIFORM`; change the default there and here together.
    "trace_spacing_mode": ("choice", SPACING_UNIFORM, SPACING_MODES),
    "trace_spacing": ("float", 0.62, (0.0, 5.0)),
    "trace_linewidth": ("float", 1.1, (0.1, 10.0)),
    "distance_label_pt": ("int", 9, (4, 96)),
    "trace_colormap": ("choice", "viridis", TRACE_COLORMAPS),
    # The y axis carries a name and no ticks and the traces are offset, so without this bar a reader
    # cannot say how big any band is — on a figure whose whole subject is amplitude.
    "show_intensity_scale": ("bool", True, None),
    # Off by default: the full caption wraps to seventeen lines, and seventeen lines of small grey type
    # under a figure is where a reader stops reading. The short form says how many sentences it is
    # withholding, so an incomplete caption cannot pass for a complete one.
    "detailed_notes": ("bool", False, None),
    # --- the cell image ---------------------------------------------------------------------------
    "show_outline": ("bool", True, None),
    "outline_thickness": ("float", 1.4, (0.1, 12.0)),
    "outline_color": ("color", DEFAULT_OUTLINE_COLOR, None),
    "show_circles": ("bool", True, None),
    "circle_means": ("choice", CIRCLE_FIT_ACCURACY, CIRCLE_MEANINGS),
    "circle_thickness": ("float", 1.0, (0.1, 10.0)),
    "number_spots": ("bool", True, None),
    "spot_marker_pt": ("float", 11.0, (1.0, 30.0)),
    "show_scale_bar": ("bool", True, None),
    "scale_bar_um": ("float", 10.0, (1.0, 200.0)),
    # --- the second box beside the bright field ----------------------------------------------------
    "show_second_image": ("bool", False, None),
    "second_image": ("choice", "blue_fl", SECOND_IMAGES),
    "gradient_interpolator": ("text", "", None),
    "gradient_center": ("float", 2934.0, ANALYSIS_WINDOW),
    "gradient_halfwidth": ("float", 50.0, (1.0, 400.0)),
    "gradient_colormap": ("text", "viridis", None),
    "per_cell_levels": ("bool", False, None),
    "fl_opacity": ("int", 70, (0, 100)),
    # --- export -----------------------------------------------------------------------------------
    "figure_width_in": ("float", 16.50, (4.0, 24.0)),
    # 0.0 means "derive it from the number of traces" (:func:`figure_height_in`); the panel writes the
    # derived number into its spin box when a cell is picked, so the operator can then override it.
    "figure_height_in": ("float", 0.0, (0.0, 24.0)),
    "dpi": ("int", 300, (72, 1200)),
}


def _valid_color(value, dflt):
    """``"#RRGGBB"`` upper-cased, or ``dflt``. Accepts ``(r, g, b)`` too, because the colour picker
    hands back a ``QColor`` the panel converts either way."""
    if isinstance(value, (list, tuple)) and len(value) == 3:
        try:
            rgb = [max(0, min(255, int(c))) for c in value]
        except (TypeError, ValueError):
            return dflt
        return "#%02X%02X%02X" % tuple(rgb)
    if not isinstance(value, str):
        return dflt
    text = value.strip()
    if len(text) == 7 and text.startswith("#"):
        try:
            int(text[1:], 16)
        except ValueError:
            return dflt
        return "#" + text[1:].upper()
    return dflt


def _coerce(value, kind, dflt, extra):
    """One value onto its field's kind, clamped; ``dflt`` for anything uncoercible."""
    if kind == "bool":
        return bool(value)
    if kind == "text":
        return str(value) if isinstance(value, str) else dflt
    if kind == "color":
        return _valid_color(value, dflt)
    if kind == "choice":
        return value if value in extra else dflt
    lo, hi = extra
    try:
        num = float(value)
    except (TypeError, ValueError):
        return dflt
    if not np.isfinite(num):
        return dflt
    num = max(float(lo), min(float(hi), num))
    if kind == "float":
        return float(num)
    if kind == "int":
        return int(round(num))
    if kind == "odd":
        # `RamanPreprocessor._validate_params` RAISES on an even window, so odd is mandatory here and
        # not cosmetic: rounding up to odd could leave `hi` (21, odd) — clamp, then step DOWN if even.
        num = int(round(num))
        num = max(int(lo), min(int(hi), num))
        return num if num % 2 else num - 1
    raise AssertionError(f"unknown field kind {kind!r}")


def default_settings():
    """Every field at its default, plus the seeded annotation lines."""
    out = {name: dflt for name, (_k, dflt, _e) in FIELDS.items()}
    out["annotation_lines"] = default_annotation_lines()
    return out


def sanitize(settings):
    """An arbitrary dict merged onto :func:`default_settings`: numbers clamped, choices checked,
    colours validated, unknown keys dropped — plus the four cross-field rules that are not clamps.

    The cross-field rules, each of which a clamp alone would get wrong:

    * **asPLS is floored at 1e6.** The shared stiffness range reaches 1e5, which is fine for arPLS and
      is not fine for asPLS: at 1e4 it removes 42–53 % of the C-H band and inflates the across-trace
      amplitude ratio from 4.67 to 26.3. The floor is here, in the model, and not in the spin box, so a
      restored settings file cannot re-enter the band-eating regime behind the widget's back.
    * **Savitzky-Golay order stays below the window.** ``RamanPreprocessor._validate_params`` RAISES on
      ``sg_polyorder >= sg_window``, so a 5-channel window with a quintic order would make the figure
      un-drawable rather than merely odd-looking.
    * **The display range is ordered and has a floor width.** A reversed pair would give matplotlib an
      inverted axis; a degenerate one would read the pooled span off a couple of channels.
    """
    given = settings or {}
    out = {}
    for name, (kind, dflt, extra) in FIELDS.items():
        out[name] = _coerce(given.get(name, dflt), kind, dflt, extra)
    out["annotation_lines"] = sanitize_annotation_lines(given.get("annotation_lines"))

    if out["baseline_method"] == "aspls":
        out["baseline_lam_exponent"] = max(ASPLS_MIN_EXPONENT, out["baseline_lam_exponent"])
    if out["sg_polyorder"] >= out["sg_window"]:
        out["sg_polyorder"] = SG_POLYORDERS[0]

    lo, hi = sorted((out["display_from"], out["display_to"]))
    if hi - lo < MIN_DISPLAY_SPAN:
        hi = min(ANALYSIS_WINDOW[1], lo + MIN_DISPLAY_SPAN)
        lo = min(lo, hi - MIN_DISPLAY_SPAN)
    out["display_from"], out["display_to"] = float(lo), float(hi)
    return out


def to_json(settings):
    return json.dumps(sanitize(settings), indent=2, ensure_ascii=False)


def from_json(text):
    return sanitize(json.loads(text))


#: The one top-level application-state key this feature owns. It is in
#: ``app_state.SAVABLE_KEYS``, which is both what carries the operator's tuning into the session file
#: and what makes changing it mark the session unsaved.
STATE_KEY = "cell_spectra_figure"


def settings_in(state):
    """This feature's settings as they sit in a live application state, or ``None`` when none were set.

    Paired with :func:`restore_settings`. The pair exists so the session save/restore chain reads and
    writes the key through ONE function each instead of a string subscript at every site: the
    repository's stringly-keyed-state counter (``test_codebase_metrics.MAX_SUBSCRIPTS``) is at its
    ceiling, and one function is also one place to change when the key moves into a typed slice.
    """
    return (state or {}).get(STATE_KEY)


def restore_settings(state, payload):
    """Write ``payload`` into ``state`` as this feature's settings — **unconditionally**.

    Unconditional is the whole point, and it is the cross-session carryover bug class
    (``src/test_no_conditional_state_restore.py``): one application state object is reused for the whole
    run and mutated in place on every session open, and the session reader leaves a member ``None`` both
    when it is absent and when its decode raised and was swallowed. So a restore written as "if the
    bundle carries it, assign it" does not mean "restore the settings" — it means "keep whatever the
    PREVIOUSLY-OPEN session left here". A missing member therefore lands on the DEFAULTS, which is what
    ``sanitize(None)`` returns.

    Sanitising on the way in matters here more than anywhere else: this is the one path that does not
    come from a widget, so it is the path a hand-edited or older settings file arrives on, and the
    asPLS stiffness floor (which keeps a baseline from eating half the C-H band) has to run on it.
    """
    state[STATE_KEY] = sanitize(payload)
    return state[STATE_KEY]


def baseline_lam(settings):
    """``λ`` from the exponent the operator sees, so the UI never shows a raw 1e6."""
    return float(10.0 ** int(sanitize(settings)["baseline_lam_exponent"]))


def figure_height_in(settings, n_traces):
    """The figure height in inches: the operator's number, or one derived from the trace count.

    A stack of N traces needs vertical room proportional to N; a fixed height squeezes ten traces into
    the space three were drawn in. ``0.0`` in the settings means "derive it", which is what the panel
    writes into its spin box the first time a cell is picked.
    """
    given = float(sanitize(settings)["figure_height_in"])
    if given > 0:
        return given
    return float(max(7.0, 0.62 * max(1, int(n_traces)) + 3.2))


def build_preprocessor(settings):
    """ONE :class:`~raman.imaging.preprocess.RamanPreprocessor` for the whole figure.

    The point of returning one instance, rather than parameters for the caller to apply row by row, is
    that "identical parameters for every trace" then falls out of the construction instead of being
    asserted afterwards. :func:`assemble` calls ``fit_transform`` ONCE, on the whole
    ``(n_points, 1024)`` block.

    ``normalize_enabled=False`` is passed explicitly and is NOT the constructor's default — see the
    module docstring on what L2 does to this figure.
    """
    cfg = sanitize(settings)
    from raman.imaging.preprocess import RamanPreprocessor
    return RamanPreprocessor(
        crop_enabled=True, crop_range=ANALYSIS_WINDOW,
        despike_enabled=bool(cfg["despike_enabled"]),
        despike_threshold=float(cfg["despike_threshold"]), despike_window=4,
        baseline_enabled=bool(cfg["baseline_enabled"]),
        baseline_method=str(cfg["baseline_method"]),
        baseline_lam=float(10.0 ** int(cfg["baseline_lam_exponent"])),
        baseline_poly_order=int(cfg["baseline_poly_order"]),
        baseline_asls_p=float(cfg["baseline_asls_p"]),
        denoise_enabled=bool(cfg["denoise_enabled"]),
        sg_window=int(cfg["sg_window"]), sg_polyorder=int(cfg["sg_polyorder"]),
        normalize_enabled=False,
    )


# --------------------------------------------------------------------------------------------------
# Ordering along the cell
# --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PointOrder:
    """The order the traces are stacked in, and the coordinate that ordered them.

    ``order`` indexes the points as they were supplied; ``distance`` is the coordinate value of each
    point IN THAT ORDER, already in ``units``. ``axis`` is the unit ``(dx, dy)`` the long-axis mode
    projected onto, in image pixel coordinates, and ``None`` for the radial mode.

    ``offaxis`` is the coordinate the ordering THREW AWAY, one value per point in the same order:
    signed distance across the long axis (in ``offaxis_units`` = ``units``) for the long-axis mode, and
    the bearing from the centroid in degrees for the radial mode. It travels with the distance because
    it is the only thing that can tell two points at the same ordering coordinate apart, and because
    projecting a 2-D scatter onto a line without ever showing what was projected away is the defect
    this record exists to close (2026-09-25 review: cell 860 of A5 printed "32.7 µm" twice for two
    points 42.3 µm apart in the cell).
    """
    mode: str
    order: tuple
    distance: np.ndarray
    units: str
    words: str
    axis: Optional[tuple] = None
    elongation: Optional[float] = None
    offaxis: Optional[np.ndarray] = None
    offaxis_units: str = ""
    offaxis_words: str = ""
    cell_shape: Optional["OrderingShape"] = None


def canonical_axis(axis):
    """``axis`` with a DETERMINISTIC sign: the component of largest magnitude is positive.

    An eigen/SVD routine is free to return either ``v`` or ``−v`` for the same axis, and the two give
    opposite orderings of the same points. Fixing the sign here means the numbering on the figure is a
    property of the cell and not of whichever sign the linear-algebra library happened to produce, so
    re-running the figure never silently renumbers the traces.
    """
    v = np.asarray(axis, dtype=float).reshape(-1)
    n = float(np.linalg.norm(v))
    if not np.isfinite(n) or n <= 0:
        return np.array([1.0, 0.0])
    v = v / n
    lead = int(np.argmax(np.abs(v)))
    if v[lead] < 0:
        v = -v
    return v


def long_axis_of_mask(mask):
    """``(elongation, (dx, dy))`` of the cell's long axis in IMAGE pixel coordinates.

    The eigen decomposition is
    :func:`raman.imaging.cell_sampling._elongation_and_axis`, which is the same axis the prototype got
    from an SVD of the mask pixels — reused rather than re-derived so the figure's axis and the
    acquisition planner's axis cannot drift apart. That helper works in ``(row, col)``, so the vector
    is flipped to ``(x, y)`` here, and the sign is then canonicalised.
    """
    from raman.imaging.cell_sampling import _elongation_and_axis
    coords = np.argwhere(np.asarray(mask).astype(bool))
    elong, axis_rc = _elongation_and_axis(coords)
    axis_xy = canonical_axis((float(axis_rc[1]), float(axis_rc[0])))
    return float(elong), (float(axis_xy[0]), float(axis_xy[1]))


#: Bootstrap resamples used to measure how well determined the long axis is. 400 draws put the 95 %
#: half-width's own Monte-Carlo error near 5 % of itself, which is far finer than the figure quotes
#: (one decimal of a degree), and 400 covariances of a few thousand mask pixels costs a few
#: milliseconds — this runs on every redraw, including every step of a slider drag.
AXIS_BOOTSTRAP_DRAWS = 400
#: The seed those draws use. FIXED, for the same reason :func:`canonical_axis` fixes the eigenvector's
#: sign: a number printed on a paper figure must be a property of the cell, not of when it was drawn.
AXIS_BOOTSTRAP_SEED = 20260925

#: When the separation an adjacency HIDES exceeds the separation it SHOWS, that adjacency in the stack
#: is not supported by the coordinate that produced it. 1.0 is not a tuned tolerance: it is the point
#: at which the ordering coordinate resolves less than half of the real distance between two traces the
#: figure has drawn next to each other.
#:
#: Measured over the 78 ten-point cells of the A5 bundle, this separates shapes rather than flagging
#: everything: under the long-axis default 50 cells have NO unsupported adjacency and 28 have at least
#: one, and the split is by shape — every one of the 26 cells with elongation below 2 is flagged
#: (mean 8.1 of 9 pairs) against 2 % of the 49 cells above elongation 3 (mean 0.18). Cell 550 (the
#: spindle, elongation 4.96) has 0 of 9; cell 860 (the blob, 1.54) has 7 of 9.
#:
#: The same measurement is why the radial mode is NOT made the default for compact cells: radius from
#: the centroid discards the whole angle, and under it ALL 78 cells carry at least one unsupported
#: adjacency (42 of them all nine). Neither coordinate is safe unread; the figure's job is to say which
#: spread the one in force is hiding.
HIDDEN_OVER_SHOWN_MAX = 1.0


@dataclass(frozen=True)
class OrderingShape:
    """What the ordering coordinate keeps, what it discards, and how well determined the axis is.

    The stack orders a 2-D scatter of measured points by projecting it onto ONE coordinate. For a
    spindle that is nearly lossless; for a compact cell it is not, and the figure then implies a
    proximity between adjacent traces that the data do not support. Every field here is measured on the
    cell being drawn so the figure can state the loss instead of leaving a reader to assume there is
    none — and so a reader can tell a spindle from a blob from the numbers alone, without the image.

    ``elongation``, ``long_sd`` and ``long_extent`` describe the MASK. **Every one of these numbers is
    a different kind of quantity and the sentence has to say which**, because the 2026-09-25 review
    found that it did not: ``long_sd``/``short_sd`` are STANDARD DEVIATIONS of the mask pixels along and
    across the axis (the elongation is exactly their ratio, the ``sqrt(l1/l2)`` every shape measurement
    in this project uses), ``long_extent``/``short_extent`` are the mask's FULL extents in those same
    directions, and ``kept_fraction`` is a share of VARIANCE. Printed together under the one word
    "spread" they do not reconcile: cell 550's "53.0 µm" is a 1-sd number sitting beside a "154.6 µm"
    distance label that is a full range, and "keeps 98 %, hides 7.6 µm" read linearly implies a total
    spread of 335 µm against an actual 50.4.

    ``axis_ci_deg`` is the 95 % half-width of the axis DIRECTION under a bootstrap of those same mask
    pixels, which is what separates "the axis is undetermined" from "the axis is fine and the summary
    is still weak". It describes the LONG AXIS, so :meth:`words` says so out loud in the radial mode
    rather than letting a reader attach it to the coordinate actually in force.

    ``kept`` and ``discarded`` describe the MEASURED POINTS: the standard deviation the ordering
    coordinate reproduces and the standard deviation it does not, in ``units``. ``unsupported`` names
    the adjacent pairs by the index of the lower trace.
    """
    units: str
    mode: str = ORDER_LONG_AXIS
    elongation: Optional[float] = None
    long_sd: Optional[float] = None
    short_sd: Optional[float] = None
    long_extent: Optional[float] = None
    short_extent: Optional[float] = None
    axis_ci_deg: Optional[float] = None
    kept: float = 0.0
    discarded: float = 0.0
    kept_fraction: float = 1.0
    unsupported: tuple = ()
    n_pairs: int = 0

    @property
    def weak(self) -> bool:
        """Whether this ordering is a WEAK SUMMARY of this cell — i.e. whether the stack, as drawn,
        puts at least one pair of traces next to each other that the coordinate cannot place."""
        return bool(self.unsupported)

    def _axis_words(self) -> str:
        """How well determined the LONG AXIS is — and, in the radial mode, that it is not the
        coordinate the stack was ordered by.

        Printed unconditionally before the 2026-09-25 review, inside the same sentence as "this
        ordering keeps N %", on a figure whose heading said the stack was ordered by radius from the
        centroid. A reader attaches a ±2.0° to the coordinate in force; in that mode the long axis is
        not in force at all and the number describes nothing on the page.
        """
        if self.axis_ci_deg is None:
            return ""
        if self.mode == ORDER_LONG_AXIS:
            return f", long axis determined to ±{self.axis_ci_deg:.1f}°"
        return (f"; the long axis, which this ordering does not use, is determined to "
                f"±{self.axis_ci_deg:.1f}°")

    def words(self) -> str:
        """The shape sentence the figure prints, in the units the distances are in — **with the kind
        of each quantity named**.

        Everything a reader needs to tell a spindle from a blob is here as a number, because the point
        of the sentence is that the image is not always beside the stack — and because the two failure
        modes (an undetermined axis, a lossy projection) read identically on the page unless both are
        stated. The elongation and the unsupported-pair count are what carry the spindle-or-blob
        question; the absolute sizes are what misled, so each one now says whether it is a standard
        deviation, a full extent or a share of variance.
        """
        if self.elongation is None:
            return ""
        shape = (f"Cell shape {self.elongation:.2f}:1 (mask {self.long_sd:.1f} x {self.short_sd:.1f} "
                 f"{self.units} standard deviation along/across the long axis, full extent "
                 f"{self.long_extent:.0f} x {self.short_extent:.0f}{self._axis_words()}).")
        keep = (f" This ordering reproduces {self.kept:.1f} {self.units} of the measured points' "
                f"{np.sqrt(self.kept ** 2 + self.discarded ** 2):.1f} {self.units} standard deviation "
                f"({self.kept_fraction * 100:.0f} % of their variance) and hides "
                f"{self.discarded:.1f} {self.units}.")
        if not self.weak:
            return shape + keep + " Every adjacency in the stack is supported by the coordinate."
        return (shape + keep + f" WEAK SUMMARY: {len(self.unsupported)} of {self.n_pairs} adjacent "
                "pairs in this stack are further apart in the cell than the coordinate can show, so "
                "neighbouring traces are NOT necessarily neighbouring points.")


def axis_direction_ci_deg(mask, draws=AXIS_BOOTSTRAP_DRAWS, seed=AXIS_BOOTSTRAP_SEED):
    """The 95 % half-width, in degrees, of the mask's long-axis DIRECTION under a bootstrap of its own
    pixels — or ``None`` when the mask is too small to resample.

    Resampling the mask pixels with replacement is the cheapest honest statement about how much of the
    axis is the cell and how much is the particular pixels the segmenter drew. The deviations are taken
    modulo 180°, because an axis has no head and no tail (:func:`canonical_axis` fixes the SIGN, not the
    direction), so a draw that comes back at 179° is 1° away and not 179° away.
    """
    from raman.imaging.cell_sampling import _elongation_and_axis
    coords = np.argwhere(np.asarray(mask).astype(bool))
    n = int(coords.shape[0])
    if n < 8:
        return None
    base = np.asarray(long_axis_of_mask(mask)[1], dtype=float)
    base_deg = np.degrees(np.arctan2(base[1], base[0]))
    rng = np.random.default_rng(int(seed))
    devs = []
    for _ in range(int(draws)):
        pick = coords[rng.integers(0, n, n)]
        try:
            _elong, axis_rc = _elongation_and_axis(pick)
        except (ValueError, np.linalg.LinAlgError):
            continue
        v = canonical_axis((float(axis_rc[1]), float(axis_rc[0])))
        ang = np.degrees(np.arctan2(v[1], v[0]))
        devs.append((ang - base_deg + 90.0) % 180.0 - 90.0)
    if len(devs) < 8:
        return None
    lo, hi = np.percentile(np.asarray(devs, dtype=float), [2.5, 97.5])
    return float(0.5 * (hi - lo))


def _mask_shape(mask, per_pixel):
    """``(elongation, sd_long, sd_short, extent_long, extent_short, axis_ci_deg)`` of one mask.

    Split out of :func:`ordering_shape` so the four size numbers are computed in ONE place from ONE
    projection of the mask pixels — the standard deviations and the full extents cannot then be taken
    along different axes, which is the confusion the sentence printing them was found to have.
    """
    elong, axis = long_axis_of_mask(mask)
    coords = np.argwhere(np.asarray(mask).astype(bool))
    xy = np.column_stack([coords[:, 1], coords[:, 0]]).astype(float) * float(per_pixel)
    ax = np.asarray(axis, dtype=float)
    along = (xy - xy.mean(axis=0)) @ ax
    across = (xy - xy.mean(axis=0)) @ np.array([-ax[1], ax[0]])
    return (float(elong), float(np.std(along)), float(np.std(across)),
            float(np.ptp(along)), float(np.ptp(across)), axis_direction_ci_deg(mask))


def ordering_shape(mask, ordered_points, distance, units, per_pixel=1.0, mode=ORDER_LONG_AXIS):
    """:class:`OrderingShape` for one drawn cell.

    ``ordered_points`` are the measured points ALREADY in stacking order and already in ``units``;
    ``distance`` is the ordering coordinate of each, in the same order and the same units. Both are
    taken as given rather than recomputed, so what is described here cannot drift from what is drawn.
    ``per_pixel`` converts the MASK's pixel coordinates into those same units.

    ``discarded`` is derived from the TOTAL spread rather than from a second projection, so it means
    the same thing for both modes: the radial coordinate discards the angle, which is not a straight
    line to project onto, and ``sqrt(total - kept²)`` is the spread left over either way.
    """
    pts = np.asarray(ordered_points, dtype=float).reshape(-1, 2)
    d = np.asarray(distance, dtype=float).reshape(-1)
    elong = long = short = ci = None
    span_long = span_short = None
    if mask is not None and np.asarray(mask).any():
        elong, long, short, span_long, span_short, ci = _mask_shape(mask, per_pixel)
    total = float(np.sum(np.var(pts, axis=0))) if pts.shape[0] else 0.0
    kept = float(np.std(d)) if d.size else 0.0
    discarded = float(np.sqrt(max(0.0, total - kept ** 2)))
    frac = 1.0 if total <= 0 else min(1.0, kept ** 2 / total)
    shown = np.diff(d)
    true = np.linalg.norm(np.diff(pts, axis=0), axis=1) if pts.shape[0] > 1 else np.zeros(0)
    hidden = np.sqrt(np.maximum(0.0, true ** 2 - shown ** 2))
    bad = tuple(int(k) for k in np.flatnonzero(hidden > HIDDEN_OVER_SHOWN_MAX * shown))
    return OrderingShape(units=units, mode=str(mode), elongation=elong, long_sd=long, short_sd=short,
                         long_extent=span_long, short_extent=span_short,
                         axis_ci_deg=ci, kept=kept, discarded=discarded, kept_fraction=frac,
                         unsupported=bad, n_pairs=int(max(0, d.size - 1)))


def distance_label(order, k):
    """The right-hand label of trace ``k``: the ordering coordinate AND the one it discarded.

    Both halves, always. The distance alone is what let cell 860 of A5 print "32.7 µm" twice for two
    points 42.3 µm apart in the cell; the off-axis value is what tells the two apart, and it is on every
    trace rather than only on the tied ones so a reader never has to assume the omission means zero.
    """
    value = float(np.asarray(order.distance).reshape(-1)[int(k)])
    head = f"{value:.1f} {order.units}"
    if order.offaxis is None:
        return head
    off = float(np.asarray(order.offaxis).reshape(-1)[int(k)])
    tail = f"bearing {off:+.0f}°" if order.offaxis_units == "°" else f"across {off:+.1f}"
    return f"{head}   {tail}"


def trace_label(order, k):
    """The right-hand label of trace ``k`` as the FIGURE prints it: its spot number, then the ordering
    coordinate, then the one the ordering discarded.

    The number is the link the figure was missing. The bright field numbers its ten spots 1-10 and the
    stack labelled its ten traces with distances and no number, so the only thing joining a dot to its
    trace was colour — and adjacent viridis steps are 13 CIE76 units apart across three thousand pixels
    of canvas. Worse, the caption named a trace ("trace 6 … carries whatever the solver reached") by a
    number that appeared nowhere on the stack. ``distance_label`` stays numberless because it is also
    the phrase those caption sentences embed, where the number is already in the carrier sentence.
    """
    # RIGHT-aligned over the stack's own digit count, so "10" does not hang a character to the left of
    # every other label in the column.
    wide = len(str(int(np.asarray(order.distance).size)))
    return f"{int(k) + 1:>{wide}}   {distance_label(order, k)}"


def tied_pairs(order):
    """The adjacent trace pairs whose PRINTED distance is the same, by the lower trace's index.

    Detected off the formatted string rather than off the float, because the defect is what the READER
    compares: two labels that read alike. Deciding it on the number instead would need a tolerance that
    could disagree with the rounding actually used, and then a tie would be marked where none is visible
    or — worse — left unmarked where one is.
    """
    d = np.asarray(order.distance, dtype=float).reshape(-1)
    text = [f"{float(v):.1f} {order.units}" for v in d]
    return tuple(k for k in range(len(text) - 1) if text[k] == text[k + 1])


def order_points(mask, points, um_per_px=None, mode=ORDER_LONG_AXIS, centroid=None):
    """:class:`PointOrder` for ``points`` (an ``(N, 2)`` array of image-pixel ``(x, y)``).

    ``mode`` is :data:`ORDER_LONG_AXIS` — project onto the mask's long axis, trace 1 at the minimum
    projection — or :data:`ORDER_RADIAL`, distance from the cell's centroid, which is the coordinate
    the cohort's within-cell gradient is defined in.

    ``um_per_px`` converts the coordinate to micrometres; ``None`` keeps it in PIXELS and says so in
    ``units``, because a distance in fabricated micrometres is worse than one in honest pixels.
    """
    pts = np.asarray(points, dtype=float).reshape(-1, 2)
    if pts.shape[0] == 0:
        raise CellFigureRefusal("no measured point positions to order")
    if mode not in ORDERING_MODES:
        raise ValueError(f"unknown ordering mode {mode!r}; expected one of {ORDERING_MODES}")
    scale = None
    if um_per_px is not None:
        try:
            value = float(um_per_px)
        except (TypeError, ValueError):
            value = 0.0
        if np.isfinite(value) and value > 0:
            scale = value
    units = "µm" if scale else "pixels"

    if centroid is None:
        if mask is not None and np.asarray(mask).any():
            ys, xs = np.nonzero(np.asarray(mask).astype(bool))
            centroid = (float(xs.mean()), float(ys.mean()))
        else:
            centroid = (float(pts[:, 0].mean()), float(pts[:, 1].mean()))
    cen = np.asarray(centroid, dtype=float).reshape(2)

    axis = elong = None
    if mode == ORDER_LONG_AXIS:
        if mask is None or not np.asarray(mask).any():
            raise CellFigureRefusal(
                "the long-axis ordering needs the cell's mask; none was supplied")
        elong, axis = long_axis_of_mask(mask)
        ax = np.asarray(axis, dtype=float)
        raw = (pts - cen) @ ax
        raw = raw - raw.min()
        # The coordinate the projection DISCARDS, kept in step with the one it keeps.
        off = (pts - cen) @ np.array([-ax[1], ax[0]])
        off_units, off_words = units, "across the long axis"
    else:
        raw = np.linalg.norm(pts - cen, axis=1)
        off = np.degrees(np.arctan2(pts[:, 1] - cen[1], pts[:, 0] - cen[0]))
        off_units, off_words = "°", "bearing from the centroid"
    order = tuple(int(i) for i in np.argsort(raw, kind="stable"))
    per = float(scale) if scale else 1.0
    dist = raw[list(order)] * per
    off = off[list(order)] * (per if mode == ORDER_LONG_AXIS else 1.0)
    shape = ordering_shape(mask, pts[list(order)] * per, dist, units, per_pixel=per, mode=mode)
    return PointOrder(mode=mode, order=order, distance=np.asarray(dist, dtype=float), units=units,
                      words=ORDERING_WORDS[mode], axis=axis, elongation=elong,
                      offaxis=np.asarray(off, dtype=float), offaxis_units=off_units,
                      offaxis_words=off_words, cell_shape=shape)


# --------------------------------------------------------------------------------------------------
# The scale, reported and never invented
# --------------------------------------------------------------------------------------------------
#: How far the µm/px in force may differ from a refit of the available landmarks before the figure
#: stops claiming micrometres. 2 %: two honest fits of the same capture agree to ~0.02 % (measured on
#: A5: 1.518191 against 1.518461 over all 190 landmark pairs), so 2 % is far outside fitting noise and
#: far inside the 101 % disagreement A5's recorded objective scale actually shows.
SCALE_REFIT_TOL = 0.02


NO_SCALE_WARNING = ("No pixel size is recorded for this image, so distances are in pixels rather than in "
                    "micrometres that nothing measured.")


@dataclass(frozen=True)
class FigureScale:
    """The pixel size the figure uses, where it came from, and whether it may be called micrometres.

    Report only. The landmark fit is the measurement of record (the capture-scale work already merged
    made it so), and this tab uses what is in force and NAMES it; there is no write-back here.
    """
    um_per_px: Optional[float]
    source: Optional[str]
    words: str
    in_micrometres: bool
    warning: str = ""

    @property
    def units(self) -> str:
        return "µm" if self.in_micrometres else "pixels"


def no_scale(words="no recorded pixel size"):
    """The ONE "this image has no pixel size" record, so :func:`figure_scale` and :func:`assemble`'s own
    fallback cannot end up saying it two different ways — or, worse, one of them saying nothing."""
    return FigureScale(None, None, words, False, NO_SCALE_WARNING)


def figure_scale(state, refit_um_per_px=None, tol=SCALE_REFIT_TOL):
    """:class:`FigureScale` for a live state or a manifest, read ONLY through
    :func:`raman.imaging.image_scale.measurement_scale`.

    Three outcomes, and the third is the one that matters. With a landmark fit in force, micrometres.
    With no scale at all, pixels. With a scale that is NOT a landmark fit and a refit of the available
    landmarks that disagrees by more than ``tol``, also pixels — with both numbers named in the
    warning.

    That third outcome is exercised by any session whose scale is an objective pick while its landmarks
    say otherwise. **It is no longer the A5 case**, and this paragraph used to say it was (corrected
    2026-09-24): measured then, ``measurement_scale`` returned 0.754884 µm/px from the objective pick
    while the bundle's own 20 landmarks refit to 1.5181909 — a factor of 2.011 on every µm label, the
    scale bar, the accuracy circle and the %/µm slope, and 4.04 on every area. The capture-scale work
    has since written ``fit_um_per_px`` into that manifest, so ``measurement_scale`` now returns the
    landmark fit and the figure draws A5 in micrometres with no warning. The 2.011 stands as a
    historical measurement of what an unwritten fit cost, not as a description of the data today.
    """
    from raman.imaging import image_scale as _scale
    um, source = _scale.measurement_scale(state)
    words = _scale.in_force_words(state) if um is not None else "no recorded pixel size"
    if um is None:
        return no_scale(words)
    fitted = source in (_scale.SCALE_SOURCE_FIT, _scale.SCALE_SOURCE_CAPTURE_FIT)
    if fitted:
        return FigureScale(float(um), source, words, True)
    refit = None
    try:
        refit = float(refit_um_per_px) if refit_um_per_px is not None else None
    except (TypeError, ValueError):
        refit = None
    if refit is not None and np.isfinite(refit) and refit > 0:
        rel = abs(float(um) - refit) / refit
        if rel > float(tol):
            return FigureScale(
                float(um), source, words, False,
                f"The pixel size in force is {float(um):.6g} µm/px ({words}), but a fit of this "
                f"capture's own landmarks gives {refit:.6g} µm/px — {rel * 100:.0f} % apart, a factor "
                f"of {float(um) / refit:.3f} on every distance and {(float(um) / refit) ** 2:.3f} on "
                "every area. Distances are shown in PIXELS rather than in micrometres that would be "
                "wrong by that factor.")
        return FigureScale(float(um), source, words, True)
    return FigureScale(float(um), source, words, True,
                       f"The pixel size in force is not a landmark fit ({words}); no landmarks were "
                       "available to check it against.")


# --------------------------------------------------------------------------------------------------
# Positions
# --------------------------------------------------------------------------------------------------
def position_refusal(positions, sub_indices, source):
    """"" when these positions may be drawn; the reason they may not, otherwise.

    The refused case is a replay of the acquisition plan with a points-per-cell nobody recorded. It is
    refused rather than caveated because the wrong answer is not visibly wrong: on the A5 bundle an
    inferred count put 194 of 302 cells more than 1 px from the exported point list, up to 176 px —
    267 µm, outside the cell the point is labelled with — while the manifest's recorded count put all
    2116 points within 0.0000 px. A figure cannot carry a dot that might be in the wrong cell.
    """
    src = str(source or "")
    if src in REFUSED_POSITION_SOURCES:
        return ("These point positions were replayed from the acquisition plan with a points-per-cell "
                "that was never recorded, which on this project's own bundle misplaces most cells (up "
                "to 176 px, outside the cell). Re-export the band, or pick a cell whose positions were "
                "recorded.")
    if src not in ACCEPTED_POSITION_SOURCES:
        return (f"The provenance of these point positions is {src or 'unrecorded'!r}, which this figure "
                "does not know how to vouch for.")
    have = {int(s) for s in (positions or {})}
    missing = [int(s) for s in sub_indices if int(s) not in have]
    if missing:
        return (f"{len(missing)} measured point(s) of this cell have no recorded position "
                f"(sub-index {missing[0]} first), so they cannot be placed on the image.")
    return ""


# --------------------------------------------------------------------------------------------------
# Diagnostics: is the baseline flat, and did it cost the amplitude story
# --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Flatness:
    """Whether the baseline is flat where there is nothing to see — and what it cost to get there.

    Both halves are needed. ``silent_span`` / ``worst_silent_span`` say how flat
    :data:`SILENT_WINDOW` is, in counts across the window; ``climb`` is the measured quantity from the
    baseline comparison (the mean difference between :data:`CLIMB_WINDOWS`, +53.9 counts on the
    prototype's chord and +0.19 on the default). ``ch_ratio`` / ``raw_ch_ratio`` are the across-trace
    C-H amplitude ratio the figure exists to show, after processing and on the raw spectra, measured
    with the baseline-independent local two-flank estimator — so a baseline that bought its flatness by
    eating the band shows up as a ratio that moved.

    ``strong_height_slope`` is the ACCEPTANCE measure and ``ch_ratio`` is not (2026-09-24 review). The
    ratio is a ``max/min``, so the weakest trace sets it, and the pipeline costs every trace a roughly
    constant ~2.4 counts of apparent C-H height rather than a constant fraction: measured over all 97
    ten-point cells of the A5 bundle the ratio moves by a median 22.6 % under the shipped default, while
    asPLS at λ = 1e3 — which leaves the strong traces only a quarter of their band — moves it by +1.0 %
    on the synthetic fixture. A tolerance on the ratio therefore failed the default and passed a band
    eater. ``strong_height_slope`` and ``strong_height_recovery`` are read over the traces at or above
    this cell's median raw height, where a couple of counts of estimator bias is negligible, and they
    separate the two regimes: 0.961 / 96 % at the default against 0.833 / 82 % (asPLS 1e4) and
    0.263 / 26 % (asPLS 1e3).

    ``height_rho`` / ``worst_height_recovery`` stay because they explain the ratio. Measured on four real
    cells at the shipped default (mean blank subtracted, arPLS 1e6, Savitzky-Golay 9/3): the ratio moves
    by +3.0 / +14.3 / +16.1 / +48.9 % on cells 790 / 994 / 737 / 211, while the per-trace correlation of
    processed against raw heights is 0.9997 / 0.9994 / 0.9984 / 0.9988 throughout. Cell 211 is the
    extreme because its two weakest traces keep 66 % and 76 % of their raw height where its strongest
    keeps 99 %, and a few counts off a 23-count minimum is a large change in a ratio and a small change
    in the figure.
    """
    silent_window: tuple
    silent_span: float
    worst_silent_span: float
    climb: float
    worst_climb: float
    worst_tilt: float
    ch_ratio: Optional[float]
    raw_ch_ratio: Optional[float]
    ratio_change_pct: Optional[float]
    #: Pearson correlation of the per-trace C-H heights, processed against raw — whether the amplitude
    #: ORDERING and spacing survived. ``None`` when there is no raw block to compare against; never a
    #: substituted 1.0, which would read as "perfectly recovered" on a figure that measured nothing.
    height_rho: Optional[float] = None
    #: The smallest processed/raw height ratio over the traces — which trace paid the most.
    worst_height_recovery: Optional[float] = None
    #: The median processed/raw C-H height over the traces at or above this cell's MEDIAN raw height.
    strong_height_recovery: Optional[float] = None
    #: Least squares through the origin, processed C-H heights on raw ones, over those same strong
    #: traces. THE acceptance measure — see :data:`STRONG_SLOPE_MIN`.
    strong_height_slope: Optional[float] = None

    def note(self) -> str:
        """The live one-liner the panel shows, so the operator can see the fix working.

        The DISTORTION is said before the ratio, and the ratio is labelled as description. A flatter
        setting can be the worse figure — arPLS at the exposed floor of 1e5 reads a median 1.09 counts
        across the silent region against the default's 2.27 and costs the worst trace 55 % of its band
        against the default's 75 % — so a note that led with flatness alone would recommend the wrong
        control.
        """
        lo, hi = self.silent_window
        out = (f"Silent region {lo:.0f}–{hi:.0f} cm⁻¹ is flat to {self.silent_span:.1f} counts; "
               f"worst trace {self.worst_silent_span:.1f}.")
        if self.strong_height_slope is not None:
            out += (f" The strong traces keep {100.0 * (self.strong_height_recovery or 0.0):.0f} % of "
                    f"their raw C-H height (slope {self.strong_height_slope:.3f} against the raw "
                    f"heights, 1.000 = untouched; below {STRONG_SLOPE_MIN:.2f} the baseline is eating "
                    "the band).")
        if self.ch_ratio is not None and self.raw_ch_ratio is not None:
            out += (f" For description only, the across-trace C-H amplitude ratio is {self.ch_ratio:.2f} "
                    f"against {self.raw_ch_ratio:.2f} raw ({self.ratio_change_pct:+.1f} %): a max/min, so "
                    "the weakest trace sets it.")
        if self.height_rho is not None:
            out += (f" Per-trace heights correlate with the raw heights at rho = {self.height_rho:.4f}")
            if self.worst_height_recovery is not None:
                # Said with the COUNTS, because the pipeline costs each trace a roughly constant ~2.4
                # counts: a trace whose band is a few counts tall loses a large FRACTION of it while the
                # figure barely changes, and the percentage alone reads as "a third of that band was
                # destroyed".
                out += (f", and the worst-recovered trace keeps "
                        f"{100.0 * self.worst_height_recovery:.0f} % of its raw height — the cost is a "
                        "roughly constant few counts per trace, so the smallest band pays the largest "
                        "fraction")
            out += "."
        return out


def _window_mean(wn, Y, window):
    m = (wn >= float(window[0])) & (wn <= float(window[1]))
    if not m.any():
        return None
    return Y[:, m].mean(axis=1)


def _span_across(wn, Y, window):
    """Per trace, the counts a straight fit rises or falls across ``window`` — "flat to N counts"."""
    m = (wn >= float(window[0])) & (wn <= float(window[1]))
    if m.sum() < 3:
        return np.zeros(Y.shape[0])
    x = wn[m]
    width = float(x[-1] - x[0])
    return np.array([abs(np.polyfit(x, row[m], 1)[0]) * width for row in Y])


def ch_amplitude_ratio(wn, Y):
    """max/min of the C-H height across the traces, or ``None`` when the band is off the axis.

    The estimator is ``substrate_confound.band_height``: a peak height above a LOCAL two-flank line, so
    it is independent of whatever baseline produced ``Y`` and a processed block can be compared with
    the raw one it came from.
    """
    from raman.analysis.substrate_confound import band_height
    h = band_height(np.atleast_2d(Y), wn, CH_BAND, CH_FLANKS)
    if h is None:
        return None
    h = np.asarray(h, dtype=float)
    if h.size == 0 or not np.all(np.isfinite(h)) or h.min() <= 0:
        return None
    return float(h.max() / h.min())


def _height_recovery(wn, Y, raw_wn, raw):
    """``(rho, worst, strong_recovery, strong_slope)`` for the C-H heights, or four ``None``.

    ``rho`` is the correlation of processed against raw heights (does the amplitude ORDERING survive),
    ``worst`` the smallest processed/raw ratio (which trace paid), and the last two are read over the
    STRONG half of the traces — those at or above this cell's median raw height — which is where the
    question "did the baseline remove band" can be asked at all: the pipeline's cost is a roughly
    constant couple of counts per trace, so on a trace whose band is 5 counts tall it is 40 % of the
    height and says nothing about the baseline. ``strong_slope`` is least squares THROUGH THE ORIGIN,
    processed on raw, so it is a bias-free scale factor rather than a fit that can hide a deficit in an
    intercept: measured over the A5 cohort, a fit WITH an intercept reads 0.994 at the shipped default
    and 0.997 under asPLS at 1e4, which eats a fifth of the band — it cannot tell them apart.

    ``None`` rather than a substituted 1.0 when there is nothing to compare against.
    """
    nothing = (None, None, None, None)
    if raw is None or raw_wn is None:
        return nothing
    from raman.analysis.substrate_confound import band_height
    a = band_height(np.atleast_2d(np.asarray(Y, dtype=float)), np.asarray(wn, dtype=float),
                    CH_BAND, CH_FLANKS)
    b = band_height(np.atleast_2d(np.asarray(raw, dtype=float)), np.asarray(raw_wn, dtype=float),
                    CH_BAND, CH_FLANKS)
    if a is None or b is None:
        return nothing
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if a.size != b.size or a.size < 2 or not (np.all(np.isfinite(a)) and np.all(np.isfinite(b))):
        return nothing
    if b.min() <= 0 or np.std(a) <= 0 or np.std(b) <= 0:
        return nothing
    strong = b >= float(np.median(b))
    recovery = float(np.median(a[strong] / b[strong]))
    slope = float(np.dot(b[strong], a[strong]) / np.dot(b[strong], b[strong]))
    return float(np.corrcoef(a, b)[0, 1]), float(np.min(a / b)), recovery, slope


def band_cost_warning(flatness):
    """The sentence saying this baseline removed band, or ``""`` — ONE predicate, read by the panel's
    live note and by the exported caption, so the screen and the page cannot disagree.

    It is a statement about THIS cell's figure and not about the method: 2 of the 97 real A5 cells trip
    it under the shipped default, because on those cells the default really does cost their strong traces
    that much.
    """
    slope = getattr(flatness, "strong_height_slope", None)
    if slope is None or not np.isfinite(slope) or slope >= STRONG_SLOPE_MIN:
        return ""
    kept = getattr(flatness, "strong_height_recovery", None)
    how_much = ("" if kept is None or not np.isfinite(kept)
                else f", and keep a median {100.0 * kept:.0f} % of their raw height")
    return (f"THE BASELINE REMOVED BAND: this cell's strong traces come through at a slope of "
            f"{slope:.3f} against their raw C-H heights{how_much}, below the {STRONG_SLOPE_MIN:.2f} this "
            "figure accepts (1.000 would be untouched). A flatter background is not a better figure — "
            "raise the baseline stiffness, or read the amplitudes off the raw arm.")


def silent_noise(wn, Y):
    """Per trace, the standard deviation over :data:`SILENT_WINDOW` — the noise a band is measured against.

    The same clean null window the flatness diagnostic reads, for the same reason: 1800-2700 reaches into
    the C-H foot, so a "noise" measured across a band is not noise.
    """
    Y = np.atleast_2d(np.asarray(Y, dtype=float))
    m = (np.asarray(wn, dtype=float) >= SILENT_WINDOW[0]) & (np.asarray(wn, dtype=float) <= SILENT_WINDOW[1])
    if m.sum() < 3:
        return np.full(Y.shape[0], np.nan)
    return np.std(Y[:, m], axis=1)


def ch_norm_noise_warning(heights, noise):
    """The sentence naming the traces whose C-H band is noise, or ``""`` — for the per-trace scaling mode.

    A trace is drawn at the SAME visual amplitude as every other one after being divided by its own band
    height, so a 1.7-count band at 3 sigma becomes a full-height shape multiplied 105x more than the
    strongest trace in the figure. That is noise presented as a spectrum, and the figure has to say which
    trace it is: the mode is legitimate and the operator asked for it, so this names rather than refuses.
    """
    h = np.asarray(heights, dtype=float).ravel()
    n = np.asarray(noise, dtype=float).ravel()
    if h.size == 0 or h.size != n.size or not np.isfinite(h).all():
        return ""
    with np.errstate(divide="ignore", invalid="ignore"):
        snr = np.where((n > 0) & np.isfinite(n), h / n, np.inf)
    weak = [k for k in range(h.size) if snr[k] < CH_NORM_MIN_SNR]
    if not weak:
        return ""
    top = float(np.max(h))
    said = "; ".join(f"trace {k + 1} is {h[k]:.1f} counts at {snr[k]:.1f}σ and was multiplied "
                     f"{top / h[k]:.0f}x more than the strongest" for k in weak)
    many = len(weak) > 1
    return (f"EACH TRACE WAS DIVIDED BY ITS OWN C-H HEIGHT, and {len(weak)} of these bands "
            f"{'are' if many else 'is'} below {CH_NORM_MIN_SNR:g}σ of the noise in "
            f"{SILENT_WINDOW[0]:.0f}–{SILENT_WINDOW[1]:.0f} cm⁻¹: {said}. "
            f"{'Their shapes' if many else 'Its shape'} on this figure "
            f"{'are' if many else 'is'} noise, drawn at the same amplitude as the rest.")


#: How far either side of a seeded mark a band's own local maximum is looked for, in cm⁻¹. Wide
#: enough to find a peak the instrument's calibration or the cell's chemistry has shifted (the C-H
#: stretch sits at a median 2932.7 against a mark at 2934, and CH₂ bend at 1448.4 against 1450),
#: narrow enough that the search cannot wander onto the neighbouring band: the closest pair of seeded
#: marks, 1097 and 1180, is 83 cm⁻¹ apart.
MARK_PEAK_SEARCH = 25.0

#: The symbol a band label wears when this cell's own traces do not support the mark. A second symbol
#: beside :data:`NONCONVERGED_MARK` and never confusable with it: that one rides a TRACE's label at the
#: right of the stack, this one rides a BAND's label along the top of the axis.
UNSUPPORTED_MARK_KEY = "‡"

#: The signal-to-noise floor a seeded mark's band must clear on this cell before the figure draws it
#: like a measurement. **The same 3 sigma the module already applies to the C-H band** — see
#: :data:`CH_NORM_MIN_SNR` — against the same noise, the per-trace standard deviation over
#: :data:`SILENT_WINDOW`. It was applied only to the per-trace-scaling mode; the seeded marks got no
#: test at all, and the 2026-09-25 review measured what that costs: on cell 860 of A5 the "Amide III"
#: mark at 1300 cm⁻¹ has a median SNR of 1.4, seven of ten traces below 3 sigma and four of
#: ten sitting BELOW ZERO at the mark, and it was drawn in exactly the style of the CH₂ bend mark
#: at 1450, whose median SNR on the same cell is 5.2.
MARK_MIN_SNR = CH_NORM_MIN_SNR


@dataclass(frozen=True)
class MarkSupport:
    """Whether one seeded mark is standing on a band THIS cell actually shows.

    Two independent ways for a mark to be unsupported, and they are different facts about the figure:

    * **Not resolved.** No local maximum inside :data:`MARK_PEAK_SEARCH` of the mark is interior to the
      search window on most traces — the search keeps returning the window's own edge, which is
      what a monotone flank does. The seeded "CH₂ stretch" at 2850 cm⁻¹ is this on both
      A5 cells: an interior maximum on 1 of 10 traces (cell 550) and 0 of 10 (cell 860), the first
      derivative at the mark reading +1.9 and +2.6 counts per cm⁻¹, and the value at the mark
      21-31 % of the 2934 peak's. It is the rising flank of the C-H envelope, not a band. The SNR there
      is fine, which is exactly why a noise test alone would pass it.
    * **At the noise.** The band is resolved but its height is not above :data:`MARK_MIN_SNR` of this
      cell's own noise on most traces.

    Either one means the mark annotates where a band WOULD be, not a band that is there — and the
    figure now draws it differently and says so, rather than leaving it in the style of the marks that
    are real. This matters past cosmetics: the project's lipid/protein work asks for a CH₂/CH₃
    ratio, and a mark drawn like a band at 2850 implies an amplitude can be read there that cannot.
    """
    wavenumber: float
    label: str
    n_traces: int
    resolved_on: int
    median_snr: float
    below_snr: int

    @property
    def resolved(self) -> bool:
        return self.resolved_on * 2 > self.n_traces

    @property
    def quiet(self) -> bool:
        """Whether the band is DOWN in the noise — the failure the SNR test catches.

        A non-finite median is "the noise was not measurable here", not "the band is weak", and it
        makes no claim: a display crop that excludes :data:`SILENT_WINDOW` would otherwise condemn
        every mark on the figure for a reason that is about the crop.
        """
        return bool(np.isfinite(self.median_snr)
                    and (self.median_snr < MARK_MIN_SNR or self.below_snr * 2 > self.n_traces))

    @property
    def weak(self) -> bool:
        return (not self.resolved) or self.quiet

    def suffix(self) -> str:
        """The mark the label on the axis wears, or ``""`` for a supported mark.

        A SYMBOL, not the words. The words read better and they cost the figure real amplitude: these
        labels hang down the axis, :func:`_fit_mark_headroom` reserves the strip they need above the
        traces, and " (no peak here)" on the C-H label — which stands over the tallest part of the
        page — more than doubled the label's length and took the traces from 0.79 of the y range
        down to 0.63 at a single-column width. The distinction between the two failures is kept, in the
        caption, where a sentence is free.
        """
        if not self.weak:
            return ""
        return " " + UNSUPPORTED_MARK_KEY

    def words(self) -> str:
        """The clause naming this mark in the caption, with the measurement that condemned it."""
        if not self.weak:
            return ""
        if not self.resolved:
            return (f"{self.label} at {self.wavenumber:g} cm⁻¹ has no local maximum within "
                    f"{MARK_PEAK_SEARCH:g} cm⁻¹ either side on "
                    f"{self.n_traces - self.resolved_on} of {self.n_traces} traces")
        return (f"{self.label} at {self.wavenumber:g} cm⁻¹ sits at a median "
                f"{self.median_snr:.1f}σ of this cell's noise, with {self.below_snr} of "
                f"{self.n_traces} traces below {MARK_MIN_SNR:g}σ")


def mark_support(wn, Y, wavenumber, label="", noise=None):
    """:class:`MarkSupport` for one mark, measured on the traces the figure DRAWS.

    On the drawn traces rather than on the raw block, because the question is what a reader of this
    page can see at that mark — and the drawn traces are the processed ones.
    """
    wn = np.asarray(wn, dtype=float).reshape(-1)
    Y = np.atleast_2d(np.asarray(Y, dtype=float))
    w = float(wavenumber)
    sd = silent_noise(wn, Y) if noise is None else np.asarray(noise, dtype=float)
    m = (wn >= w - MARK_PEAK_SEARCH) & (wn <= w + MARK_PEAK_SEARCH)
    inside = 0
    if int(m.sum()) >= 3:
        for row in Y[:, m]:
            j = int(np.argmax(row))
            inside += int(0 < j < int(m.sum()) - 1)
    at = np.array([float(np.interp(w, wn, row)) for row in Y])
    with np.errstate(divide="ignore", invalid="ignore"):
        snr = np.where((sd > 0) & np.isfinite(sd), at / sd, np.nan)
    below = int(np.sum(snr[np.isfinite(snr)] < MARK_MIN_SNR))
    # A window with no measurable noise (a fixture of straight lines, a display crop that excludes the
    # silent region) gives an all-NaN ratio. nan is carried through rather than substituted, and
    # `quiet` reads a non-finite median as "not above the floor" - the honest reading of "nothing here
    # was measured against anything".
    usable = snr[np.isfinite(snr)]
    return MarkSupport(wavenumber=w, label=str(label), n_traces=int(Y.shape[0]),
                       resolved_on=inside,
                       median_snr=float(np.median(usable)) if usable.size else float("nan"),
                       below_snr=below)


def mark_supports(inputs):
    """:class:`MarkSupport` for every seeded mark inside the DISPLAYED window, in drawing order."""
    cfg = inputs.settings
    lo, hi = float(cfg["display_from"]), float(cfg["display_to"])
    noise = silent_noise(inputs.wavenumbers, inputs.traces)
    return tuple(mark_support(inputs.wavenumbers, inputs.traces, float(line["wavenumber"]),
                              label=str(line["label"]), noise=noise)
                 for line in cfg["annotation_lines"] if lo <= float(line["wavenumber"]) <= hi)


def unsupported_marks_warning(inputs):
    """The sentence naming the marks this cell's own traces do not support, or ``""``.

    In the SHORT caption, not behind Detailed Notes: a mark drawn on the page is a claim the figure
    makes, and a reader cannot measure it off the picture.
    """
    weak = [m for m in mark_supports(inputs) if m.weak]
    if not weak:
        return ""
    return (f"{len(weak)} of the marks on this figure are NOT supported by this cell's own traces: "
            + "; ".join(m.words() for m in weak)
            + f". Each is drawn dotted and pale and labelled {UNSUPPORTED_MARK_KEY} on the axis "
              "— they show where a band would be, not a band that is here.")


def ch_band_range(inputs):
    """``(heights, snr)`` of the C-H band on every drawn trace, or ``(None, None)``.

    The height is the local two-flank estimator the rest of the module uses, so it is the same number
    the flatness diagnostic compares against the raw block; the noise is this cell's own standard
    deviation over :data:`SILENT_WINDOW`.
    """
    from raman.analysis.substrate_confound import band_height
    h = band_height(inputs.traces, inputs.wavenumbers, CH_BAND, CH_FLANKS)
    if h is None:
        return None, None
    noise = silent_noise(inputs.wavenumbers, inputs.traces)
    h = np.asarray(h, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        snr = np.where((noise > 0) & np.isfinite(noise), h / noise, np.inf)
    return h, snr


def ch_range_words(inputs):
    """What the scale bar is worth: the largest and smallest C-H band on the page, and whether the
    smallest is a band at all.

    Printed UNCONDITIONALLY beside the bar, and deliberately not behind a threshold. The bar states a
    number of counts, which invites a reader to measure any band on the page against it; the honest
    accompaniment is the range it will be measured over and the noise the small end sits in. On cell
    550 of A5 the bar is 100 counts and the weakest C-H band is 4.9 counts at 3.0 sigma — 5 % of
    the bar, and exactly the module's own :data:`MARK_MIN_SNR` floor. Nothing on the page said so.
    """
    h, snr = ch_band_range(inputs)
    if h is None or h.size == 0 or not np.all(np.isfinite(h)):
        return ""
    k = int(np.argmin(h))
    out = (f" The C-H bands on this page run {float(np.max(h)):.1f} down to {float(h[k]):.1f} counts, "
           f"the weakest on trace {k + 1} at {float(snr[k]):.1f}σ of this cell's noise")
    # Judged on the number the sentence PRINTS, not on the unrounded one: a page that reads "3.0σ"
    # and does not warn is telling a reader the trace cleared a floor it is printed as sitting on.
    if round(float(snr[k]), 1) <= MARK_MIN_SNR:
        return out + (f" — at or below the {MARK_MIN_SNR:g}σ this figure treats as a band, "
                      "so do not read an amplitude off it against the bar.")
    return out + "."


def flatness_of(wn, Y, raw_wn=None, raw=None):
    """:class:`Flatness` for a processed block ``Y`` on axis ``wn``, against the raw block it came from."""
    Y = np.atleast_2d(np.asarray(Y, dtype=float))
    wn = np.asarray(wn, dtype=float)
    spans = _span_across(wn, Y, SILENT_WINDOW)
    a = _window_mean(wn, Y, CLIMB_WINDOWS[0])
    b = _window_mean(wn, Y, CLIMB_WINDOWS[1])
    climb = (b - a) if (a is not None and b is not None) else np.zeros(Y.shape[0])
    m = (wn >= TILT_WINDOW[0]) & (wn <= TILT_WINDOW[1])
    tilt = (np.array([abs(np.polyfit(wn[m], row[m], 1)[0]) * 1000.0 for row in Y])
            if m.sum() >= 3 else np.zeros(Y.shape[0]))
    ratio = ch_amplitude_ratio(wn, Y)
    raw_ratio = (ch_amplitude_ratio(np.asarray(raw_wn, dtype=float), np.asarray(raw, dtype=float))
                 if raw is not None and raw_wn is not None else None)
    change = (100.0 * (ratio - raw_ratio) / raw_ratio
              if (ratio is not None and raw_ratio) else None)
    rho, worst_recovery, strong_recovery, strong_slope = _height_recovery(wn, Y, raw_wn, raw)
    return Flatness(
        silent_window=SILENT_WINDOW,
        silent_span=float(np.median(spans)), worst_silent_span=float(np.max(spans)),
        climb=float(np.mean(climb)), worst_climb=float(np.max(np.abs(climb))),
        worst_tilt=float(np.max(tilt)),
        ch_ratio=ratio, raw_ch_ratio=raw_ratio, ratio_change_pct=change,
        height_rho=rho, worst_height_recovery=worst_recovery,
        strong_height_recovery=strong_recovery, strong_height_slope=strong_slope)


# --------------------------------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------------------------------
@dataclass
class FigureInputs:
    """Everything the renderer draws, and everything the sidecar records, for ONE cell.

    ``traces`` are on the DISPLAY window (``wavenumbers``), in stacking order: row 0 is the trace drawn
    at the bottom, ``offsets[0]``. The analysis window the baseline was fitted on is recorded in
    ``preprocess_params`` and stated in :meth:`provenance_rows`, because the two crops are different
    things and confusing them is worth up to 61 % of the plotted amplitude.
    """
    wavenumbers: np.ndarray
    traces: np.ndarray
    offsets: np.ndarray
    step: float
    span: float
    order: PointOrder
    sub_indices: tuple
    positions: tuple
    ch_heights: Optional[np.ndarray]
    flatness: Flatness
    preprocess_params: dict
    settings: dict
    scale: FigureScale
    cell_id: Optional[int] = None
    well: Optional[str] = None
    #: How the well got its name — "" when it was recorded by the acquisition, otherwise a phrase naming
    #: the weaker source it was taken from, which the caption prints. A figure that cannot identify its
    #: sample is unusable in a paper, and a BLANK well reads as "no well recorded" rather than as "this
    #: route carries none".
    well_source: str = ""
    normalised: bool = False
    blank_subtracted: bool = False
    position_source: str = "recorded"
    notes: tuple = ()
    baseline_nonconverged: Optional[int] = None
    #: WHICH traces carry a baseline the solver never converged, as indices into the STACK (row 0 is the
    #: bottom trace). A count alone puts the suspicion on all ten traces and the mark on none.
    nonconverged_rows: tuple = ()
    #: How the offsets above were chosen, and the per-pair clearance they achieve. Carried on the record
    #: rather than recomputed by each reader, so the figure, the caption, the sidecar and the panel's
    #: warning are all quoting one measurement of one stack.
    spacing: Optional[StackSpacing] = None

    @property
    def n_traces(self) -> int:
        return int(self.traces.shape[0])

    @property
    def distance_label(self) -> str:
        return f"{self.order.words} ({self.order.units})"

    def provenance_rows(self):
        """``(label, value)`` rows for the sidecar CSV and the figure's provenance block.

        Nothing in this app writes any provenance into an exported figure beyond the DPI tag today. A
        figure that goes into a paper needs to be able to say which pixel size, which baseline, which
        crop and which position provenance produced it.
        """
        cfg = self.settings
        shape = self.order.cell_shape or OrderingShape(units=self.order.units)
        tied = tied_pairs(self.order)
        rows = [
            ("well", str(self.well or "")),
            ("well_source", self.well_source or ("recorded by the acquisition" if self.well else "")),
            ("cell_id", "" if self.cell_id is None else str(int(self.cell_id))),
            ("n_measured_points", str(self.n_traces)),
            ("ordering", self.order.mode),
            ("ordering_coordinate", self.order.words),
            ("distance_units", self.order.units),
            # The shape of the cell being drawn, and how lossy the projection onto one coordinate was.
            # Recorded here so a reader can check the sentence printed on the figure, and so a cohort of
            # exported figures can be sorted by how much each one's ordering actually summarises.
            ("cell_elongation", "" if shape.elongation is None else f"{shape.elongation:.4g}"),
            # NAMED for what they are. "mask_spread_long" was read as a length beside a distance
            # column that is a full range, and the two differ by a factor of ~2.3-2.9 on these cells.
            ("mask_sd_long", "" if shape.long_sd is None else f"{shape.long_sd:.4g}"),
            ("mask_sd_short", "" if shape.short_sd is None else f"{shape.short_sd:.4g}"),
            ("mask_extent_long", "" if shape.long_extent is None else f"{shape.long_extent:.4g}"),
            ("mask_extent_short", "" if shape.short_extent is None else f"{shape.short_extent:.4g}"),
            ("long_axis_direction_ci_deg", "" if shape.axis_ci_deg is None
             else f"{shape.axis_ci_deg:.4g}"),
            ("ordering_spread_kept", f"{shape.kept:.4g}"),
            ("ordering_spread_discarded", f"{shape.discarded:.4g}"),
            ("ordering_spread_kept_fraction", f"{shape.kept_fraction:.4g}"),
            ("ordering_unsupported_adjacent_pairs", f"{len(shape.unsupported)}/{shape.n_pairs}"),
            ("ordering_is_a_weak_summary", str(bool(shape.weak))),
            ("tied_distance_labels", ",".join(
                f"{self.sub_indices[k]}+{self.sub_indices[k + 1]}" for k in tied)),
            ("um_per_px", "" if self.scale.um_per_px is None else f"{self.scale.um_per_px:.6g}"),
            ("um_per_px_source", str(self.scale.source or "not recorded")),
            ("um_per_px_in_force_words", self.scale.words),
            ("analysis_window_cm-1", f"{ANALYSIS_WINDOW[0]:g}-{ANALYSIS_WINDOW[1]:g}"),
            ("display_window_cm-1", f"{cfg['display_from']:g}-{cfg['display_to']:g}"),
            ("blank_subtracted", str(bool(self.blank_subtracted))),
            ("per_trace_ch_normalised", str(bool(self.normalised))),
            ("stack_spacing_rule", str(cfg["trace_spacing_mode"])),
            ("stack_spacing_multiple", f"{cfg['trace_spacing']:g}"),
            ("stack_pooled_span_counts", f"{self.span:.10g}"),
            ("stack_step_counts", f"{self.step:.10g}"),
        ] + self.spacing_rows() + [
            ("position_source", self.position_source),
            ("silent_window_cm-1", f"{SILENT_WINDOW[0]:g}-{SILENT_WINDOW[1]:g}"),
            ("silent_flatness_counts_median", f"{self.flatness.silent_span:.4g}"),
            ("silent_flatness_counts_worst", f"{self.flatness.worst_silent_span:.4g}"),
            ("climb_counts", f"{self.flatness.climb:.4g}"),
            ("ch_amplitude_ratio", "" if self.flatness.ch_ratio is None
             else f"{self.flatness.ch_ratio:.4g}"),
            ("ch_amplitude_ratio_raw", "" if self.flatness.raw_ch_ratio is None
             else f"{self.flatness.raw_ch_ratio:.4g}"),
            # Recorded WITH the ratio, because the ratio is a max/min and the weakest trace sets it.
            ("ch_height_rho_processed_vs_raw", "" if self.flatness.height_rho is None
             else f"{self.flatness.height_rho:.4f}"),
            ("ch_worst_trace_height_recovery", "" if self.flatness.worst_height_recovery is None
             else f"{self.flatness.worst_height_recovery:.4g}"),
            # The ACCEPTANCE measure, recorded with the floor it was judged against.
            ("ch_strong_trace_height_recovery", "" if self.flatness.strong_height_recovery is None
             else f"{self.flatness.strong_height_recovery:.4g}"),
            ("ch_strong_trace_height_slope", "" if self.flatness.strong_height_slope is None
             else f"{self.flatness.strong_height_slope:.4g}"),
            ("ch_strong_trace_height_slope_floor", f"{STRONG_SLOPE_MIN:g}"),
            ("baseline_nonconverged_rows", "" if self.baseline_nonconverged is None
             else str(int(self.baseline_nonconverged))),
            # The count says how many; this says WHICH, by the sub-index the acquisition gave the point,
            # so a reader of the table can find the marked trace on the page and the point on the image.
            ("baseline_nonconverged_sub_indices",
             ",".join(str(self.sub_indices[k]) for k in self.nonconverged_rows)),
        ]
        rows += [("preprocess." + k, str(v)) for k, v in sorted(self.preprocess_params.items())]
        rows += [("note", n) for n in self.notes]
        return rows

    def spacing_rows(self):
        """The stack's clearance, as rows for the sidecar — the proof that no two traces touch.

        A reader who wants to know whether this published figure overlaps should not have to measure
        the picture: the worst gap, the clearance it was judged against, how many pairs failed it and
        every offset are all here, in counts on the drawn traces.
        """
        sp = self.spacing
        if sp is None:
            return []
        return [
            # The DRAWN multiple beside the typed one. `stack_spacing_multiple` is what the operator
            # typed and `stack_step_counts` is what was drawn; between them there was no row saying that
            # the two disagree, so a table reader could not tell a raised stack from an obeyed one.
            ("stack_effective_multiple", f"{sp.effective_multiple:.4g}"),
            ("stack_offsets_equal", str(bool(sp.equal))),
            ("stack_offsets_counts", ",".join(f"{v:.4g}" for v in sp.offsets)),
            ("stack_clearance_counts", f"{sp.clearance:.4g}"),
            ("stack_clearance_window_cm-1", f"{SILENT_WINDOW[0]:g}-{SILENT_WINDOW[1]:g}"),
            ("stack_tightest_gap_counts", "" if not sp.gaps else f"{min(sp.gaps):.4g}"),
            ("stack_pairs_below_clearance", f"{len(sp.failing)}/{len(sp.gaps)}"),
            ("stack_pairs_overlapping", f"{len(sp.crossing)}/{len(sp.gaps)}"),
        ]

    def caption_lines(self):
        """The caption, including what the figure NO LONGER shows.

        A figure whose background has been removed can be over-read in specific ways, so each is said
        out loud: zero is "background removed" and not "detector dark", so no absolute count level can be
        read off the page; arPLS absorbs broad substrate/fluorescence structure along with the rest of
        the curved background, so the figure supports an argument about BANDS and not about broad
        background; and the well's own mean blank was subtracted before any of that, which is the
        LARGEST single subtraction in the pipeline and the one whose consequence is visible on the page.

        The sentences that are WARNINGS — the blank/coverslip statement, the amplitude-comparability
        one, the unsupported marks, the band-cost measurement and every carried note — are NOT here:
        they live in :func:`figure_warnings`, which the SHORT caption prints too. They were in this
        list, which meant the short caption withheld them, which is the defect the 2026-09-25 review
        found on cell 550 (a drawn across-trace amplitude ratio 57 % larger than the raw one, with the
        sentence saying so behind an off-by-default checkbox and the reassuring half still printed).

        The blank sentences were missing until the 2026-09-24 review. The blank carries ~97 counts of the
        coverslip's 1097 cm⁻¹ band, so wherever the cell displaces the coverslip the subtraction
        over-corrects: measured over all 97 ten-point cells of the A5 bundle, the median trace sits BELOW
        ZERO at the seeded "Glass" mark 1097 on 37 of them and at 569 on 40, down to −45 counts. Those
        two marks are the figure's own "this cannot change chemically" control, so a reader who is not
        told about the blank sees two bands labelled Glass pointing at troughs.

        Absolute heights are good to a few percent, and the cost is stated as a COUNT rather than only as
        a percentage: measured over 25 real cells, Savitzky-Golay 9/3 takes a median 2.4 counts of
        apparent C-H height off each trace — about 5 % of the broad C-H stretch, not the 2.4 % this
        docstring claimed before the review — so a trace whose band is a few counts tall loses a large
        fraction of it while the figure barely changes. Ratios and orderings are what this figure is for.
        """
        cfg = self.settings
        lines = []
        if cfg["baseline_enabled"]:
            lines.append(method_words(self))
            lines.append(
                "Zero on the intensity axis is BACKGROUND REMOVED, not detector dark: the flat "
                "pedestal is gone, so no absolute count level can be read off this figure. The "
                "baseline also absorbs broad substrate and fluorescence structure, so the figure "
                "argues about bands, not about broad background.")
        else:
            lines.append("No baseline was subtracted: these traces still carry the detector pedestal "
                         "and the coverslip's broad background.")
        if self.well and self.well_source:
            lines.append(f"Well {self.well} is identified {self.well_source} — this acquisition "
                         "recorded no well id of its own.")
        lines.append(self.flatness.note())
        return lines


#: Below this processed/raw C-H height ratio on the WORST-recovered trace, the comparability sentence
#: is a warning rather than a statement. The same number as :data:`STRONG_SLOPE_MIN` and for a related
#: reason, but it is NOT an acceptance floor and nothing is refused by it: the pipeline costs each
#: trace a roughly constant couple of counts, so a weak trace losing a large FRACTION says little about
#: the baseline — and a great deal about the across-trace amplitude ratio the figure prints, which
#: is a max/min the weakest trace sets. On cell 550 of A5 the worst trace keeps 62 % while the strong
#: traces keep 97 %, and the drawn ratio comes out 57 % above the raw one.
WORST_RECOVERY_WARN = STRONG_SLOPE_MIN


def method_words(inputs):
    """The one sentence that enumerates the processing — EVERY step of it, and both windows.

    The short form of this sentence used to be built from the baseline, the denoiser, the blank and the
    normalisation only, so it dropped "despike at 7 sigma" while asserting a complete list; despiking is
    on by default and is scientifically load-bearing here (the project carries an open finding that
    un-despiked spikes feed a difference of means). It also named the ANALYSIS crop while the axis
    beside it was drawn over a different window, which a reader cannot reconcile. Both windows are
    named now, and they are named as what they are.
    """
    cfg = inputs.settings
    bits = []
    if cfg["despike_enabled"]:
        bits.append(f"despike at {cfg['despike_threshold']:g}σ")
    bits.append(f"{cfg['baseline_method']} baseline at λ = "
                f"1e{int(cfg['baseline_lam_exponent'])} fitted per trace" if cfg["baseline_enabled"]
                else "no baseline")
    if cfg["denoise_enabled"]:
        bits.append(f"Savitzky-Golay {int(cfg['sg_window'])}/{int(cfg['sg_polyorder'])}")
    bits.append("this well's mean blank subtracted" if inputs.blank_subtracted
                else "no blank subtracted")
    bits.append("no normalisation")
    return (f"{inputs.n_traces} measured points, every one processed with the SAME parameters: "
            + ", ".join(bits)
            + f". Fitted over {ANALYSIS_WINDOW[0]:g}–{ANALYSIS_WINDOW[1]:g} cm⁻¹ and "
              f"drawn over {cfg['display_from']:g}–{cfg['display_to']:g} cm⁻¹.")


def substrate_marks(inputs):
    """The wavenumbers of the SUBSTRATE marks inside the drawn window, low to high.

    Read off the settings rather than seeded, because the marks are editable and the sentences about
    them have to name the ones the figure actually drew.
    """
    lo, hi = float(inputs.settings["display_from"]), float(inputs.settings["display_to"])
    return sorted(float(ln["wavenumber"]) for ln in inputs.settings["annotation_lines"]
                  if ln["kind"] == ANNOTATION_SUBSTRATE and lo <= float(ln["wavenumber"]) <= hi)


def substrate_over_cell(inputs):
    """``(substrate counts, C-H counts, ratio)`` for the tallest marked substrate band, or ``None``.

    Measured on the traces the figure draws: the median across traces of the largest value within
    ±10 cm⁻¹ of the mark, against the median C-H band height. It is the number that says
    how completely the coverslip dominates a figure drawn with no blank subtracted — 2.6x on cell
    550 of A5 and 4.7x on cell 860 — and a reader of the picture alone cannot get it.
    """
    subs = substrate_marks(inputs)
    h, _snr = ch_band_range(inputs)
    if not subs or h is None or h.size == 0:
        return None
    wn = np.asarray(inputs.wavenumbers, dtype=float)
    best = 0.0
    for w in subs:
        m = (wn >= w - 10.0) & (wn <= w + 10.0)
        if m.any():
            best = max(best, float(np.median(np.max(inputs.traces[:, m], axis=1))))
    ch = float(np.median(h))
    if not (np.isfinite(best) and np.isfinite(ch) and ch > 0):
        return None
    return best, ch, best / ch


def glass_control_words(inputs):
    """What the marked substrate bands are, when no blank was subtracted — or the opposite
    statement when one was.

    On the SHORT caption either way. With the blank off (the operator's instruction, and the default),
    the two tallest peaks on every trace of the page are the coverslip, and the sentence saying so was
    behind the Detailed Notes checkbox while the default caption mentioned the blank only as
    "no blank subtracted" inside a parameter list. The new counts scale bar makes that worse, not
    better: it invites a reader to measure a 1097 cm⁻¹ peak 2.6–4.7x the height of the
    only real cell band on the page and believe they measured the cell.
    """
    at = ", ".join(f"{w:g}" for w in substrate_marks(inputs)) or "the substrate marks"
    if inputs.blank_subtracted:
        return ("This well's own MEAN BLANK was subtracted from every trace before the baseline was "
                f"fitted. The blank carries the coverslip's own glass bands, so at {at} cm\u207b\u00b9 "
                "a trace can sit BELOW ZERO where the cell displaces the coverslip and a mark labelled "
                "Glass can point at a trough. That is the subtraction, not the chemistry.")
    measured = substrate_over_cell(inputs)
    how = ""
    if measured is not None:
        sub, ch, ratio = measured
        how = (f" — the tallest of them stands at a median {sub:.0f} counts against {ch:.0f} at "
               f"the C-H stretch, {ratio:.1f}x")
    return (f"NO BLANK WAS SUBTRACTED, so every trace still carries this well's coverslip: the marks "
            f"at {at} cm\u207b\u00b9 stand on the SUBSTRATE and are the figure's control, not its "
            "subject" +
            how + ". They do not bound the substrate either — it contributes across this whole "
            f"window and only these {len(substrate_marks(inputs))} of its bands are marked.")


def amplitude_words(inputs):
    """``(sentence, is_warning)`` on whether the drawn heights may be compared with each other.

    The claim and the number that qualifies it must not be separated by a checkbox. The short caption
    used to assert "no normalisation, so the heights are comparable" and leave the measurement — on
    cell 550 of A5, a drawn across-trace C-H amplitude ratio of 25.48 against 16.21 raw, +57.2 % —
    in the detailed notes, which ship off. No existing guard fired, because
    :func:`band_cost_warning` reads the STRONG traces' slope (0.969 there, comfortably above its floor)
    and the inflation is made by the weakest trace, which keeps 62 % of its raw height.
    """
    if inputs.normalised:
        return ("Each trace was divided by its OWN C-H height, so the traces are SHAPES and their "
                "heights are NOT comparable between traces.", True)
    flat = inputs.flatness
    head = "No trace was normalised, so the heights are comparable between traces"
    if flat.ch_ratio is None or flat.raw_ch_ratio is None:
        return head + ".", False
    worst = flat.worst_height_recovery
    tail = (f" — with the pipeline's own cost on them: the across-trace C-H amplitude ratio drawn "
            f"here is {flat.ch_ratio:.2f} against {flat.raw_ch_ratio:.2f} on the raw spectra "
            f"({flat.ratio_change_pct:+.0f} %)")
    if worst is None or not np.isfinite(worst):
        return head + tail + ".", False
    tail += (f", because the worst-recovered trace keeps {100.0 * worst:.0f} % of its raw height "
             f"while the strong traces keep {100.0 * (flat.strong_height_recovery or 0.0):.0f} %")
    if worst < WORST_RECOVERY_WARN:
        return ("CAUTION, " + head[0].lower() + head[1:] + tail
                + ". The amplitude RANGE on this page is wider than the raw one by that much.", True)
    return head + tail + ".", False


def figure_warnings(inputs):
    """Every sentence that must reach the page whatever Detailed Notes says.

    Detailed Notes decides how much DESCRIPTION is printed. It may not decide whether the figure states
    its own limits: the 2026-09-25 review found the amplitude caveat, the coverslip statement and the
    flatness/band-cost measurement all behind an off-by-default checkbox, with the reassuring halves of
    the same sentences still on the page. So the short caption carries these, and only the descriptive
    remainder is counted as withheld.
    """
    out = [glass_control_words(inputs)]
    said, _warn = amplitude_words(inputs)
    out.append(said)
    out += [band_cost_warning(inputs.flatness), unsupported_marks_warning(inputs)]
    out += list(inputs.notes)
    return tuple(n for n in out if n)


def warning_count(inputs):
    """How many of :func:`figure_warnings` are warnings rather than plain statements — the number
    the short caption's last sentence quotes."""
    _said, warn = amplitude_words(inputs)
    return int(bool(band_cost_warning(inputs.flatness))) + int(bool(unsupported_marks_warning(inputs))) \
        + int(warn) + len([n for n in inputs.notes if n])


def _pooled_span(traces):
    """The pooled 1st–99th-percentile span of the plotted traces.

    The stack step is a MULTIPLE of this rather than a raw count so the spacing control stays sensible
    when the baseline or the display crop changes — 0.62 reproduces the prototype exactly (span 328.7
    counts → step 203.8 on its chord) and 0.00 overlays the traces. Percentiles rather than min/max
    because one cosmic spike would otherwise set the spacing for the whole figure.
    """
    flat = np.asarray(traces, dtype=float).reshape(-1)
    if flat.size == 0:
        return 0.0
    lo, hi = np.percentile(flat, [1.0, 99.0])
    return float(max(0.0, hi - lo))


# --------------------------------------------------------------------------------------------------
# How far apart the traces are stacked, and the arithmetic that proves they do not touch
# --------------------------------------------------------------------------------------------------


def stack_gaps(traces, offsets):
    """The vertical clearance of every adjacent pair of traces AS DRAWN, in counts, bottom pair first.

    ``gaps[k]`` is the SMALLEST vertical distance anywhere in the plotted window between trace ``k``
    and the trace stacked above it, so it is positive exactly when the two never touch and its
    magnitude is how much white is left at their closest point. The traces passed in are the ones the
    renderer draws — already cropped to the display window — because cropping changes which peaks are
    in view and so changes the answer.

    This is the one definition of "do these two traces overlap": the panel's warning, the automatic
    spacing and the tests all read it, so none of them can disagree about what an overlap is.
    """
    Y = np.atleast_2d(np.asarray(traces, dtype=float))
    off = np.asarray(offsets, dtype=float).reshape(-1)
    if Y.shape[0] < 2 or off.size != Y.shape[0] or Y.shape[1] == 0:
        return ()
    drawn = Y + off[:, None]
    return tuple(float(np.min(drawn[k + 1] - drawn[k])) for k in range(Y.shape[0] - 1))


def pair_rises(traces):
    """Per adjacent pair, how far apart the two traces must be offset to exactly touch, in counts.

    ``rises[k] = max over the plotted channels of (lower - upper)``, which makes the whole rule exact:
    with an offset increment ``d`` between the pair, :func:`stack_gaps` returns ``d - rises[k]``
    identically, so the step that buys any wanted clearance can be solved for rather than searched.

    It is deliberately NOT ``max(lower) - min(upper)``. That bound assumes the lower trace's tallest
    point and the upper trace's lowest point land at the same wavenumber; they do not, and on cell 860
    of the A5 bundle it asks for 200.5 counts where the pair actually needs 137.8 — a 46 % taller
    figure bought for nothing.
    """
    Y = np.atleast_2d(np.asarray(traces, dtype=float))
    if Y.shape[0] < 2 or Y.shape[1] == 0:
        return ()
    return tuple(float(np.max(Y[k] - Y[k + 1])) for k in range(Y.shape[0] - 1))


#: How much of one trace ROW the white gap at the tightest point has to be, as a fraction.
#:
#: This is the term that gives the stack ROOM, in counts, and it is a function of the cell alone — the
#: row it is a tenth of is the row the automatic rule derives from the cell's own worst pair rise, not
#: the row a typed multiple happened to ask for. On the four real geometries this figure is drawn at —
#: the shipped 16.50 x 9.40 in, the 7.00 in height a four-trace cell derives, a 7 in single-column
#: width and a deliberately squashed 6 in height — the 1.1 pt stroke measures 2.5, 2.5, 3.8 and 5.9 %
#: of the stack's row spacing, so a tenth of a row is wider than the shipped ink at every one of them
#: and leaves 4-7.5 % of a row of actual white at the closest point: 2.7 pt on the shipped page, 0.7 pt
#: on the squashed one.
#:
#: The first build of this rule used the cell's own noise band alone (5.6 counts on cell 860, and that
#: IS the resolution limit of the page) — and the rendered figure showed the two traces kissing at the
#: C-H peak, because 5.6 counts is 1.5 pt there and 1.1 pt of it is ink. The raster is why this
#: constant exists; :func:`noise_band` survives as the floor under it.
#:
#: What it is NOT is a guarantee about the ink, because the operator can ask for a 10 pt stroke and a
#: tenth of a row is between 0.7 and 2.7 pt. The ink is capped instead, against the geometry of the
#: page it is actually drawn on — see :func:`trace_ink`.
CLEARANCE_FRACTION = 0.10


def noise_band(wavenumbers, traces):
    """The counts a reader cannot resolve on this cell: the traces' own peak-to-peak wiggle.

    A white gap narrower than the wiggle of the two lines bounding it cannot be read as a gap. The
    measure is each trace's peak-to-peak excursion over a window where nothing is happening
    (:data:`SILENT_WINDOW`, this project's clean null), medianed over the traces: 5.58, 5.63 and 5.94
    counts on the three real A5 cells, about 4x the per-trace standard deviation.

    It is the FLOOR under the clearance, not the clearance — being larger than the noise does not make
    a gap visible if the ink is wider still, which is what :data:`CLEARANCE_FRACTION` measures.

    When the display crop excludes the silent window the same measure is taken over the QUIETEST
    window of the same width that is actually drawn, rather than falling back to zero and letting the
    traces touch. On the real cells that scan lands on 1852-2152 cm-1 and returns within 7 % of the
    silent-window number, so the two rules agree where both apply.
    """
    wn = np.asarray(wavenumbers, dtype=float).reshape(-1)
    Y = np.atleast_2d(np.asarray(traces, dtype=float))
    if Y.size == 0 or wn.size != Y.shape[1]:
        return 0.0
    width = float(SILENT_WINDOW[1] - SILENT_WINDOW[0])
    if wn.min() <= SILENT_WINDOW[0] and wn.max() >= SILENT_WINDOW[1]:
        starts = [float(SILENT_WINDOW[0])]
    else:
        stop = max(float(wn.min()), float(wn.max()) - width)
        starts = list(np.linspace(float(wn.min()), stop, 25))
    seen = [_band_excursion(wn, Y, lo, width) for lo in starts]
    seen = [v for v in seen if v is not None]
    if not seen:
        seen = [float(np.median(Y.max(axis=1) - Y.min(axis=1)))]
    return float(max(0.0, min(seen)))


def _band_excursion(wn, Y, lo, width):
    """Median per-trace peak-to-peak counts inside ``[lo, lo + width]``, or ``None`` if too few
    channels fall in it to measure anything."""
    m = (wn >= lo) & (wn <= lo + width)
    if m.sum() < 3:
        return None
    band = Y[:, m]
    return float(np.median(band.max(axis=1) - band.min(axis=1)))


@dataclass(frozen=True)
class StackSpacing:
    """Where each trace sits vertically, and the measurement that says the stack is readable.

    Everything here is in counts on the drawn traces. ``rises`` and ``gaps`` are per adjacent pair,
    bottom pair first; ``offsets`` is per trace, bottom trace first, and is what the renderer draws at.
    """
    mode: str
    offsets: tuple
    rises: tuple
    gaps: tuple
    #: The white a pair must keep at its closest point: a tenth of the row spacing, floored at the
    #: cell's own noise band. One number for the whole figure — see :func:`spacing_plan`.
    clearance: float
    #: The floor that clearance sits on, kept separately because it is what the page quotes when it
    #: explains where the number came from.
    noise: float
    span: float
    typed_step: float

    @property
    def equal(self) -> bool:
        """Whether every trace is offset from the one below it by the SAME amount."""
        d = np.diff(np.asarray(self.offsets, dtype=float))
        return bool(d.size == 0 or np.allclose(d, d[0], rtol=0.0, atol=1e-9))

    @property
    def step(self) -> float:
        """The offset increment — the mean of them when the mode made them unequal."""
        d = np.diff(np.asarray(self.offsets, dtype=float))
        return 0.0 if d.size == 0 else float(np.mean(d))

    @property
    def failing(self) -> tuple:
        """The pairs closer than the clearance: the ones this figure must not be published with.

        Compared with a slack of :data:`GAP_TOLERANCE` counts because the automatic rules solve for
        equality — the pair that sets the step lands exactly ON the clearance, and without the slack
        the rule would report its own solution as a failure once in every few cells.

        Written as "did NOT clear" rather than "is closer than", so a gap that is not a number fails.
        ``nan < clearance`` is False, and the first build of this therefore reported a pair whose
        clearance could not be measured at all as a pair that had passed — with the warning silent and a
        finite step handed back. An unmeasurable gap is not a gap that cleared.
        """
        return tuple(k for k, g in enumerate(self.gaps) if not g >= self.clearance - GAP_TOLERANCE)

    @property
    def unmeasurable(self) -> tuple:
        """The pairs whose clearance is not a number — a non-finite channel in one of the two traces."""
        return tuple(k for k, g in enumerate(self.gaps) if not np.isfinite(g))

    @property
    def crossing(self) -> tuple:
        """The pairs whose lines actually cross — a subset of :attr:`failing`, and the worse half."""
        return tuple(k for k, g in enumerate(self.gaps) if g <= 0.0)

    @property
    def needed_step(self) -> float:
        """The smallest uniform offset increment that clears every pair."""
        return (max(self.rises) + self.clearance) if self.rises else 0.0

    @property
    def multiple(self) -> float:
        """The typed step as a multiple of the pooled span — what the operator's spin box holds."""
        return 0.0 if self.span <= 0.0 else self.typed_step / self.span

    @property
    def effective_multiple(self) -> float:
        """The multiple actually DRAWN, in the units of the spin box — which is not always the typed one.

        Under either automatic rule the typed value is a floor, so the number on the page can be larger
        than the number in the box; ``0.0`` when the traces are flat and there is no span to divide by.
        """
        return 0.0 if self.span <= 0.0 else self.step / self.span

    @property
    def needed_multiple(self) -> float:
        """:attr:`needed_step` in the units of the spin box, so the warning can quote a number the
        operator can type. ``0.0`` when the traces are flat and there is no span to divide by."""
        return 0.0 if self.span <= 0.0 else self.needed_step / self.span

    @property
    def quoted_multiple(self) -> float:
        """:attr:`needed_multiple` rounded UP to the two decimals the spin box holds.

        Up, not to nearest: on cell 860 the exact answer is 0.9429, and a sentence that told the
        operator to type "0.94" would be telling them to type a value that still leaves the tightest
        pair 0.5 counts inside the clearance. A number a figure quotes has to be a number that works
        when it is typed back in.
        """
        return math.ceil(self.needed_multiple * 100.0 - 1e-9) / 100.0

    def warning(self) -> str:
        """The sentence for a TYPED spacing whose traces touch, or ``""``.

        Carries the three numbers the operator needs to act — how many pairs, by how much, and the
        multiple that would clear them — and states outright that nothing was moved, because a figure
        that silently corrected a typed number would be lying about what was asked for. Only the typed
        mode can produce it: the automatic rules clear the stack by construction.
        """
        if self.mode != SPACING_TYPED or not self.failing or not self.gaps:
            return ""
        crossed = len(self.crossing)
        # The MEASURABLE gaps only: an unmeasurable pair has its own sentence, and a `nan` reached
        # through `min` would print "the tightest pair is +nan counts apart".
        measured = [g for g in self.gaps if np.isfinite(g)]
        if not measured:
            return ""
        return (f"THE TRACES TOUCH: at the typed vertical spacing {self.multiple:.2f}, "
                f"{len(self.failing)} of {len(self.gaps)} adjacent pairs of traces are closer than "
                f"this cell's {self.clearance:.1f}-count clearance"
                + (f" and {crossed} of them CROSS" if crossed else "")
                + f"; the tightest pair is {min(measured):+.1f} counts apart, line to line. The typed "
                f"spacing was "
                f"drawn exactly as typed and nothing was moved — a spacing of "
                f"{self.quoted_multiple:.2f} or more clears every pair, and the automatic rule sets "
                "it there for you.")

    def raised_words(self) -> str:
        """The sentence an AUTOMATIC rule owes the operator when it raised what they typed, or ``""``.

        The figure is scrupulous about saying it did not move a typed value, and was silent about the
        case where it did — including the one the spin box's own tooltip describes, a typed 0.00, which
        "overlays them" everywhere except under the rule that now ships as the default. A record that
        states one direction and not the other is not a record of the rule.
        """
        if self.mode == SPACING_TYPED or self.span <= 0.0:
            return ""
        if self.step <= self.typed_step + GAP_TOLERANCE:
            return ""
        return (f"The typed vertical spacing {self.multiple:.2f} was RAISED to "
                f"{self.effective_multiple:.2f} — a step of {self.step:.0f} counts — because at the "
                f"typed value "
                + ("two traces would have touched." if len(self.gaps) > 1 else "the traces would have "
                   "touched.")
                + f" This page is drawn at {self.effective_multiple:.2f}, not at "
                f"{self.multiple:.2f}; the automatic rule never packs a stack tighter than what was "
                "typed, only wider.")

    def unmeasured_words(self) -> str:
        """The sentence a stack with an unmeasurable pair owes its reader, or ``""``.

        A pair carrying a non-finite channel has no clearance at all, and no spacing rule can give it
        one. Naming the pair is the only honest thing the page can do with it.
        """
        bad = self.unmeasurable
        if not bad:
            return ""
        return ("THE CLEARANCE OF "
                + ("A PAIR OF TRACES" if len(bad) == 1 else f"{len(bad)} PAIRS OF TRACES")
                + " COULD NOT BE MEASURED: trace "
                + ", ".join(f"{k + 1} against {k + 2}" for k in bad)
                + (" carries" if len(bad) == 1 else " carry")
                + " a channel that is not a number, so whether they touch is unknown and this figure "
                  "must not be published as one whose traces are known to clear.")

    def unequal_words(self) -> str:
        """The sentence a non-uniform stack owes its reader, or ``""`` when the offsets are equal."""
        if self.equal or len(self.offsets) < 2:
            return ""
        return ("THE VERTICAL OFFSETS ON THIS FIGURE ARE NOT EQUAL: each gap was sized to its own pair "
                "of traces, so the traces sit at "
                + ", ".join(f"{v:.0f}" for v in self.offsets)
                + " counts from the bottom up. Two vertical distances on this page are measured with "
                "two different rulers, so compare heights WITHIN a trace, not gaps between traces.")

    def axis_words(self) -> str:
        """What the intensity axis says about the stacking, so the page always states the rule."""
        if len(self.offsets) < 2:
            return "not offset"
        if self.equal:
            return f"traces equally offset by {self.step:.0f} counts"
        return "traces UNEQUALLY offset, see the note"


def spacing_plan(wavenumbers, traces, settings):
    """The offsets one cell's stack is drawn at, under whichever of the three rules is set.

    The automatic rules never pack TIGHTER than the operator's multiple: they are that multiple raised
    — as one step, or gap by gap — to the smallest offset that leaves every pair its clearance. That
    is what keeps a fix from becoming a redesign: on A5 cells 550 and 1156, whose traces already clear
    at 0.62, the automatic rule returns exactly 0.62 and the figure is unchanged; on cell 860, where
    two pairs collide, the uniform rule goes to 0.9429 (a step of 153.06 counts against a pooled span
    of 162.34) and the per-gap rule lifts only those two pairs.
    """
    cfg = sanitize(settings)
    Y = np.atleast_2d(np.asarray(traces, dtype=float))
    span = _pooled_span(Y)
    typed = float(cfg["trace_spacing"]) * span
    mode = str(cfg["trace_spacing_mode"])
    rises = pair_rises(Y)
    noise = noise_band(wavenumbers, Y)
    worst = max(rises) if rises else 0.0
    # The automatic UNIFORM step, solved rather than searched: a gap of a tenth of a row is
    # ``step * CLEARANCE_FRACTION``, and the gap is ``step - worst``, so the step that buys it is
    # ``worst / (1 - CLEARANCE_FRACTION)``. The noise floor is the other candidate. The operator's own
    # multiple is NOT one of them — it enters below, as a floor under the STEP, which is what makes the
    # automatic rules only ever RAISE what was typed without letting the typed value move the bar.
    room = max(worst / (1.0 - CLEARANCE_FRACTION), worst + noise)
    # ONE clearance for the whole figure, and it is a function of the CELL and nothing else: the worst
    # pair rise, which is a property of the drawn traces, and the noise band, which is a property of the
    # cell. `typed` was in the `room` term until the 2026-09-27 review measured that typing 4.00
    # quadrupled the clearance on cell 860 (15.31 -> 64.94 counts) while the comment above it said the
    # clearance was deliberately not a function of the typed value. The safety half was always the point
    # and is unchanged — typing smaller cannot lower the bar — and now typing larger cannot raise it
    # either, which is what makes the published `stack_clearance_counts` the per-cell constant the
    # sidecar documents.
    clear = max(noise, CLEARANCE_FRACTION * room)
    if mode == SPACING_TYPED or not rises:
        steps = [typed] * len(rises)
    elif mode == SPACING_PER_GAP:
        steps = [max(typed, r + clear) for r in rises]
    else:
        steps = [max(typed, worst + clear)] * len(rises)
    offsets = np.concatenate([[0.0], np.cumsum(steps)]) if steps else np.zeros(Y.shape[0])
    return StackSpacing(mode=mode, offsets=tuple(float(v) for v in offsets), rises=rises,
                        gaps=stack_gaps(Y, offsets), clearance=float(clear), noise=float(noise),
                        span=float(span), typed_step=float(typed))


# --------------------------------------------------------------------------------------------------
# The ink: a clearance measured in counts has to survive the width of the two lines bounding it
# --------------------------------------------------------------------------------------------------
#: The least white that still READS as a gap between two strokes, in points and in pixels.
#:
#: MEASURED on the raster, in two steps, because the first answer was wrong in a way only the second
#: measurement showed. Two FLAT butt strokes through this module's own axes at the shipped 300 dpi: 0.83
#: px of white leaves no pure-white pixel row and the brightest pixel between the two centrelines
#: reaches 52 of 255 — on the page that is one line; 1.25 px leaves one white row and 2.08 px (half a
#: point at 300 dpi) leaves two. Half a point therefore looked like the answer, and on the real stack it
#: is not: the traces are not flat, and a stroke drawn along a sloped line covers more ROWS than its own
#: width, so the antialiasing eats about four pixels rather than two. Swept against the raster on the
#: colliding cell at 7.00 and 16.50 in and at 1.1, 3.0 and 10.0 pt of asked stroke, counting the light
#: pixel rows at the closest column of the tightest pair and at three columns either side: 0.50, 0.75,
#: 1.00 and 1.25 pt of white all leave columns with NO light row, and 1.50 pt leaves at least two at
#: every column of every case. So 1.50 pt it is — three times what two flat strokes need, and the reason
#: is on the page rather than in a safety factor.
#:
#: 1.50 pt is 6.25 px at the shipped 300 dpi, which is what the pixel floor restates: the export dpi
#: goes down to 72, where 1.50 pt is a pixel and a half and the points rule alone would promise white the
#: raster cannot hold.
#:
#: It is deliberately as SMALL as the raster allows, because the cap is only ever a second-best: at 1.50
#: pt the shipped 1.1 pt stroke is never capped on any real cell — cell 860 of A5 at a 7 in single column
#: is the tightest case in the bundle and allows 1.34 pt — so no figure that was clean becomes a figure
#: with a notice on it. That 0.24 pt of margin is worth knowing: it is the shipped default, on the
#: tightest real cell, at the narrowest sensible width.
MIN_WHITE_PT = 1.5
MIN_WHITE_PX = 6.0
#: The thinnest a trace is ever drawn, in points. Below this the cap has stopped rescuing the figure
#: and is destroying it instead, so the page says so rather than drawing a hairline — see
#: :meth:`TraceInk.merged`.
MIN_TRACE_PT = 0.3


def required_white_pt(dpi):
    """The white a gap must keep on THIS page, in points — see :data:`MIN_WHITE_PT`."""
    return float(max(MIN_WHITE_PT, MIN_WHITE_PX * 72.0 / max(1.0, float(dpi))))


def ink_white_pt(gaps, counts_per_point, linewidth_pt):
    """Per adjacent pair, the white left between the two STROKES on the page, in points.

    :func:`stack_gaps` measures centrelines, which have no width. The traces are strokes, and this is
    the same measurement taken in the units the reader's eye works in, with the ink subtracted.
    """
    per = float(counts_per_point)
    if per <= 0.0:
        return ()
    return tuple(float(g) / per - float(linewidth_pt) for g in gaps)


@dataclass(frozen=True)
class TraceInk:
    """How wide the traces may be drawn on the page they ended up on, and what that owes the reader.

    All four numbers are in points on the drawn page: ``tightest_pt`` is the closest pair's centreline
    separation, ``needed_pt`` the white this page needs, ``asked_pt`` what the operator typed and
    ``drawn_pt`` what the renderer used.
    """
    asked_pt: float
    drawn_pt: float
    tightest_pt: float
    needed_pt: float

    @property
    def thinned(self) -> bool:
        """Whether the stroke was capped below what was asked for."""
        return self.drawn_pt < self.asked_pt - 1e-9

    @property
    def merged(self) -> bool:
        """Whether the closest pair is beyond rescue: closer than the thinnest line plus the white.

        The cap cannot help here, so the stroke is left as asked for and the page says so — see
        :func:`trace_ink`.
        """
        return self.tightest_pt - MIN_TRACE_PT < self.needed_pt - 1e-9

    def words(self) -> str:
        """The sentence the page owes about the ink, or ``""`` when the stroke was drawn as asked."""
        if self.merged:
            where = ("the two cross" if self.tightest_pt <= 0.0 else
                     f"their closest approach is {self.tightest_pt:.2f} pt of page")
            return (f"THE TWO CLOSEST TRACES MERGE INTO ONE LINE ON THIS PAGE: {where}, and this page "
                    f"needs {self.needed_pt:.2f} pt of white between two strokes — so not even the "
                    f"thinnest line this figure will draw ({MIN_TRACE_PT:g} pt) would leave a gap to "
                    f"see, and the traces are drawn at the {self.asked_pt:.1f} pt asked for rather than "
                    f"hairlined to no purpose. The vertical spacing has to be raised — the automatic "
                    f"rule does it — before this page can be read.")
        if self.thinned:
            return (f"The traces are drawn at {self.drawn_pt:.2f} pt, not the {self.asked_pt:.1f} pt "
                    f"asked for: the closest pair is {self.tightest_pt:.2f} pt apart on this page and a "
                    f"{self.asked_pt:.1f} pt stroke would have closed the gap between them. The spacing "
                    "and the data are unchanged; only the line width was capped.")
        return ""


def trace_ink(gaps, counts_per_point, settings):
    """The width to draw the traces at on a page with this geometry, or ``None`` when there is none.

    The clearance the spacing rule solves for is in COUNTS, and counts are not ink. Two strokes whose
    centrelines are closer than the strokes are wide are one line on the page however far apart the
    numbers behind them are, which is the one way this figure could assert a clearance it does not
    show: on cell 860 of A5, under the new default rule at a 7 in width, the tightest pair clears by
    15.31 counts — exactly its clearance — and that is 11.85 px of page, while a 3.0 pt stroke is
    12.50 px. The figure said "no two traces overlap" over a single merged stroke.

    So the stroke is capped at what the gap can hold, and the page says when it was capped. Capping the
    INK rather than re-solving the OFFSETS is deliberate: the offsets carry the data and the spacing
    rule the operator chose, the line width is decoration, and thinning a line changes nothing else on
    the page — no limit, no margin and no other artist depends on it. (The SENTENCE it adds does move
    the page, which is why :func:`render` runs its last pass twice.) ``counts_per_point`` must be read
    off the DRAWN axes (``y range / axes height in points``); there is no predicting it, because the
    stack axes take between 20 and 80 % of the figure height across the geometries the panel can make.
    """
    cfg = sanitize(settings)
    asked = float(cfg["trace_linewidth"])
    room = [v for v in ink_white_pt(gaps, counts_per_point, 0.0) if np.isfinite(v)]
    if not room:
        return None
    tightest = float(min(room))
    need = required_white_pt(cfg["dpi"])
    fits = tightest - need                   # the widest stroke that still leaves the needed white
    # Thin the stroke only where thinning RESCUES the page. When the pair is closer than the thinnest
    # line this figure draws — the operator has typed one trace on top of another — no width helps, so
    # the stroke is left exactly as asked for and the page carries the sentence instead. Hairlining a
    # whole figure to no purpose would be a second defect on top of the first.
    drawn = asked if (fits >= asked or fits < MIN_TRACE_PT) else float(fits)
    return TraceInk(asked_pt=asked, drawn_pt=drawn, tightest_pt=tightest, needed_pt=need)


def stack_warnings(inputs):
    """Every sentence about the STACKING that the page prints in the warning colour.

    Kept out of :func:`figure_warnings` and out of the caption, and given a block of their own: the
    2026-09-27 review read the overlap sentence off the raster and found it set in the caption's
    ordinary ``#333333`` at 7 pt, the sixth of seven lines and typographically identical to "No trace
    was normalised". The requirement was that it be impossible to miss.
    """
    sp = getattr(inputs, "spacing", None)
    if sp is None:
        return ()
    return tuple(n for n in (sp.unmeasured_words(), sp.warning(), sp.unequal_words()) if n)


def assemble(*, wavenumbers, spectra, sub_indices=None, settings=None, blank=None,
             positions=None, position_source="recorded", mask=None, scale=None,
             cell_id=None, well=None, well_source="", extra_notes=()):
    """:class:`FigureInputs` for one cell: process, order, stack, diagnose.

    ``spectra`` is ``(n_points, n_wn)`` of RAW counts row-aligned with ``sub_indices``; ``positions``
    is ``{sub_index: (x, y)}`` in full-resolution bright-field pixels; ``mask`` is the cell's interior
    as a boolean array in those same pixel coordinates (only the long-axis ordering needs it);
    ``scale`` is a :class:`FigureScale` from :func:`figure_scale`, and ``None`` means pixels.

    The whole block goes through ONE preprocessor in ONE ``fit_transform`` call, which is what makes
    "the same parameters for every trace" structural rather than asserted. The display crop is applied
    AFTERWARDS, to the processed block, so it cannot move the baseline.
    """
    cfg = sanitize(settings)
    wn = np.asarray(wavenumbers, dtype=float).reshape(-1)
    X = np.atleast_2d(np.asarray(spectra, dtype=float))
    if X.shape[0] == 0:
        raise CellFigureRefusal("this cell has no measured spectra to draw")
    if X.shape[1] != wn.size:
        raise ValueError(f"spectra have {X.shape[1]} channels against {wn.size} wavenumbers")
    subs = tuple(int(s) for s in (sub_indices if sub_indices is not None else range(X.shape[0])))
    if len(subs) != X.shape[0]:
        raise ValueError(f"{len(subs)} sub-indices against {X.shape[0]} spectra")

    pos_map = {int(k): (float(v[0]), float(v[1])) for k, v in (positions or {}).items()
               if v is not None}
    refusal = position_refusal(pos_map, subs, position_source)
    if refusal:
        raise CellFigureRefusal(refusal)

    notes = [n for n in extra_notes if n]
    blank_used = bool(cfg["subtract_blank"]) and blank is not None
    if blank_used:
        # The axis check is HERE, and it refuses rather than dropping the blank or resampling it. The
        # mean blank is the subtrahend of the co-primary RAW arm, so a background on another axis
        # mis-subtracts every band by an amount nothing on the figure would show; and interpolating a
        # background onto an axis it was not measured on invents counts. This was a live defect: the
        # blank came off the MergedResult on its native 1024-channel axis while the spectra came off the
        # art's 668-channel preprocessed layer, and the operator saw a library ValueError out of a
        # worker thread instead of a sentence.
        b = np.asarray(blank, dtype=float).reshape(-1)
        if b.size != wn.size:
            raise CellFigureRefusal(
                f"the mean blank spectrum has {b.size} channels and this cell's spectra have "
                f"{wn.size}, so the two were measured on different wavenumber axes. A background is "
                "never resampled onto another axis and never quietly skipped: subtract the blank at "
                "the source that produced the spectra, or turn 'Subtract The Mean Blank Spectrum' off.")
        from raman.imaging.background import subtract_background
        X = subtract_background(X, b)
    elif cfg["subtract_blank"]:
        notes.append("No blank spectrum was available for this well, so none was subtracted.")

    pre = build_preprocessor(cfg)
    Y = np.asarray(pre.fit_transform(X, wn), dtype=float)
    axis = np.asarray(pre.wavenumbers_, dtype=float)
    keep = (wn >= ANALYSIS_WINDOW[0]) & (wn <= ANALYSIS_WINDOW[1])
    slow = tuple(int(i) for i in (pre.last_baseline_nonconverged_rows_ or ()))
    if slow and len(slow) == Y.shape[0]:
        # The ONE refusal this failure earns. A figure with SOME unconverged traces keeps them: they are
        # marked on the page and named in the table, and refusing would delete every good trace for the
        # sake of one bad one. A figure with NO converged trace is different in kind — there is nothing
        # left to read the others against, and every band height on the page came out of a solver that
        # stopped at max_iter rather than at a baseline.
        raise CellFigureRefusal(
            f"all {Y.shape[0]} of this cell's baseline fits did not converge, so there is no trace on "
            "this figure that could be compared against a converged one. Raise the baseline stiffness, "
            "or turn the baseline off and say so, rather than publishing a stack of solver states.")

    flat = flatness_of(axis, Y, raw_wn=wn[keep], raw=X[:, keep])
    ch = None
    ch_noise = None
    if cfg["scale_traces_to_ch"]:
        from raman.analysis.substrate_confound import band_height
        ch = band_height(Y, axis, CH_BAND, CH_FLANKS)
        if ch is None or not np.all(np.isfinite(ch)) or float(np.min(ch)) <= 0:
            raise CellFigureRefusal(
                "cannot divide each trace by its own C-H height: the band is not measurable on every "
                "trace of this cell")
        ch = np.asarray(ch, dtype=float)
        # Measured BEFORE the division, on the same processed trace the height came off, so the ratio is a
        # signal-to-noise and not a ratio of two already-scaled numbers.
        ch_noise = silent_noise(axis, Y)
        Y = Y / ch[:, None]

    scale = scale if scale is not None else no_scale()
    pts = np.array([pos_map[int(s)] for s in subs], dtype=float)
    order = order_points(mask, pts, um_per_px=(scale.um_per_px if scale.in_micrometres else None),
                         mode=str(cfg["ordering"]))
    idx = list(order.order)
    Y = Y[idx]
    subs = tuple(subs[i] for i in idx)
    pts = pts[idx]
    if ch is not None:
        ch = ch[idx]
        ch_noise = np.asarray(ch_noise, dtype=float)[idx]
        # Appended AFTER the reordering, so the trace numbers in the sentence are the numbers on the page.
        weak = ch_norm_noise_warning(ch, ch_noise)
        if weak:
            notes.append(weak)

    show = (axis >= float(cfg["display_from"])) & (axis <= float(cfg["display_to"]))
    if not show.any():
        raise CellFigureRefusal(
            f"the display window {cfg['display_from']:g}–{cfg['display_to']:g} cm⁻¹ contains no "
            "recorded channel of this spectrum")
    traces = Y[:, show]
    # The stacking is decided HERE, on the traces as they will be drawn, and it carries its own
    # arithmetic with it: which pairs would have touched, how close they come, and (when the operator
    # typed a multiple that overlaps) the sentence saying so. Nothing downstream re-derives an offset.
    spacing = spacing_plan(axis[show], traces, cfg)
    span, step = spacing.span, spacing.step
    offsets = np.asarray(spacing.offsets, dtype=float)
    # Only the STATEMENT goes in the notes, which are printed in the caption's body grey. The two
    # warnings — the traces touch, the offsets are unequal — go to `stack_warnings` and get a block of
    # their own in the warning colour, because the review read them off the raster set in #333333 as
    # the sixth of seven caption lines.
    notes += [n for n in (spacing.raised_words(),) if n]

    if scale.warning:
        notes.append(scale.warning)
    # Re-expressed in the STACK's order — the traces were reordered above, so a row index from the
    # preprocessor names a different trace than the one the figure draws at that height.
    where = {int(src): row for row, src in enumerate(idx)}
    slow_rows = tuple(sorted(where[i] for i in slow if i in where))
    if slow_rows:
        notes.append(
            f"{NONCONVERGED_MARK} {len(slow_rows)} of {traces.shape[0]} baseline fits did not "
            "converge; "
            f"trace{'s' if len(slow_rows) > 1 else ''} "
            + ", ".join(f"{r + 1} ({distance_label(order, r)})" for r in slow_rows)
            + " carr" + ("y" if len(slow_rows) > 1 else "ies")
            + " whatever the solver reached, not a converged baseline, and "
            + ("are" if len(slow_rows) > 1 else "is")
            + f" drawn dashed and marked {NONCONVERGED_MARK} in the stack.")
    return FigureInputs(
        wavenumbers=axis[show], traces=traces, offsets=offsets, step=step, span=span,
        order=order, sub_indices=subs, positions=tuple((float(x), float(y)) for x, y in pts),
        ch_heights=ch, flatness=flat, preprocess_params=pre.get_params(), settings=cfg,
        scale=scale, cell_id=(None if cell_id is None else int(cell_id)), well=well,
        well_source=str(well_source or ""),
        normalised=bool(cfg["scale_traces_to_ch"]), blank_subtracted=blank_used,
        position_source=str(position_source), notes=tuple(notes),
        baseline_nonconverged=pre.last_baseline_nonconverged_, nonconverged_rows=slow_rows,
        spacing=spacing)


# --------------------------------------------------------------------------------------------------
# What the circle around each spot is allowed to claim
# --------------------------------------------------------------------------------------------------
#: The measured laser spot, as a DIAMETER. ``point_positions.position_accuracy_note`` uses the same
#: number the same way ("the ~1.3 µm laser spot it was measured with"), so the circle drawn at "true
#: size" has radius 0.65 µm. Halving it matters at this magnification: the two claims the circle can
#: make differ by a factor of five, which is the whole reason the figure has to name which it draws.
DEFAULT_LASER_SPOT_UM = 1.3


@dataclass(frozen=True)
class CircleSpec:
    """The radius of the ring drawn around each measured spot, and what that ring CLAIMS.

    Three different claims, and the figure must say which: the landmark fit's position accuracy, the
    laser spot at true size, or nothing at all (a cosmetic marker edge, which is what the prototype's
    white rings were — ``mec="white", mew=1.4`` on an 11-point marker). The default is the same radius
    Targeting already draws for its error circle, the worst in-sample landmark residual, because two
    parts of one app must not show two different position accuracies.
    """
    draw: bool
    radius_px: Optional[float]
    radius_um: Optional[float]
    words: str


def circle_spec(settings, scale, fit_residual_um=None, laser_spot_um=DEFAULT_LASER_SPOT_UM,
                residual_words=""):
    """:class:`CircleSpec` for these settings — never an invented radius.

    Asking for the fit's accuracy in a session that records no landmark residual falls back to the
    no-measurement marker edge and SAYS so, rather than substituting the export gate's accepted maximum
    and letting the figure assert an accuracy nothing measured. ``residual_words`` names WHERE the
    residual came from (the panel's ``fit_residual_detail`` has three sources), and it is printed: a
    number recovered by refitting this session's landmarks is worth having and worth labelling as that.
    """
    cfg = sanitize(settings)
    means = str(cfg["circle_means"])
    if not cfg["show_circles"]:
        return CircleSpec(False, None, None, "")
    umpp = scale.um_per_px if (scale is not None and scale.in_micrometres) else None

    def _ring(radius_um, words):
        px = (float(radius_um) / float(umpp)) if umpp else None
        return CircleSpec(True, px, float(radius_um), words)

    if means == CIRCLE_FIT_ACCURACY:
        try:
            residual = float(fit_residual_um) if fit_residual_um is not None else None
        except (TypeError, ValueError):
            residual = None
        if residual is None or not np.isfinite(residual) or residual <= 0:
            return CircleSpec(True, None, None,
                              "Marker edge only: this session records no landmark-fit residual, so no "
                              "position accuracy is claimed by the ring.")
        # "the worst residual of the landmarks the fit was made ON", not "where a planned point may
        # actually have landed": an IN-SAMPLE residual is measured at the points the fit minimised, so it
        # understates the error anywhere else. On A5 the leave-one-out worst is 3.901 µm against this
        # 3.499 µm. The circle is the same radius Targeting draws, and it is now described as that.
        whence = f" ({residual_words})" if residual_words else ""
        return _ring(residual, f"Circle radius = the worst residual of the landmarks this fit was made "
                               f"on, {residual:.2f} µm{whence} — an "
                               "IN-SAMPLE residual, so the error away from a landmark can be larger.")
    if means == CIRCLE_LASER_SPOT:
        return _ring(float(laser_spot_um) / 2.0,
                     f"Circle = the laser spot at true size ({float(laser_spot_um):.1f} µm diameter), "
                     "not a position accuracy.")
    return CircleSpec(True, None, None,
                      "Marker edge only: no measurement is claimed by this ring.")


# --------------------------------------------------------------------------------------------------
# The renderer
# --------------------------------------------------------------------------------------------------
#: The formats offered. TIFF is deliberately absent: matplotlib writes it uncompressed and the same
#: figure came out at 223 MB against 1.52 MB for PNG at the same 600 dpi.
SAVE_FORMATS = ("png", "pdf", "svg")

#: The pixel ceiling one image may reach. The same number as the Figure Board's, for the same measured
#: reason: 1200 dpi over 20 inches asks for 48000 by 48000, about 7 GB, and a handler that trusted a
#: disabled button once allocated it.
MAX_FIGURE_PX = 60_000_000


@dataclass
class CellPanel:
    """The bright-field window beside the traces: the pixels, where they sit, and the cell's outline.

    ``origin`` is the full-resolution pixel of ``image[0, 0]``, so the point positions and the outline —
    which live in full-resolution coordinates — are placed without the caller pre-shifting them.
    ``levels`` is the display stretch; ``None`` lets matplotlib take the window's own min/max, which is
    honest for a single-channel bright field.
    """
    image: np.ndarray
    origin: tuple = (0.0, 0.0)
    outline: Optional[np.ndarray] = None
    levels: Optional[tuple] = None
    title: str = "Bright field"
    outline_source: str = ""


@dataclass
class SecondPanel:
    """The second box beside the bright field — a fluorescence channel or the within-cell gradient.

    Its own aspect-locked axes, never composited onto the bright field: a LUT-mapped scalar at alpha
    proportional to intensity, drawn under a pre-mapped RGBA field, is not readable and no colorbar can
    describe it. ``levels`` is REQUIRED for a scalar field, because a colour a reader cannot place on a
    stated scale is not data.
    """
    image: np.ndarray
    title: str
    levels: Optional[tuple] = None
    colormap: str = "viridis"
    colorbar_label: str = ""
    note: str = ""


def export_refusal(settings, n_traces):
    """Why this figure cannot be written, with the arithmetic, or ``""`` when it can.

    ONE predicate, so the panel's note and the export handler cannot disagree. Disabling a button is not
    a refusal: a keyboard shortcut, a stale enabled state or a second press already queued all reach the
    handler anyway, and the size ceiling is exactly where that matters.
    """
    cfg = sanitize(settings)
    dpi = int(cfg["dpi"])
    inches_w = float(cfg["figure_width_in"])
    inches_h = figure_height_in(cfg, n_traces)
    w, h = int(round(inches_w * dpi)), int(round(inches_h * dpi))
    if w * h > MAX_FIGURE_PX:
        return (f"{w:,} by {h:,} pixels ({inches_w:.2f} x {inches_h:.2f} in at {dpi} dpi) is more than "
                f"this can hold in one image. Lower the resolution or the figure size. The ceiling is "
                f"{MAX_FIGURE_PX:,} pixels.")
    return ""


def _new_figure(inputs):
    """A ``Figure`` with an Agg canvas attached and NO ``pyplot`` anywhere.

    ``pyplot`` keeps a process-global figure manager and mutates the backend process-wide, and this
    figure is drawn on a ``qt_worker`` thread beside a live Qt event loop. One ``Figure`` per job, its
    own canvas, and the worker hands back a numpy array — the pixmap is made on the GUI thread.
    """
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    cfg = inputs.settings
    fig = Figure(figsize=(float(cfg["figure_width_in"]), figure_height_in(cfg, inputs.n_traces)),
                 dpi=int(cfg["dpi"]))
    FigureCanvasAgg(fig)
    return fig


def _trace_colors(name, n):
    """One colour per trace, so the dot on the image and its trace are the SAME colour."""
    from matplotlib import colormaps
    cmap = colormaps[str(name)]
    return [cmap(v) for v in (np.linspace(0.0, 0.92, n) if n > 1 else [0.0])]


#: The dash pattern a trace whose baseline never converged is drawn with. A LINE STYLE rather than a
#: colour, because the colour is already spoken for: it is the one link between a trace and its numbered
#: dot on the bright field, and recolouring the bad trace would break that link to say something else.
NONCONVERGED_DASHES = (0, (5, 2))
#: The mark that mark appears in the trace's own label, and the key printed once beneath the shape line.
#: A symbol rather than the sentence: the sentence is nine words long, it would set the right margin for
#: the whole figure, and at a 7-inch single-column width it drove the labels down to 4.8 pt — smaller
#: than anything else on the page and smaller than the thing it was trying to warn about.
NONCONVERGED_MARK = "†"
#: The key is no longer a block of its own above the title. It led the mark and its explanation to sit
#: at opposite corners of the page — 8.89 inches apart on the shipped 16.5-inch export, 5.28 at a
#: 7-inch column — so the key now opens the caption sentence that names the trace, which is one
#: statement instead of two and sits directly under the stack the mark is in.
NONCONVERGED_KEY = ""


#: The colour a touching pair is marked in — the same red the app uses for a warning, and nothing else
#: on this axes is red except an annotation line the operator chose themselves.
OVERLAP_MARK_COLOR = "#B00020"


def _draw_overlap_marks(ax, inputs):
    """Mark, ON the traces, every adjacent pair drawn closer than the clearance.

    The sentence in the caption is 7 pt grey type at the foot of a page readers stop reading, and the
    panel's red line is not on the exported PNG at all — so the pair that touches is marked WHERE it
    touches: a bar between the two traces at the wavenumber of their closest approach, with the gap in
    counts beside it. Only the typed rule can produce one; the automatic rules clear the stack first.
    """
    sp = inputs.spacing
    if sp is None or not sp.failing:
        return
    wn = np.asarray(inputs.wavenumbers, dtype=float)
    drawn = np.asarray(inputs.traces, dtype=float) + np.asarray(inputs.offsets, dtype=float)[:, None]
    for k in sp.failing:
        j = int(np.argmin(drawn[k + 1] - drawn[k]))
        lo, hi = float(drawn[k][j]), float(drawn[k + 1][j])
        ax.plot([wn[j], wn[j]], [min(lo, hi), max(lo, hi)], color=OVERLAP_MARK_COLOR, lw=1.6,
                solid_capstyle="butt", zorder=6, label=f"overlap {k}")
        ax.text(float(wn[j]), max(lo, hi), f" {k + 1}/{k + 2}: {sp.gaps[k]:+.0f}",
                color=OVERLAP_MARK_COLOR, fontsize=7, va="bottom", ha="left",
                label=f"overlap label {k}", clip_on=False)


def _stack_ylabel(inputs):
    """The intensity axis's name, which also says HOW the traces were stacked.

    The axis is where a reader looks to find out what a vertical distance means, so it is where the
    stacking rule belongs: a stack with unequal offsets is a page with two rulers on it, and a reader
    who cannot tell that from the figure can be misled by it. Equal offsets say so with the step, so
    the statement is falsifiable against the scale bar rather than being a reassurance.
    """
    head = ("Intensity, each trace over its own C-H height" if inputs.normalised
            else "Intensity (counts above the removed background)")
    tail = inputs.spacing.axis_words() if inputs.spacing is not None else "offset"
    # TWO LINES, and that is not cosmetic. A rotated label is as TALL as its longest line, and the
    # one-line version of this sentence (84 characters) ran off the bottom of a four-trace figure and
    # printed "Intensity" through the first line of the caption — measured on cell 1156 of A5, 7.00 in
    # tall: ylabel y0 = 276 px against a caption reaching 298. Split, the longest line is 46 characters,
    # shorter than the label this replaced.
    return head + chr(10) + tail[0].upper() + tail[1:]


def _draw_stack(ax, inputs, colors):
    """The vertically stacked traces, their right-hand distance labels, and the axis limits.

    Two things are marked ON the traces rather than left to the caption: a baseline that never converged
    (that trace is dashed and its label says so), and a pair of traces whose printed distances are the
    same (a rule between them, saying how far apart in the cell those two points really are).
    """
    cfg = inputs.settings
    wn = inputs.wavenumbers
    bad = set(int(k) for k in inputs.nonconverged_rows)
    for k in range(inputs.n_traces):
        ax.plot(wn, inputs.traces[k] + inputs.offsets[k], color=colors[k],
                lw=float(cfg["trace_linewidth"]), label=f"trace {k}", zorder=3,
                linestyle=(NONCONVERGED_DASHES if k in bad else "-"))
    for k in range(inputs.n_traces):
        text = trace_label(inputs.order, k)
        if k in bad:
            text += "  " + NONCONVERGED_MARK
        ax.text(float(wn[-1]), inputs.offsets[k] + float(inputs.traces[k][-1]),
                "  " + text, color=colors[k], va="center", ha="left", label=f"distance {k}",
                fontsize=int(cfg["distance_label_pt"]), clip_on=False)
    _draw_ties(ax, inputs)
    ax.set_xlim(float(cfg["display_from"]), float(cfg["display_to"]))
    ax.set_xlabel("Raman shift (cm⁻¹)")
    ax.set_ylabel(_stack_ylabel(inputs))
    # BOXED, like the bright-field axes beside it. Dropping the top and right spines is the convention
    # for an axis a reader reads values off; this one has no y ticks at all, and with one panel boxed
    # and the other open the two halves of one figure read as two figures pasted together. The scale
    # bar, not the frame, is what makes the amplitude readable.
    ax.set_yticks([])


#: The colour of the rule that separates two traces reading the same number. Grey, thin and dotted, so
#: it cannot be mistaken for a spectrum; the annotation marks are vertical and coloured, so the two
#: kinds of line on this axes stay distinguishable.
TIE_RULE_COLOR = "#6E6E6E"


def tie_separations(inputs):
    """``{lower trace index: true 2-D separation}`` for every pair whose printed distances are alike.

    The separation is the real distance between the two points in the cell, not the difference of the
    printed numbers — that difference is zero, and being zero is the defect.
    """
    pts = np.asarray(inputs.positions, dtype=float).reshape(-1, 2)
    per = inputs.scale.um_per_px if inputs.scale.in_micrometres else 1.0
    return {int(k): float(np.linalg.norm(pts[k + 1] - pts[k]) * float(per))
            for k in tied_pairs(inputs.order)}


def _draw_ties(ax, inputs):
    """A rule between any two traces whose printed distance is identical, and a tag in the RIGHT
    MARGIN saying how far apart in the cell those two points actually are.

    This is the tie made visible without being paid for in data. Two touching traces labelled "32.7 µm"
    read as one measurement taken twice; on cell 860 of A5 they were two points 42.3 µm apart, which is
    more than half the cell.

    **The note is outside the axes, and that is the whole point of this revision.** It used to sit in
    the gap the stack step leaves, on an opaque white patch so it could be read over the traces — and
    the 2026-09-25 review measured what the patch cost: an ink-over-ink test (hide the text, redraw, ask
    what colour the changed pixels used to be) found 908 trace-coloured pixels DESTROYED at the shipped
    width and 751 at a 7-inch column, a band 23 % of the plot wide cut straight through both glass
    peaks of the upper tied trace and both ascending flanks of the lower one. The acceptance test of the
    day counted trace pixels VISIBLE inside the note's box and read zero; zero was the erasure, not its
    absence. So the note now hangs beside the two distance labels, where
    :func:`_fit_right_labels` already measures and reserves the room, the dotted rule stays UNDER the
    traces (``zorder`` 2 against their 3) where it separates without covering, and the tag is short
    enough that it cannot set the right margin: the long form is in the caption.
    """
    lo, hi = float(inputs.settings["display_from"]), float(inputs.settings["display_to"])
    for k, apart in tie_separations(inputs).items():
        y = 0.5 * (float(inputs.offsets[k]) + float(inputs.offsets[k + 1]))
        ax.plot([lo, hi], [y, y], color=TIE_RULE_COLOR, lw=0.8, linestyle=(0, (1, 3)),
                label=f"tie {k}", zorder=2)
        ax.text(hi, y, f"  tie: {apart:.1f} {inputs.order.units} apart",
                color=TIE_RULE_COLOR, va="center", ha="left", zorder=4, clip_on=False,
                fontsize=max(5, int(inputs.settings["distance_label_pt"]) - 2),
                label=f"tie note {k}")


#: The dash pattern and the opacity multiplier a mark this cell's own traces do not support is drawn
#: with. A THIRD style, distinct from both the solid cell marks and the dashed substrate ones, because
#: the module already spends those two on a scientific distinction (a glass band cannot change
#: chemically) and "this band is not here" is a third fact, not a variant of either.
UNSUPPORTED_MARK_DASHES = (0, (1, 4))
UNSUPPORTED_MARK_FADE = 0.55


def _draw_marks(ax, inputs):
    """The vertical annotation lines and their labels, inside the displayed window only — each drawn
    according to whether THIS cell's traces support it.

    The labels hang from the top of the AXES rather than from the top of the data: ``get_xaxis_transform``
    is x in data and y in axes fraction, so the marks stay put when the intensity scale reserves room
    below the stack. Anchored to ``ylim`` they slid down by the reserved strip.

    A mark that fails :class:`MarkSupport` is drawn finely dotted, faded, and labelled with what is
    wrong with it. Until the 2026-09-25 review every seeded mark was drawn identically, so "CH₂ stretch"
    standing on the rising flank of the C-H envelope and "Amide III" standing in noise looked exactly
    like the CH₂ bend mark, which is a real resolved band on both cells measured.
    """
    cfg = inputs.settings
    lo, hi = float(cfg["display_from"]), float(cfg["display_to"])
    shown = [ln for ln in cfg["annotation_lines"] if lo <= float(ln["wavenumber"]) <= hi]
    for line, support in zip(shown, mark_supports(inputs)):
        wn = float(line["wavenumber"])
        weak = support.weak
        alpha = float(line["opacity"]) / 100.0 * (UNSUPPORTED_MARK_FADE if weak else 1.0)
        ax.axvline(wn, color=line["color"], lw=float(line["thickness"]), alpha=alpha,
                   linestyle=(UNSUPPORTED_MARK_DASHES if weak else
                              ("--" if line["style"] == "dashed" else "-")),
                   label=f"mark {wn:g}", zorder=1)
        if line["show_label"] and line["label"]:
            ax.text(wn, 1.0, f" {line['label']}{support.suffix()}", rotation=90, va="top", ha="left",
                    transform=ax.get_xaxis_transform(), label=f"mark label {wn:g}",
                    fontsize=int(line["font_pt"]), color=line["color"],
                    alpha=min(1.0, alpha + (0.15 if weak else 0.35)))


#: Clear air left between two band labels that had to be separated, in points.
MARK_LABEL_GAP_PT = 3.0


def _mark_labels(ax):
    """The band labels, ordered by the wavenumber each one hangs on."""
    labels = [t for t in ax.texts if str(t.get_label()).startswith("mark label ")]
    labels.sort(key=lambda t: float(str(t.get_label()).rsplit(" ", 1)[1]))
    return labels


def _nudge_x(fig, artist, points):
    """Slide ``artist`` sideways by ``points``, keeping whatever transform it already had."""
    from matplotlib.transforms import offset_copy
    base = getattr(artist, "_mark_base_transform", None) or artist.get_transform()
    artist._mark_base_transform = base
    artist._mark_dx_pt = float(getattr(artist, "_mark_dx_pt", 0.0)) + float(points)
    artist.set_transform(offset_copy(base, fig=fig, x=artist._mark_dx_pt, y=0.0, units="points"))


def _spread_mark_labels(fig, ax, gap_pt=MARK_LABEL_GAP_PT):
    """Slide the lower-wavenumber label of any band-label pair that MEASURES as overprinting the other
    SIDEWAYS, to the far side of its own mark line.

    2850 and 2934 cm⁻¹ are 84 cm⁻¹ apart on a 2700 cm⁻¹ axis: at the shipped 16.5-inch width their
    rotated labels clear each other by 53 px, and at a 7-inch single-column width they overlap by 2–3 px
    and the two names read as one. Nothing else on the default set collides.

    Measured rather than seeded, so it is the figure's WIDTH that decides — a rule keyed on the two
    wavenumbers would move them apart on a page where they were already fine, and would do nothing for
    the next pair of marks an operator adds at the same spacing. Labels that do not collide are not
    touched, so the five cell marks still hang from one line unless the page forces otherwise.

    **Sideways, not down.** The first version of this rule dropped the colliding label vertically, with
    nothing in its loop that knew the traces existed, and at a 7-inch width it printed "CH₂ stretch"
    straight across the top two traces' C-H peaks — the very band it names (183 trace-coloured pixels
    destroyed on cell 550, 155 on cell 860, measured by hiding the labels and re-rendering). These
    labels are rotated, so their collision is horizontal and a horizontal displacement is the one that
    answers it: the label moves to the other side of the line it belongs to, which is a few points, and
    it stays in the strip along the top of the axes that :func:`_fit_mark_headroom` keeps clear of data.
    """
    labels = _mark_labels(ax)
    if len(labels) < 2:
        return
    for _attempt in range(4):
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        boxes = [t.get_window_extent(renderer) for t in labels]
        moved = False
        for i in range(len(labels) - 1):
            a, b = boxes[i], boxes[i + 1]
            if a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1:
                over = (b.x0 - a.x1 - gap_pt * fig.dpi / 72.0) * 72.0 / fig.dpi
                _nudge_x(fig, labels[i], over)
                moved = True
        if not moved:
            return


#: Clear air left between the foot of the band labels and the highest trace below them, in points.
MARK_LABEL_TRACE_GAP_PT = 4.0


def _trace_top_under(inputs, label_box, ax, renderer):
    """The largest plotted value under ``label_box``'s x span, in DATA units, or ``None``.

    Read off the drawn traces rather than off ``ylim``: a band label only has to clear the data that is
    actually beneath it, and the C-H labels stand over the tallest part of the figure while the
    low-wavenumber ones stand over almost nothing.
    """
    inv = ax.transData.inverted()
    x0 = float(inv.transform((label_box.x0, 0.0))[0])
    x1 = float(inv.transform((label_box.x1, 0.0))[0])
    wn = np.asarray(inputs.wavenumbers, dtype=float)
    m = (wn >= min(x0, x1)) & (wn <= max(x0, x1))
    if not m.any():
        return None
    return float(np.max(inputs.traces[:, m] + inputs.offsets[:, None]))


def _fit_mark_headroom(fig, ax, inputs, gap_pt=MARK_LABEL_TRACE_GAP_PT):
    """Raise the top of the stack axes until no band label reaches the traces beneath it.

    The labels hang from the top of the AXES, so the only way to keep them off the data without moving
    them onto the data is to give them a strip of their own — the same reservation
    :func:`_draw_intensity_scale` makes at the other end of the axes, measured instead of assumed. The
    strip is sized from the longest label that has data under it, so a figure whose marks all sit over
    empty axis gets no reservation at all.

    Iterated because raising ``ylim`` changes how many data units a label's fixed pixel height is
    worth; it converges in two or three passes because each pass only shrinks the discrepancy.
    """
    labels = _mark_labels(ax)
    if not labels:
        return
    for _attempt in range(6):
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        low, high = ax.get_ylim()
        per_px = (high - low) / max(1e-9, ax.get_window_extent(renderer).height)
        want = high
        for t in labels:
            box = t.get_window_extent(renderer)
            top = _trace_top_under(inputs, box, ax, renderer)
            if top is None:
                continue
            want = max(want, top + (box.height + gap_pt * fig.dpi / 72.0) * per_px)
        if want <= high * (1.0 + 1e-6) and want - high < 0.5 * per_px:
            return
        ax.set_ylim(low, want)


#: Where the intensity bar stands, as a fraction of the displayed wavenumber window from its left edge.
INTENSITY_BAR_X = 0.012
#: How much clear air is reserved under the lowest trace for the bar, as a multiple of the bar itself.
#: 1.4, not the 2.1 this shipped at first: the reservation cost the stack more height than the bar
#: used, and the traces came to fill 0.759 of the y range against 0.9091 before the bar existed —
#: re-creating, at the bottom of the axes, the "the stack does not fill the axes" complaint the brief
#: had retracted. 1.4 leaves the bar a fifth of its own height of clear air at each end, which is what
#: keeps its caps off the lowest trace, and gives the rest back to the traces.
INTENSITY_BAR_ROOM = 1.4


def nice_counts(span):
    """The largest 1/2/5 x 10ⁿ value at or below ``span`` — the bar's length, read off the data.

    A scale bar is only useful if its number is one a reader can hold in their head and carry to
    another band on the page, so it is rounded to one of three mantissas rather than printed as
    "328.7 counts". Sized from the POOLED 1st-99th-percentile span of the plotted traces, which is the
    same quantity the stack step is a multiple of: the bar is then about as tall as one trace's own
    range, whatever the cell's amplitude turns out to be.
    """
    value = float(span)
    if not np.isfinite(value) or value <= 0:
        return 0.0
    power = 10.0 ** np.floor(np.log10(value))
    for mantissa in (5.0, 2.0, 1.0):
        if mantissa * power <= value:
            return float(mantissa * power)
    return float(power)


def _draw_intensity_scale(ax, inputs):
    """A vertical bar of a stated number of counts, in reserved air below the lowest trace.

    The figure offsets every trace and shows no y ticks, so before this bar there was no way to say how
    tall any band was — on a figure whose whole subject is amplitude. The bar is drawn in a strip
    reserved by lowering ``ylim``, not squeezed in beside the data, so it cannot land on a trace however
    the stack is spaced; and its drawn length is the number it prints, so the two cannot drift apart.
    """
    if not inputs.settings["show_intensity_scale"]:
        return
    counts = nice_counts(inputs.span)
    if counts <= 0:
        return
    low, high = ax.get_ylim()
    foot = float(low) - INTENSITY_BAR_ROOM * counts
    ax.set_ylim(foot, float(high))
    lo, hi = float(inputs.settings["display_from"]), float(inputs.settings["display_to"])
    x = lo + INTENSITY_BAR_X * (hi - lo)
    y0 = foot + 0.5 * (INTENSITY_BAR_ROOM - 1.0) * counts
    ax.plot([x, x], [y0, y0 + counts], color="#222222", lw=1.6, solid_capstyle="butt",
            label="intensity bar", zorder=6)
    for end in (y0, y0 + counts):
        ax.plot([x - 0.006 * (hi - lo), x + 0.006 * (hi - lo)], [end, end], color="#222222",
                lw=1.2, label="intensity cap", zorder=6)
    unit = "× C-H height" if inputs.normalised else "counts"
    # Set clear of the bar, and on a ground. The label sits in the strip reserved BELOW the lowest
    # trace, so unlike the tie note a white ground here can only cover the dashed substrate marks that
    # run down through it — which is what its glyphs were crossing before (10-89 pixels of mark ink,
    # depending on the width). It can never cover a trace, because there is no trace in this strip.
    ax.text(x + 0.022 * (hi - lo), y0 + 0.5 * counts, f"{counts:g} {unit}", color="#222222",
            va="center", ha="left", fontsize=max(6, int(inputs.settings["distance_label_pt"]) - 1),
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.5},
            label="intensity label", zorder=6)


def _panel_extent(panel, umpp):
    """``(extent, units_per_pixel)`` for the cell image — micrometres with a scale, pixels without.

    The panel is sized in the measured unit rather than in pixels because cell 790 is 49 by 29 px while
    its accuracy circle has a radius of 1.44 px: drawn in pixel space those marks become decoration.
    """
    h, w = int(panel.image.shape[0]), int(panel.image.shape[1])
    per = float(umpp) if umpp else 1.0
    return [0.0, w * per, h * per, 0.0], per


#: Above this relative luminance a marker is "light" and takes black text. 0.5 sits between viridis's
#: dark end (#440154, luminance 0.11) and its light end (#B5DE2B, 0.79).
_DARK_MARKER_LUMINANCE = 0.5


def _readable_on(color):
    """``"black"`` or ``"white"`` — whichever the spot NUMBER can be read in on this marker.

    The number was always black, so on the dark end of viridis (and of plasma and cividis) the first
    spot's number was invisible, breaking the one link that makes this figure readable: the numbered dot
    on the bright field and its trace in the stack. Rec. 601 luminance, which is what the eye weights.
    """
    from matplotlib.colors import to_rgb
    r, g, b = to_rgb(color)
    return "black" if (0.299 * r + 0.587 * g + 0.114 * b) > _DARK_MARKER_LUMINANCE else "white"


def _draw_cell(ax, inputs, panel, circle):
    """Bright field + outline + numbered spots + rings + scale bar, in the measured unit."""
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Circle
    cfg = inputs.settings
    umpp = inputs.scale.um_per_px if inputs.scale.in_micrometres else None
    extent, per = _panel_extent(panel, umpp)
    kw = ({} if panel.levels is None
          else {"vmin": float(panel.levels[0]), "vmax": float(panel.levels[1])})
    ax.imshow(np.asarray(panel.image), cmap="gray", extent=extent, origin="upper",
              interpolation="nearest", aspect="equal", **kw)
    x0, y0 = float(panel.origin[0]), float(panel.origin[1])

    def _to_panel(x, y):
        return ((float(x) - x0) * per, (float(y) - y0) * per)

    if cfg["show_outline"] and panel.outline is not None and len(panel.outline) > 1:
        ring = np.array([_to_panel(x, y) for x, y in np.asarray(panel.outline, dtype=float)])
        ax.add_collection(LineCollection([ring], colors=[cfg["outline_color"]],
                                         linewidths=float(cfg["outline_thickness"]),
                                         label="cell outline", zorder=4))
    colors = _trace_colors(cfg["trace_colormap"], inputs.n_traces)
    # The white marker edge is the outline an operator actually SEES around every spot — it is what the
    # prototype's rings were — so it answers the same request as the accuracy circle and is turned off by
    # the same control. Until the 2026-09-24 review it was unconditional, so unchecking "Show Circles
    # Around Each Point" left the page looking identical.
    rings = bool(cfg["show_circles"])
    for k, (px, py) in enumerate(inputs.positions):
        cx, cy = _to_panel(px, py)
        ax.plot([cx], [cy], marker="o", color=colors[k], markersize=float(cfg["spot_marker_pt"]),
                mec=("white" if rings else "none"),
                mew=(float(cfg["circle_thickness"]) if rings else 0.0), label=f"spot {k}", zorder=5)
        if circle.draw and circle.radius_px is not None:
            ax.add_patch(Circle((cx, cy), circle.radius_px * per, fill=False, edgecolor=colors[k],
                                lw=float(cfg["circle_thickness"]), label=f"circle {k}", zorder=6))
        if cfg["number_spots"]:
            ax.text(cx, cy, str(k + 1), color=_readable_on(colors[k]), ha="center", va="center",
                    fontsize=max(4, int(float(cfg["spot_marker_pt"]) * 0.7)), zorder=7)
    _draw_scale_bar(ax, inputs, extent)
    ax.set_title(panel.title, fontsize=10)
    ax.set_xticks([])
    ax.set_yticks([])


def _draw_scale_bar(ax, inputs, extent):
    """A bar of the asked-for length, or nothing at all.

    Routed through :func:`raman.session.figure_board.scale_bar`, which REFUSES rather than guessing when
    the pixel size is missing or non-finite — a bar of confidently wrong length on a figure that goes
    into a paper cannot be told from a measured one.
    """
    cfg = inputs.settings
    if not cfg["show_scale_bar"]:
        return
    from matplotlib.patches import Rectangle
    from raman.session import figure_board
    umpp = inputs.scale.um_per_px if inputs.scale.in_micrometres else None
    bar = figure_board.scale_bar(umpp, float(cfg["scale_bar_um"]))
    if not bar.drawable:
        return
    width = float(cfg["scale_bar_um"])            # the panel is already drawn in micrometres
    span_x, span_y = float(extent[1]), float(extent[2])
    pad = 0.06 * span_x
    height = max(span_y * 0.012, 1e-9)
    x, y = span_x - pad - width, span_y - pad
    ax.add_patch(Rectangle((x, y - height), width, height, color="white", ec="black", lw=0.5,
                           zorder=8, label="scale bar"))
    ax.text(x + width / 2.0, y - height * 2.2, bar.label, color="white", ha="center", va="bottom",
            fontsize=8, zorder=8)


def _draw_second(fig, ax, second):
    """The second box: an RGBA field as it is, or a scalar field on STATED levels."""
    arr = np.asarray(second.image)
    if arr.ndim == 3:
        ax.imshow(arr, origin="upper", interpolation="nearest", aspect="equal")
    else:
        if second.levels is None:
            raise CellFigureRefusal(
                f"the second panel {second.title!r} is a scalar field with no stated levels; a colour a "
                "reader cannot place on a scale is not data")
        im = ax.imshow(arr, cmap=str(second.colormap), origin="upper", interpolation="nearest",
                       aspect="equal", vmin=float(second.levels[0]), vmax=float(second.levels[1]))
        # HORIZONTAL, under the box. A vertical bar puts its label in the gap between this column and
        # the stack, which is exactly where the stack's own y-axis label lives: measured on the
        # rendered canvas, the two overlapped by 28 x 112 px and the words read
        # "...above the[counts]moved background...". Under the box the label has the column's whole
        # width and the strip it uses is the dead paper the aspect-locked image leaves anyway.
        bar = fig.colorbar(im, ax=ax, orientation="horizontal", fraction=0.046, pad=0.04)
        bar.ax.tick_params(labelsize=7)
        if second.colorbar_label:
            bar.set_label(second.colorbar_label, fontsize=8)
        ax._csf_colorbar = bar.ax
    ax.set_title(second.title, fontsize=10)
    ax.set_xticks([])
    ax.set_yticks([])


#: The narrowest the stack axes may be squeezed to in order to fit the right-hand labels, as a fraction
#: of the figure width. A label the figure cannot hold is worse than a narrow plot — it runs off the
#: page, which is how "82.4 µm across +28.2" came out as "82.4 µm acros" — but a plot squeezed past this
#: is no longer a spectrum. Below it the labels are shrunk instead.
MIN_STACK_AXES_FRACTION = 0.55
#: Space left between the longest right-hand label and the edge of the canvas, in points.
LABEL_MARGIN_PAD_PT = 8.0


def _fit_right_labels(fig, ax, right, pad_pt=LABEL_MARGIN_PAD_PT):
    """Reserve exactly as much right margin as the widest right-hand label MEASURES, and return it.

    Measured from the rendered artists in DISPLAY coordinates rather than estimated from the string
    length: the label carries two numbers, a unit, a sign and — on a failed baseline — a whole clause,
    and a character-count estimate of that at an arbitrary font size is how a label ends up half off the
    page. One extra ``draw`` pays for it; text widths do not depend on the axes width, so the measure
    taken before the adjustment is still right after it.

    When the labels cannot be given their room without squeezing the plot past
    :data:`MIN_STACK_AXES_FRACTION` — a 7-inch single-column print, chiefly — the labels are shrunk to
    the size that does fit rather than the plot being shrunk further or the text left overflowing.
    """
    # "tie note " too: the tie tag hangs in this same margin, and a margin measured off the distance
    # labels alone would let it run off the canvas — which is the edge the caption's own overflow bug
    # was found at.
    texts = [t for t in ax.texts if str(t.get_label()).startswith(("distance ", "tie note "))]
    if not texts:
        return right
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    left = ax.get_position().x0
    for _attempt in range(6):
        widest = max(t.get_window_extent(renderer).width for t in texts)
        want = 1.0 - (widest + pad_pt * fig.dpi / 72.0) / float(fig.bbox.width)
        if want >= right:
            return right
        if want - left >= MIN_STACK_AXES_FRACTION * (right - left):
            return float(want)
        for t in texts:
            size = t.get_fontsize()
            if size <= 4.0:
                return float(max(want, left + MIN_STACK_AXES_FRACTION * (right - left)))
            t.set_fontsize(size - 1.0)
    return float(max(want, left + MIN_STACK_AXES_FRACTION * (right - left)))


def _fit_left_label(fig, ax, left, pad_pt=LABEL_MARGIN_PAD_PT):
    """Reserve as much LEFT margin as the intensity label measures, and return it.

    The same "measure, then reserve" rule the right-hand labels get, and for the same reason: the
    label now carries the stacking rule on a second line, and two rotated lines are wider than the
    0.05 constant margin at a 7-inch single-column width — measured on cell 1156, the label started
    2.3 px OFF the left edge of the canvas. The margin is only ever widened, so a figure that already
    fits is untouched.
    """
    fig.canvas.draw()
    box = ax.yaxis.label.get_window_extent(renderer=fig.canvas.get_renderer())
    if box.width <= 0.0:
        return left
    # The label is positioned from the axes' left edge, so widening the margin moves it right by the
    # same amount: the deficit at the canvas edge IS the extra margin needed.
    short = (pad_pt * fig.dpi / 72.0) - box.x0
    return float(left if short <= 0.0 else left + short / float(fig.bbox.width))


def _fit_ylabel_height(fig, ax, pad_pt=LABEL_MARGIN_PAD_PT):
    """Shrink the intensity label until it is no taller than the axes it names.

    A rotated label is centred on the axes, so one taller than the axes hangs past BOTH ends — into
    the x tick labels below and the title above. Run LAST, because the axes height is only final after
    the caption, the shape block and the bright-field column have all been fitted; on a four-trace
    figure at 7 in the axes loses 83 px between the first fit and the last, which is exactly the
    overhang. Half a point at a time, never below 5 pt.
    """
    label = ax.yaxis.label
    room = ax.get_position().height * fig.bbox.height - pad_pt * fig.dpi / 72.0
    for _attempt in range(16):
        fig.canvas.draw()
        box = label.get_window_extent(renderer=fig.canvas.get_renderer())
        if box.height <= room or label.get_fontsize() <= 5.0:
            return float(label.get_fontsize())
        label.set_fontsize(max(5.0, label.get_fontsize() - 0.5))
    return float(label.get_fontsize())


def _fit_title(fig, ax, heading):
    """Wrap the axes heading onto as many lines as the axes width takes, MEASURED.

    At a 7-inch single-column width the heading — cell, well, point count and the coordinate the stack
    is ordered by — is about twice the width of the axes, and it ran straight off the right edge of the
    canvas: "… ordered by" and then nothing. Shrinking it to fit instead would have taken it to about
    6 pt, smaller than anything else on the page. Re-set from ``heading`` on every pass rather than
    re-wrapped from its own wrapped text, so a second pass at a different width cannot wrap the wrapping.

    Returns the heading's own artist. ``loc="left"`` writes a DIFFERENT ``Text`` from ``ax.title`` —
    ``ax.title`` is the centre one and stays empty here — so the block above it has to be given this
    object to measure rather than looking the title up on the axes.
    """
    title = ax.set_title(heading, fontsize=11, loc="left")
    _wrap_to_width(fig, title, ax.get_position().width * float(fig.bbox.width))
    return title


#: Room left between the shape block and the TOP OF THE TITLE, in points. The title's own height is
#: MEASURED and added to it, because the title wraps to two lines on a single-column page and a block
#: sized by a constant is what put the caption through the axis at the other end of the figure.
SHAPE_TITLE_GAP_PT = 16.0


#: The largest share of the figure's inner width the bright-field column may take. The image is allowed
#: to grow until it fills the height it is given; past this it would be growing at the spectra's
#: expense, and a stack narrower than this stops being a spectrum.
MAX_CELL_PANEL_FRACTION = 0.45
#: Clear air between the bright-field column and the stack, in points.
PANEL_GAP_PT = 26.0


def _box_aspect(box_ax):
    """The DATA aspect of one image box: height over width, from the axes limits.

    The data limits, not the array's shape: the outline polygon and the spots share the bright field's
    axes and can reach past the image window, and it is the limits that ``aspect="equal"`` holds.
    """
    x_span = abs(float(np.diff(box_ax.get_xlim())[0]))
    y_span = abs(float(np.diff(box_ax.get_ylim())[0]))
    return y_span / max(1e-9, x_span)


#: Clear air left between an image box and the colour bar under it, in points, plus the bar's own
#: height. The bar is drawn in the paper the aspect-locked image leaves below itself, so it costs the
#: figure nothing; both numbers are small because the bar is a key, not a panel.
CBAR_GAP_PT = 10.0
CBAR_HEIGHT_PT = 9.0


def _place_colorbar(fig, box_ax, left_px, top_frac, width_px, image_h_px):
    """Put a box's colour bar in the strip directly under its image."""
    bar_ax = getattr(box_ax, "_csf_colorbar", None)
    if bar_ax is None:
        return
    width, height = float(fig.bbox.width), float(fig.bbox.height)
    gap = CBAR_GAP_PT * fig.dpi / 72.0
    tall = CBAR_HEIGHT_PT * fig.dpi / 72.0
    y0 = top_frac - (image_h_px + gap + tall) / height
    bar_ax.set_position([left_px / width, max(0.01, y0), width_px / width, tall / height])


def _fit_boxes(fig, box_axes, ax):
    """Widen the image column(s) until each aspect-locked image fills the height of its row.

    The column used to be a constant ``width_ratios`` entry. An image drawn with ``aspect="equal"``
    cannot fill an axes of a different shape, so it shrank to whatever its own aspect allowed and
    floated in the middle of the column: on the two shipped A5 exports the bright field occupied 970 of
    2820 canvas rows and 73-74 % of everything left of the stack was blank paper, most of it the whole
    lower-left quadrant. So the ratio is MEASURED from the image and from the row height the caption
    and the shape block ended up leaving, and it is set last - after ``bottom``, ``top`` and ``right``
    are settled, because every one of those changes the height the image has to fill.

    Generalised from the one-box version on the 2026-09-25 review, which measured that the one-box
    case was skipped entirely whenever an operator asked for a second image: ``render`` ran the sizing
    only when ``second is None``, and in the two-box configuration the branch's own change made the
    dead space WORSE than before it (80.6 % of everything left of the stack blank against 77.9 % at the
    base commit), because the right margin grew for the longer labels and the gridspec shrank every
    column in proportion. Each box is now sized against the same row height, they share one cap, and
    the width they do not need goes back to the stack.
    """
    boxes = [b for b in box_axes if b is not None and b.images]
    if not boxes:
        return
    row = ax.get_position()
    left = boxes[0].get_position(original=True).x0
    width_px, height_px = float(fig.bbox.width), float(fig.bbox.height)
    gap = PANEL_GAP_PT * fig.dpi / 72.0
    # The LAST gap — the one between the final image and the stack — is the gutter the stack's own
    # intensity label hangs in, so it is sized from the rendered label rather than from the constant.
    # `_fit_left_label` cannot do it: it measures the label against the CANVAS edge, and with a panel
    # present the label sits ~1800 px in, so it returns the margin unchanged in exactly the layout where
    # the label is tight. Measured on cell 860 at the shipped 16.50 in, the two-line label left 1.1 px
    # (0.26 pt) of white against the bright field's frame, against 47 px when the label was one line.
    gaps = [gap] * (len(boxes) - 1) + [max(gap, _ylabel_reach(fig, ax)
                                           + LABEL_MARGIN_PAD_PT * fig.dpi / 72.0)]
    inner = (row.x1 - left) * width_px - float(sum(gaps))
    if inner <= 0:
        return
    wants = [row.height * height_px / max(1e-9, _box_aspect(b)) for b in boxes]
    total = float(sum(wants))
    cap = MAX_CELL_PANEL_FRACTION * inner
    if not (total > 0):
        return
    if total > cap:
        wants = [w * cap / total for w in wants]
        total = cap
    # Set BOTH positions outright rather than re-rating the gridspec: ``wspace`` is a fraction of the
    # mean axes width, so it changes with the ratio it is supposed to sit beside, and the columns then
    # no longer add up to the width they were measured against. This is the last structural step in
    # `render` for the same reason - any later `subplots_adjust` would re-derive these from the
    # gridspec.
    at = left
    for box, want, lead in zip(boxes, wants, gaps):
        box.set_position([at / width_px, row.y0, want / width_px, row.height])
        box.set_anchor("N")
        _place_colorbar(fig, box, at, row.y1, want, min(row.height * height_px,
                                                        want * _box_aspect(box)))
        at += want + lead
    ax.set_position([at / width_px, row.y0, (inner - total) / width_px, row.height])


def _ylabel_reach(fig, ax):
    """How far LEFT of the stack axes the intensity label reaches, in pixels — 0 when it has none.

    The reach, not the width: matplotlib hangs a rotated label a ``labelpad`` clear of the spine (16.6 px
    on the shipped export), and a gutter sized from the width alone hands that pad back to the label
    instead of leaving it as white. Measured, so it follows the label's font size after it has been
    shrunk to fit a narrow page.
    """
    fig.canvas.draw()
    box = ax.yaxis.label.get_window_extent(renderer=fig.canvas.get_renderer())
    if box.width <= 0.0:
        return 0.0
    return float(max(0.0, ax.get_position().x0 * float(fig.bbox.width) - box.x0))


#: The one colour on this page that means "read this before you read the figure". It was introduced for
#: a cell-shape summary the ordering cannot support, and the stacking warnings now share it rather than
#: adding a second warning colour to the page.
SHAPE_WARN_COLOR = "#A03000"
#: Clear air between the top of the caption block and the lowest thing hanging off the stack axes —
#: the x tick labels and the axis title — in points.
CAPTION_AXIS_GAP_PT = 10.0
#: The most of the figure's height the caption may push the axes up by. Past this the stack has stopped
#: being the subject of the page, so the caption is SHRUNK instead of the plot.
MAX_CAPTION_BOTTOM = 0.45
#: The smallest the caption may be shrunk to, in points. Below this it is not a caption any more.
MIN_CAPTION_PT = 5.0


#: Clear air between the stacked caption blocks — the descriptive caption and the warning block above
#: it — in points.
CAPTION_BLOCK_GAP_PT = 5.0
#: Where the lowest caption block's baseline sits, as a fraction of the figure height.
CAPTION_FOOT = 0.005


def _stack_blocks(fig, blocks):
    """Sit each caption block on top of the one below it, from their MEASURED heights.

    The warning block has to be directly above the descriptive caption and directly below the axis, and
    its own height depends on how its sentences wrapped — so the position is measured rather than set
    from a constant, in the same way and for the same reason as every other margin on this page.
    """
    at = CAPTION_FOOT
    for block in blocks:
        if block is None or not block.get_text():
            continue
        block.set_position((block.get_position()[0], at))
        fig.canvas.draw()
        box = block.get_window_extent(fig.canvas.get_renderer())
        at += (box.height + CAPTION_BLOCK_GAP_PT * fig.dpi / 72.0) / float(fig.bbox.height)


def _fit_caption(fig, ax, note, bottom, gap_pt=CAPTION_AXIS_GAP_PT):
    """Push the axes up until nothing hanging off its bottom edge reaches the caption, and return the
    margin that did it.

    ``note`` is one text block or the list of them, lowest first; with a list the blocks are re-stacked
    from their measured heights on every pass, because shrinking the caption moves the block above it.

    The margin used to be ``0.06 + 0.014 * len(caption)``, counting caption SENTENCES while the block
    that gets printed is the WRAPPED lines — six sentences wrap to sixteen lines at the shipped width.
    So the reserved strip was under half the height of the thing it was reserving for, and on both
    shipped exports the caption printed straight through the "500" and "1000" tick labels and through
    "Raman shift (cm⁻¹)".

    Measured instead, from the rendered caption and the rendered tick labels in display coordinates,
    and iterated because moving the axes moves the tick labels with it. That makes the reservation
    independent of how the caption is worded, how many notes a cell carries and how wide the page is —
    which is what "no caption can ever land on the axis again" has to mean.
    """
    blocks = [b for b in (note if isinstance(note, (list, tuple)) else [note])
              if b is not None and b.get_text()]
    if not blocks:
        return bottom
    gap = gap_pt * fig.dpi / 72.0
    height_px = float(fig.bbox.height)
    for _attempt in range(8):
        _stack_blocks(fig, blocks)
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        hanging = [ax.xaxis.label] + list(ax.get_xticklabels())
        floor = min([t.get_window_extent(renderer).y0 for t in hanging if t.get_text()]
                    + [ax.get_window_extent(renderer).y0])
        short_by = max(b.get_window_extent(renderer).y1 for b in blocks) + gap - floor
        if short_by <= 0.5:
            return bottom
        if bottom + short_by / height_px > MAX_CAPTION_BOTTOM:
            # A caption too tall for the page it is on. Shrink the CAPTION rather than the plot, and
            # rather than letting it print over the axis: the promise this function makes is that the
            # tick labels stay readable, and a caption that has run out of room is the caption's problem.
            size = min(b.get_fontsize() for b in blocks)
            if size <= MIN_CAPTION_PT:
                return MAX_CAPTION_BOTTOM
            for b in blocks:
                b.set_fontsize(max(MIN_CAPTION_PT, b.get_fontsize() - 1.0))
            continue
        bottom = bottom + short_by / height_px
        fig.subplots_adjust(bottom=bottom)
    return bottom


def _draw_shape_note(fig, ax, shape, key="", bottom=0.06, title=None):
    """The shape sentence above the title, wrapped to the axes and given room of its own.

    Placed on the FIGURE rather than on the axes, and the axes are then pushed down by exactly the
    height the wrapped block measures: anchored to the axes it grew upward off the top of the canvas as
    soon as it wrapped past two lines, which at a 7-inch single-column width it always does. Reserving
    the space is the same rule the caption needs at the other end of the figure — a block whose height
    depends on its content cannot sit in a margin sized by a constant.
    """
    for stale in [t for t in fig.texts if str(t.get_label()) == "shape"]:
        stale.remove()                           # this runs once per layout pass; one block, not three
    if shape is None or not shape.words():
        return
    # Anchored to the FIGURE's own margins, not to the stack axes. The bright-field column is sized
    # last, from the row height this function settles, so a block that wrapped to the axes width would
    # have to be re-wrapped after the column moved — and re-wrapping changes its height, which changes
    # the row height, which changes the column. Spanning the page breaks that loop, and the sentence is
    # about the cell in the image as much as about the stack beside it.
    box = fig.subplotpars
    left, room = float(box.left), (float(box.right) - float(box.left)) * float(fig.bbox.width)
    text = shape.words() + (("\n" + key) if key else "")
    note = fig.text(left, 0.99, text, va="top", ha="left", label="shape",
                    fontsize=8, color=(SHAPE_WARN_COLOR if shape.weak else "#333333"))
    _wrap_to_width(fig, note, room)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    height = note.get_window_extent(renderer).height / float(fig.bbox.height)
    tall = (title.get_window_extent(renderer).height
            if (title is not None and title.get_text()) else 0.0)
    gap = (SHAPE_TITLE_GAP_PT * fig.dpi / 72.0 + tall) / float(fig.bbox.height)
    fig.subplots_adjust(top=max(bottom + 0.2, min(0.90, 0.99 - height - gap)), bottom=bottom)
    note.set_position((left, 0.99))


def _wrap_to_width(fig, artist, room):
    """Wrap ``artist``'s text onto as many lines as it takes to fit ``room`` display pixels, MEASURED.

    Both blocks this wraps are long by design — the shape sentence carries four numbers and, when the
    ordering is a weak summary, the sentence that says so; the caption carries the figure's own limits —
    and a sentence that runs off the right edge of the canvas states nothing. The characters-per-line is
    derived from the rendered width of the text itself, so it follows the font size and the page width
    rather than a character count that was right at one size and wrong at the other: a fixed 190
    characters fits a 16.5-inch page and is a third wider than a 7-inch one.
    """
    import textwrap
    if artist is None or not artist.get_text():
        return
    paragraphs = artist.get_text().split("\n")
    probe = max(paragraphs, key=len)
    artist.set_text(probe)                       # measure ONE line, so the width is a line's width
    fig.canvas.draw()
    width = artist.get_window_extent(fig.canvas.get_renderer()).width
    if width <= 0:
        artist.set_text("\n".join(paragraphs))
        return
    columns = max(20, int(len(probe) * float(room) / width))

    def _lay(cols):
        out = []
        for line in paragraphs:
            out += textwrap.wrap(line, cols) or [""]
        artist.set_text("\n".join(out))
        fig.canvas.draw()
        return artist.get_window_extent(fig.canvas.get_renderer()).width

    # Laid out, MEASURED, and narrowed until it fits. One estimate is not enough: the columns come from
    # the average character width of the LONGEST paragraph, and a different paragraph made of wider
    # characters then overflows at the same count — which is how the caption came out 33 px past the
    # right edge of a 7-inch canvas once the warning sentences moved back onto the page.
    for _attempt in range(8):
        got = _lay(columns)
        if got <= float(room) or columns <= 20:
            return
        columns = max(20, int(columns * float(room) / got) - 1)


#: How many DESCRIPTIVE sentences the on-figure caption carries when Detailed Notes is off: what was
#: done, what the zero means, and the one that counts what is being withheld. Every WARNING sentence is
#: printed on top of these whatever the checkbox says — see :func:`figure_warnings` — so this is
#: a ceiling on description, not on the figure's statement of its own limits.
SHORT_CAPTION_MAX = 3


def caption_for(inputs, circle, panel=None, second=None):
    """The sentences printed under the figure — the short form, or the whole thing.

    The long form is not deleted, it is moved: ``detailed_notes`` puts every sentence back on the page.
    What the short form may NOT do is withhold silently, so its last sentence counts what is missing and
    names the control that prints it — and it may not withhold a warning at all.
    """
    full = full_caption_for(inputs, circle, panel=panel, second=second)
    if inputs.settings["detailed_notes"]:
        return full
    return _short_caption(inputs, full)


def _reading_words(inputs):
    """How to read the page: what zero means, what the bar is worth, and how a dot finds its trace."""
    if not inputs.settings["baseline_enabled"]:
        return ("No baseline was subtracted: these traces still carry the detector pedestal and the "
                "coverslip's broad background.")
    return ("Zero on the intensity axis is BACKGROUND REMOVED, not detector dark, so no absolute count "
            "level can be read off this page; the bar at the left of the stack is the scale."
            + ch_range_words(inputs)
            + " Each trace is labelled with the number of its spot on the bright field, and the spots "
              "run bottom to top up the stack.")


def _short_caption(inputs, full):
    """The method, how to read the page, every warning, and a count of what is withheld."""
    size = ("no recorded pixel size" if inputs.scale.um_per_px is None
            else f"{inputs.scale.um_per_px:.6g} µm/px")
    head = (method_words(inputs) + f" Pixel size {size} ({inputs.scale.words}); distances in "
            f"{inputs.order.units}.")
    warnings = list(figure_warnings(inputs))
    # Only DESCRIPTION can be withheld, so only description is counted. `full` already carries the
    # warnings, and printing them here as well would double-count them into the withheld total and tell
    # a reader that sentences they can see are missing.
    withheld = max(0, len(full) - len(warnings) - (SHORT_CAPTION_MAX - 1))
    n_warn = warning_count(inputs)
    tail = ("" if not n_warn else
            " One of the sentences above is a warning about this figure." if n_warn == 1 else
            f" {n_warn} of the sentences above are warnings about this figure.")
    return [head, _reading_words(inputs)] + warnings + [
        f"{withheld} further sentences — the method's limits, the flatness measurement and what "
        f"this figure no longer shows — are NOT printed here; tick Detailed Notes to put them on "
        f"the page.{tail}"]


def full_caption_for(inputs, circle, panel=None, second=None):
    """Every sentence, including the ones that limit what the figure may be read for.

    The warnings come first after the method, because they are the sentences a reader who stops early
    most needs; the descriptive remainder follows. The short caption prints the same warnings, so the
    two forms never disagree about what the figure is admitting to.
    """
    out = list(inputs.caption_lines())
    out[1:1] = list(figure_warnings(inputs))
    # Only describe a ring that reached the page. `_draw_cell` adds a patch when `radius_px` is not None,
    # so a radius in micrometres on a figure drawn in pixels draws NOTHING — and until the 2026-09-24
    # review the caption asserted "Circle radius = ... 3.50 µm" on exactly those figures. A caption
    # describing a mark that is not there is worse than no caption.
    if circle.radius_px is not None:
        out.append(circle.words)
    elif circle.draw and circle.radius_um is not None:
        out.append(f"No ring is drawn around the measured points: its radius is {circle.radius_um:.2f} µm "
                   "and the distances on this figure are in pixels, so it cannot be placed. The radius "
                   "is recorded in the table beside this figure.")
    elif circle.words:
        out.append(circle.words)
    size = ("not recorded" if inputs.scale.um_per_px is None
            else f"{inputs.scale.um_per_px:.6g} µm/px")
    out.append(f"Pixel size: {size} ({inputs.scale.words}); distances in {inputs.order.units}.")
    if panel is not None and panel.outline_source:
        out.append(f"Cell outline from {panel.outline_source}.")
    if second is not None and second.note:
        out.append(second.note)
    return out


def render(inputs, panel=None, second=None, fit_residual_um=None,
           laser_spot_um=DEFAULT_LASER_SPOT_UM, residual_words=""):
    """A ``matplotlib.figure.Figure`` for one cell — built with ``Figure`` + ``FigureCanvasAgg``.

    Never ``pyplot``: it keeps a process-global figure manager and mutates the backend, and this runs on
    a worker thread beside a live Qt event loop. ``panel`` is the bright-field window (omitted, the
    figure is the stack alone); ``second`` is the optional box beside it, in its OWN aspect-locked axes.
    """
    cfg = inputs.settings
    circle = circle_spec(cfg, inputs.scale, fit_residual_um=fit_residual_um,
                         laser_spot_um=laser_spot_um, residual_words=residual_words)
    fig = _new_figure(inputs)
    boxes = [b for b in (panel, second) if b is not None]
    widths = [1.0] * len(boxes) + [2.6]
    grid = fig.add_gridspec(1, len(widths), width_ratios=widths, wspace=0.18)
    at = 0
    cell_ax = None
    if panel is not None:
        cell_ax = fig.add_subplot(grid[0, at])
        _draw_cell(cell_ax, inputs, panel, circle)
        at += 1
    second_ax = None
    if second is not None:
        second_ax = fig.add_subplot(grid[0, at])
        _draw_second(fig, second_ax, second)
        at += 1
    ax = fig.add_subplot(grid[0, at])
    _draw_stack(ax, inputs, _trace_colors(cfg["trace_colormap"], inputs.n_traces))
    _draw_overlap_marks(ax, inputs)
    _draw_marks(ax, inputs)
    _draw_intensity_scale(ax, inputs)

    head = f"Cell {inputs.cell_id}" + (f" of well {inputs.well}" if inputs.well else "")
    heading = f"{head} — {inputs.n_traces} measured points, ordered by {inputs.order.words}"
    # The shape sentence sits WITH the claim it qualifies — under the line that says what ordered the
    # stack — and not in the caption, which is where a reader stops reading. It is the only thing on the
    # page that tells a spindle from a blob when the bright field is not beside it.
    shape = inputs.order.cell_shape
    caption = caption_for(inputs, circle, panel=panel, second=second)
    note = fig.text(0.01, CAPTION_FOOT, "\n".join(caption), fontsize=7, va="bottom", ha="left",
                    color="#333333", label="caption")
    # The stacking warnings in a block of their own, in the same red the shape line uses for a weak
    # summary. In the caption they were 7 pt of #333333, the sixth of seven lines and set exactly like
    # "No trace was normalised" — the review read that off the raster and called it missable, which it is.
    warn = fig.text(0.01, CAPTION_FOOT, "\n".join(stack_warnings(inputs)), fontsize=7, va="bottom",
                    ha="left", color=SHAPE_WARN_COLOR, label="stack warnings")
    fig.subplots_adjust(left=0.05, right=0.94, top=0.90, bottom=0.10)
    _wrap_to_width(fig, note, 0.97 * float(fig.bbox.width))
    _wrap_to_width(fig, warn, 0.97 * float(fig.bbox.width))
    # EVERY margin below is measured off the drawn page, and each one has to be settled before the next
    # can be: the caption sets how far up the axes starts, the shape block sets where it stops, and only
    # then is the row height known that decides how wide the bright-field column has to be to fill it.
    bottom = _fit_caption(fig, ax, [note, warn], 0.10)
    # The right-hand labels grew when they took on the coordinate the ordering discards, and a constant
    # margin sized for "154.6 µm" cut "82.4 µm   across +28.2" off at the canvas edge. Measure, then
    # reserve.
    # ``right`` depends on the labels alone, not on the column widths, so it is settled once.
    fig.subplots_adjust(right=_fit_right_labels(fig, ax, 0.94), bottom=bottom,
                        left=_fit_left_label(fig, ax, 0.05))
    # The last three measurements are mutually dependent — the bright-field column is sized from the row
    # HEIGHT, the title wraps to the width that column leaves, and the shape block's own height (which
    # sets the row height) is measured above the wrapped title. Two passes, in the order that ends with
    # the title wrapped to the width it actually got: the loop converges because the only thing that can
    # still change is the title's line count, and that changes in whole lines.
    for _pass in range(2):
        title = _fit_title(fig, ax, heading)
        _draw_shape_note(fig, ax, shape, bottom=bottom, title=title)
        # LAST in the pass: it writes axes positions outright, and the `subplots_adjust` the shape
        # block uses to set `top` re-derives every position from the gridspec and would undo it.
        # Re-running it from the original column edge and the new row height is exact, not cumulative.
        _fit_boxes(fig, [cell_ax, second_ax], ax)
    _spread_mark_labels(fig, ax)
    # The ink is measured LAST, against the final y range, because `_fit_mark_headroom` raises it and
    # there is no predicting it. Two passes: capping a stroke moves nothing on the page, but the
    # sentence it may add to the warning block pushes the axes up, which changes the counts-per-point
    # the cap was solved from — so the second pass re-measures, and the applied width and the sentence
    # then come from one geometry. A figure with nothing to say leaves the first pass having changed
    # nothing, which is what keeps every clean render bit-for-bit what it was.
    for _pass in range(2):
        _fit_mark_headroom(fig, ax, inputs)
        ink = _fit_trace_ink(fig, ax, inputs)
        said = "\n".join(stack_warnings(inputs) + ((ink.words(),) if ink and ink.words() else ()))
        if said == warn.get_text():
            break
        warn.set_text(said)
        _wrap_to_width(fig, warn, 0.97 * float(fig.bbox.width))
        bottom = _fit_caption(fig, ax, [note, warn], bottom)
        # `_fit_caption` ends in `subplots_adjust`, which re-derives EVERY axes position from the
        # gridspec and so throws away the column widths `_fit_boxes` wrote outright. Re-run it, for the
        # same reason the layout loop above ends with it.
        _fit_boxes(fig, [cell_ax, second_ax], ax)
    _fit_ylabel_height(fig, ax)
    return fig


def _fit_trace_ink(fig, ax, inputs):
    """Cap every trace's stroke to the white its own tightest gap leaves, and return the :class:`TraceInk`.

    Measured on the drawn axes, because the stack's counts-per-point cannot be predicted: across the
    geometries the panel can produce the stack axes take between 20 and 80 % of the figure height. The
    dashed non-converged traces are capped with the rest — a dash pattern in points scales with the
    width, and the mark has to stay legible, which it does because the cap only ever thins.
    """
    sp = inputs.spacing
    if sp is None or not sp.gaps:
        return None
    fig.canvas.draw()
    low, high = ax.get_ylim()
    height_pt = ax.get_window_extent(fig.canvas.get_renderer()).height * 72.0 / fig.dpi
    ink = trace_ink(sp.gaps, (high - low) / height_pt if height_pt > 0 else 0.0, inputs.settings)
    if ink is None:
        return None
    for line in ax.lines:
        if str(line.get_label()).startswith("trace "):
            line.set_linewidth(ink.drawn_pt)
    return ink


def to_rgba(fig):
    """The drawn figure as an ``(H, W, 4)`` uint8 array — a COPY, safe to hand across a thread.

    ``buffer_rgba()`` is a view onto the canvas's own memory, which the next draw overwrites. The Qt
    side turns this into a pixmap on the GUI thread; a ``QPixmap`` built off that thread is forbidden.
    """
    canvas = fig.canvas
    canvas.draw()
    return np.asarray(canvas.buffer_rgba()).copy()


def save(fig, path, fmt=None, dpi=None):
    """Write the figure in one of :data:`SAVE_FORMATS`, and refuse anything else BY NAME."""
    import os
    chosen = str(fmt or os.path.splitext(str(path))[1].lstrip(".")).lower()
    if chosen not in SAVE_FORMATS:
        raise CellFigureRefusal(
            f"{chosen or 'that format'} is not written here; choose one of {', '.join(SAVE_FORMATS)}. "
            "TIFF is deliberately absent: matplotlib writes it uncompressed and this figure came out at "
            "223 MB against 1.52 MB for PNG at the same resolution.")
    fig.savefig(str(path), format=chosen, dpi=(int(dpi) if dpi else fig.dpi), facecolor="white")
    return str(path)
