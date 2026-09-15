"""Headless tests for the capture-splitting dialog.

Built offscreen with the preview array injected — the dialog never reads a file, so this runs with no
images on disk. What matters here is that display coordinates become PARENT coordinates on the way
out, and that an unusable split cannot be committed.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QDialog

from raman.app import capture_split_dialog as csd


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _dlg(scale=1.0, wells=("A1", "A3", "A5"), shape=(400, 600)):
    return csd._CaptureSplitDialog(image=np.zeros(shape, dtype=np.float32), scale=scale,
                                   wells=list(wells))


def test_a_region_becomes_a_named_assignment_in_parent_pixels(_app):
    d = _dlg(scale=4.0)
    d.add_region(rect=(10, 20, 30, 40), well_id="A3")
    assert d.assignments() == {"A3": (40, 80, 120, 160)}, "the region must be scaled to the parent"


def test_regions_are_identity_scaled_when_the_preview_is_full_resolution(_app):
    d = _dlg(scale=1.0)
    d.add_region(rect=(5, 6, 7, 8), well_id="A1")
    assert d.assignments() == {"A1": (5, 6, 7, 8)}


def test_several_wells_are_assigned_from_one_capture(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 50, 50), well_id="A1")
    d.add_region(rect=(100, 0, 50, 50), well_id="A3")
    assert set(d.assignments()) == {"A1", "A3"}


def test_an_unnamed_region_is_not_assigned(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10))                 # no well chosen
    assert d.assignments() == {}


def test_a_default_region_lands_inside_the_image(_app):
    """A fresh region must be visible and draggable, not parked off-canvas where the operator cannot
    find it."""
    d = _dlg(shape=(300, 300))
    roi = d.add_region()
    x, y = float(roi.pos()[0]), float(roi.pos()[1])
    w, h = float(roi.size()[0]), float(roi.size()[1])
    assert 0 <= x and 0 <= y and x + w <= 300 and y + h <= 300


def test_removing_a_region_drops_its_assignment(_app):
    d = _dlg()
    roi = d.add_region(rect=(0, 0, 10, 10), well_id="A1")
    d.add_region(rect=(50, 0, 10, 10), well_id="A3")
    d._remove_region(roi, d._rows[0][2])
    assert set(d.assignments()) == {"A3"}


# --- validation: an unusable split must not be committable ------------------------------------------

def test_no_regions_at_all_is_refused(_app):
    assert "region" in _dlg().validate().lower()


def test_an_unnamed_region_is_refused(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10), well_id="A1")
    d.add_region(rect=(50, 0, 10, 10))                # left unnamed
    assert "needs a well" in d.validate()


def test_the_same_well_twice_is_refused(_app):
    """Two regions claiming one well would leave whichever wrote last silently in charge."""
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10), well_id="A1")
    d.add_region(rect=(50, 0, 10, 10), well_id="A1")
    reason = d.validate()
    assert "only appear once" in reason and "A1" in reason


def test_a_complete_split_validates(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10), well_id="A1")
    d.add_region(rect=(50, 0, 10, 10), well_id="A3")
    assert d.validate() is None


def test_accepting_an_invalid_split_does_not_close_the_dialog(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10))                 # unnamed
    d._on_accept()
    assert d.result() != QDialog.DialogCode.Accepted
    assert d._notice.isVisibleTo(d)


# --- the unequal-size notice (allowed, but said out loud) -------------------------------------------

def test_unequal_regions_raise_a_visible_notice_without_blocking(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 100, 100), well_id="A1")
    d.add_region(rect=(200, 0, 60, 80), well_id="A3")
    assert d._notice.isVisibleTo(d) and "different sizes" in d._notice.text()
    assert d.validate() is None, "unequal regions are a notice, never a refusal"


def test_equal_regions_raise_no_notice(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 100, 100), well_id="A1")
    d.add_region(rect=(200, 0, 100, 100), well_id="A3")
    assert not d._notice.isVisibleTo(d)


# --- drawing three coverslips: the defaults must be usable without dragging ---------------------------

def test_consecutive_added_regions_do_not_overlap(_app):
    """Clicking "Add Region" once per coverslip used to place boxes stepped by HALF a side, so three
    clicks produced three 50%-overlapping boxes — and overlap was refused only after the dialog had
    closed, discarding every box. The default layout must be committable as-is."""
    from raman.session.capture_split import _rectangles_overlap
    d = _dlg(shape=(410, 1223))                       # the operator's slide preview, 3 coverslips
    for wid in ("A1", "A3", "A5"):
        d.add_region(well_id=wid)                     # no rect: exercise the DEFAULT placement
    placed = list(d.assignments().values())
    assert len(placed) == 3
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            assert not _rectangles_overlap(placed[i], placed[j]), \
                f"default boxes {i} and {j} overlap: {placed[i]} vs {placed[j]}"
    assert d.validate() is None, "the default three-box layout must be committable as drawn"


def test_overlapping_boxes_are_refused_in_the_dialog_not_after_it_closes(_app):
    """assign_regions refuses an overlap, but by then the dialog is gone and the drawing is lost."""
    d = _dlg()
    d.add_region(rect=(0, 0, 100, 100), well_id="A1")
    d.add_region(rect=(50, 50, 100, 100), well_id="A3")      # shares area with the first
    reason = d.validate()
    assert reason is not None and "overlap" in reason.lower()
    d._on_accept()
    assert d.result() != QDialog.DialogCode.Accepted, "must not close on an overlapping split"


def test_a_box_clamped_to_zero_area_is_refused_with_its_own_reason(_app):
    """A region clamped to nothing survives the overlap check (_rectangles_overlap calls a zero-area
    rect overlapping, so it gets blamed on the wrong thing) and is otherwise only refused by
    well_source.apply_roi at Save Slide Wells — after the slide has been segmented."""
    d = csd._CaptureSplitDialog(image=np.zeros((400, 600), dtype=np.float32), scale=1.0,
                                wells=["A1"], parent_shape=(100, 100))   # parent smaller than preview
    d.add_region(rect=(200, 200, 50, 50), well_id="A1")                  # entirely outside the parent
    assert d.assignments()["A1"][2:] == (0, 0), d.assignments()
    reason = d.validate()
    assert reason is not None and "none of the slide" in reason, repr(reason)


def test_touching_boxes_are_still_allowed(_app):
    # Adjacent coverslips share an edge; zero shared AREA is legal (capture_split uses a strict <).
    d = _dlg()
    d.add_region(rect=(0, 0, 100, 100), well_id="A1")
    d.add_region(rect=(100, 0, 100, 100), well_id="A3")
    assert d.validate() is None


def test_a_region_at_the_far_edge_is_clamped_to_the_real_parent_extent(_app):
    """display_to_parent ceils the far edge outward, so a box flush to the preview edge yields a
    window a few pixels wider than the image. apply_roi refuses that — but only at "Save Slide Wells",
    after the whole slide has been segmented. Clamp it here instead."""
    d = csd._CaptureSplitDialog(image=np.zeros((410, 1223), dtype=np.float32), scale=5.0,
                                wells=["A1"], parent_shape=(2049, 6111))
    d.add_region(rect=(1123, 310, 100, 100), well_id="A1")   # flush to the preview's far corner
    (x, y, w, h) = d.assignments()["A1"]
    assert x + w <= 6111 and y + h <= 2049, f"region {(x, y, w, h)} escapes the 6111x2049 parent"


def test_region_rows_are_renumbered_after_a_removal(_app):
    d = _dlg()
    for wid in ("A1", "A3", "A5"):
        d.add_region(well_id=wid)
    first_roi, _c, first_row = d._rows[0]
    d._remove_region(first_roi, first_row)
    d.add_region(well_id="A1")
    labels = [row._region_label.text() for _r, _c, row in d._rows]
    assert all("Region " in t for t in labels), f"a row lost its number entirely: {labels}"
    numbers = [t.split("Region ")[1].split(" ")[0].split("&")[0] for t in labels]
    assert numbers == ["1", "2", "3"], f"duplicate/gapped region numbers: {numbers}"


# --- drag on the image to create a box, and reuse the last box's size ---------------------------------

def test_dragging_on_the_image_creates_a_region(_app):
    """The operator's first instinct is to drag a box over the coverslip. That used to only pan the
    view, leaving them with no way to create a region except a button the hint never named."""
    d = _dlg()
    assert d._viewbox.draw_enabled is True, "dragging must create a box by default"
    d._on_box_drawn(10.0, 20.0, 30.0, 40.0)          # what the viewbox reports on drag release
    assert len(d._rows) == 1
    roi = d._rows[0][0]
    assert (float(roi.pos()[0]), float(roi.pos()[1])) == (10.0, 20.0)
    assert (float(roi.size()[0]), float(roi.size()[1])) == (30.0, 40.0)


def test_a_new_box_copies_the_size_of_the_previous_one(_app):
    """Coverslips on one slide are the same glass, so after framing the first the operator wants the
    others framed identically rather than re-dragging each by eye."""
    d = _dlg(shape=(400, 900))
    d._on_box_drawn(10.0, 10.0, 120.0, 90.0)          # frame the first coverslip by dragging
    d.add_region()                                     # "Add Region" for the second
    d.add_region()                                     # and the third
    sizes = [(float(r[0].size()[0]), float(r[0].size()[1])) for r in d._rows]
    assert sizes == [(120.0, 90.0)] * 3, f"boxes should share the drawn size, got {sizes}"


def test_boxes_that_copy_a_size_still_do_not_overlap(_app):
    from raman.session.capture_split import _rectangles_overlap
    d = _dlg(shape=(400, 900))
    d._on_box_drawn(10.0, 10.0, 120.0, 90.0)
    for wid in ("A1", "A3", "A5"):
        d.add_region(well_id=wid)
    placed = [(float(r[0].pos()[0]), float(r[0].pos()[1]),
               float(r[0].size()[0]), float(r[0].size()[1])) for r in d._rows]
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            assert not _rectangles_overlap(placed[i], placed[j]), f"{placed[i]} vs {placed[j]}"


def test_copied_boxes_do_not_overlap_when_only_two_fit_per_row(_app):
    """The real slide's geometry: the preview is 479x1355 and a box framing one coverslip is 431 px
    tall, so only two fit across and NOTHING fits on a second row. A fixed-grid default wrapped the
    third box to a row that could not fit, clamped it back to the top, and landed it on the first.
    Caught only by running the real slide end to end — the earlier fixtures all fit three per row."""
    from raman.session.capture_split import _rectangles_overlap
    d = _dlg(shape=(479, 1355))
    d._on_box_drawn(27.0, 24.0, 406.5, 431.1)          # dragged over the first coverslip
    for wid in ("A4", "A6"):
        d.add_region(well_id=wid)
    placed = [(float(r[0].pos()[0]), float(r[0].pos()[1]),
               float(r[0].size()[0]), float(r[0].size()[1])) for r in d._rows]
    assert len(placed) == 3
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            assert not _rectangles_overlap(placed[i], placed[j]), \
                f"box {i} {placed[i]} overlaps box {j} {placed[j]}"


def test_three_coverslip_boxes_all_keep_the_drawn_size(_app):
    """Found by the user-flow harness, not by a unit test. Candidate positions used to come from a
    lattice anchored at the image corner, so a first box dragged slightly inside the margin offset
    every later slot by that amount: the next candidate landed two pixels inside the first box, was
    rejected, and the search skipped the perfectly good gap beside it — so the third box shrank to
    half size on a slide with room for three at full size."""
    d = _dlg(shape=(479, 1355))                       # the operator's real preview geometry
    d._on_box_drawn(40.65, 28.7, 383.9, 407.15)       # dragged, and NOT flush to the corner
    for wid in ("A3", "A5"):
        d.add_region(well_id=wid)
    for row, wid in zip(d._rows, ("A1", "A3", "A5")):  # the dragged box needs a well too
        row[1].setCurrentIndex(row[1].findData(wid))
    sizes = [(round(float(r[0].size()[0]), 1), round(float(r[0].size()[1]), 1)) for r in d._rows]
    assert sizes == [(383.9, 407.1)] * 3, f"boxes did not all keep the drawn size: {sizes}"
    assert d.validate() is None, d.validate()


def test_a_box_shrinks_to_fit_rather_than_overlapping(_app):
    """When a copied box will not fit beside what is drawn but a smaller one will, shrink it —
    never place an overlapping one, because overlap is refused and costs the whole drawing."""
    from raman.session.capture_split import _rectangles_overlap
    d = _dlg(shape=(200, 340))
    d._on_box_drawn(5.0, 5.0, 190.0, 190.0)            # leaves a strip too narrow for a full copy
    d.add_region(well_id="A3")
    a, b = [(float(r[0].pos()[0]), float(r[0].pos()[1]),
             float(r[0].size()[0]), float(r[0].size()[1])) for r in d._rows]
    assert not _rectangles_overlap(a, b), f"{a} vs {b}"
    assert b[2] < a[2], "the second box should have shrunk to fit the remaining strip"


def test_an_image_with_no_room_left_is_explained_not_silently_overlapped(_app):
    """If nothing useful fits, the operator is TOLD, in the dialog, while their boxes still exist —
    rather than the split being accepted and refused after the dialog has closed."""
    d = _dlg(shape=(200, 220))
    d._on_box_drawn(5.0, 5.0, 190.0, 190.0)            # fills the image
    d.add_region(well_id="A3")
    for row, wid in zip(d._rows, ("A1", "A3")):
        row[1].setCurrentIndex(row[1].findData(wid))
    reason = d.validate()
    assert reason is not None and "overlap" in reason.lower(), \
        "a split with no room must be refused with a reason, not accepted"


def test_a_box_dragged_past_the_image_edge_is_trimmed_to_the_image(_app):
    """A drag starting off the picture gives a negative origin. The committed region would be
    clamped, but the box left on screen would show the untrimmed rectangle — so what the operator
    sees would not be what is saved."""
    d = _dlg(shape=(200, 300))
    d._on_box_drawn(-40.0, -30.0, 150.0, 120.0)
    roi = d._rows[0][0]
    x, y = float(roi.pos()[0]), float(roi.pos()[1])
    w, h = float(roi.size()[0]), float(roi.size()[1])
    assert (x, y) == (0.0, 0.0), f"origin not trimmed: {(x, y)}"
    assert x + w <= 300 and y + h <= 200
    assert (w, h) == (110.0, 90.0), f"the visible box must be the trimmed one, got {(w, h)}"


def test_a_drag_entirely_outside_the_image_creates_nothing(_app):
    d = _dlg(shape=(200, 300))
    d._on_box_drawn(-500.0, -500.0, 100.0, 100.0)
    assert d._rows == [], "a drag off the picture must not leave a phantom region"


def test_turning_the_drag_mode_off_restores_panning(_app):
    d = _dlg()
    d._chk_drag.setChecked(False)
    assert d._viewbox.draw_enabled is False, "unticking must hand left-drag back to panning"
    d._chk_drag.setChecked(True)
    assert d._viewbox.draw_enabled is True


# --- the preview loader ------------------------------------------------------------------------------

def test_preview_of_a_huge_rgb_capture_never_materialises_the_full_frame(tmp_path):
    """The operator's real bright field is 9569x27100x3 uint16 — a 1.58 GB file. The loader used to
    read it whole and then call .mean(axis=-1), allocating a further float64 copy of the FULL frame
    (~2.07 GB) before striding. Attempted from the running app, which already held that image and its
    fluorescence, the spike made "Draw Slide Regions" appear to do nothing. Collapse channels AFTER
    striding, and read only the strided pixels where the tiff is tiled."""
    import tifffile
    p = tmp_path / "big_rgb.tif"
    # tiled + uncompressed, the same layout as the Axioscan export
    tifffile.imwrite(str(p), np.zeros((2100, 4300, 3), dtype=np.uint16), tile=(256, 256))

    calls = {"n": 0}
    real_imread = csd_imread_ref()

    def _counting_imread(*a, **k):
        calls["n"] += 1
        return real_imread(*a, **k)

    import skimage.io
    orig = skimage.io.imread
    skimage.io.imread = _counting_imread
    try:
        img, scale, parent_shape = csd.load_capture_preview(str(p), max_edge=1400)
    finally:
        skimage.io.imread = orig

    assert parent_shape == (2100, 4300)
    assert img.ndim == 2, "channels must be collapsed"
    assert max(img.shape) <= 1400 and scale > 1.0
    assert calls["n"] == 0, "a tiled tiff must be read strided, not through a full skimage.io.imread"


def csd_imread_ref():
    import skimage.io
    return skimage.io.imread


def test_preview_falls_back_to_a_full_read_for_a_non_tiff(tmp_path):
    import imageio.v3 as iio
    p = tmp_path / "small.png"
    iio.imwrite(str(p), np.zeros((120, 200), dtype=np.uint8))
    img, scale, parent_shape = csd.load_capture_preview(str(p), max_edge=1400)
    assert parent_shape == (120, 200) and scale == 1.0 and img.shape == (120, 200)

def test_preview_downsamples_a_large_capture_and_reports_the_scale(tmp_path):
    import tifffile
    p = tmp_path / "capture.tif"
    tifffile.imwrite(str(p), np.zeros((3000, 4200), dtype=np.uint16))
    img, scale, parent_shape = csd.load_capture_preview(str(p), max_edge=1400)
    assert max(img.shape) <= 1400 and scale > 1.0
    assert img.shape[0] < img.shape[1], "aspect must survive"
    # The TRUE extent, which striding rounds away: 4200/4 -> 1050, and 1050*4 = 4200 here, but the
    # clamp needs the real number for widths that do not divide evenly (6111 at step 5 previews 1223,
    # and 1223*5 = 6115 — four pixels that do not exist).
    assert parent_shape == (3000, 4200)


def test_preview_of_a_small_capture_is_untouched_and_scale_is_one(tmp_path):
    import tifffile
    p = tmp_path / "small.tif"
    tifffile.imwrite(str(p), np.zeros((200, 300), dtype=np.uint16))
    img, scale, parent_shape = csd.load_capture_preview(str(p), max_edge=1400)
    assert img.shape == (200, 300) and scale == 1.0
    assert parent_shape == (200, 300)
