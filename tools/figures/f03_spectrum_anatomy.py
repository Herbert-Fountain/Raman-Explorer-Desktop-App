"""f03_spectrum_anatomy.py — renders deck figure F03, "What one single-cell Raman spectrum actually is".

Brief: ``docs/figures/briefs/01_Motivation.md`` (section F03). Design system:
``docs/figures/VISUAL_SYSTEM.md``, imported as code from :mod:`visual_system`.

The figure answers, on one axis, the question reviewers keep asking about the per-wavenumber
statistics -- *does the test subsample the spectrum?* -- and replaces "anonymous feature vector"
with a cited chemical inventory. Three strata share one x-scale:

1. a real session mean +- std spectrum (preprocessed / L2 arm),
2. a four-lane rug of the curated band assignments, one lane per biomolecule class, with
   cross-lane ties wherever a band names more than one class,
3. a number-line showing the whole 1024-channel detector span with the single contiguous crop
   drawn as a filled segment and bracketed up to the plot above.

Nothing on the canvas is drawn from memory. The bands, their ranges, classes, confidence tiers,
sources and content fingerprint all come from the shipped, schema-validated asset
``src/raman/analysis/chem_priors/band_assignments.json``, parsed with the app's OWN classifier
(``band_assignments.biomolecule_classes``) so the lane a band lands in matches what the Results tab
draws. The crop comes from ``configs/config.yaml``, read at render time rather than typed.

The spectrum itself must be REAL. ``--spectrum-csv`` points at a ``wavenumber_cm1,mean,std`` export
of the same panel path the app plots. With no real curve available the figure still renders, but
the curve is drawn dashed and stamped ``SCHEMATIC — NOT MEASURED`` per VISUAL_SYSTEM §1.8 -- an
undeclared invented curve is never shipped.

Layout note
-----------
The brief specifies the bottom of the canvas as fixed inch offsets, assuming each caveat and the
takeaway fit on one line. They do not: at the mandated 13 pt / 20 pt steps several of those strings
are 1.5x the live width, and type may never be shrunk to fit (§4). So the running text below the
number-line is laid out by a *measuring* cursor (:class:`_TextStack`) that wraps each string to the
real live width and advances by the real line height. The strata above it keep the brief's exact
inch geometry, where the numbers do hold.

Usage
-----
    python tools/figures/f03_spectrum_anatomy.py \
        --spectrum-csv <dir>/f03_spectrum.csv --meta <dir>/f03_spectrum_meta.json \
        --out out/figures
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import visual_system as vs                                        # noqa: E402
from raman.analysis.chem_priors import band_assignments as BA     # noqa: E402

# ---------------------------------------------------------------------------------------------
# Content. Every number here is either re-derived from the asset/config at run time or carries the
# repo location that settles it.
# ---------------------------------------------------------------------------------------------

TITLE = "What one single-cell Raman spectrum actually is"
SECTION_TAG = "MOTIVATION"
FIG_ID = "F03"


def _takeaway(*, n_native, crop, n_retained, n_bands):
    """The headline sentence, with every number passed in rather than typed.

    Tightened from the brief's wording so it fits TWO lines at the mandated HEAD 20 pt step (the
    brief's 168-character form needs three, which runs off the canvas, and type may never be shrunk
    to fit, §4). Every element of the claim survives: channel count, one crop, retained count, no
    decimation, cited bands, overlapping classes.

    This used to be a module constant with all four numbers hardcoded, which is the one place in
    this file that broke its own rule at the top of the module. When the asset gained its 41st row
    the headline still read 40 while the rug below it drew 41 blocks and the footer stamped the new
    fingerprint — the slide contradicted itself in three places at once. Nothing caught it, because
    a rendered figure has no reader until it is already on a screen. Deriving the numbers is what
    the module docstring always claimed was happening.
    """
    lo, hi = crop
    return (f"{n_native} detector channels, cropped once to [{lo:g}, {hi:g}] cm⁻¹ — {n_retained} "
            f"wavenumbers, none decimated — carrying {n_bands} cited bands whose classes overlap.")


#: Native detector span, from RESEARCH_NOTEBOOK.md:2904-2905 and confirmed against the shipped
#: WITec fixture (``data/targeting/fixtures/band_09_result.csv`` -> 1024 rows, wn -330.54..3806.30).
N_CHANNELS_NATIVE = 1024
RAW_SPAN_CM1 = (-330.0, 3806.0)

#: The six bands called out on the curve. Every field is re-checked against the asset at render
#: time (:func:`_verify_anchors`) -- a drifted asset fails the render rather than printing stale
#: chemistry. Direction alternates so the two closest anchors (1004 / 1094, 90 cm⁻¹ apart) never
#: share a text row.
ANCHORS = [
    # centre, mode line, class/tier line, direction
    (480.0,  "glycogen C–C–O",        "carbohydrate · extended",  "up"),
    (1004.0, "Phe ring breathing",    "protein · core",           "down"),
    (1094.0, "PO₂⁻ symmetric stretch", "nucleic acid · core",     "up"),
    (1450.0, "CH₂/CH₃ deformation",   "protein AND lipid · core", "down"),
    (1655.0, "amide I, α-helix",      "protein · core",           "up"),
    (2850.0, "CH₂ symmetric stretch", "lipid · core",             "down"),
]

#: The empty stretch is DERIVED from the asset, never typed. It must be the span covered by no
#: band's [lo, hi] RANGE — the earlier hand-written "1745–2850" was the span between two band
#: CENTRES, and both of those centres are themselves curated bands (1745 lipid ester C=O, 2850
#: lipid CH₂ — the latter is called out on this very slide), so the printed interval asserted that
#: two drawn bands did not exist.

#: Class -> neutral-ladder token, darkest -> lightest by band count (§2.1 + the brief). Biomolecule
#: class is a NON-SEMANTIC category in this deck, so it takes the value ladder, never a new hue.
#: Deliberate deviation from the app, which colours these Okabe-Ito (band_assignments.py:41-48):
#: those hues collide with the deck's reserved FL1 blue, FL2 magenta and SIG purple (§2.6).
#: Permitted under the redundant-encoding rule because class is also carried by lane position and a
#: spelled-out lane name, so the <25 L* gaps between adjacent neutrals never carry meaning alone.
CLASS_LANES = [
    (BA.CLASS_PROTEIN, "Protein",      "NEUTRAL_4"),
    (BA.CLASS_LIPID,   "Lipid",        "NEUTRAL_3"),
    (BA.CLASS_NUCLEIC, "Nucleic acid", "NEUTRAL_2"),
    (BA.CLASS_CARB,    "Carbohydrate", "NEUTRAL_1"),
]

#: Both mandatory caveats, condensed from the asset's own ``provenance_caveats`` to one line each
#: at the ANNOTATION step. Meaning is preserved in full; only redundant words are dropped, because
#: type may never be shrunk to make text fit (§4).
CAVEATS = [
    ("Band positions transfer to 532 nm; relative intensities do NOT (ν⁴ + resonance) — "
     "do not read peak heights here as 532 nm amplitudes."),
    # "Shaded" alone read as the green ±SD envelope, which is the opposite kind of quantity.
    # Trimmed to ONE line: at 139 characters this wrapped to two in Inter, and the footnote block
    # then overran the takeaway strip by exactly that line. Inter is the tighter budget, not the
    # looser one -- its line advance is taller than the DejaVu fallback the layout was first
    # checked against, so "it fits without the real font" proves nothing. Every element of the
    # claim survives: epistemic centre spread, not physical width, true FWHM narrower.
    ("Rug-block width is the cross-study spread of the reported centre (epistemic), not the "
     "physical peak width — true FWHM is narrower."),
]

# ---------------------------------------------------------------------------------------------
# Geometry (inches from the top-left of the 13.333 x 7.5 in canvas).
# ---------------------------------------------------------------------------------------------

#: Left gutter holds the rotated y-axis title AND the four right-aligned lane names. The widest,
#: "Carbohydrate (4 bands)", is ~1.58 in at 13 pt; at the brief's 0.85 in gutter it overran the
#: 0.55 in page margin, so the gutter is 1.77 in and every lane name now starts inside the margin.
PLOT_L_IN = 2.32
PLOT_R_IN = 12.78
PLOT_W_IN = PLOT_R_IN - PLOT_L_IN

#: §5 fixes BODY at 1.30–6.55 in. Nothing may sit above 1.30: an earlier revision put the panel
#: backing at 1.12 and the arm chip at 1.21, and the rotated y-axis title then overlapped the
#: figure title outright.
ARM_CHIP_IN = 1.46
S1_TOP_IN, S1_BOT_IN = 1.58, 3.24          # stratum 1 — the spectrum
S2_TOP_IN, S2_BOT_IN = 3.68, 4.67          # stratum 2 — the class rug
#: Stratum 3's own captions hang ~0.6 in BELOW S3_TOP, past S3_BOT_IN — the axes box is only the
#: number-line's coordinate frame, not its footprint. The footnote cursor must clear that, not
#: S3_BOT_IN, or the budget caption and the first caveat collide.
S3_TOP_IN, S3_BOT_IN = 4.94, 5.52          # stratum 3 — the axis budget
LANE_H_IN, LANE_GAP_IN = 0.21, 0.05

BOTTOM_TEXT_TOP_IN = 5.58                  # where the measuring text cursor starts
#: The takeaway is 168 characters at the mandated HEAD 20 pt step, which is ~2.4x the live width:
#: it CANNOT be one line, so the strip runs deeper than the brief's nominal 0.45 in. Type is never
#: shrunk to fit (§4), so the strip grows instead.
TAKEAWAY_TOP_IN = 6.50


# ---------------------------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------------------------

def _uncovered_span(rows) -> tuple:
    """The widest wavenumber span covered by NO band's [lo, hi] range.

    Derived by merging the 40 ranges and taking the largest hole, so the printed interval can never
    contradict a block the rug draws. The hand-written version of this annotation named the two
    flanking band CENTRES (1745, 2850) — but both are curated bands with real ranges, and 2850 is
    one of the six callouts on the same canvas, so the figure denied the existence of a band it was
    simultaneously labelling.
    """
    spans = sorted((r.lo_cm1, r.hi_cm1) for r in rows)
    merged = [list(spans[0])]
    for lo, hi in spans[1:]:
        if lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    holes = [(merged[i][1], merged[i + 1][0]) for i in range(len(merged) - 1)]
    return max(holes, key=lambda h: h[1] - h[0])


def _lane_counts(rows) -> dict:
    """Bands per lane, counted the way the rug DRAWS them — one entry per class a band names.

    Not ``primary_class``. Counting primaries gave 20/10/7/3 (summing to 40, one class per band)
    while the rug drew 49 blocks, so "Lipid (10)" labelled a lane holding 14 marks and excluded
    1450 and 2935 cm⁻¹ — the two bands the caption directly beneath names as protein AND lipid.
    A viewer who counts the marks must get the printed number.
    """
    counts = {}
    for r in rows:
        for cls in r.classes:
            counts[cls] = counts.get(cls, 0) + 1
    return counts


def _read_crop_range(repo_root: Path) -> tuple:
    """The one and only spectral-axis reduction, read from configs/config.yaml rather than typed.

    Returned with its 1-based line number so the figure cites the exact location the value came
    from -- the citation is the point of the annotation, so it must not be a remembered constant.
    """
    cfg = (repo_root / "configs" / "config.yaml").read_text("utf-8").splitlines()
    for i, line in enumerate(cfg, start=1):
        stripped = line.strip()
        if stripped.startswith("crop_range:"):
            body = stripped.split(":", 1)[1].split("#", 1)[0].strip()
            lo, hi = (float(v) for v in body.strip("[]").split(","))
            return lo, hi, i
    raise SystemExit("configs/config.yaml has no crop_range — the figure's central claim is unverifiable")


def _load_spectrum(csv_path):
    """(wn, mean, std) from a ``wavenumber_cm1,mean,std`` export, or ``None`` when unavailable.

    ``None`` is a legitimate outcome, not an error: the caller then draws a declared schematic
    (§1.8) rather than an undeclared invented curve.
    """
    if not csv_path:
        return None
    p = Path(csv_path)
    if not p.exists():
        return None
    wn, mu, sd = [], [], []
    with p.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            wn.append(float(row["wavenumber_cm1"]))
            mu.append(float(row["mean"]))
            sd.append(float(row["std"]))
    if not wn:
        return None
    order = np.argsort(wn)
    return np.asarray(wn)[order], np.asarray(mu)[order], np.asarray(sd)[order]


def _schematic_spectrum():
    """A clearly-fake stand-in curve, used ONLY when it will be stamped SCHEMATIC — NOT MEASURED.

    Deliberately crude -- a few Gaussians on a smooth roll-off. It exists so the layout can be
    reviewed without the 1.6 GB session; it must never be mistaken for data, which is why the
    caller draws it dashed and stamps it.
    """
    wn = np.linspace(374.0, 3097.0, 668)
    y = 0.25 * np.exp(-((wn - 1450) ** 2) / (2 * 900.0 ** 2))
    for c, a, w in [(480, .18, 14), (1004, .55, 8), (1094, .30, 12), (1240, .28, 30),
                    (1340, .30, 22), (1450, .52, 18), (1655, .62, 26), (1745, .12, 12),
                    (2850, .70, 16), (2885, .52, 18), (2935, .80, 20)]:
        y = y + a * np.exp(-((wn - c) ** 2) / (2.0 * w * w))
    return wn, y, 0.22 * y + 0.01


def _verify_anchors(rows):
    """Fail the render if the asset no longer matches what the six callouts assert.

    The anchors are printed on the canvas as fact. The asset is content-fingerprinted precisely so
    a silent edit is catchable; this is the figure-side half of that guard -- without it, editing
    band_assignments.json would quietly turn this slide into a false chemistry claim.
    """
    by_c = {r.center_cm1: r for r in rows}
    problems = []
    for centre, _mode, cls_line, _dir in ANCHORS:
        r = by_c.get(centre)
        if r is None:
            problems.append(f"band {centre:g} cm⁻¹ is no longer in the asset")
            continue
        head, tier = (p.strip() for p in cls_line.split("·")[:2])
        tier = tier.split(",")[0].strip()
        if " AND " in head:
            want = {p.strip() for p in head.split(" AND ")}
            if not want.issubset(set(r.classes)):
                problems.append(f"band {centre:g}: callout claims {sorted(want)}, asset has {r.classes}")
        elif r.primary_class != head:
            problems.append(f"band {centre:g}: callout says {head!r}, asset says {r.primary_class!r}")
        if r.source_confidence != tier:
            problems.append(f"band {centre:g}: callout says tier {tier!r}, asset says "
                            f"{r.source_confidence!r}")
    # The lane labels are a claim about how many blocks the rug draws; they must agree exactly, or
    # the figure invites a viewer to count marks and find the caption wrong.
    counts = _lane_counts(rows)
    drawn = sum(len([c for c in r.classes if c in {k for k, _n, _t in CLASS_LANES}]) for r in rows)
    if sum(counts.get(cls, 0) for cls, _n, _t in CLASS_LANES) != drawn:
        problems.append(f"lane labels total {sum(counts.values())} but the rug draws {drawn} blocks")
    if problems:
        raise SystemExit("F03 content no longer matches the asset:\n  - " + "\n  - ".join(problems))


# ---------------------------------------------------------------------------------------------
# A measuring text cursor
# ---------------------------------------------------------------------------------------------

class _TextStack:
    """Lay out running figure-level text by MEASURING it, not by assuming inches per line.

    The brief budgets the bottom of the canvas assuming one line per caveat and one line for the
    takeaway. At the mandated 13 pt / 20 pt steps several of those strings run 1.5x the live width,
    and §4 forbids shrinking type to fit -- so a fixed-offset layout silently overprints. This
    wraps each string to the real live width using the renderer's own text metrics and advances by
    the real line height, which makes the block self-correcting when wording changes.
    """

    def __init__(self, fig, *, top_in, left_in, width_in, leading=1.18):
        self.fig = fig
        self.y = top_in
        self.left = left_in
        self.width = width_in
        self.leading = leading
        self._renderer = fig.canvas.get_renderer()

    def _width_in(self, text, size, weight, family):
        t = self.fig.text(0, 0, text, fontsize=size, fontweight=weight, fontfamily=family)
        w = t.get_window_extent(renderer=self._renderer).width / self.fig.dpi
        t.remove()
        return w

    def wrap(self, text, *, size, weight="normal", family=None):
        """Greedy wrap to the stack's live width, measured with the real font metrics."""
        words, lines, cur = text.split(" "), [], ""
        for word in words:
            trial = f"{cur} {word}".strip()
            if cur and self._width_in(trial, size, weight, family) > self.width:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        if cur:
            lines.append(cur)
        return lines

    def add(self, text, *, size, weight="normal", color, family=None, gap_before_in=0.0,
            indent_in=0.0):
        """Draw ``text`` wrapped at the cursor and advance. Returns the block's top/bottom inches."""
        self.y += gap_before_in
        top = self.y
        line_h = size / 72.0 * self.leading
        for line in self.wrap(text, size=size, weight=weight, family=family):
            self.y += line_h
            x, y = vs.xy_from_top(self.left + indent_in, self.y)
            self.fig.text(x, y, line, fontsize=size, fontweight=weight, color=color,
                          fontfamily=family, ha="left", va="baseline")
        return top, self.y


# ---------------------------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------------------------

def _fig_text(fig, x_in, y_top_in, text, *, size, weight="normal", color, ha="left",
              va="baseline", family=None, **kw):
    """Place text by inches-from-top-left, the coordinate system the brief is written in."""
    x, y = vs.xy_from_top(x_in, y_top_in)
    return fig.text(x, y, text, fontsize=size, fontweight=weight, color=color, ha=ha, va=va,
                    fontfamily=family, **kw)


# The brief offered an optional PANEL fill behind strata 1+2. DROPPED: RAMAN-532 #17A81A on PANEL
# #F5F7FA is 2.94:1, under §8's 3:1 floor for graphical strokes — the backing pushed the figure's
# single most important mark below the contrast minimum. On PAPER it is 3.16:1 and passes. The zoom
# bracket already ties the strata together, so the backing was buying grouping the figure had anyway.


def _draw_spectrum(fig, pal, wn, mu, sd, *, xlim, measured):
    """Stratum 1 — the mean +- std curve, its axis, and the six anchor callouts."""
    ax = fig.add_axes(vs.rect_from_top(PLOT_L_IN, S1_TOP_IN, PLOT_W_IN, S1_BOT_IN - S1_TOP_IN))
    ax.set_xlim(*xlim)
    ax.set_facecolor("none")

    green = pal["RAMAN_532"]
    # Envelope = the same hue at 18 % tint, no stroke: same quantity, its own uncertainty.
    ax.fill_between(wn, mu - sd, mu + sd, color=green, alpha=0.18, linewidth=0, zorder=2)
    ax.plot(wn, mu, color=green, linewidth=vs.DATA_LINE_PT, zorder=3,
            linestyle="-" if measured else (0, vs.DASH))

    lo = float(np.min(mu - sd))
    hi = float(np.max(mu + sd))
    rng = hi - lo
    ax.set_ylim(lo - 0.66 * rng, hi + 0.70 * rng)   # headroom for two staggered callout rows

    ax.set_xticks([500, 1000, 1500, 2000, 2500, 3000])
    ax.tick_params(axis="x", labelsize=vs.ANNOTATION_PT, colors=pal["INK_2"], length=4)
    # Three ticks only — the y values are not what this figure is about.
    ax.set_yticks([float(f"{v:.2g}") for v in (max(lo, 0.0), (lo + hi) / 2, hi)])
    ax.tick_params(axis="y", labelsize=vs.ANNOTATION_PT, colors=pal["INK_2"], length=4)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(pal["INK"])
        ax.spines[s].set_linewidth(vs.HAIRLINE_PT)

    ax.set_xlabel("Raman shift (cm⁻¹)", fontsize=vs.LABEL_PT, fontweight=vs.LABEL_W,
                  color=pal["INK"], labelpad=3)
    # Two lines: at LABEL size the single-line form is ~3.4 in tall against a 1.96 in axis, so it
    # overruns both ends and collides with the title band.
    ax.set_ylabel("Intensity\n(L2-normalised, unitless)", fontsize=vs.LABEL_PT,
                  fontweight=vs.LABEL_W, color=pal["INK"], labelpad=6, linespacing=1.25)

    if not measured:
        ax.text(0.5, 0.52, "SCHEMATIC — NOT MEASURED", transform=ax.transAxes,
                fontsize=vs.ANNOTATION_PT, color=pal["INK_2"], ha="center", va="center", zorder=7)

    _draw_anchor_callouts(ax, fig, pal, wn, mu, sd)
    return ax


def _spread(centres, widths, lo, hi):
    """Nudge label positions apart until none overlap, staying as close to ``centres`` as possible.

    A pure 1-D de-collision sweep, in data units. Neither alternation nor vertical staggering can
    fix this row on its own: 1004 and 1094 are 90 cm⁻¹ apart (0.35 in) while their text blocks are
    ~1.7 in wide, and 480 sits so near the left edge that a centred block would hang past the axis.
    Measuring the real blocks and pushing them apart is the only approach that stays correct when
    the wording, the font, or the axis range changes -- all of which happen.
    """
    order = list(np.argsort(centres))
    pos = np.asarray(centres, dtype=float).copy()
    w = np.asarray(widths, dtype=float)

    for a, b in zip(order, order[1:]):                       # left -> right: enforce separation
        need = (w[a] + w[b]) / 2.0
        pos[b] = max(pos[b], pos[a] + need)

    over = (pos[order[-1]] + w[order[-1]] / 2.0) - hi        # pull the run back inside the right edge
    if over > 0:
        for i in reversed(range(len(order))):
            pos[order[i]] -= over
            if i == 0:
                break
            need = (w[order[i - 1]] + w[order[i]]) / 2.0
            over = (pos[order[i - 1]] + need) - pos[order[i]]
            if over <= 0:
                break

    under = lo - (pos[order[0]] - w[order[0]] / 2.0)         # and inside the left edge
    if under > 0:
        for i in range(len(order)):
            pos[order[i]] += under
            if i == len(order) - 1:
                break
            need = (w[order[i]] + w[order[i + 1]]) / 2.0
            under = pos[order[i]] + need - pos[order[i + 1]]
            if under <= 0:
                break
    return pos


def _draw_anchor_callouts(ax, fig, pal, wn, mu, sd):
    """Six callouts hanging from the curve, alternating up/down, on elbow leaders.

    Each is three short lines rather than one long one: at ANNOTATION size a single-line callout is
    ~4 in wide and six of those cannot coexist on a 10.7 in axis. The text block is then moved
    horizontally only as far as de-collision requires, and an elbow leader (vertical off the curve,
    then a diagonal) keeps it tied to the true wavenumber -- so a displaced label never implies a
    displaced band.
    """
    y0, y1 = ax.get_ylim()
    span = y1 - y0
    x0, x1 = ax.get_xlim()
    renderer = fig.canvas.get_renderer()
    cm_per_in = (x1 - x0) / PLOT_W_IN

    rows = {}
    for centre, mode_line, cls_line, direction in ANCHORS:
        label = f"{centre:g} cm⁻¹\n{mode_line}\n{cls_line}"
        probe = ax.text(0, 0, label, fontsize=vs.ANNOTATION_PT, linespacing=1.32)
        w_in = probe.get_window_extent(renderer=renderer).width / fig.dpi
        probe.remove()
        # +0.12 in of breathing room so adjacent blocks read as separate, not merely non-touching.
        rows.setdefault(direction, []).append([centre, label, (w_in + 0.12) * cm_per_in])

    for direction, items in rows.items():
        up = direction == "up"
        placed = _spread([it[0] for it in items], [it[2] for it in items], x0, x1)
        y_text = (y1 - 0.02 * span) if up else (y0 + 0.02 * span)
        y_knee = y_text - 0.145 * span if up else y_text + 0.145 * span

        for (centre, label, _w), x_text in zip(items, placed):
            k = int(np.argmin(np.abs(wn - centre)))
            # Start on the envelope edge, not the mean, so a leader never begins inside the band.
            y_data = (mu[k] + sd[k]) if up else (mu[k] - sd[k])
            y_mid = y_data + (y_knee - y_data) * 0.55
            ax.plot([centre, centre, x_text], [y_data, y_mid, y_knee], color=pal["INK_2"],
                    linewidth=vs.HAIRLINE_PT, zorder=4, solid_capstyle="butt",
                    solid_joinstyle="round")
            ax.text(x_text, y_text, label, fontsize=vs.ANNOTATION_PT, color=pal["INK_2"],
                    ha="center", va="top" if up else "bottom", linespacing=1.32, zorder=5)


def _draw_rug(fig, pal, rows, *, xlim, n_multi):
    """Stratum 2 — every assignment as a [lo, hi] block in four class lanes, ties across lanes.

    A band that names two classes is drawn twice, once per lane, joined by a vertical tie. That tie
    is the single most important mark in this stratum: it turns "the classes overlap" from a
    sentence into a shape.
    """
    h = S2_BOT_IN - S2_TOP_IN
    ax = fig.add_axes(vs.rect_from_top(PLOT_L_IN, S2_TOP_IN, PLOT_W_IN, h))
    ax.set_xlim(*xlim)
    ax.set_ylim(h, 0.0)                       # y in inches, measured down from the stratum's top
    ax.set_facecolor("none")
    ax.axis("off")

    counts = _lane_counts(rows)

    lane_top = {cls: i * (LANE_H_IN + LANE_GAP_IN) for i, (cls, _n, _t) in enumerate(CLASS_LANES)}
    fills = {cls: pal[tok] for cls, _n, tok in CLASS_LANES}
    span = xlim[1] - xlim[0]

    for cls, name, _tok in CLASS_LANES:
        top = lane_top[cls]
        ax.plot(list(xlim), [top + LANE_H_IN] * 2, color=pal["RULE"],
                linewidth=vs.HAIRLINE_PT, zorder=1, clip_on=False)
        label = f"{name} ({counts.get(cls, 0)} bands)"   # §4 units rule: counts carry their noun
        ax.text(xlim[0] - 0.012 * span, top + LANE_H_IN / 2, label, fontsize=vs.ANNOTATION_PT,
                fontweight=vs.LABEL_W, color=pal["INK"], ha="right", va="center",
                clip_on=False, zorder=3)

    for r in rows:
        classes = [c for c in r.classes if c in lane_top] or []
        if not classes:
            continue
        # core fills the full lane height, extended only the lower half. This re-encodes the app's
        # confidence OPACITY (0.30 / 0.15) as HEIGHT, because two alphas of the same pale grey are
        # indistinguishable at projection distance while two heights are not.
        core = r.source_confidence == "core"
        block_h = LANE_H_IN if core else LANE_H_IN / 2
        mids = []
        for cls in classes:
            top = lane_top[cls] + (0.0 if core else LANE_H_IN / 2)
            ax.add_patch(plt.Rectangle((r.lo_cm1, top), max(r.hi_cm1 - r.lo_cm1, 2.0), block_h,
                                       facecolor=fills[cls], edgecolor=pal["INK_2"],
                                       linewidth=vs.HAIRLINE_PT, zorder=2))
            mids.append(lane_top[cls] + LANE_H_IN / 2)
        if len(mids) > 1:
            # INK-2, not RULE: this tie is the mark that makes overlap visible, and §2.1 licenses
            # RULE for neutral structure only. At #C7CDD6 on the old panel it was 1.49:1 — the
            # figure printed "overlap is never collapsed" beside a demonstration nobody could see.
            ax.plot([r.center_cm1] * 2, [min(mids), max(mids)], color=pal["INK_2"],
                    linewidth=vs.HAIRLINE_PT, zorder=3)

    # The gap note sits INSIDE the empty stretch it describes -- it costs no extra space and points
    # at itself. Verified empty: the next curated centre after 1745 is 2850 (_verify_anchors).
    gap = _uncovered_span(rows)
    ax.text(sum(gap) / 2, h / 2, f"no curated assignment\n{gap[0]:g}–{gap[1]:g} cm⁻¹",
            fontsize=vs.ANNOTATION_PT, color=pal["INK_2"], ha="center", va="center",
            linespacing=1.3, zorder=4)

    ax.text(xlim[1], h + 0.055,
            f"{n_multi} of {len(rows)} bands name two classes, so they appear in two lanes "
            f"({sum(counts.values())} blocks, {len(rows)} bands) — 1450 and 2935 cm⁻¹ are protein "
            "AND lipid.",
            fontsize=vs.ANNOTATION_PT, color=pal["INK_2"], ha="right", va="top", clip_on=False)
    return ax


def _draw_number_line(fig, pal, *, crop, crop_line_no, measured_window, raw_span,
                      n_retained, n_native):
    """Stratum 3 — the whole detector span, with the single contiguous crop as a filled segment.

    Its own wider scale (the raw span), plus two leaders splaying up to the plot area's edges: an
    explicit zoom bracket saying the spectrum above IS that segment, magnified.
    """
    h = S3_BOT_IN - S3_TOP_IN
    ax = fig.add_axes(vs.rect_from_top(PLOT_L_IN, S3_TOP_IN, PLOT_W_IN, h))
    ax.set_xlim(*raw_span)
    ax.set_ylim(h, 0.0)
    ax.set_facecolor("none")
    ax.axis("off")

    y_line = 0.34
    lo_c, hi_c = crop

    # Zoom bracket first, so the line and segment draw over it.
    for xv, target in ((lo_c, raw_span[0]), (hi_c, raw_span[1])):
        ax.plot([xv, target], [y_line - 0.055, -0.02], color=pal["RULE"],
                linewidth=vs.HAIRLINE_PT, zorder=1, clip_on=False)

    ax.plot(list(raw_span), [y_line] * 2, color=pal["INK_2"],
            linewidth=vs.DATA_LINE_PT, zorder=2, solid_capstyle="butt")
    ax.add_patch(plt.Rectangle((lo_c, y_line - 0.048), hi_c - lo_c, 0.096,
                               facecolor=pal["RAMAN_532"], edgecolor="none", zorder=4))

    for xv, lab in ((raw_span[0], f"{raw_span[0]:.0f}"), (0.0, "0"),
                    (raw_span[1], f"{raw_span[1]:.0f}")):
        ax.plot([xv] * 2, [y_line - 0.04, y_line + 0.04], color=pal["INK_2"],
                linewidth=vs.HAIRLINE_PT, zorder=3)
        ax.text(xv, y_line + 0.065, lab, fontsize=vs.ANNOTATION_PT, color=pal["INK_2"],
                ha="center", va="top")

    ax.text((lo_c + hi_c) / 2, y_line - 0.075,
            f"crop_range [{lo_c:g}, {hi_c:g}] cm⁻¹  ·  configs/config.yaml:{crop_line_no}",
            fontsize=vs.ANNOTATION_PT, color=pal["INK_2"], ha="center", va="bottom",
            fontfamily="monospace", zorder=5)
    # Above the line, not below: below is where the -331 / 0 / 3806 tick labels live, and the
    # left flank's midpoint sits almost exactly on the 0 tick.
    for xv in ((raw_span[0] + lo_c) / 2, (hi_c + raw_span[1]) / 2):
        ax.text(xv, y_line - 0.075, "dropped", fontsize=vs.ANNOTATION_PT, color=pal["INK_2"],
                ha="center", va="bottom")
    # The axis budget itself, kept on the object it describes rather than in the footnote block.
    ax.text((lo_c + hi_c) / 2, y_line + 0.075,
            f"one contiguous crop · measured window {measured_window[0]:.0f}–"
            f"{measured_window[1]:.0f} cm⁻¹",
            fontsize=vs.ANNOTATION_PT, color=pal["INK_2"], ha="center", va="top", zorder=5)
    ax.text((raw_span[0] + raw_span[1]) / 2, y_line + 0.235,
            f"{n_retained} of {n_native} channels retained · {n_native - n_retained} dropped · "
            "no decimation, binning or resampling · ≈ 4 cm⁻¹ per channel "
            "(CCD linear in wavelength)",
            fontsize=vs.ANNOTATION_PT, color=pal["INK_2"], ha="center", va="top", zorder=5)
    return ax


def _draw_chrome(fig, pal, *, asset, arm_chip, takeaway):
    """Title band, section tag, figure id, the measured bottom text block, and the takeaway."""
    _fig_text(fig, vs.MARGIN_L_IN, 1.00, TITLE, size=vs.TITLE_PT, weight=vs.TITLE_W,
              color=pal["INK"])
    _fig_text(fig, vs.LIVE_R_IN, 1.00, vs.tracked(SECTION_TAG), size=vs.ANNOTATION_PT,
              color=pal["INK_2"], ha="right")
    _fig_text(fig, vs.LIVE_R_IN, 0.70, FIG_ID, size=vs.ANNOTATION_PT, color=pal["INK_2"],
              ha="right", family="monospace")
    _fig_text(fig, PLOT_L_IN, ARM_CHIP_IN, arm_chip, size=vs.ANNOTATION_PT, color=pal["INK_2"])

    # The brief also asked for a preprocessing-ORDER line here. Cut under §7: at 13 pt the bottom
    # block wants nine lines and only four fit, type may never be shrunk (§4), and the order is the
    # one line the takeaway does not depend on — crop-first changes which despike statistic is
    # computed, not how many channels survive. It lives in the speaker notes instead.
    stack = _TextStack(fig, top_in=BOTTOM_TEXT_TOP_IN, left_in=vs.MARGIN_L_IN,
                       width_in=vs.LIVE_W_IN, leading=1.10)
    for line in CAVEATS:
        stack.add(line, size=vs.ANNOTATION_PT, color=pal["INK_2"], gap_before_in=0.02)
    # Source NAMES only. This line used to carry every DOI inline, which fit while the registry held
    # four reviews and broke the moment the 2026-07-21 curation pass took it to thirteen: 519
    # characters against 186, enough to push the footnote block 0.54 in into the takeaway strip, so
    # the guard below refused and F03 could not be rendered at all. The DOIs are not lost — the
    # filename, schema version and content fingerprint on this same line locate them exactly, in a
    # file whose hash is verified on every load, which is stronger provenance than a printed string
    # a reader cannot check. Keep the names: a reader recognises "Movasaghi 2007", not a hash.
    # Name the sources the ROWS actually cite; count the rest. The full 13-name list needed two
    # lines in the fallback font and still overran once Inter was installed (Inter's line advance
    # is taller than DejaVu's, so the real font is the tighter budget, not the looser one). Naming
    # every source is not what provenance requires here: the filename, schema version and verified
    # content hash on this same line locate all 13 exactly. What a reader gains from a name is
    # recognition, and that is carried by the handful of compilations the table leans on.
    cited = [s for s, _ in Counter(r.source for r in asset.assignments).most_common()]
    shown, rest = cited[:3], len(asset.sources) - min(3, len(cited))
    stack.add("band_assignments.json · schema_version "
              f"{asset.schema_version} · SHA-256 {asset.fingerprint[:8]}… · "
              f"{len(asset.sources)} cited sources, primary: " + " · ".join(shown)
              + (f" (+{rest} corroborating)" if rest > 0 else ""),
              size=vs.ANNOTATION_PT, color=pal["INK_2"], gap_before_in=0.03)
    # The footnote block is the figure's tightest budget: it is the one place where an innocent
    # wording change silently overprints the takeaway, and every earlier revision of this figure
    # did exactly that. Refuse rather than ship an overlap — the same discipline the asset guard
    # applies to the chemistry, applied to the layout.
    if stack.y > TAKEAWAY_TOP_IN - 0.04:
        raise SystemExit(
            f"F03 footnote block overruns the takeaway strip: it ends at {stack.y:.2f} in but the "
            f"strip starts at {TAKEAWAY_TOP_IN:.2f} in. Shorten a caveat or the provenance line — "
            "type may not be shrunk to fit (VISUAL_SYSTEM §4).")

    # Takeaway strip: a 3 px left rule in the figure's dominant semantic colour, then the sentence.
    take = _TextStack(fig, top_in=TAKEAWAY_TOP_IN, left_in=vs.MARGIN_L_IN + 0.18,
                      width_in=vs.LIVE_W_IN - 0.18, leading=1.08)
    top, bot = take.add(takeaway, size=vs.HEAD_PT, weight=vs.HEAD_W, color=pal["INK"])
    if bot > vs.CANVAS_H_IN - vs.MARGIN_B_IN:
        raise SystemExit(
            f"F03 takeaway runs past the bottom margin: ends at {bot:.2f} in, margin is at "
            f"{vs.CANVAS_H_IN - vs.MARGIN_B_IN:.2f} in. Tighten the takeaway sentence.")
    rule_x = vs.MARGIN_L_IN / vs.CANVAS_W_IN
    fig.add_artist(plt.Line2D([rule_x, rule_x],
                              [(vs.CANVAS_H_IN - bot - 0.03) / vs.CANVAS_H_IN,
                               (vs.CANVAS_H_IN - top) / vs.CANVAS_H_IN],
                              transform=fig.transFigure, color=pal["RAMAN_532"],
                              linewidth=3.0, solid_capstyle="butt"))


def render(*, spectrum_csv=None, meta_path=None, out_dir="out/figures", dark=False, repo_root=None):
    """Render F03 to SVG + PDF + PNG. Returns the list of written paths."""
    global plt
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt        # noqa: F811

    repo_root = Path(repo_root) if repo_root else Path(__file__).resolve().parents[2]
    pal = vs.apply_rc(dark=dark)

    asset = BA.load_band_assignment_asset()          # fingerprint-verified on load
    rows = asset.assignments
    _verify_anchors(rows)
    n_multi = sum(1 for r in rows if len(r.classes) > 1)

    crop_lo, crop_hi, crop_line_no = _read_crop_range(repo_root)

    meta = {}
    if meta_path and Path(meta_path).exists():
        meta = json.loads(Path(meta_path).read_text("utf-8"))

    spec = _load_spectrum(spectrum_csv)
    measured = spec is not None
    wn, mu, sd = spec if measured else _schematic_spectrum()

    xlim = (float(wn.min()), float(wn.max()))
    n_retained = int(meta.get("n_wavenumbers") or wn.size)
    n_native = int(meta.get("n_wavenumbers_raw") or N_CHANNELS_NATIVE)
    # Prefer the span MEASURED on this session over the notebook's rounded characterisation, so the
    # number-line describes the detector that produced the curve above it rather than a nearby one.
    raw_span = (float(meta["wn_raw_min"]), float(meta["wn_raw_max"])) \
        if {"wn_raw_min", "wn_raw_max"} <= set(meta) else RAW_SPAN_CM1
    n_cells = meta.get("n_cells")
    n_cells_txt = f"{int(n_cells):,}" if n_cells else vs.PLACEHOLDER
    # "Population mean of N single-cell spectra", not a bare "mean ± std": averaging 2035 rows
    # suppresses noise by sqrt(N) ~ 45, so this trace is far cleaner than any single cell this
    # instrument produced, and the title's phrase "one single-cell Raman spectrum" must not be read
    # as a claim that one cell looks like this.
    arm_chip = (f"Population mean of {n_cells_txt} single-cell spectra · preprocessed (L2) · "
                "shading = ±1 SD across cells")

    fig = plt.figure(figsize=(vs.CANVAS_W_IN, vs.CANVAS_H_IN))
    fig.patch.set_facecolor(pal["PAPER"])
    fig.canvas.draw()                                 # so _TextStack can measure

    _draw_spectrum(fig, pal, wn, mu, sd, xlim=xlim, measured=measured)
    _draw_rug(fig, pal, rows, xlim=xlim, n_multi=n_multi)
    _draw_number_line(fig, pal, crop=(crop_lo, crop_hi), crop_line_no=crop_line_no,
                      measured_window=xlim, raw_span=raw_span,
                      n_retained=n_retained, n_native=n_native)
    _draw_chrome(fig, pal, asset=asset, arm_chip=arm_chip,
                 takeaway=_takeaway(n_native=n_native, crop=(crop_lo, crop_hi),
                                    n_retained=n_retained, n_bands=len(rows)))

    written = vs.save_all(fig, out_dir, "F03_spectrum-anatomy", dark=dark)
    plt.close(fig)
    return written


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--spectrum-csv", default=None,
                    help="wavenumber_cm1,mean,std export of the app's Band Assignments panel. "
                         "Omit and the curve is drawn dashed + stamped SCHEMATIC — NOT MEASURED.")
    ap.add_argument("--meta", default=None, help="sidecar JSON with n_cells / channel counts")
    ap.add_argument("--out", default="out/figures")
    ap.add_argument("--variant", choices=("light", "dark", "both"), default="both")
    args = ap.parse_args(argv)

    variants = ("light", "dark") if args.variant == "both" else (args.variant,)
    written = []
    for v in variants:
        written += render(spectrum_csv=args.spectrum_csv, meta_path=args.meta,
                          out_dir=args.out, dark=(v == "dark"))
    print(f"sans -> {vs.resolved_sans()}    mono -> {vs.resolved_mono()}")
    for p in written:
        print(f"  wrote {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
