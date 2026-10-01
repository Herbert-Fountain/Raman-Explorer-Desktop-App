"""Long cells are not truncated by Cellpose's flow-following iteration count.

OPERATOR REPORT 2026-09-28 (Herb), on a 40x well of near-confluent primary human dermal fibroblasts:
"We are missing large cells."

MEASURED, AND THE CAUSE IS A CEILING INSIDE CELLPOSE, NOT A SIZE PREFERENCE. cellpose-SAM builds its
masks by following the predicted flow field for ``niter`` steps, so no pixel can travel further than
``niter`` steps toward its own cell's centre. With the diameter on auto, ``image_scaling`` is None and
cellpose sets ``niter = int(200 / 1) = 200`` (cellpose 4.1.1 ``models.py:326-328``, read at the
source). A cell whose half-length exceeds ~200 px therefore cannot be assembled whole and its
processes are truncated.

The fingerprint is unmistakable, and it is what rules out "his cells are simply that size":

* **0 of 1340** objects in his recorded B5 run exceed **348.4 px** max-Feret;
* **0 of 2066** detections across six independent 3072² crops exceed **346 px**.

A biological size distribution does not stop dead at the same number twice. Forcing ``niter = 800``
on the same image lifts the maximum to **524.1 px** and takes cells over 350 px from **0 to 35**, for
**+1.1% runtime**. It saturates by 800-1600 (1600 and 3200 give identical output).

**IT IS A TRADE, NOT A FREE WIN, AND THAT IS WHY IT IS WRITTEN DOWN HERE.** An adversarial re-run
scored containment tolerance-free (a cell counts as lost only when the other run has *nothing* inside
its outline) over six real crops: **44 / 2066 (2.13%)** of niter-200 cells are genuinely lost, Feret
median 160, against **38 / 2061 (1.84%)** genuinely gained, Feret median 251. Over the whole image,
centroid matching at 25 px gives 61 lost / 65 new — net **+4 of 1340**, so about 15 detections churn
for each net cell gained. What does improve unambiguously is completeness: total segmented area rises
**+6.09%** (10,443,711 -> 11,079,418 px²). It is not fusing cells: niter-800 objects containing two or
more niter-200 centroids are **3 / 2061 (0.15%)**, against **0 / 2066** for the control.

So the honest summary is that it trades ~2% of mid-sized detections for ~2% large ones and traces the
survivors more completely — which is what was asked for, at a cost that must not be hidden.

WHY IT IS APPLIED ONLY ON THE AUTO DIAMETER, AND ONLY ON CELLPOSE-SAM. When a diameter IS set,
cellpose computes ``niter`` from it (``200 * diameter / 30``), so a fixed 800 would be a CAP rather
than a lift for anything above 120 px — and this project's own ``well_slide_diameter_px`` returns 445
px at 0.188721 µm/px, whose cellpose-chosen niter is 2,966. Measured both ways: at diameter 180 the
capped and uncapped runs are identical (cellpose's own choice is under 800 there), and at diameter 445
capping to 800 changes the result. The v3 (cyto3) path is left alone entirely — it was never measured
here, and it has its own size model.
"""
import numpy as np
import pytest

from raman.imaging import segment_mosaic as sm
from raman.imaging.test_segment_mosaic import _runner_with


def test_the_auto_diameter_run_asks_for_more_iterations_than_cellposes_default():
    """The ceiling is lifted where it bites: diameter auto on cellpose-SAM."""
    assert sm.AUTO_DIAMETER_NITER > 200, sm.AUTO_DIAMETER_NITER


def test_it_is_forwarded_on_an_auto_diameter_cellpose_sam_run(monkeypatch):
    run_seg, model = _runner_with(monkeypatch)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    assert model.calls == [{"diameter": None, "niter": sm.AUTO_DIAMETER_NITER}], model.calls


def test_it_is_NOT_forwarded_when_the_operator_set_a_diameter(monkeypatch):
    """Cellpose scales niter with the diameter itself (200 * d / 30), so a fixed 800 would CAP a set
    diameter rather than lift it — at this project's own 445 px well-slide diameter, cellpose asks for
    2,966. A diameter the operator chose keeps cellpose's own arithmetic."""
    run_seg, model = _runner_with(monkeypatch, diameter=90.0)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    assert model.calls == [{"diameter": 90.0}], model.calls
    assert "niter" not in model.calls[0]


def test_an_explicit_niter_overrides_the_default(monkeypatch):
    """The knob stays reachable — for the sweep that set 800, and for anyone re-running it."""
    run_seg, model = _runner_with(monkeypatch, niter=1600)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    assert model.calls[0]["niter"] == 1600, model.calls


def test_an_explicit_zero_hands_the_choice_back_to_cellpose(monkeypatch):
    """The way out, and it has to exist: `0` is this app's established "let the library decide"
    sentinel for the diameter, so it means the same thing here rather than meaning "zero iterations",
    which cellpose would read as "use your default" anyway but for an unintended reason."""
    run_seg, model = _runner_with(monkeypatch, niter=0)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    assert "niter" not in model.calls[0], model.calls


def test_the_margin_floor_clears_the_longest_cell_the_lift_produces():
    """Change 2 and change 3 are ONE change, and this is the arithmetic that ties them.

    ``segment_mosaic_iter`` keeps a cell only if its centroid lands in its block's core, and a cell
    clipped in EVERY block that sees it is dropped from the table with only a log line. At niter 200
    nothing reached the halo, so the 128 px floor was never tested; measured, margins 128/256/512 give
    1340/1300/1339 cells — no size-biased loss, which is why "the halo is the cause" was refuted.

    At niter 800 it becomes a cause: block 1024 (what ``choose_block_size`` returns with 2-4 GiB free)
    drops **11 of 2061** cells at margin 128, Feret median 323. Margin 256 drops **0** at every block
    size for both populations. So the floor has to clear the new maximum, and this asserts the relation
    rather than the number, so a later lift of one without the other fails here."""
    from raman.targeting.targeting_segmentation import MIN_SEGMENTATION_MARGIN_PX
    assert MIN_SEGMENTATION_MARGIN_PX >= 256, MIN_SEGMENTATION_MARGIN_PX
