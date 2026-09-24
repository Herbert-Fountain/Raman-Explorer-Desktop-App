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
    "subtract_blank": ("bool", True, None),
    "scale_traces_to_ch": ("bool", False, None),
    # --- the stacked spectra ----------------------------------------------------------------------
    "display_from": ("float", 400.0, ANALYSIS_WINDOW),
    "display_to": ("float", 3100.0, ANALYSIS_WINDOW),
    "trace_spacing": ("float", 0.62, (0.0, 5.0)),
    "trace_linewidth": ("float", 1.1, (0.1, 10.0)),
    "distance_label_pt": ("int", 9, (4, 96)),
    "trace_colormap": ("choice", "viridis", TRACE_COLORMAPS),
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
    """
    mode: str
    order: tuple
    distance: np.ndarray
    units: str
    words: str
    axis: Optional[tuple] = None
    elongation: Optional[float] = None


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
        raw = (pts - cen) @ np.asarray(axis, dtype=float)
        raw = raw - raw.min()
    else:
        raw = np.linalg.norm(pts - cen, axis=1)
    order = tuple(int(i) for i in np.argsort(raw, kind="stable"))
    dist = raw[list(order)] * (scale if scale else 1.0)
    return PointOrder(mode=mode, order=order, distance=np.asarray(dist, dtype=float), units=units,
                      words=ORDERING_WORDS[mode], axis=axis, elongation=elong)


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
        rows = [
            ("well", str(self.well or "")),
            ("well_source", self.well_source or ("recorded by the acquisition" if self.well else "")),
            ("cell_id", "" if self.cell_id is None else str(int(self.cell_id))),
            ("n_measured_points", str(self.n_traces)),
            ("ordering", self.order.mode),
            ("ordering_coordinate", self.order.words),
            ("distance_units", self.order.units),
            ("um_per_px", "" if self.scale.um_per_px is None else f"{self.scale.um_per_px:.6g}"),
            ("um_per_px_source", str(self.scale.source or "not recorded")),
            ("um_per_px_in_force_words", self.scale.words),
            ("analysis_window_cm-1", f"{ANALYSIS_WINDOW[0]:g}-{ANALYSIS_WINDOW[1]:g}"),
            ("display_window_cm-1", f"{cfg['display_from']:g}-{cfg['display_to']:g}"),
            ("blank_subtracted", str(bool(self.blank_subtracted))),
            ("per_trace_ch_normalised", str(bool(self.normalised))),
            ("stack_spacing_multiple", f"{cfg['trace_spacing']:g}"),
            ("stack_pooled_span_counts", f"{self.span:.10g}"),
            ("stack_step_counts", f"{self.step:.10g}"),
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
        ]
        rows += [("preprocess." + k, str(v)) for k, v in sorted(self.preprocess_params.items())]
        rows += [("note", n) for n in self.notes]
        return rows

    def caption_lines(self):
        """The caption, including what the figure NO LONGER shows.

        A figure whose background has been removed can be over-read in specific ways, so each is said
        out loud: zero is "background removed" and not "detector dark", so no absolute count level can be
        read off the page; arPLS absorbs broad substrate/fluorescence structure along with the rest of
        the curved background, so the figure supports an argument about BANDS and not about broad
        background; and the well's own mean blank was subtracted before any of that, which is the
        LARGEST single subtraction in the pipeline and the one whose consequence is visible on the page.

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
        meth = str(cfg["baseline_method"])
        lines = []
        if cfg["baseline_enabled"]:
            lines.append(
                f"Every trace of this cell was processed with the SAME parameters: crop "
                f"{ANALYSIS_WINDOW[0]:g}–{ANALYSIS_WINDOW[1]:g} cm⁻¹, "
                + (f"despike at {cfg['despike_threshold']:g}σ, " if cfg["despike_enabled"] else "")
                + f"{meth} baseline at λ = 1e{int(cfg['baseline_lam_exponent'])} fitted per trace, "
                + (f"Savitzky-Golay {int(cfg['sg_window'])}/{int(cfg['sg_polyorder'])}, "
                   if cfg["denoise_enabled"] else "")
                + "no normalisation.")
            lines.append(
                "Zero on the intensity axis is BACKGROUND REMOVED, not detector dark: the flat "
                "pedestal is gone, so no absolute count level can be read off this figure. The "
                "baseline also absorbs broad substrate and fluorescence structure, so the figure "
                "argues about bands, not about broad background.")
        else:
            lines.append("No baseline was subtracted: these traces still carry the detector pedestal "
                         "and the coverslip's broad background.")
        if self.blank_subtracted:
            # The sidecar's blank_subtracted row does not travel with the image, and the panel's own
            # wording stays on screen. The one artefact that reaches a paper needs the explanation on
            # the page.
            lines.append(
                "This well's own MEAN BLANK spectrum — the points measured with no cell under them — was "
                "subtracted from every trace before the baseline was fitted. The blank carries the "
                "coverslip's own glass bands, so at 1097 and 569 cm⁻¹ a trace can sit BELOW ZERO where "
                "the cell displaces the coverslip, and the marks labelled Glass may point at troughs "
                "rather than at peaks. That is the subtraction, not the chemistry.")
        if self.well and self.well_source:
            lines.append(f"Well {self.well} is identified {self.well_source} — this acquisition recorded "
                         "no well id of its own.")
        if self.normalised:
            lines.append("Each trace was divided by its OWN C-H height, so the traces are SHAPES and "
                         "their heights are no longer comparable.")
        else:
            lines.append("No trace was normalised, so the heights are comparable between traces.")
        lines.append(self.flatness.note())
        cost = band_cost_warning(self.flatness)
        if cost:
            lines.append(cost)
        lines += [n for n in self.notes if n]
        return lines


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
    span = _pooled_span(traces)
    step = float(cfg["trace_spacing"]) * span
    offsets = np.arange(traces.shape[0], dtype=float) * step

    if scale.warning:
        notes.append(scale.warning)
    if pre.last_baseline_nonconverged_:
        notes.append(f"{int(pre.last_baseline_nonconverged_)} of {traces.shape[0]} baseline fits did "
                     "not converge; those traces carry whatever the solver reached.")
    return FigureInputs(
        wavenumbers=axis[show], traces=traces, offsets=offsets, step=step, span=span,
        order=order, sub_indices=subs, positions=tuple((float(x), float(y)) for x, y in pts),
        ch_heights=ch, flatness=flat, preprocess_params=pre.get_params(), settings=cfg,
        scale=scale, cell_id=(None if cell_id is None else int(cell_id)), well=well,
        well_source=str(well_source or ""),
        normalised=bool(cfg["scale_traces_to_ch"]), blank_subtracted=blank_used,
        position_source=str(position_source), notes=tuple(notes),
        baseline_nonconverged=pre.last_baseline_nonconverged_)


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


def _draw_stack(ax, inputs, colors):
    """The vertically stacked traces, their right-hand distance labels, and the axis limits."""
    cfg = inputs.settings
    wn = inputs.wavenumbers
    for k in range(inputs.n_traces):
        ax.plot(wn, inputs.traces[k] + inputs.offsets[k], color=colors[k],
                lw=float(cfg["trace_linewidth"]), label=f"trace {k}", zorder=3)
    for k in range(inputs.n_traces):
        value = float(inputs.order.distance[k])
        ax.text(float(wn[-1]), inputs.offsets[k] + float(inputs.traces[k][-1]),
                f"  {value:.1f} {inputs.order.units}", color=colors[k], va="center", ha="left",
                fontsize=int(cfg["distance_label_pt"]), clip_on=False)
    ax.set_xlim(float(cfg["display_from"]), float(cfg["display_to"]))
    ax.set_xlabel("Raman shift (cm⁻¹)")
    ax.set_ylabel("Intensity, each trace over its own C-H height (offset)" if inputs.normalised
                  else "Intensity (counts above the removed background, offset)")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.set_yticks([])


def _draw_marks(ax, inputs):
    """The vertical annotation lines and their labels, inside the displayed window only."""
    cfg = inputs.settings
    lo, hi = float(cfg["display_from"]), float(cfg["display_to"])
    top = ax.get_ylim()[1]
    for line in cfg["annotation_lines"]:
        wn = float(line["wavenumber"])
        if not (lo <= wn <= hi):
            continue
        ax.axvline(wn, color=line["color"], lw=float(line["thickness"]),
                   alpha=float(line["opacity"]) / 100.0,
                   linestyle=("--" if line["style"] == "dashed" else "-"),
                   label=f"mark {wn:g}", zorder=1)
        if line["show_label"] and line["label"]:
            ax.text(wn, top, f" {line['label']}", rotation=90, va="top", ha="left",
                    fontsize=int(line["font_pt"]), color=line["color"],
                    alpha=min(1.0, float(line["opacity"]) / 100.0 + 0.35))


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
        bar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
        if second.colorbar_label:
            bar.set_label(second.colorbar_label, fontsize=8)
    ax.set_title(second.title, fontsize=10)
    ax.set_xticks([])
    ax.set_yticks([])


def _wrap(lines, width=190):
    import textwrap
    out = []
    for line in lines:
        out += textwrap.wrap(str(line), width) or [""]
    return out


def caption_for(inputs, circle, panel=None, second=None):
    """Every sentence printed under the figure, including the ones that limit what it may be read for."""
    out = list(inputs.caption_lines())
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
    if panel is not None:
        _draw_cell(fig.add_subplot(grid[0, at]), inputs, panel, circle)
        at += 1
    if second is not None:
        _draw_second(fig, fig.add_subplot(grid[0, at]), second)
        at += 1
    ax = fig.add_subplot(grid[0, at])
    _draw_stack(ax, inputs, _trace_colors(cfg["trace_colormap"], inputs.n_traces))
    _draw_marks(ax, inputs)

    head = f"Cell {inputs.cell_id}" + (f" of well {inputs.well}" if inputs.well else "")
    ax.set_title(f"{head} — {inputs.n_traces} measured points, ordered by {inputs.order.words}",
                 fontsize=11, loc="left")
    caption = caption_for(inputs, circle, panel=panel, second=second)
    fig.text(0.01, 0.005, "\n".join(_wrap(caption)), fontsize=7, va="bottom", ha="left",
             color="#333333")
    fig.subplots_adjust(left=0.05, right=0.94, top=0.90,
                        bottom=min(0.45, 0.06 + 0.014 * len(caption)))
    return fig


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
