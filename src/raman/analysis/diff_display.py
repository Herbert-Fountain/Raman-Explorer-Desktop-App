"""diff_display.py — directional-significance coloring for the diff / correlation plots.

Pure (numpy + string formatting, no Qt) so the point-classification and legend text are
unit-tested away from the GUI. Each tested wavenumber on a difference/correlation plot
is colored by the SIGN of its effect combined with whether it is significant:

    green  = significant AND effect > 0   (Compare: mean_B > mean_A;  Correlate: ρ > 0)
    red    = significant AND effect < 0   (Compare: mean_B < mean_A;  Correlate: ρ < 0)
    blue   = not significant in either direction

The three masks PARTITION every index exactly once: a "significant" point whose effect
is exactly zero or non-finite (which the real tests never produce — significance
requires |effect| to clear a positive threshold) falls to ``ns`` so the partition still
holds. The COLOR_* constants are the single source of truth reused by BOTH the plot
renderer and the on-screen legend, so the swatches can never drift from the dots.
"""
from __future__ import annotations

import numpy as np

# tab10 green / red / blue — reused by the renderer (_draw_diff_on) AND legend_html().
COLOR_UP = (44, 160, 44)      # significant increase
COLOR_DOWN = (214, 39, 40)    # significant decrease
COLOR_NS = (31, 119, 180)     # not significant

# (text, rgb) in legend display order.
LEGEND = (("significant increase", COLOR_UP),
          ("significant decrease", COLOR_DOWN),
          ("not significant", COLOR_NS))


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


def legend_html(bullet: str = "●", sep: str = "&nbsp;&nbsp;&nbsp;") -> str:
    """HTML snippet for the on-screen legend (pure string; the caller drops it into a
    QLabel). Uses the same COLOR_* as the plot dots so the swatches never drift."""
    parts = []
    for text, (r, g, b) in LEGEND:
        parts.append(f'<span style="color:#{r:02x}{g:02x}{b:02x}; '
                     f'font-size:15px;">{bullet}</span> {text}')
    return sep.join(parts)


# --- equivalence (TOST) coloring -----------------------------------------------------------------
# The equivalence plot has INVERTED semantics vs the difference plot: a colored point means the two
# groups were shown to be the SAME (the difference is ruled out within the margin), not different. So
# it uses its own two-class palette + legend to avoid reusing green/red ("significant change").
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
