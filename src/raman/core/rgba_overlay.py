"""The levels every RGBA overlay in this app is drawn with — one constant, for every module.

An RGBA array is ALREADY in display bytes: its levels are the byte range, full stop. Left to itself
pyqtgraph auto-levels an ``ImageItem`` to the array's own min/max on every ``setImage``, which for an
overlay means the picture is stretched by 255/brightest-byte-present — so the colour on screen is not
the colour the code wrote, while the colorbar beside it does not move. The operator then reads a
colour off a scale the pixel was never drawn on.

It was measured in both windows that draw such overlays. In Explore's Measured Points reading the
array holds only ``(0, 0, 0, 0)`` and ``(120, 120, 120, 55)``, so the levels became ``[0, 120]`` and
the 26-grey footprint was painted 116-grey at more than twice the opacity asked for; a well-scoped
gradient whose cells all sit low on the slide-wide scale was painted 1.8x too bright and fully
opaque. In the Results window the measured-cell fills are ``(0, 110, 0, 150)`` and the group colours
peak at 190, so ``ResultsWindow._cov`` auto-levelled to ``[0, 150]`` or ``[0, 190]`` depending on
which groups happened to be named — the same defect, on a window whose overlay is read as "which
cells are in which group".

This constant lives in ``raman.core`` rather than in either window so that both import the SAME
levels, and so that the static guard in :mod:`raman.core.test_rgba_overlay` can hold every module in
the package to it rather than only the one it was first found in.
"""
from __future__ import annotations

#: The levels EVERY RGBA overlay is drawn with: the byte range.
RGBA_LEVELS = (0, 255)
