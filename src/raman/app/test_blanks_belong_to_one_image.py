"""A blank belongs to ONE image, and a new bright field starts with none.

OPERATOR REPORT 2026-09-28 (Herb). ``_apply_bf_loaded`` clears every other image-specific key when a
bright field lands — the coverslip boxes, the gate polygons, the crop origin, the nuclei, the
image-layout answer — and for a long while it left the blanks standing. Measured then: a 640x640
image loaded after a 700x700 one arrived carrying the first image's ten blank ids at the first
image's pixels, and a save that asks nothing wrote them into a well's bundle.

WHY THIS ONE IS QUANTITATIVE AND NOT COSMETIC. A blank is where a BACKGROUND spectrum is acquired,
and the mean blank is the subtrahend of the RAW arm that this project treats as co-primary with the
preprocessed one. A spot carried over from another image names a coordinate that means nothing here
— plausibly a cell, plausibly debris — and the exported WITec point list carries it to the
instrument. The operator gets a background measured on a cell, and every RAW-arm number downstream
is quietly wrong rather than obviously broken.

``raman.core.blank_ids.clear_for_new_image`` is the fix and it shipped guarded by nothing: these are
its tests. Two claims, and they pull in OPPOSITE directions, which is the whole reason both are here:

* a new image inherits no spots and no ids — the report above;
* a session restore still puts its OWN blanks back. The restore path begins with this very apply, so
  a clear that ran too late (or a restore that did not overwrite) would trade Herb's bug for the
  worse one of losing saved work. Driven through the real well swap in both directions so neither
  claim is proven against a stand-in.

The monotonic counter is the deliberate exception and has its own test: it is a high-water mark, not
an image fact. See :func:`raman.core.blank_ids.clear_for_new_image` for why keeping it is the safer
half — resetting it trades a stale coordinate for a ``blank_NNN`` collision at merge, which silently
drops one physical blank's spectrum instead of putting one spot in the wrong place.

Driven through the same REAL rig as ``test_floppy_saves_the_experiment``: a real ``TargetingWindow``
built offscreen, the real experiment controller, the real session writer, a real experiment folder.
"""
import os

import numpy as np
import pytest
import tifffile

from raman.app.test_floppy_saves_the_experiment import (_bundle, _open, _wait_for_session_save,  # noqa: F401
                                                        _app, rig)
# The RESTORE half is driven on the slide harness, not this one: there a well is cut from a real
# slide, so ``_open`` genuinely reads its bundle back and the module's own tests already prove it
# (``test_file_save_inside_a_well_writes_the_reference_back_not_the_capture`` compares before/after
# snapshots across a swap). On the experiment rig a well filed by loading an image keeps
# ``WellHandle.status == 'empty'`` with ``bundle_path`` None even once ``wells/D4.zip`` is on disk,
# so a swap there restores nothing at all and would read as a blanks failure. That is a separate
# question about the in-memory handle, noted 2026-09-28, and NOT what these tests are for.
from raman.targeting.test_slide_wells_keep_one_capture import _OPENED, _sync_save, slide  # noqa: F401
from raman.targeting.test_slide_wells_keep_one_capture import _open as _open_slide_well


def _another_image(path, hw=(640, 640)):
    """A DIFFERENT bright field — deliberately a different shape from the rig's slide, so nothing
    about it could be mistaken for a re-load of the same file or a crop of it."""
    h, w = hw
    img = np.full((h, w), 2000, dtype=np.uint16)
    yy, xx = np.mgrid[0:h, 0:w]
    img[(yy - h / 2) ** 2 + (xx - w / 2) ** 2 < (0.44 * min(h, w)) ** 2] = 30000
    tifffile.imwrite(str(path), img)
    return str(path)


def _place_ten_blanks(st):
    """Ten blanks, as Auto-Pick Blanks leaves them: positions, parallel ids, and the counter in step."""
    st["blank_px"] = [[10.0 + 5 * k, 12.0] for k in range(10)]
    st["blank_ids"] = list(range(1, 11))
    st["blank_seq"] = 10


def test_a_second_bright_field_does_not_inherit_the_first_images_blanks(rig, tmp_path):
    """Herb's report, end to end through the real window: ten blanks on one image, load another, and
    the new image starts with none. The positions AND the ids — an id list left standing beside an
    empty position list is the same defect one step later, because the two are parallel."""
    _place_ten_blanks(rig.st)
    assert len(rig.st["blank_px"]) == 10, "control: the blanks are on the first image"

    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_another_image(tmp_path / "another well.tif")))

    assert rig.st["blank_px"] == [], rig.st["blank_px"]
    assert rig.st["blank_ids"] == [], rig.st["blank_ids"]


def test_the_monotonic_blank_counter_survives_a_new_bright_field(rig, tmp_path):
    """The deliberate exception, and the reason it is one. ``blank_seq`` is not a fact about the image
    — it is the high-water mark that stops a blank placed AFTER this load from reusing a ``blank_NNN``
    name already exported for this session. Reset it and two physically-different blanks collide on
    one number, and the per-band merge (first-wins on ``(kind, id)``) drops one of them.

    So this asserts the opposite of the test above ON PURPOSE, and a fix that cleared all three keys
    together would pass that one and fail this one."""
    _place_ten_blanks(rig.st)

    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_another_image(tmp_path / "after ten.tif")))

    assert rig.st["blank_seq"] == 10, "the counter is a session high-water mark, not an image fact"
    from raman.core import blank_ids as _bid
    ids, seq = _bid.add_one(rig.st["blank_ids"], rig.st["blank_seq"])
    assert ids == [11] and seq == 11, "the next blank placed must not reuse a name already exported"


def test_a_saved_wells_own_blanks_come_back_when_it_is_reopened(slide, _sync_save):
    """The other direction, and the one that makes the clear safe rather than merely tidy.

    A session restore BEGINS with ``_apply_bf_loaded`` — the clear runs FIRST and the bundle's blanks
    are put back behind it. So the ordering is the whole correctness argument, exactly as it is for
    the image-layout answer a few lines above it in that method: a clear that ran after the restore,
    or a restore that did not overwrite, trades Herb's stale-coordinate bug for the worse one of
    losing saved work. Driven through the real well swap in both directions — place blanks on B3 and
    save, swap to A1 (where they must not follow), swap back (where they must return).
    """
    tw = slide.tw
    _open_slide_well(slide, _OPENED)
    _place_ten_blanks(tw._state)
    # The CELL EDIT is the control for the reopen. Without it, a swap that restores NOTHING — the load
    # still in flight, a refused bundle, a well whose handle says it is empty — reads exactly like a
    # blanks failure and gets diagnosed as one. Measured while writing this test, on the experiment
    # rig, where every key came back empty and the blanks assertion was the one that fired.
    tw._state["mosaic_cells"][0].update(excluded=True, excl_reason="manual")
    tw._save_session()

    _open_slide_well(slide, "A1")
    assert tw._state["blank_px"] == [], "another well must not inherit B3's blanks"

    _open_slide_well(slide, _OPENED)
    assert tw._state["mosaic_cells"][0].get("excluded") is True, "control: the reopen restored B3"
    assert len(tw._state["blank_px"]) == 10, tw._state["blank_px"]
    assert tw._state["blank_ids"] == list(range(1, 11)), tw._state["blank_ids"]
