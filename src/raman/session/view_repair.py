"""view_repair.py — rebuild a per-well view record from its saved bundle, without opening the well.

Two writer defects put wrong records on disk, and this module fixes both without re-opening a well.

Every view record written before 2026-07-27 stores NaN for fluorescence. A cell's readout is a
per-channel dict (``fl = {"0": 6368.21}``, because the platform images more than one stain) and the
record writer flattened it with ``float()``, which raises on a dict and was swallowed into NaN. The
side-by-side comparison consequently reported no fluorescence for wells that had plenty.

Every record written before 2026-07-28 also stores a malformed fluorescence THUMBNAIL. The writer
strided a ``(C, H, W)`` stack with 2-D logic, decimating its channel and height axes and leaving
width at full size: the operator's A1 record holds ``bf=(694, 723)`` beside
``fl_image=(1, 694, 3612)``. The comparison panel drew a caption and no image.

Records regenerate when a well is saved, so the repair *could* be "open and save all 24 wells". That
is an hour of clicking through ~50 MB bundles to fix a writer bug. Everything a record needs is
already in the bundle, so this reads it directly.

Deliberately NOT via ``session_io.read_session``: that wants reader callbacks, scratch-directory
management and the whole session-restore path, to produce far more state than a record summarises.
Reading the four members that matter keeps the repair cheap enough to run over a plate.

WHAT A BUNDLE DOES NOT KNOW
---------------------------
A bundle is one well's own data. It does not know the well's place on a plate, and it does not know
which shared capture it was cut from — that lives in the experiment index, and in the record itself.
So a rebuild READS THE OLD RECORD FIRST and carries four fields forward untouched: ``capture_id``,
``origin``, ``um_per_px`` and ``signature`` (see :func:`_existing_provenance`). Recomputing them from
the bundle would answer ``""``, ``(0, 0)``, ``NaN`` and a different hash — and ``capture_id`` is the
*recorded basis* for saying two wells' fluorescence is comparable at all, so wiping it turns a true
statement ("cut from one capture, one exposure, one gain") into a false one ("imaged separately") on
a File ▸ Open Experiment. A repair must never lose what it did not measure.

THE CROP CASE
-------------
A well cut out of a shared multi-well capture re-embeds the WHOLE capture: the bright field and every
fluorescence colour's file are the capture's own bytes, while ``state["bf_img"]`` is the crop. Taking
the bundled images at face value
would therefore record a picture of the whole plate as one well's thumbnail. The window is
recoverable — the manifest records the CROP's shape (it is taken from ``bf_img``) and the record
records its ``origin`` — so :func:`_bundle_well_frame` cuts the same well out of the same capture,
repeating the live loader's order of operations exactly (see :func:`_bundle_channel_plane`).

THE TABLE AND THE PICTURE ARE REPAIRED SEPARATELY
-------------------------------------------------
This module exists for the per-cell NaN bug. A record can be broken in the table, in the thumbnail,
or in both, and the bundle can be able to rebuild one and not the other — so a rebuild treats them as
two independent repairs. Making the picture a precondition for the table stranded exactly the records
this module was written for: a record with the NaN table AND a thumbnail, whose bundle no longer
carries a fluorescence file, reported ``record_needs_repair() == True`` and was then never repaired,
on every pass, forever (measured 2026-07-28 over three consecutive
:func:`repair_experiment_views` passes). The table is now always rebuilt; when the bundle cannot
redraw the picture, the record's existing ``fl_image`` is carried across unchanged rather than
dropped or used as a veto — see :func:`rebuild_view_record`.

That carry is the one path here that assembles a record from TWO reads, so it is gated on the frames
agreeing (:func:`_same_field_of_view`) and not merely on the thumbnails being the same size: both are
decimated to fit 768 px, which makes a whole 1536² capture and a 768² well cut out of it
indistinguishable by shape.
"""
from __future__ import annotations

import csv
import io
import json
import os
import zipfile

import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.imaging.image_scale import SCALE_SOURCE_CAPTURE_FIT, SCALE_SOURCE_FIT
from raman.session.shared_capture import SharedCaptureError
from raman.session.well_view import fl_state_from_planes, write_view_record

_logger = _get_logger("view_repair")

#: Members read out of a well bundle. The outline is NOT among them: a record stores centroids,
#: areas, readouts and exclusion, and re-parsing thousands of polygons would dominate the repair.
_CELLS_MEMBER = "mosaic_cells.csv"
_MANIFEST_MEMBER = "manifest.json"

#: The two image members are identified by STEM, never by a full filename. A session stores an image
#: under the operator's ORIGINAL extension — ``"bright_field" + ext`` with ``ext`` defaulting to
#: ``".png"``, and ``"fluorescence" + ext`` defaulting to ``".tif"`` (see the ``bf_stored`` /
#: ``fl_stored`` assignments in ``raman.targeting.targeting_session``'s session save). The hard-coded
#: ``"bright_field.tif"`` / ``"fluorescence.tif"`` this replaces therefore made any other extension
#: INVISIBLE, and the two failures were not equally loud: a ``.tiff``/``.png`` fluorescence quietly
#: degraded the repair to "this well has no fluorescence", while a ``.tiff``/``.png`` bright field
#: aborted it outright ("no bright field in ... — nothing to rebuild"), so the per-cell table was
#: never repaired either. Measured 2026-07-28; the operator's current plate is ``.tif``, which is the
#: only reason it was not biting.
_BF_STEM = "bright_field"
_FL_STEM = "fluorescence"

#: Extensions decoded with ``tifffile`` rather than ``imageio`` — the same split the live loaders use
#: (``fl_channels.load_fl_stack`` is tifffile; ``targeting_display._read_bf_arrays`` is
#: ``skimage.io.imread``, which hands a ``.png`` to imageio).
_TIFF_EXTENSIONS = (".tif", ".tiff", "")


def _json_or_none(text):
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _float_or_nan(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return float("nan")


def bundle_cells(bundle_path: str) -> list:
    """The per-cell table from a well bundle, in the ``mosaic_cells`` dict shape.

    ``fl`` and ``fl_raw`` come back as the per-channel dicts they are stored as, not flattened —
    flattening them is the bug this module exists to repair.
    """
    try:
        with zipfile.ZipFile(bundle_path) as zf:
            if _CELLS_MEMBER not in zf.namelist():
                return []
            text = zf.read(_CELLS_MEMBER).decode("utf-8")
    except (OSError, zipfile.BadZipFile):
        _logger.debug("could not read cells from %s", bundle_path, exc_info=True)
        return []
    from raman.imaging.nucleus_link import decode as _nucleus_decode
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        out.append({
            "id": int(_float_or_nan(row.get("id"))) if row.get("id") else None,
            "x": _float_or_nan(row.get("x_px")),
            "y": _float_or_nan(row.get("y_px")),
            "area_px": _float_or_nan(row.get("area_px")),
            "fl": _json_or_none(row.get("fl")),
            "fl_raw": _json_or_none(row.get("fl_raw")),
            "excluded": str(row.get("excluded", "")).strip().lower() == "true",
            # WHY it was left out, not merely THAT it was. The bundle stores this column, so a repair
            # can recover it — and must: "Debris Removed" reads it, and a repair that wrote the column
            # back empty turned a rule's real removals into a measured-looking zero.
            "excl_reason": str(row.get("excl_reason") or "").strip(),
            "flag": str(row.get("flag") or "").strip(),
        })
        # The cell's own nucleus (nucleus_link, 2026-10-02): small, and the one record that says which
        # nucleus is this cell's, so it is carried although the cell outline is not. Absent for a cell
        # with no nucleus and for a table written before the column existed.
        _nrec = _nucleus_decode(row.get("nucleus"))
        if _nrec is not None:
            out[-1]["nucleus"] = _nrec
    return out


def _bundle_manifest(zf) -> dict:
    """The bundle's ``manifest.json``, or ``{}``. Read BEFORE either image, because it is what names
    them (see :func:`_bundle_member`)."""
    if _MANIFEST_MEMBER not in zf.namelist():
        return {}
    try:
        parsed = _json_or_none(zf.read(_MANIFEST_MEMBER).decode("utf-8"))
    except (KeyError, OSError, UnicodeDecodeError, zipfile.BadZipFile):
        _logger.debug("could not read the bundle manifest", exc_info=True)
        return {}
    return parsed if isinstance(parsed, dict) else {}


class _KeptFile:
    """An image a well bundle REFERENCES in its experiment's kept capture (session schema 5,
    :mod:`raman.session.shared_capture`) rather than holding as a member. Stands where a member name
    would, so the readers below take either; :meth:`path` fingerprints the file before it is read and
    raises :class:`~raman.session.shared_capture.SharedCaptureError` when it is missing or altered —
    never "absent", which would rebuild a well without its image and say nothing."""

    def __init__(self, bundle_path, ref, what):
        self.bundle_path, self.ref, self.what = bundle_path, ref, what

    def path(self) -> str:
        from raman.session.shared_capture import verify
        return verify(self.bundle_path, self.ref, self.what)

    def __str__(self):
        return str((self.ref or {}).get("path") or "")


def _member_data(zf, member):
    """What a decoder is handed for ``member``: a zip member's BYTES, or a kept file's verified PATH
    (read in place, never copied into memory whole just to be decoded)."""
    if isinstance(member, _KeptFile):
        return member.path()
    return zf.read(member)


def _bf_reference_member(zf, manifest):
    """The bright field as a :class:`_KeptFile` when this bundle references it, else ``None``."""
    from raman.session.shared_capture import reference_of
    ref = reference_of((manifest or {}).get(_BF_STEM) if isinstance(manifest, dict) else None,
                       manifest)
    return None if ref is None else _KeptFile(zf.filename, ref, "bright field")


def _bundle_member(zf, manifest, stem):
    """The member holding the ``stem`` image (``'bright_field'`` / ``'fluorescence'``), or ``None``.

    The manifest's own ``stored_as`` is asked FIRST — it is the authority, and it is what the live
    loader reads (``session_io.read_session`` opens ``manifest["bright_field"]["stored_as"]``). The
    stem scan behind it covers a bundle whose manifest lost the block, or disagrees with what is
    actually inside; matching on the stem rather than on a fixed filename is what makes a ``.tiff`` or
    ``.png`` original visible at all (see :data:`_BF_STEM`).

    Sorted, so a bundle that somehow holds two candidates resolves the same way every run rather than
    on zip order. A bright field the manifest REFERENCES in the experiment's kept capture (schema 5)
    is returned as a :class:`_KeptFile`, and no member is looked for.
    """
    if stem == _BF_STEM:
        kept = _bf_reference_member(zf, manifest)
        if kept is not None:
            return kept
    names = zf.namelist()
    block = (manifest or {}).get(stem) if isinstance(manifest, dict) else None
    stored = block.get("stored_as") if isinstance(block, dict) else None
    if stored and stored in names:
        return str(stored)
    for name in sorted(names):
        base = os.path.basename(name)
        if base and os.path.splitext(base)[0].lower() == stem:
            return name
    return None


def _decode_tiff(data):
    try:
        import tifffile
        return tifffile.imread(io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data)
    except Exception:
        _logger.debug("tifffile could not decode a bundled image", exc_info=True)
        return None


def _decode_other(data):
    try:
        import imageio.v3 as _iio
        return _iio.imread(data)
    except Exception:
        _logger.debug("imageio could not decode a bundled image", exc_info=True)
        return None


def _bundle_image(zf, member):
    """Decode one image member out of a bundle; ``None`` when it is absent or will not decode.

    Two readers, ordered by extension and then tried the other way round, because the extension is the
    operator's filename and not a guarantee of the bytes: ``tifffile`` for a tiff (what
    ``fl_channels.load_fl_stack`` uses) and ``imageio`` for anything else (what ``skimage.io.imread``,
    the bright-field loader, delegates to for a ``.png``). Reading only the tiff branch was the other
    half of the hard-coded-name defect — a bundle whose bright field is the DEFAULT ``.png`` would
    have been found by the stem scan and then failed to decode.
    """
    if not member:
        return None
    try:
        data = _member_data(zf, member)      # a kept file that is missing or altered RAISES, not None
    except (KeyError, OSError, zipfile.BadZipFile):
        _logger.debug("could not read %s", member, exc_info=True)
        return None
    tiff_first = os.path.splitext(str(member))[1].lower() in _TIFF_EXTENSIONS
    for decode in ((_decode_tiff, _decode_other) if tiff_first else (_decode_other, _decode_tiff)):
        img = decode(data)
        if img is not None:
            return img
    _logger.info("could not decode the bundled image %s with either reader", member)
    return None


def _bf_grayscale(img):
    """The bundled bright field as the app itself holds it: ONE 2-D plane, the channel mean.

    A bundle stores the operator's ORIGINAL file, and those are routinely RGB — but ``state["bf_img"]``,
    which a live save hands to ``write_view_record``, is the float32 channel mean computed by
    ``targeting_display._read_bf_arrays``. Passing the raw read straight through recorded a 3-D
    ``(h, w, 3)`` ``bf``, breaking the "``bf`` is 2-D ``(h, w)``" contract in
    :mod:`raman.session.well_view` for the very same well a save would record as 2-D — measured
    2026-07-28, and not caught by :func:`_fl_image_is_malformed`, which only compares ``bf``'s first
    two axes.

    Defers to ``_bf_gray_f32`` rather than restating its reduction: that function is bit-exact about
    its summation order on purpose (see its docstring), and a second copy here would drift from the
    live save this repair has to agree with. Its channels-LAST assumption comes along with it, which
    is correct for a file read by imageio/tifffile and is the same assumption the live loader makes.
    The import is lazy and Qt-free — ``targeting_display``'s module body pulls only
    ``targeting_common``.
    """
    arr = np.asarray(img)
    if arr.ndim != 3:
        return arr
    from raman.targeting.targeting_display import _bf_gray_f32
    return _bf_gray_f32(arr)


def _member_shape(zf, key):
    """The shape of one array inside an ``.npz``, WITHOUT decompressing it.

    An ``.npz`` is a zip of ``.npy`` members, and every ``.npy`` opens with a short header that states
    the shape. Reading it costs one buffer of the deflate stream; ``z[key]`` costs the whole array —
    ~10 MB for a fluorescence thumbnail, times every well of a plate, every time one is opened. That
    is the difference this function exists for, and the test named
    ``..._malformed_check_never_decompresses_the_image`` pins it: it truncates the member's body and
    requires the check to succeed anyway, which it can only do by never reading past the header.

    ``None`` when the member is absent or written in a ``.npy`` format version this numpy does not
    expose a public header reader for — the caller then treats the shape as unknown, not as broken.
    """
    member = f"{key}.npy"
    if member not in zf.namelist():
        return None
    readers = {(1, 0): np.lib.format.read_array_header_1_0,
               (2, 0): np.lib.format.read_array_header_2_0}
    with zf.open(member) as f:
        reader = readers.get(np.lib.format.read_magic(f))
        if reader is None:
            return None
        shape, _fortran, _dtype = reader(f)
    return tuple(int(n) for n in shape)


def _fl_image_is_malformed(view_path: str) -> bool:
    """True when a record's ``fl_image`` breaks the shape contract in :mod:`raman.session.well_view`:
    3-D ``(C, h, w)`` whose ``h, w`` are the bright-field thumbnail's.

    Every record written before 2026-07-28 fails this. The writer strided the fluorescence STACK with
    2-D logic, decimating its channel and height axes and leaving width untouched — the operator's A1
    record holds ``bf=(694, 723)`` beside ``fl_image=(1, 694, 3612)``, a 5:1 stretch. The comparison
    panel drew the caption and no image, so the damage looked like missing data rather than a broken
    array, which is how it survived.

    Compares against ``bf`` rather than against ``full_shape`` and the decimation rule, because it is
    the two THUMBNAILS a viewer puts side by side; re-deriving the expected size here would restate
    ``_downsample``'s arithmetic and could agree with itself while disagreeing with the file.

    EXACT shape equality, deliberately, and this function is the SINGLE definition of "malformed" for
    the whole codebase — the display side defers to it rather than carrying a looser rule of its own.
    Nothing here is tolerant: not an off-by-one from a different decimation step, not a transposed
    pair, not a stack that merely "looks close". Two thumbnails claim to be the same field of view at
    the same scale, so anything but an exact match means one of them is being drawn over the wrong
    cells, and there is no shape mismatch small enough for that to be acceptable. A single strict rule
    in one place is also what keeps a repair and a viewer from disagreeing about whether a given
    record is broken — a disagreement that would show as a record repaired forever, or as one drawn
    though the repair had already given up on it.

    WHAT THIS TEST IS AND IS NOT (read before relying on it)
    --------------------------------------------------------
    Shape equality is a sound proxy for "same field of view" only because every writer decimates BOTH
    thumbnails out of ONE read: whatever the source frame was, the two came from it together. The one
    path that composes a record out of two SEPARATE reads is the carry-forward in
    :func:`rebuild_view_record`, and there the decimation step can cancel a real difference in field
    of view — a 1536² capture and a 768² well cut out of it both decimate to 768², so a record holding
    the capture as its picture would pass this test while showing the wrong cells (measured
    2026-07-28). That path therefore does NOT rely on this function; it checks the FULL-size frame
    with :func:`_same_field_of_view` before carrying anything. Any future writer that composes two
    thumbnails from two reads must do the same.
    """
    try:
        with zipfile.ZipFile(view_path) as zf:
            fl_shape = _member_shape(zf, "fl_image")
            bf_shape = _member_shape(zf, "bf") if fl_shape is not None else None
    except (OSError, zipfile.BadZipFile, ValueError):
        return False
    if fl_shape is None or bf_shape is None:
        return False                             # no fluorescence recorded, or nothing to compare to
    return len(fl_shape) != 3 or fl_shape[1:] != bf_shape[:2]


def _bf_is_malformed(view_path: str) -> bool:
    """True when a record's ``bf`` thumbnail is not 2-D, the other half of the shape contract.

    Split from :func:`_fl_image_is_malformed` because that one answers "no" the moment there is no
    ``fl_image`` to compare against — so a record with a 3-D bright field and no fluorescence was
    never flagged by anything, and a bright field is the one thumbnail EVERY record has.

    The damage is silent end to end: :func:`raman.app.well_compare_dialog._pixmap` takes ``h, w`` from
    the first two axes and tells Qt the buffer is ``h*w`` grayscale bytes, so an ``(h, w, 3)`` array
    renders the first third of its interleaved RGB as the picture, without an error. That is what the
    pre-2026-07-28 repair produced when it rebuilt a bright field from the operator's channels-LAST
    original tiff.

    Reads the ``.npy`` header only, like its sibling — this runs over every well of a plate on open.
    """
    try:
        with zipfile.ZipFile(view_path) as zf:
            bf_shape = _member_shape(zf, "bf")
    except (OSError, zipfile.BadZipFile, ValueError):
        return False
    return bf_shape is not None and len(bf_shape) != 2


def record_needs_repair(view_path: str) -> bool:
    """True when a record holds cells but not one finite fluorescence value, or when either of its
    thumbnails is malformed.

    A well with NO cells is not broken — it was never segmented, and there is nothing to measure.
    Rebuilding it would be work with no change. An unreadable or missing record is left alone too:
    this is a repair, not a creator, and inventing a record for a well nobody has saved would be a
    different operation with different failure modes.

    Reads ONLY the ``fl`` array and two ``.npy`` headers. A record is ~4.5 MB, most of it the two
    thumbnails, and this runs over every well of a plate every time one is opened — decompressing
    110 MB of images to look at one column would make the check cost more than the repair. The
    malformed-image test therefore reads shapes out of the headers rather than the arrays, and is
    tried FIRST because it is the cheaper of the two.
    """
    if _fl_image_is_malformed(view_path) or _bf_is_malformed(view_path):
        return True
    try:
        with np.load(view_path, allow_pickle=False) as z:
            if "fl" not in z.files:
                return False
            fl = np.asarray(z["fl"], dtype=float)
    except Exception:
        return False
    if fl.size == 0:
        return False
    return not bool(np.isfinite(fl).any())


def _existing_provenance(view_path: str) -> dict:
    """What a rebuild must carry forward from the record it is about to overwrite.

    Returns any of ``capture_id``, ``origin``, ``um_per_px``, ``image_um_per_px``,
    ``um_per_px_source``, ``signature`` and ``has_fl_image`` the file actually carries. None of them
    can be recovered from a bundle:

    * ``capture_id`` and ``origin`` are the EXPERIMENT's knowledge — which shared capture this well
      was cut from and where — and a bundle is one well's own data. ``capture_id`` is the recorded
      basis for :func:`raman.session.well_compare.fl_comparability` saying two wells share an exposure
      and a gain, so a repair that blanked it would flip a true comparability verdict to a false one
      without anything about the data having changed.
    * ``um_per_px`` is read off the live ``AppState`` at save time. The record is the FIRST source,
      but — contrary to what this docstring claimed until 2026-07-28 — it is NOT the only one: a
      bundle's manifest carries the same number as ``pixel_size_um`` (the mapping
      ``"um_per_px": manifest.get("pixel_size_um")`` is already made in
      ``raman.analysis.calibration.session_probe``). :func:`_manifest_um_per_px` is the fallback, and
      it is load-bearing rather than defensive: an intermediate build of this module recomputed the
      field instead of carrying it, writing ``NaN`` over three of the operator's real records, and
      because a later carry-forward faithfully preserves whatever it finds, the NaN would have been
      permanent with no way back. A repair must be able to recover a value, not only avoid losing it.
    * ``image_um_per_px`` and ``um_per_px_source`` are the IMAGE's own scale (file metadata, or the
      operator's objective pick) and the name of where the record's areas got their scale. On a well
      slide there is no landmark fit, so these two are the ONLY scale the cell areas have, and the
      bundle carries neither. A rebuild that dropped them wrote NaN over the objective pick and
      blanked all four area columns for a well that had reported sizes a moment earlier. The source
      is carried back as the IMAGE's source, so ``"landmark_fit"`` is not carried: that word is the
      resolved preference, and the fit it names is carried forward in ``um_per_px`` anyway, where
      :func:`raman.imaging.image_scale.measurement_scale` will resolve it again.
    * ``signature`` is a token over inputs including the label image, which a rebuild never loads —
      see ``write_view_record``'s ``signature`` argument for why minting a new one is wrong.

    Reads scalars and two tiny arrays. ``np.load`` on an npz is lazy per key, so the ~4.5 MB of
    thumbnails are never decompressed.
    """
    out = {}
    try:
        with np.load(view_path, allow_pickle=False) as z:
            names = set(z.files)
            for key in ("capture_id", "signature"):
                if key in names:
                    out[key] = str(z[key])
            for key in ("um_per_px", "image_um_per_px"):
                if key in names:
                    val = float(z[key])
                    if np.isfinite(val):      # a NaN is not provenance worth carrying forward
                        out[key] = val
            if "um_per_px_source" in names:
                source = str(z["um_per_px_source"])
                if source == SCALE_SOURCE_CAPTURE_FIT:
                    # The fit was measured in ANOTHER WELL of this record's capture. It is kept
                    # under its own key, so the rebuild puts it back in the capture slot and the
                    # rebuilt record keeps saying where it came from: dropped into
                    # image_um_per_px_source it would name the objective pick's slot, and
                    # treated like SCALE_SOURCE_FIT (below) it would be stripped and the number
                    # would come back as a fit this well does not have.
                    out.pop("um_per_px", None)
                    val = float(z["um_per_px"]) if "um_per_px" in names else float("nan")
                    if np.isfinite(val):
                        out["capture_fit_um_per_px"] = val
                elif source and source != SCALE_SOURCE_FIT:
                    out["image_um_per_px_source"] = source
            for key in ("origin", "full_shape"):
                if key in names:
                    out[key] = tuple(int(n) for n in np.asarray(z[key]).ravel())
            out["has_fl_image"] = "fl_image" in names
            if "fl_image_cids" in names:
                out["fl_image_cids"] = tuple(str(c) for c in np.asarray(z["fl_image_cids"]).ravel())
            if "fl_flat_cid" in names:
                # The colour of the record's numbers: the figure board's full resolution export draws
                # that colour, not the first picture plane (figure_board._full_panel_cid).
                out["fl_flat_cid"] = str(z["fl_flat_cid"])
    except Exception:
        _logger.debug("could not read the provenance of %s", view_path, exc_info=True)
    return out


def _calibration_ran(manifest) -> bool:
    """Did a WITec landmark registration actually produce a spatial scale for this well?

    ``True`` only when at least two landmarks carry BOTH a pixel and a stage coordinate, which is what
    the fit needs to relate the two frames. Anything less and there is no measured scale, whatever the
    manifest's ``pixel_size_um`` says.

    It is a predicate about the LANDMARKS and nothing else. It no longer gates a scale: the scale comes
    from :func:`_manifest_um_per_px`, which asks the manifest for the fit itself (recorded, or re-derived
    from those same pairs) rather than pairing this predicate with a number that means something else.
    """
    marks = (manifest or {}).get("landmarks") or []
    paired = [m for m in marks
              if isinstance(m, dict) and m.get("pixel") is not None and m.get("stage") is not None]
    return len(paired) >= 2


def _manifest_um_per_px(manifest):
    """The LANDMARK FIT's µm/px a bundle manifest can vouch for, or None — never ``pixel_size_um``.

    Delegates to :func:`raman.session.manifest_scale.manifest_fit_um_per_px`: the recorded
    ``fit_um_per_px``, else the fit RE-DERIVED from the manifest's own paired landmarks. That recovery
    is what this module's own rule demands — a repair must recover a value, not merely avoid losing one —
    and the landmarks are a second, independent source for the number, so a bundle written before the
    key existed is repaired to its true fitted scale rather than to nothing.

    WHAT THIS NO LONGER DOES, and why. It used to return ``manifest["pixel_size_um"]`` whenever two
    landmarks were paired. On Herb's well A5 (20 paired landmarks, fit 1.5182 µm/px) that key holds
    0.363 — ``image_scale.PIXEL_SIZE_DEFAULT_UM``, the hidden widget's shipped placeholder, which the
    landmark fit never touches — so a rebuilt record was handed 0.363 AS the measured scale: a 50 µm
    bar drawn 137.7 px long where the truth is 32.9 px, and cell areas 17.5x too small. That is the
    2026-07-28 mistake in a new costume (see the history below), and a scale bar is a claim a reader
    measures off the page.

    HISTORY, kept because this function got it wrong once already. It was added on 2026-07-28 to recover
    a ``um_per_px`` an earlier build had overwritten with NaN, and it read ``pixel_size_um`` as
    provenance. The operator caught the result: their plate drew a 50 µm scale bar on a well whose
    landmarks are all ``{"pixel": None, "stage": None}``, so no fit had ever run and there was no
    calibration behind the number. Recovering a default and calling it a measurement is worse than
    recovering nothing.

    ``None`` therefore still means "no scale this file can vouch for", and a well with no scale gets no
    bar."""
    from raman.session.manifest_scale import manifest_fit_um_per_px
    return manifest_fit_um_per_px(manifest)


def _capture_fit_um_per_px(bundle_path):
    """The µm/px the CAPTURE this bundle is cut from was measured at, or None.

    The same recovery argument as :func:`_manifest_um_per_px` one scope wider: a fit measures the
    capture, not the well it was placed in, so a sibling with no landmarks of its own has a second,
    independent source for its pixel size — the experiment index's capture record, itself derived from
    a well bundle's own paired landmarks (:mod:`raman.session.capture_scale`). Without this a repaired
    record would write the objective's number back over the measured one and the plate would go on
    pooling two scales. A refused number does not come back (``capture_fit`` applies the same residual
    and plausibility tests as a recovery), and None still means "no scale this file can vouch for"."""
    from raman.session.capture_scale import capture_fit_for_bundle
    try:
        detail = capture_fit_for_bundle(bundle_path)
    except Exception:
        _logger.debug("could not read the capture scale for %s", bundle_path, exc_info=True)
        return None
    return None if detail is None else detail.get("um_per_px")


def _well_hw(manifest, fallback=None):
    """This well's OWN bright-field ``(h, w)``, or ``None`` if nothing records it.

    ``manifest["bright_field"]["shape"]`` is taken from ``state["bf_img"]`` at save time, so for a
    crop well it is the CROP's shape while the bundled image file is the whole capture. ``fallback``
    is the record's ``full_shape``, which is the same number from the other side — used only when a
    bundle predates the manifest block, so the crop repair does not silently turn into a no-op.
    """
    shape = ((manifest or {}).get("bright_field") or {}).get("shape")
    if not shape or len(shape) < 2:
        shape = fallback
    if not shape or len(shape) < 2:
        return None
    return int(shape[0]), int(shape[1])


def _well_roi(bundle_hw, well_hw, origin):
    """The ``(x, y, w, h)`` window this well occupies inside the BUNDLED images, or ``None`` when the
    bundled images already are the well.

    A crop well's bundle holds the whole shared capture (the session re-embeds the file it loaded,
    and for a crop that is the capture's file). The well's own shape disagreeing with the bundled
    image's is exactly the signal that a window has to be cut, and the record's ``origin`` — ``(x,
    y)``, the first two entries of the source region — says where.

    A window that would run off the bundled image is REFUSED (``None``) rather than clipped, the same
    rule :func:`raman.session.well_source.apply_roi` applies: a truncated crop would still be recorded
    with the full window's origin, so every parent-frame coordinate derived from it would be wrong.
    """
    if well_hw is None:
        return None
    h, w = int(well_hw[0]), int(well_hw[1])
    parent_h, parent_w = int(bundle_hw[0]), int(bundle_hw[1])
    if (h, w) == (parent_h, parent_w):
        return None
    x, y = (int(origin[0]), int(origin[1])) if origin is not None and len(origin) >= 2 else (0, 0)
    if x < 0 or y < 0 or y + h > parent_h or x + w > parent_w:
        _logger.info("the recorded window (x=%d, y=%d, w=%d, h=%d) falls outside the bundled "
                     "%dx%d image — rebuilding from the bundled image whole", x, y, w, h,
                     parent_h, parent_w)
        return None
    return (x, y, w, h)


def _bundle_fl_entries(manifest) -> list:
    """The bundle's fluorescence colours in slot order, each as
    ``{cid, slot, stored_as, rot, offset, collapse, name, provenance, legacy, canvas_confirmed}``.

    A schema 4 manifest lists one ``fluorescence_channels`` entry per colour, each with its OWN
    rotation, alignment offset, collapse rule and flat-field provenance. An entry whose collapse rule is
    not one this build knows is left out (logged) rather than read by a guessed rule.

    An older manifest has one ``fluorescence`` block for one image, whose readouts are keyed ``"0"``. It
    becomes a single legacy entry under ``"0"``, read by the legacy per-pixel max, because the readouts
    in that very bundle were measured on the max projection. The repair does NOT re-key it into a colour
    row: the cells table beside it still says ``"0"``, and re-keying one without the other would put a
    picture under one colour and its numbers under another. That migration belongs to opening the well,
    after which a save writes schema 4.
    """
    from raman.core.app_state import _clean_offset
    from raman.imaging import fl_slots as _fls
    from raman.session.shared_capture import reference_of
    m = manifest if isinstance(manifest, dict) else {}
    listed = m.get("fluorescence_channels")
    if isinstance(listed, list):
        by_cid = {}
        for raw in listed:
            if isinstance(raw, dict) and str(raw.get("cid")) in _fls.SLOT_BY_CID:
                by_cid[str(raw.get("cid"))] = raw
        out = []
        for slot in _fls.SLOTS:
            raw = by_cid.get(slot.cid)
            if raw is None:
                continue
            collapse = str(raw.get("collapse") or "plane")
            if collapse not in ("plane", "max"):
                _logger.info("the bundled %s fluorescence names an unknown collapse rule %r, so it is "
                             "left out of the rebuild", slot.label, collapse)
                continue
            prov = raw.get("readout_flatfield")
            out.append({"cid": slot.cid, "slot": slot.key, "stored_as": raw.get("stored_as"),
                        "rot": int(raw.get("rot") or 0) % 4, "collapse": collapse,
                        "offset": _clean_offset(raw.get("offset")),
                        "name": str(raw.get("name") or ""),
                        "provenance": ({slot.cid: dict(prov)} if isinstance(prov, dict) else {}),
                        "legacy": False,
                        # The operator's yes to a slightly wider canvas (2026-10-21). Without it the
                        # file is refused as not fitting, so the colour would vanish from the rebuild
                        # and the board while opening the well still places it.
                        "canvas_confirmed": raw.get("canvas_confirmed") is True,
                        # A reference to the experiment's kept copy (schema 5), or None.
                        "shared": reference_of(raw, m)})
        return out
    block = m.get("fluorescence") if isinstance(m.get("fluorescence"), dict) else {}
    prov = block.get("readout_flatfield")
    return [{"cid": "0", "slot": _fls.SLOT_BY_CID["0"].key, "stored_as": block.get("stored_as"),
             "rot": int(block.get("rot") or 0) % 4, "collapse": "max",
             "offset": _clean_offset(block.get("offset")), "canvas_confirmed": False,
             # The same name opening the well gives it (an unnamed channel is "ch0", the name its gate
             # groups were exported under), so a repaired record and a re-saved one name it alike.
             "name": _fls.legacy_channel_name(block.get("channel_names")) if block else "",
             "provenance": ({str(k): dict(v or {}) for k, v in prov.items()}
                            if isinstance(prov, dict) else {}),
             "legacy": True}]


def _colour_label(entry) -> str:
    """How a log line names a colour entry."""
    from raman.imaging import fl_slots as _fls
    if entry.get("legacy"):
        return "single-channel"
    slot = _fls.SLOT_BY_KEY.get(str(entry.get("slot")))
    return slot.label if slot is not None else str(entry.get("slot"))


def _bundle_channel_member(zf, manifest, entry):
    """The member holding one colour's file, or ``None``.

    A legacy entry defers to :func:`_bundle_member` (the manifest's ``stored_as``, then the
    ``fluorescence`` stem). A schema 4 colour asks its OWN ``stored_as`` first and then the
    ``fluorescence_<colour>`` stem (a member stored under another extension), and never the bare
    ``fluorescence`` stem, so another colour's file can never answer for this one. A colour recorded
    without a file (``stored_as`` of ``None``) has none.
    """
    if entry.get("legacy"):
        return _bundle_member(zf, manifest, _FL_STEM)
    if entry.get("shared") is not None:        # kept once in the experiment folder (schema 5)
        return _KeptFile(zf.filename, entry["shared"], f"{_colour_label(entry)} fluorescence")
    stored = entry.get("stored_as")
    if not stored:
        return None
    names = zf.namelist()
    if stored in names:
        return str(stored)
    stem = f"{_FL_STEM}_{entry.get('slot')}"
    for name in sorted(names):
        base = os.path.basename(name)
        if base and os.path.splitext(base)[0].lower() == stem:
            return name
    return None


def _bundle_slot_plane(zf, member, slot_key, target_hw, canvas_confirmed=False):
    """Decode one colour member and return its OWN plane at ``target_hw``, or ``None`` when it will not
    decode. Decoded by :func:`raman.imaging.fl_slots.read_fl_file` — the live loader's reader, handed the
    member's bytes — so "is this file photometric RGB" is decided by one rule, not two. The plane is
    selected BEFORE the resample, as the live loader does, so a third-resolution RGB export never
    allocates three full-size planes."""
    from raman.imaging import fl_slots as _fls
    from raman.imaging.fl_channels import resample_fl_to_bf
    data = _member_data(zf, member)      # a kept file that is missing or altered RAISES, not None
    try:
        arr, photometric_rgb = _fls.read_fl_file(
            io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data)
    except Exception:
        _logger.info("could not decode the bundled fluorescence %s", member, exc_info=True)
        return None
    plane = _fls.select_slot_plane(arr, photometric_rgb, str(slot_key)).plane
    matched = resample_fl_to_bf(plane, target_hw, canvas_confirmed=canvas_confirmed)
    return plane if matched is None else matched


def _bundle_max_plane(zf, member, target_hw, canvas_confirmed=False):
    """The legacy member collapsed by per-pixel max at ``target_hw`` — ``_read_fl_arrays``'s rule, kept
    for bundles whose readouts were measured on the max projection. ``None`` when it will not decode."""
    raw = _bundle_image(zf, member)
    if raw is None:
        return None
    from raman.imaging.fl_channels import as_channel_stack, collapse_single_stain, resample_fl_to_bf
    matched = resample_fl_to_bf(raw, target_hw, canvas_confirmed=canvas_confirmed)
    if matched is not None:
        raw = matched
    return collapse_single_stain(as_channel_stack(raw, target_hw))[0]


def _bundle_channel_plane(zf, manifest, entry, bf_hw, *, parent_hw=None, roi=None):
    """One colour's plane the way the live loader holds it, or ``None`` (logged) when it cannot be put
    in the bright field's frame.

    Repeats the live loader's order of operations for THAT colour's rule, and the order is the point:

    * ``collapse == "plane"`` mirrors ``DisplayMixin._read_fl_channel``: the colour's own plane first
      (:func:`_bundle_slot_plane`), then the same-field resample of that one plane;
    * ``collapse == "max"`` mirrors ``_read_fl_arrays``: resample every plane, resolve the channel axis
      against the parent, collapse by per-pixel max (:func:`_bundle_max_plane`);
    * then, for both, this well's window is cut out of the parent frame, the rotation is applied LAST,
      and the result is validated against the bright field. A rotation together with a window is
      refused, as the live loader refuses it: rotating first would crop the wrong pixels.

    The result is a contiguous copy, so neither the decoded file nor a whole capture plane stays alive
    behind a well-sized crop.
    """
    member = _bundle_channel_member(zf, manifest, entry)
    if not member:
        return None
    from raman.imaging.fl_channels import rotate_stack, validate_fl_dims
    from raman.session.well_source import apply_roi
    target_hw = parent_hw or bf_hw
    rot = int(entry.get("rot") or 0) % 4
    try:
        if roi is not None and rot:
            raise ValueError("a well cropped from a multi-well capture cannot also be rotated")
        _confirmed = entry.get("canvas_confirmed") is True      # the operator's placement, kept (2026-10-21)
        if entry.get("collapse") == "plane":
            plane = _bundle_slot_plane(zf, member, entry.get("slot"), target_hw, canvas_confirmed=_confirmed)
        else:
            plane = _bundle_max_plane(zf, member, target_hw, canvas_confirmed=_confirmed)
        if plane is None:
            return None
        if roi is not None:
            plane = apply_roi(plane, roi)
        stack = rotate_stack(np.asarray(plane)[None, ...], rot)
        validate_fl_dims(stack, bf_hw)
    except SharedCaptureError:
        # A ValueError, so it must leave BEFORE the clause below: a kept file that is missing or altered
        # is not a colour that does not fit, and reading as one rebuilt and drew the well as unstained
        # with no word said (see _KeptFile). Every caller has a place for it.
        raise
    except (ValueError, IndexError, TypeError) as exc:
        _logger.info("the bundled %s fluorescence %s does not fit the bright field %s (%s), so the "
                     "record is rebuilt without it", _colour_label(entry), member, tuple(bf_hw), exc)
        return None
    return np.ascontiguousarray(stack[0])


def _bundle_fl_planes(zf, bf_hw, manifest, *, parent_hw=None, roi=None, cids=None) -> dict:
    """The bundle's fluorescence as the live app holds it:
    ``{"planes": {cid: 2-D plane}, "names": {cid: name}, "readout_flatfield": {cid: prov},
    "offsets": {cid: [dx, dy]}, "colours_recorded": bool}``.

    Colours are decoded ONE AT A TIME in slot order, and each decoded file is released before the next
    is read, so the peak is one file plus the planes already kept (the planes a live well holds anyway).
    ``cids`` limits which colours are DECODED (the figure board draws one); names and provenance are
    returned for every colour regardless, because a colour whose file cannot be decoded still has
    readouts on the cells.

    THE PLANES ARE NOT MOVED BY THEIR OFFSETS, as the live app's are not: ``fl_slots.plane`` is in the
    file's own position and a view record's thumbnail is decimated from that. A surface that puts a
    plane under the bright field's cells applies the offset itself (``fl_slots.shift_plane_to_bf``, as
    :func:`raman.session.figure_board.read_full_panel` does).

    ``colours_recorded`` is ``False`` for a schema 3 bundle: its one channel is kept under ``"0"`` (see
    :func:`_bundle_fl_entries`), and that ``"0"`` names no colour, so a record written from it must say
    so rather than let the id read as Blue.
    """
    wanted = None if cids is None else {str(c) for c in cids}
    planes, names, prov, offsets = {}, {}, {}, {}
    entries = _bundle_fl_entries(manifest)
    for entry in entries:
        cid = str(entry.get("cid"))
        if entry.get("name"):
            names[cid] = str(entry.get("name"))
        prov.update(entry.get("provenance") or {})
        offsets[cid] = list(entry.get("offset") or [0, 0])
        if wanted is not None and cid not in wanted:
            continue
        plane = _bundle_channel_plane(zf, manifest, entry, bf_hw, parent_hw=parent_hw, roi=roi)
        if plane is not None:
            planes[cid] = plane
    return {"planes": planes, "names": names, "readout_flatfield": prov, "offsets": offsets,
            "colours_recorded": not any(entry.get("legacy") for entry in entries)}


def _bundle_well_frame(zf, view_origin, well_hw_fallback=None):
    """``(bf, roi, manifest, parent_hw)`` — this well's OWN bright field out of the bundle, as the
    single 2-D grayscale plane a live save would record.

    ``bf`` is ``None`` when the bundle has none. ``roi`` is the window that was cut, or ``None`` when
    the bundled image already was the well.

    Grayscale FIRST, then crop — the live loader's order (``_read_bf_arrays``). The values are the
    same either way; the order is kept so there is one sequence to compare against, not two.
    """
    manifest = _bundle_manifest(zf)
    bf = _bundle_image(zf, _bundle_member(zf, manifest, _BF_STEM))
    if bf is None:
        return None, None, manifest, None
    bf = _bf_grayscale(bf)
    parent_hw = tuple(int(n) for n in np.asarray(bf).shape[:2])
    roi = _well_roi(parent_hw, _well_hw(manifest, well_hw_fallback), view_origin)
    if roi is not None:
        from raman.session.well_source import apply_roi
        bf = apply_roi(np.asarray(bf), roi)
    return bf, roi, manifest, parent_hw


def _same_field_of_view(prior: dict, bf_hw, origin) -> bool:
    """True when this rebuild landed on the SAME window of the SAME frame the record already described.

    The gate on the carry-forward, and the reason it needs one. Carrying a picture over is the only
    place in the codebase that composes a record out of TWO reads — a bright field freshly derived
    from the bundle, and the record's own ``fl_image`` — so it is the only place where the two
    thumbnails can disagree about what they are pictures OF. :func:`_fl_image_is_malformed` cannot
    catch that: it compares the two DECIMATED thumbnails, and the decimation step is chosen to fit
    768 px, so a 1536² capture and a 768² well cut out of that capture decimate to the very same
    768² thumbnail. A record whose picture is the whole capture would pass the shape contract and be
    drawn, full-size, under one well's name — in the panel whose entire purpose is reading one well's
    fluorescence against another's. Measured 2026-07-28; the shape test alone returns "healthy".

    So the comparison is made on the FULL-size frame, which is what actually identifies a field of
    view and which the decimation cannot flatten: the record's ``full_shape`` (its un-decimated
    ``bf``) and its ``origin`` (where that frame sits inside its shared capture). Both are read out
    of the record by :func:`_existing_provenance` BEFORE the rebuild overwrites it, so this costs no
    extra I/O. Both must match — the shape alone would accept the same-sized window slid to a
    different place on a capture, which is a different set of cells.

    A record carrying neither is treated as NOT verifiable and its picture is dropped.
    ``write_view_record`` has written both keys for as long as it has written records, so the only
    records missing them are ones nothing in this module can vouch for; guessing in their favour is
    guessing about which cells the operator is looking at.
    """
    prior_shape = tuple(int(n) for n in (prior.get("full_shape") or ()))[:2]
    prior_origin = tuple(int(n) for n in (prior.get("origin") or ()))[:2]
    if len(prior_shape) < 2 or len(prior_origin) < 2:
        return False
    return (prior_shape == tuple(int(n) for n in bf_hw)[:2]
            and prior_origin == tuple(int(n) for n in origin)[:2])


#: What a carry-forward keeps: the picture and, when the record has them, the colour of each plane.
_CARRIED_FL_KEYS = ("fl_image", "fl_image_cids", "fl_image_names")


def _carried_fl_image(view_path: str, well_id: str):
    """The record's EXISTING fluorescence picture — ``fl_image`` plus, when present, the colour id and
    name of each plane — read out BEFORE the rebuild overwrites the file, as a dict. ``None`` when there
    is none, or when it will not decompress.

    Reached only on the one path where the bundle cannot redraw the picture, which is why this is the
    only place in the module that decompresses a thumbnail (~10 MB) rather than reading its header.
    Everywhere else that cost would be paid for every well of a plate on every open; here the
    alternative is deleting the only surviving copy of a measured image. The plane colours travel with
    it: a carried picture whose planes lost their colour ids would be drawn under whichever colour a
    consumer assumes.

    A thumbnail that cannot be read is reported and then treated as absent: the rebuild still repairs
    the per-cell table, which is the data.
    """
    try:
        with np.load(view_path, allow_pickle=False) as z:
            if "fl_image" not in z.files:
                return None
            return {k: np.asarray(z[k]) for k in _CARRIED_FL_KEYS if k in z.files}
    except Exception:
        _logger.warning("well %s: the record's existing fluorescence thumbnail could not be read, so "
                        "the repaired record will have none", well_id, exc_info=True)
        return None


def _restore_fl_image(view_path: str, carried, well_id: str) -> bool:
    """Put a carried-forward picture (``fl_image`` and its plane colours) back into the record just
    rewritten. ``True`` on success.

    A second write of the record, and deliberately so. ``write_view_record`` owns the payload — the
    shape contract, the flat-field scope, the obs columns — and re-implementing it here to slip extra
    keys in would be a second writer to keep in step with the first. This path is rare (the bundle lost
    its fluorescence files), so one extra ~4.5 MB round trip is the cheap side of that trade.

    A failure here leaves the record with its per-cell table REPAIRED and no picture, which is the
    right way round to fail: the numbers are the data, the thumbnail is for looking at.
    """
    try:
        with np.load(view_path, allow_pickle=False) as z:
            payload = {k: z[k] for k in z.files}
        payload.update({k: np.asarray(v) for k, v in dict(carried).items()})
        np.savez_compressed(view_path, **payload)
        return True
    except Exception:
        _logger.warning("well %s: the per-cell table was repaired but the existing fluorescence "
                        "thumbnail could not be written back", well_id, exc_info=True)
        return False


def rebuild_view_record(bundle_path: str, view_path: str, *, well_id: str,
                        capture_id: str | None = None, origin=None):
    """Rewrite ``view_path`` from ``bundle_path``. Returns the path, or ``None`` if it could not be.

    ``capture_id`` and ``origin`` default to ``None`` meaning **carry forward whatever the record
    already holds** (see :func:`_existing_provenance`); pass a value only when the caller genuinely
    knows better than the record does. ``""`` and ``(0, 0)`` are therefore assertions, not defaults —
    the previous defaults silently blanked a shared-capture well's provenance on every repair pass.

    ``None`` rather than an empty record when the bundle has no bright field, matching
    ``write_view_record``: an empty record reads as a real but blank well, which is worse than an
    absent one. Also ``None``, with the record left as it is, when the bundle cannot be opened or a file
    it keeps in the experiment's capture (the bright field or any colour) is missing or altered.

    THE TABLE IS REPAIRED EVEN WHEN THE PICTURE CANNOT BE
    ------------------------------------------------------
    The per-cell table and the fluorescence thumbnail are two independent repairs, and a bundle can be
    able to do one and not the other. When the bundle cannot produce a thumbnail, the record's
    EXISTING ``fl_image`` is carried across unchanged — not dropped, and not treated as a veto:

    * dropping it would erase a measured picture permanently, since nothing flags an absent
      ``fl_image`` again; while
    * vetoing the whole rebuild strands the records this module was written for. Measured 2026-07-28:
      a record carrying the original all-NaN per-cell bug AND a thumbnail, whose bundle has no
      fluorescence member, was reported as needing repair and then never repaired, three passes
      running. Before the veto existed that table WOULD have been fixed. Losing per-cell data to save
      a picture is the wrong trade in a module whose whole job is the per-cell data.

    ...but ONLY ONTO THE SAME FIELD OF VIEW. The carry is gated on :func:`_same_field_of_view`, which
    requires the freshly derived bright field's ``full_shape`` AND ``origin`` to be the ones the
    record already carried. This is the only path in the codebase that builds a record out of two
    separate reads, and a shape check on the THUMBNAILS cannot police it: the decimation step fits
    both to 768 px, so a record whose picture is a whole 1536² multi-well capture, rebuilt against a
    768² well cut out of that capture, passes :func:`_fl_image_is_malformed` and is then drawn — one
    well's name over another well's cells, in the panel built for comparing wells (measured
    2026-07-28). When the frames disagree the picture is DROPPED and the reason logged. Dropping is
    the right way to fail here even though this module otherwise refuses to: the alternative is not
    "keep the operator's picture", it is "show them a picture of different cells and say nothing".

    If the carried-forward image is itself malformed it stays malformed — this rebuild has no way to
    fix it, and :func:`_fl_image_is_malformed` is the single contract the display side defers to, so
    it will be refused rather than drawn. The visible consequence is that such a record keeps
    reporting :func:`record_needs_repair` and is rebuilt again on each pass: the table is correct
    after the first, and each later pass re-derives the same content at the cost of one bundle read.
    That churn is accepted knowingly; the alternative is silently deleting the only copy of a picture,
    or refusing to repair the numbers.
    """
    prior = _existing_provenance(view_path)
    origin_out = tuple(prior.get("origin") or (0, 0)) if origin is None else tuple(origin)
    try:
        with zipfile.ZipFile(bundle_path) as zf:
            bf, roi, manifest, parent_hw = _bundle_well_frame(zf, origin_out,
                                                              prior.get("full_shape"))
            if bf is None:
                _logger.info("no bright field in %s — nothing to rebuild", bundle_path)
                return None
            bundled = _bundle_fl_planes(zf, np.asarray(bf).shape[:2], manifest,
                                        parent_hw=parent_hw, roi=roi)
    except SharedCaptureError as exc:
        # The well's image is kept once in the experiment folder and that file is missing or altered:
        # the record is left exactly as it is (never rebuilt from another image) and reported.
        _logger.warning("well %s: its record was not rebuilt. %s", well_id, exc)
        return None
    except (OSError, ValueError, zipfile.BadZipFile):
        _logger.info("could not open bundle %s", bundle_path, exc_info=True)
        return None
    carried = None
    if not bundled["planes"] and prior.get("has_fl_image"):
        bf_hw = tuple(int(n) for n in np.asarray(bf).shape[:2])
        if _same_field_of_view(prior, bf_hw, origin_out):
            _logger.warning(
                "well %s: the bundle cannot rebuild a fluorescence thumbnail, so the per-cell table "
                "is repaired and the record's existing picture is carried forward unchanged", well_id)
            carried = _carried_fl_image(view_path, well_id)
        else:
            _logger.warning(
                "well %s: the bundle cannot rebuild a fluorescence thumbnail AND this rebuild moved "
                "the well's frame (%s at %s -> %s at %s), so the record's existing picture is of a "
                "DIFFERENT field of view and is dropped rather than drawn under this well's name; "
                "the per-cell table is still repaired", well_id,
                tuple(prior.get("full_shape") or ()), tuple(prior.get("origin") or ()),
                bf_hw, origin_out)

    # Shaped like the live AppState so write_view_record derives the flat-field scope the same way it
    # does on a save — the alternative is a second implementation of that rule, which would drift.
    state = {
        "bf_img": bf,
        "mosaic_cells": bundle_cells(bundle_path),
        # The record first, the bundle manifest second. Never NaN when either can answer, and the
        # manifest answer is now the FIT (recorded, or re-derived from its own landmarks) rather than the
        # pixel-size widget's placeholder — see _manifest_um_per_px.
        "um_per_px": prior.get("um_per_px") or _manifest_um_per_px(manifest),
        # The fit measured in ANOTHER WELL of this record's capture, in its own slot so the
        # rebuilt record reports it under its own provenance tag rather than as a fit this well
        # does not have. RECOVERED, not merely preserved: a sibling of Herb's A5 whose record was
        # written before the capture's scale was known gets it here (_capture_fit_um_per_px).
        # WHAT THIS DOES NOT DO, corrected 2026-09-23 after a review finding read the claim that used
        # to stand here: it does not put a stale plate back on one scale, because a rebuild only ever
        # runs on a record `record_needs_repair` calls stale, and that predicate looks at the
        # fluorescence column and the two thumbnails and never at the scale. Extending it was
        # measured and rejected — a rebuild re-reads the capture's 770 MB bright field per well —
        # so the comparison table resolves the capture's scale WHEN IT READS a record instead
        # (capture_scale.record_with_capture_fit). This line is what keeps a rebuild that runs for
        # some other reason from writing the objective's number back over the measured one.
        "capture_fit_um_per_px": (prior.get("capture_fit_um_per_px")
                                  or _capture_fit_um_per_px(bundle_path)),
        # The measurement scale a well with no landmark fit reports its cell areas at, and the name of
        # where it came from. Carried for the same reason as the fit above, and needed more often: the
        # slide this build exists for has no landmarks at all.
        "image_um_per_px": prior.get("image_um_per_px"),
        "image_um_per_px_source": prior.get("image_um_per_px_source", ""),
        "fl": fl_state_from_planes(bundled["planes"], names=bundled["names"],
                                   readout_flatfield=bundled["readout_flatfield"]),
    }
    # A schema 3 bundle's channel stays under "0" beside its "0"-keyed cells, and the record says that
    # "0" is not a colour: labelling it Blue would contradict the migration that files the same stain
    # under its display colour the moment the well is opened.
    written = write_view_record(state, view_path, well_id=well_id,
                                capture_id=(prior.get("capture_id", "") if capture_id is None
                                            else capture_id),
                                origin=origin_out, signature=prior.get("signature"),
                                colours_recorded=bundled["colours_recorded"])
    if written is not None and carried is not None:
        _restore_fl_image(view_path, carried, well_id)
    return written


def repair_experiment_views(folder: str, *, capture_ids=None) -> dict:
    """Rebuild every stale record in an experiment folder. Returns ``{repaired, unrepairable}``.

    Only records that actually need it are touched: rewriting a healthy one costs minutes across a
    plate and rewrites a file that had nothing wrong with it. A well whose bundle is missing is
    REPORTED rather than raised on — a record can outlive its bundle (moved, or a partial copy), and
    the other wells are still worth fixing.

    ``capture_ids`` is an OPTIONAL ``{well_id: capture_id}`` override for a caller that has the
    experiment index open. A well absent from it is not "no capture" — it is "the caller did not
    say", so the rebuild carries the record's own capture id forward. The app's only caller supplies
    no map at all, which is precisely why the absent case must not resolve to ``""``: that blanks the
    shared-capture provenance of every well on a File ▸ Open Experiment.

    ``unrepairable`` means **the bundle could not produce a bright field** (it is missing, unreadable,
    or holds no bright-field member) **or a file it keeps in the experiment's capture is missing or
    altered**, and that record is left as it was. It does not cover "the bundle could not redraw the
    thumbnail" — that well is repaired, in its per-cell table, and keeps the picture it
    already had (see :func:`rebuild_view_record`). A well in that state is listed under ``repaired``
    on every pass, because its carried-forward image still fails the shape contract and so still
    reports :func:`record_needs_repair`; the table is right after the first pass and every later pass
    re-derives the same content.
    """
    views = os.path.join(folder, "views")
    wells = os.path.join(folder, "wells")
    repaired, unrepairable = [], []
    if not os.path.isdir(views):
        return {"repaired": repaired, "unrepairable": unrepairable}
    for name in sorted(os.listdir(views)):
        if not name.lower().endswith(".npz"):
            continue
        well_id = os.path.splitext(name)[0]
        view_path = os.path.join(views, name)
        if not record_needs_repair(view_path):
            continue
        bundle = os.path.join(wells, f"{well_id}.zip")
        if not os.path.exists(bundle):
            unrepairable.append(well_id)
            continue
        got = rebuild_view_record(bundle, view_path, well_id=well_id,
                                  capture_id=(capture_ids or {}).get(well_id))
        (repaired if got else unrepairable).append(well_id)
    if repaired:
        _logger.info("rebuilt %d stale view record(s): %s", len(repaired), ", ".join(repaired))
    return {"repaired": repaired, "unrepairable": unrepairable}
