"""Pure helpers for a single same-FOV multichannel fluorescence tiff overlaid on
the brightfield cells. No Qt / no global state — unit-testable. See
docs/superpowers/specs/2026-06-19-multichannel-fl-assignment-design.md."""
from __future__ import annotations

import numpy as np


def load_fl_stack(path):
    """Read a (possibly multichannel) FL tiff into a numpy array, raw layout."""
    import tifffile
    return np.asarray(tifffile.imread(str(path)))
