"""Tests for ``targeted_acquisition``, the command line that segments a bright field and writes a WITec
point list without the app."""
from __future__ import annotations

import sys

import numpy as np
import pytest

from raman.imaging.test_segment_mosaic import _stand_in_cellpose


@pytest.mark.parametrize("gpu", [False, True], ids=["no GPU", "GPU"])
@pytest.mark.parametrize("shape", ["cellpose 4", "cellpose 3", "Cellpose class only"])
def test_the_command_line_builds_and_segments_with_sparse_checks_on(monkeypatch, shape, gpu):
    """The command line builds its own Cellpose model instead of going through the app's
    ``segment_mosaic.make_cellpose_runner``, and until 2026-11-10 it did so with torch's sparse invariant
    checks off. Off is the state in which a bad index in the sparse tensor Cellpose builds its masks from
    is a memory error or a SEGFAULT with no traceback. On, building that tensor raises a Python
    ``RuntimeError`` saying which index is out of range for which dimension (see
    ``segment_mosaic._enable_sparse_invariant_checks``).

    Real torch, stand-in Cellpose, starting with the checks off. The stand-in records the checks when
    the model is built and when it segments, and both must be on. ``_run_cellpose`` picks its branch by
    whether ``CellposeModel`` exists, which cellpose 4 and cellpose 3 both have, so the third shape
    (``Cellpose`` alone, which no released cellpose has) is the one that reaches its cyto3 branch. The
    command line always asks Cellpose for the CPU, but each shape runs with torch seeing a GPU and
    seeing none, so checks that came on for only one of the two fail here on every machine."""
    torch = pytest.importorskip("torch")
    from raman.targeting import targeted_acquisition as ta
    checks = torch.sparse.check_sparse_tensor_invariants
    seen = _stand_in_cellpose(monkeypatch, "v4" if shape == "cellpose 4" else "v3", gpu)
    if shape == "Cellpose class only":
        monkeypatch.delattr(sys.modules["cellpose.models"], "CellposeModel")

    was = checks.is_enabled()
    try:
        checks.disable()
        labels = ta._run_cellpose(np.zeros((4, 4), dtype=np.float64))
    finally:
        (checks.enable if was else checks.disable)()

    assert seen == {"build": [True], "eval": [True]}, (
        f"the command line built or ran Cellpose with sparse invariant checks off, the documented "
        f"SEGFAULT path: {seen}")
    assert labels.dtype == np.int32 and labels.shape == (4, 4)
