"""diff_display.py — directional-significance coloring for the diff / correlation plots.

Pure (numpy + string formatting, no Qt) so the point-classification and legend text are
unit-tested away from the GUI. Each tested wavenumber on a difference/correlation plot
is colored by the SIGN of its effect combined with whether it is significant:

    teal       = significant AND effect > 0   (Compare: mean_B > mean_A;  Correlate: ρ > 0)
    vermillion = significant AND effect < 0   (Compare: mean_B < mean_A;  Correlate: ρ < 0)
    blue       = not significant in either direction

The three masks PARTITION every index exactly once: a "significant" point whose effect
is exactly zero or non-finite (which the real tests never produce — significance
requires |effect| to clear a positive threshold) falls to ``ns`` so the partition still
holds. The COLOR_* constants are the single source of truth reused by BOTH the plot
renderer and the on-screen legend, so the swatches can never drift from the dots.
"""
from __future__ import annotations

import numpy as np

# Okabe-Ito bluish-green / vermillion / blue — reused by the renderer (_draw_diff_on) AND
# legend_html(). NOT tab10 green/red, which encoded direction by HUE ALONE. Measured here with a
# Vienot-Brettel-Mollon (1999) dichromat simulation: under deuteranopia (~6% of men) tab10's
# (44,160,44) and (214,39,40) both collapse to khaki — (138,138,50) and (127,127,19), an sRGB
# distance of 34.7, i.e. two indistinguishable dots. The pair below separates by 107.5 under the
# same simulation (3.1x) and 96.1 under protanopia, while still reading as "green up / red down" so
# the domain convention survives.
# The up colour is Okabe-Ito bluish green DARKENED from the canonical (0,158,115). The canonical
# value measures 2.89:1 against this panel's background (239,235,233) — essentially unchanged from
# tab10 green's 2.87:1, so it does NOT fix the second half of the defect, which is contrast, not
# hue. (0,140,100) measures 3.59:1 and clears the 3:1 WCAG floor for graphical objects, at a cost of
# 10 units of dichromat separation. Vermillion is 3.27:1 and blue 4.38:1, both already clear.
# Direction is redundantly encoded on top of colour — up dots sit above the dashed zero line, down
# dots below, non-significant dots are size 4 at 80 alpha against 6 at full — and the legend carries
# ▲/▼/● glyphs, so the encoding also survives greyscale printing.
COLOR_UP = (0, 140, 100)      # significant increase   (Okabe-Ito bluish green, darkened for contrast)
COLOR_DOWN = (213, 94, 0)     # significant decrease   (Okabe-Ito vermillion)
COLOR_NS = (0, 114, 178)      # not significant        (Okabe-Ito blue)

# (glyph, text, rgb) in legend display order. The GLYPH is the redundant, non-colour channel: it
# carries direction for a viewer who cannot separate the two hues, or who printed the panel.
LEGEND = (("▲", "significant increase", COLOR_UP),
          ("▼", "significant decrease", COLOR_DOWN),
          ("●", "not significant", COLOR_NS))


def sig_point_classes(effect, sig):
    """Partition tested wavenumbers into up / down / ns boolean masks.

    ``effect`` (n,) is the signed per-wavenumber statistic (Δ = mean_B − mean_A for
    Compare, Spearman ρ for Correlate); ``sig`` (n,) is the significance mask from the
    selected correction (FWER / FDR / raw). Returns ``{"up","down","ns"}`` of (n,) bool
    arrays that partition ``[0, n)``:

        up   = sig & (effect > 0)
        down = sig & (effect < 0)
        ns   = everything else (not significant, or significant with a zero/non-finite
               effect)

    Raises ``ValueError`` if the two inputs differ in length.
    """
    effect = np.asarray(effect, dtype=float).reshape(-1)
    sig = np.asarray(sig, dtype=bool).reshape(-1)
    if effect.shape[0] != sig.shape[0]:
        raise ValueError(f"effect ({effect.shape[0]}) and sig ({sig.shape[0]}) "
                         "must have the same length")
    up = sig & (effect > 0)
    down = sig & (effect < 0)
    ns = ~(up | down)
    return {"up": up, "down": down, "ns": ns}


def legend_html(bullet: str = None, sep: str = "&nbsp;&nbsp;&nbsp;") -> str:
    """HTML snippet for the on-screen legend (pure string; the caller drops it into a
    QLabel). Uses the same COLOR_* as the plot dots so the swatches never drift.

    Each entry's swatch is its own DIRECTIONAL glyph (▲ / ▼ / ●), so the legend — the thing that
    teaches the encoding — does not rest on hue alone. Pass ``bullet`` to force one shared glyph
    (the pre-2026-07-21 look); leave it None for the per-entry glyphs."""
    parts = []
    for glyph, text, (r, g, b) in LEGEND:
        parts.append(f'<span style="color:#{r:02x}{g:02x}{b:02x}; '
                     f'font-size:15px;">{bullet or glyph}</span> {text}')
    return sep.join(parts)


# --- equivalence (TOST) coloring -----------------------------------------------------------------
# The equivalence plot has INVERTED semantics vs the difference plot: a colored point means the two
# groups were shown to be the SAME (the difference is ruled out within the margin), not different. So
# it uses its own two-class palette + legend rather than the DIRECTIONAL pair above — there is no
# up/down on an equivalence plot, and reusing a "significant decrease" red for "these are the same"
# would be actively misleading. Every constant here stays DISTINCT from the three above (pinned by
# test_diff_display), so no colour ever carries two meanings in this app.
# KNOWN, out of scope for the 2026-07-21 accessibility pass: this teal measures 2.89:1 against the
# panel background, below the 3:1 floor COLOR_UP was darkened to clear. Left alone deliberately —
# darkening it to (0,140,100) would make it identical to COLOR_UP and break that distinctness.
COLOR_EQUIV = (0, 158, 115)        # equivalence ESTABLISHED (colorblind-safe green/teal)
COLOR_NOT_EQUIV = (150, 150, 150)  # equivalence NOT established (a real difference is not ruled out)

EQUIV_LEGEND = (("equivalent (within margin)", COLOR_EQUIV),
                ("not established", COLOR_NOT_EQUIV))


def equiv_point_classes(equiv_sig):
    """Partition tested wavenumbers into equivalent / not-established boolean masks for the
    equivalence (TOST) plot. ``equiv_sig`` (n,) is the per-wavenumber equivalence mask (the
    bootstrap CI ⊂ ±margin). Returns ``{"equiv","not_equiv"}`` of (n,) bool arrays that
    partition ``[0, n)``."""
    equiv = np.asarray(equiv_sig, dtype=bool).reshape(-1)
    return {"equiv": equiv, "not_equiv": ~equiv}


def equiv_legend_html(bullet: str = "●", sep: str = "&nbsp;&nbsp;&nbsp;") -> str:
    """HTML legend for the equivalence plot (same swatch-never-drifts contract as legend_html)."""
    parts = []
    for text, (r, g, b) in EQUIV_LEGEND:
        parts.append(f'<span style="color:#{r:02x}{g:02x}{b:02x}; '
                     f'font-size:15px;">{bullet}</span> {text}')
    return sep.join(parts)
