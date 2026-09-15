"""gui_flows.py — drive the REAL application the way an operator does, and report what they'd see.

``gui_capture`` renders panels; this drives *workflows*. It boots the actual app through the same
``_CAPTURE_READY`` seam, then finds widgets **by their visible label** and clicks them, because that
is what an operator does — they do not call ``_on_place_region_boxes``, they look for a button that says
"Place Boxes" and press it.

Why this exists: the multi-coverslip workflow shipped with unit tests over its coordinate maths, its
callbacks and its panel construction, all green, while the operator could not complete a single step.
Every one of those tests asserted something *behind* the button. Nothing pressed it. A flow here
fails if an operator would be stuck, which is the only definition of "works" that matters.

Two things are captured that a normal test cannot see:

* **Modal dialogs are intercepted, not shown.** ``dialogs.warn``/``info``/``error`` are recorded, so
  "the click popped a warning and did nothing" is a visible, assertable outcome rather than silence.
* **A modal ``exec()`` can be driven.** ``ModalDriver`` replaces a dialog class's blocking ``exec()``
  / ``exec_()`` with a scripted interaction, so a flow can assert what a modal actually did;
  ``MessageBoxDriver`` answers confirmations and ``FileDialogAnswer`` answers file pickers, each while
  the app's own dialog code (owner resolution, box construction) still runs.

Where a label is ambiguous — every fluorescence row and the bright-field group all say "Add Tiff File"
and "Remove" — a flow presses the one widget with that ``objectName`` inside the right group
(``click_named``/``group``), never the first label match.

Run one flow (from the repo root, with ``src`` on ``PYTHONPATH``):

    python -m raman.app.gui_flows --flow slide_regions
    python -m raman.app.gui_flows --flow fl_channels

Every flow is called as ``flow(objs, workdir, **options)`` with the same option set (``slide``, ``bf``,
``fl``, ``save_wells``, ``shot``, ``rss``), so a flow takes the ones it uses and ``**_unused``.

Exit code is non-zero if any step fails, so this is usable as a validation gate.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

_STEPS: list[dict] = []


# --- reporting ---------------------------------------------------------------------------------

def step(name, ok, detail=""):
    _STEPS.append({"name": name, "ok": bool(ok), "detail": str(detail)})
    mark = "PASS" if ok else "FAIL"
    print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""), flush=True)
    return ok


def report():
    bad = [s for s in _STEPS if not s["ok"]]
    print("\n" + "=" * 78)
    print(f"{len(_STEPS) - len(bad)}/{len(_STEPS)} steps passed")
    for s in bad:
        print(f"  FAILED: {s['name']} — {s['detail']}")
    print("=" * 78, flush=True)
    return 0 if not bad else 1


# --- widget lookup, the way an operator finds things -------------------------------------------

def find_widgets(root, cls, text=None, visible_only=False):
    """Every ``cls`` under ``root``, optionally whose visible text contains ``text``."""
    out = []
    for w in root.findChildren(cls):
        if visible_only and not w.isVisibleTo(root):
            continue
        if text is None:
            out.append(w)
            continue
        label = ""
        for getter in ("text", "title", "windowTitle"):
            fn = getattr(w, getter, None)
            if callable(fn):
                try:
                    label = fn() or ""
                except Exception:
                    label = ""
            if label:
                break
        if text.lower() in str(label).lower():
            out.append(w)
    return out


def click(root, text, cls=None):
    """Press the button an operator would press. Raises if it is missing or disabled."""
    from qtpy.QtWidgets import QPushButton
    cls = cls or QPushButton
    hits = find_widgets(root, cls, text)
    if not hits:
        raise AssertionError(f"no {cls.__name__} labelled {text!r} anywhere in the window")
    btn = hits[0]
    if not btn.isEnabled():
        raise AssertionError(f"{text!r} is DISABLED — an operator cannot press it "
                             f"(tooltip: {btn.toolTip()!r})")
    btn.click()
    return btn


def named(root, cls, object_name):
    """The ONE ``cls`` under ``root`` whose objectName is ``object_name``.

    Raises when there is none OR several. Label lookups are ambiguous in exactly the place a per-color
    flow works: the bright-field group and every fluorescence row all have an "Add Tiff File" and a
    "Remove", and ``click(root, "Add Tiff File")`` presses the bright field's (created first) — a flow
    would PASS while never touching a fluorescence row."""
    hits = [w for w in root.findChildren(cls) if w.objectName() == object_name]
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one {cls.__name__} named {object_name!r} under "
                             f"{type(root).__name__}, found {len(hits)}")
    return hits[0]


def _press(btn, root, what):
    if not btn.isVisibleTo(root):
        raise AssertionError(f"{what} is HIDDEN — an operator cannot see it")
    if not btn.isEnabled():
        raise AssertionError(f"{what} is DISABLED — an operator cannot press it "
                             f"(tooltip: {btn.toolTip()!r})")
    btn.click()
    return btn


def click_named(root, object_name):
    """Press the one button named ``object_name`` under ``root``. Raises if it is missing, duplicated,
    hidden or disabled."""
    from qtpy.QtWidgets import QAbstractButton
    btn = named(root, QAbstractButton, object_name)
    return _press(btn, root, f"{object_name!r} ({btn.text()!r})")


def click_text(root, text):
    """Press the one button under ``root`` whose label is EXACTLY ``text`` (scope ``root`` to a group)."""
    from qtpy.QtWidgets import QAbstractButton
    hits = [b for b in root.findChildren(QAbstractButton) if b.text() == text]
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one button labelled {text!r} under "
                             f"{type(root).__name__}, found {len(hits)}")
    return _press(hits[0], root, repr(text))


def group(root, title):
    """The ONE ``QGroupBox`` under ``root`` titled exactly ``title``."""
    from qtpy.QtWidgets import QGroupBox
    hits = [g for g in root.findChildren(QGroupBox) if g.title() == title]
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one group titled {title!r}, found {len(hits)}")
    return hits[0]


def form_field(root, label):
    """The input a ``QFormLayout`` under ``root`` places beside the row label ``label`` — how an operator
    finds a spin box: by the words next to it."""
    from qtpy.QtWidgets import QFormLayout, QLabel
    hits = []
    for form in root.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            lab = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            fld = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
            lw = lab.widget() if lab is not None else None
            if isinstance(lw, QLabel) and lw.text() == label and fld is not None and fld.widget() is not None:
                hits.append(fld.widget())
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one form row labelled {label!r}, found {len(hits)}")
    return hits[0]


def select_combo(combo, prefix):
    """Pick the first item whose text starts with ``prefix`` (case-insensitive), as an operator would.
    Raises when no item matches or the match is disabled (an operator cannot choose a greyed-out item)."""
    items = [combo.itemText(i) for i in range(combo.count())]
    for i, text in enumerate(items):
        if text.lower().startswith(prefix.lower()):
            model = combo.model()
            item = model.item(i) if hasattr(model, "item") else None
            if item is not None and not item.isEnabled():
                raise AssertionError(f"{combo.objectName()!r}: {text!r} is DISABLED")
            combo.setCurrentIndex(i)
            return i
    raise AssertionError(f"{combo.objectName()!r} has no item starting with {prefix!r}: {items}")


def type_text(edit, text):
    """Replace a ``QLineEdit``'s text by TYPING it, so ``textEdited`` fires exactly as it does for an
    operator (``setText`` fires only ``textChanged``, which the app deliberately does not treat as an edit)."""
    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest
    if not edit.isEnabled():
        raise AssertionError(f"{edit.objectName()!r} is DISABLED — an operator cannot type in it")
    edit.selectAll()
    QTest.keyClick(edit, Qt.Key.Key_Delete)
    QTest.keyClicks(edit, text)
    return edit


def log_text(tw):
    """Everything the Targeting Setup status box currently shows (plain text)."""
    box = getattr(tw, "_status_box", None)
    return box.toPlainText() if box is not None else ""


def text_added(before, after):
    """The part of ``after`` that was appended since ``before`` (all of it if the box was trimmed)."""
    return after[len(before):] if after.startswith(before) else after


# --- interception ------------------------------------------------------------------------------

class DialogRecorder:
    """Records dialogs.warn/info/error instead of showing them (they are modal and would block).

    It still RESOLVES THE OWNER through ``dialogs.main_parent`` and builds the real box. Replacing
    the whole function is what let a live bug hide from this harness: every call site passed a
    ``pathlib.Path`` as the owner, ``main_parent`` returned the Path's ``.root`` *string*, and
    ``QMessageBox(str)`` raised TypeError inside a Qt slot — so the button did nothing. The recorder
    short-circuited all of that and cheerfully reported the message text. Anything that raises while
    resolving or constructing is recorded in ``errors`` and surfaces as a failed step.
    """

    def __init__(self):
        self.messages = []
        self.errors = []
        self._orig = {}

    def __enter__(self):
        from raman.app import dialogs
        for name in ("warn", "info", "error"):
            fn = getattr(dialogs, name, None)
            if fn is None:
                continue
            self._orig[name] = fn
            setattr(dialogs, name, self._make(name))
        return self

    def _make(self, kind):
        from qtpy.QtWidgets import QMessageBox
        from raman.app import dialogs

        def _rec(owner=None, text="", *a, **k):
            msg = text if isinstance(text, str) else ""
            self.messages.append((kind, msg))
            try:                       # exercise the real parent resolution + construction, never exec
                dialogs._build_message_box(owner, "Warning", msg,
                                           QMessageBox.StandardButton.Ok,
                                           QMessageBox.StandardButton.Ok)
            except Exception as exc:
                self.errors.append(f"{kind}({owner!r}): {type(exc).__name__}: {exc}")
            return None
        return _rec

    def __exit__(self, *exc):
        from raman.app import dialogs
        for name, fn in self._orig.items():
            setattr(dialogs, name, fn)
        return False

    @property
    def texts(self):
        return [m for _k, m in self.messages]


_MISSING = object()


def _patch_class_attrs(cls, names, value):
    """Set ``names`` on ``cls`` to ``value``; return what each name held in the class's OWN __dict__."""
    saved = {}
    for name in names:
        saved[name] = cls.__dict__.get(name, _MISSING)
        setattr(cls, name, value)
    return saved


def _restore_class_attrs(cls, saved):
    """Undo ``_patch_class_attrs``: put back an own attribute, or delete ours when the class had none
    (writing an inherited method back into a subclass's __dict__ would leave it unable to bind)."""
    for name, orig in saved.items():
        if orig is _MISSING:
            try:
                delattr(cls, name)
            except AttributeError:
                pass
        else:
            setattr(cls, name, orig)


class ModalDriver:
    """Replaces ``exec()`` AND ``exec_()`` on a dialog class so a scripted interaction runs instead of
    blocking.

    Both spellings are patched because the app uses both: ``qtpy`` exposes ``exec_`` on every binding and
    the fluorescence Gate dialog calls ``dlg.exec_()``. Patching only ``exec`` let that dialog open for
    real inside a flow and block it forever.

    Restores the class's OWN attributes, not whatever it inherited. ``_CaptureSplitDialog`` does not define
    ``exec``, so ``cls.exec`` reads the unbound ``QDialog.exec``; writing that back into the subclass's
    ``__dict__`` leaves it unable to bind, and the dialog can never be opened again in that process — a
    booby trap for the first flow that opens it twice.
    """

    def __init__(self, cls, interact, accept=True):
        self.cls, self.interact, self.accept = cls, interact, accept
        self.instances = []
        self.error = None
        self._saved = {}

    def __enter__(self):
        from qtpy.QtWidgets import QDialog

        def _exec(dlg, *a, **k):
            self.instances.append(dlg)
            try:
                self.interact(dlg)
            except Exception as exc:          # a failed interaction must not look like a cancel
                self.error = f"{type(exc).__name__}: {exc}"
                traceback.print_exc()
                return QDialog.DialogCode.Rejected
            return QDialog.DialogCode.Accepted if self.accept else QDialog.DialogCode.Rejected

        self._saved = _patch_class_attrs(self.cls, ("exec", "exec_"), _exec)
        return self

    def __exit__(self, *exc):
        _restore_class_attrs(self.cls, self._saved)
        return False


class MessageBoxDriver:
    """Answers every ``QMessageBox`` — ``dialogs.confirm``/``question``/``warn``/``info``/``error`` — without
    showing it, and records what it said.

    It patches only the box's blocking ``exec``/``exec_``. The caller's real ``dialogs`` function, the
    owner resolution through ``dialogs.main_parent`` and the box construction all still run, so a confirm
    that could not be SHOWN still fails the flow (the lesson ``DialogRecorder`` records). A box offering
    Yes is answered Yes (or No when ``answer_yes`` is False); any other box is answered Ok.
    """

    def __init__(self, answer_yes=True):
        self.answer_yes = answer_yes
        self.messages = []          # (window title, text the operator would read)
        self._saved = {}

    def __enter__(self):
        from qtpy.QtWidgets import QMessageBox

        def _exec(box, *a, **k):
            self.messages.append((box.windowTitle(), box.informativeText() or box.text()))
            yes = QMessageBox.StandardButton.Yes
            if box.standardButtons() & yes:
                return yes if self.answer_yes else QMessageBox.StandardButton.No
            return QMessageBox.StandardButton.Ok

        self._saved = _patch_class_attrs(QMessageBox, ("exec", "exec_"), _exec)
        return self

    def __exit__(self, *exc):
        from qtpy.QtWidgets import QMessageBox
        _restore_class_attrs(QMessageBox, self._saved)
        return False

    @property
    def texts(self):
        return [t for _title, t in self.messages]


class FileDialogAnswer:
    """Answers ``QFileDialog.getOpenFileName`` / ``getSaveFileName`` from queues of paths.

    Deliberately patches the Qt static, NOT ``dialogs.get_open_file``: the app's own picker, its filter
    policy and its ``dialogs.main_parent`` owner resolution still run, and the parent each dialog was given
    is recorded so a flow can assert it is a real window (a ``Path`` owner once made every dialog on a
    panel silently fail to open). A dialog requested with nothing queued answers "cancelled" and is
    recorded in ``unexpected``.
    """

    def __init__(self, open_paths=(), save_paths=()):
        self.open_paths = [str(p) for p in open_paths]
        self.save_paths = [str(p) for p in save_paths]
        self.calls = []             # (kind, caption, parent)
        self.unexpected = []
        self._saved = []

    def __enter__(self):
        from qtpy.QtWidgets import QFileDialog

        def _answerer(kind, queue):
            def _answer(parent=None, caption="", *a, **k):
                self.calls.append((kind, caption, parent))
                if not queue:
                    self.unexpected.append(f"{kind}: {caption!r}")
                    return "", ""
                return queue.pop(0), ""
            return staticmethod(_answer)

        self._saved = [
            _patch_class_attrs(QFileDialog, ("getOpenFileName",), _answerer("open", self.open_paths)),
            _patch_class_attrs(QFileDialog, ("getSaveFileName",), _answerer("save", self.save_paths)),
        ]
        return self

    def __exit__(self, *exc):
        from qtpy.QtWidgets import QFileDialog
        for saved in self._saved:
            _restore_class_attrs(QFileDialog, saved)
        return False

    @property
    def bad_parents(self):
        """Dialogs whose parent was not a widget (or None) — each one would have raised in the real app."""
        from qtpy.QtWidgets import QWidget
        return [(kind, caption, type(parent).__name__) for kind, caption, parent in self.calls
                if parent is not None and not isinstance(parent, QWidget)]


# --- boot --------------------------------------------------------------------------------------

def boot(on_ready):
    """Start the real application headless and hand ``on_ready`` the seam objects.

    The NATIVE Qt platform is used, not ``offscreen``: napari's vispy canvas asks for a real GL
    context at construction and dies with ``GLError(invalid operation)`` without one. The window
    stays invisible because the capture seam flags it ``WA_DontShowOnScreen`` — the same trick
    ``gui_capture`` relies on.

    ``QT_API`` defaults to ``pyside6`` BEFORE napari is imported, because that is the binding the
    operator's app runs (``napari_explorer`` sets the same default at import). Importing napari first
    let qtpy pick PyQt5, so every flow before 2026-09-14 drove the app on a binding the operator never
    uses (measured: ``QSize`` printed as ``PyQt5.QtCore.QSize`` inside a flow). ``setdefault`` keeps an
    explicit ``QT_API=pyqt5`` available for checking the other binding on purpose.
    """
    os.environ.pop("QT_QPA_PLATFORM", None)
    os.environ.setdefault("QT_API", "pyside6")
    import napari
    napari.run = lambda *a, **k: None
    from raman.app import napari_explorer
    napari_explorer._CAPTURE_READY = on_ready
    saved = sys.argv
    sys.argv = [sys.argv[0]]
    try:
        napari_explorer.main()
    finally:
        sys.argv = saved
        napari_explorer._CAPTURE_READY = None


def make_slide(path, coverslips=3, shape=(957, 2710)):
    """A synthetic slide holding N bright coverslips on a dark background.

    957x2710 strides to a 479x1355 preview — the same preview geometry as the operator's real
    9569x27100 Axioscan export, which is the geometry that broke automatic box placement.
    """
    import numpy as np
    import tifffile
    h, w = shape
    img = np.full((h, w, 3), 3000, dtype=np.uint16)
    rng = np.random.default_rng(0)
    band = w // coverslips
    for k in range(coverslips):
        x0 = k * band + band // 12
        x1 = (k + 1) * band - band // 12
        img[h // 20: h - h // 20, x0:x1, :] = 26000
        ys = rng.integers(h // 15, h - h // 15, 3000)
        xs = rng.integers(x0 + 10, x1 - 10, 3000)
        img[ys, xs, :] = 11000
    tifffile.imwrite(str(path), img, tile=(256, 256))
    return path


_DOWNLOADS = Path.home() / "Downloads"
DEFAULT_BF = str(_DOWNLOADS / "20260914113038.tif")          # Herb's real LaminB1 set, 2026-09-14
DEFAULT_FL = {"blue": str(_DOWNLOADS / "LaminB1_Blue.tif"),
              "green": str(_DOWNLOADS / "LaminB1_Green.tif"),
              "red": str(_DOWNLOADS / "LaminB1_Red.tif")}


def stand_in_cells(h, w, rows=6, cols=8):
    """A grid of square stand-in cells in the app's own cell shape (``id``, ``x``, ``y``, ``area_px``,
    ``outline``), spread over an ``h`` x ``w`` image. They stand in for a Cellpose run exactly as
    ``flow_slide_regions`` does; they validate the fluorescence path, not segmentation. Each square is 60%
    of its grid pitch, so cells never overlap and a nudge of a few pixels keeps every one inside the image."""
    half = max(2, int(min(h / rows, w / cols) * 0.3))
    cells, k = [], 1
    for i in range(rows):
        for j in range(cols):
            cx = (j + 0.5) * w / cols
            cy = (i + 0.5) * h / rows
            cells.append({"id": k, "x": float(cx), "y": float(cy), "area_px": int((2 * half) ** 2),
                          "outline": [[cx - half, cy - half], [cx + half, cy - half],
                                      [cx + half, cy + half], [cx - half, cy + half]]})
            k += 1
    return cells


def plane_digest(arr, step=(97, 89)):
    """A cheap fingerprint of an image plane: its shape, dtype and a strided sample of its pixels. Holds no
    reference to the array, so a flow can compare a plane before and after without pinning GBs."""
    import hashlib
    import numpy as np
    a = np.asarray(arr)
    h = hashlib.sha1(f"{a.shape}|{a.dtype.str}".encode())
    h.update(np.ascontiguousarray(a[::step[0], ::step[1]]).tobytes())
    return h.hexdigest()


def overview_matches_plane(ov, plane, ds, samples=16):
    """True when the RENDERED overview ``ov`` is the display overview of this very ``plane``.

    Mirrors ``DisplayMixin._make_overview``: at ``ds`` 1 the overview is the plane itself; above 1 each
    overview pixel is the rounded mean of its ``ds`` x ``ds`` block. Checking sampled blocks binds the drawn
    image to a specific color's plane, which a shape check cannot (all three planes share a shape)."""
    import numpy as np
    ov = np.asarray(ov)
    plane = np.asarray(plane)
    ds = int(ds)
    if ov.dtype != plane.dtype:
        return False
    if ds <= 1:
        return ov.shape == plane.shape and bool(np.array_equal(ov, plane))
    if ov.shape != (plane.shape[0] // ds, plane.shape[1] // ds):
        return False
    rng = np.random.default_rng(0)
    for r, c in zip(rng.integers(0, ov.shape[0], samples), rng.integers(0, ov.shape[1], samples), strict=True):
        block = plane[r * ds:(r + 1) * ds, c * ds:(c + 1) * ds]
        if int(ov[r, c]) != int(np.rint(block.mean())):
            return False
    return True


def item_rect(item):
    """``(x, y, w, h)`` of a pyqtgraph ``ImageItem`` in its parent's (full-resolution image) coordinates."""
    r = item.mapRectToParent(item.boundingRect())
    return (round(r.x(), 3), round(r.y(), 3), round(r.width(), 3), round(r.height(), 3))


def rect_if_drawn(item):
    """``item_rect`` for an item that currently holds an image, else None (an empty item has no extent)."""
    return item_rect(item) if getattr(item, "image", None) is not None else None


def lut_rgb(item):
    """The RGB of the brightest entry of an ``ImageItem``'s lookup table — the color it is drawn in."""
    import numpy as np
    lut = getattr(item, "lut", None)
    if lut is None or callable(lut):
        return None
    return tuple(int(v) for v in np.asarray(lut)[-1][:3])


def tiff_plane_info(path):
    """``(h, w, dtype)`` of a tiff's first series, read from the header without decoding any pixels
    (channels-last layouts, which is what the microscope exports)."""
    import tifffile
    with tifffile.TiffFile(str(path)) as tf:
        s = tf.series[0]
        return int(s.shape[0]), int(s.shape[1]), s.dtype


def make_fl_channel_tiffs(out_dir, shape, *, tile=(256, 256), chunk_rows=512):
    """Write one RGB uint16 tiff per color slot, each carrying its stain ONLY in its own color plane, with
    content that is DISTINCT per color and varies along both axes.

    Distinct content is the point: the only real whole-slide fluorescence on disk carries one stain, so
    splitting it gives colors that are all-zero or identical, and a readout, gate or image bound to the
    wrong color would pass every check. Each pattern is a fine sawtooth (so a nudge of a few pixels
    changes a cell's mean) plus a coarse gradient in a different direction per color (so per-cell values
    spread and a median gate splits them). Written row-chunked, so a 9569 x 27100 slide needs one output
    array, not several full-size intermediates. Returns ``{key: path}``."""
    import numpy as np
    import tifffile
    from raman.imaging import fl_slots
    h, w = int(shape[0]), int(shape[1])
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    xs = np.arange(w, dtype=np.uint32)[None, :]
    paths = {}
    for slot in fl_slots.SLOTS:
        arr = np.zeros((h, w, 3), dtype=np.uint16)
        for y0 in range(0, h, chunk_rows):
            ys = np.arange(y0, min(h, y0 + chunk_rows), dtype=np.uint32)[:, None]
            if slot.key == "blue":
                v = 500 + (xs % 97) * 150 + (xs * 30000) // w + ys * 0
            elif slot.key == "green":
                v = 800 + (ys % 89) * 200 + (xs % 83) * 60 + (ys * 30000) // h
            else:
                v = 1200 + ((xs + ys) % 101) * 150 + ((xs + ys) * 30000) // (w + h)
            arr[y0:y0 + v.shape[0], :, slot.rgb_index] = v.astype(np.uint16)
        path = out / f"synthetic_{slot.key}.tif"
        tifffile.imwrite(str(path), arr, photometric="rgb", tile=tile)
        paths[slot.key] = str(path)
        del arr
    return paths


def extract_zip_member(zip_path, member, dst):
    """Stream one member of a (multi-GB) zip to ``dst`` in 64 MB chunks; skip when a copy of the same size
    is already there. Returns ``dst`` as a string."""
    import zipfile
    dst = Path(dst)
    with zipfile.ZipFile(str(zip_path)) as z:
        info = z.getinfo(member)
        if dst.exists() and dst.stat().st_size == info.file_size:
            return str(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        part = dst.with_name(dst.name + ".part")
        with z.open(info) as src, open(part, "wb") as out:
            shutil.copyfileobj(src, out, 64 << 20)
        os.replace(part, dst)
    return str(dst)


def rss_mb():
    """This process's resident memory in MB (NaN when psutil is unavailable)."""
    try:
        import psutil
        return psutil.Process(os.getpid()).memory_info().rss / 1e6
    except Exception:
        return float("nan")


def peak_rss_mb():
    """This process's PEAK working set in MB — the number a transient allocation blows, which a sampled
    RSS misses. Windows only (psutil ``peak_wset``); NaN elsewhere, and a budget against NaN fails."""
    try:
        import psutil
        pk = getattr(psutil.Process(os.getpid()).memory_info(), "peak_wset", None)
        return pk / 1e6 if pk is not None else float("nan")
    except Exception:
        return float("nan")


def budget_verdict(measured_mb, budget_mb):
    """``(ok, detail)`` for a memory step. No budget: informational and always ok. A budget against a value
    that could not be measured FAILS — an unmeasured budget must never read as a met one."""
    import math
    if budget_mb is None:
        return True, f"{measured_mb:.0f} MB (no budget set)"
    if measured_mb is None or math.isnan(measured_mb):
        return False, f"could not measure memory against the {budget_mb:.0f} MB budget"
    return measured_mb <= budget_mb, f"{measured_mb:.0f} MB vs budget {budget_mb:.0f} MB"


def wait_fl_load(tw, cid=None, timeout_s=900.0):
    """Wait until no fluorescence load is in flight and, when ``cid`` is given, that color holds a loaded
    plane. A concurrent load is refused with only a status line, so clicking the next row without this
    wait silently loads one color, not two."""
    from raman.core.qt_wait import wait_for
    from raman.imaging import fl_slots

    def _done():
        st = tw._state
        if st.get("_fl_loading"):
            return False
        return cid is None or fl_slots.plane(st.get("fl") or {}, cid) is not None
    return wait_for(_done, timeout_s=timeout_s)


# --- the flow ----------------------------------------------------------------------------------

def flow_slide_regions(objs, workdir, slide=None, save_wells=False, shot=None, **_unused):
    """An operator with one slide of three coverslips: open an experiment, load the slide, draw a
    box round each coverslip, assign a well to each, and commit.

    ``slide`` points the flow at a REAL export instead of the synthetic stand-in — worth doing
    at least once per change, because a real whole-slide image is three orders of magnitude larger
    than any fixture and has already produced two failures no fixture reproduced. ``save_wells``
    additionally runs "Save Slide Wells", which re-reads the bright field to cut each coverslip out.
    """
    import time

    from qtpy.QtWidgets import QCheckBox, QPushButton
    from raman.app import gui_probe

    tw = objs["targeting_window"]
    ctrl = objs["experiment_controller"]

    exp_dir = Path(workdir) / "Harness Experiment.rexp"
    made = ctrl.new_experiment(str(exp_dir)) if callable(getattr(ctrl, "new_experiment", None)) else None
    step("an experiment can be created", made is not False and exp_dir.exists(),
         f"{exp_dir}  (returned {made!r})")

    central = objs["open_targeting_setup_window"]()
    gui_probe.settle(600)
    step("Targeting Setup opens", central is not None)

    root = central
    btns = find_widgets(root, QPushButton, "Place Boxes")
    step("an operator can SEE a 'Place Boxes' button", bool(btns), f"found {len(btns)}")
    if not btns:
        return

    # --- press it with no bright field loaded: must EXPLAIN, not sit silent -------------------
    with DialogRecorder() as rec:
        click(root, "Place Boxes")
        gui_probe.settle(200)
    step("with no slide loaded the click explains itself", bool(rec.texts),
         f"messages={rec.texts}")
    step("  ...and that message can actually be SHOWN", not rec.errors, f"{rec.errors}")

    # Save Slide Wells is reachable from the very start and its guard messages go through the same
    # owner resolution, so press it here too — its slot had no exception handler at all.
    with DialogRecorder() as rec_s:
        save_btn = find_widgets(root, QPushButton, "Save Slide Wells")
        if save_btn and save_btn[0].isEnabled():
            save_btn[0].click()
            gui_probe.settle(200)
    step("  ...and so can Save Slide Wells' guard messages", not rec_s.errors, f"{rec_s.errors}")

    # --- load a slide the way the operator does ------------------------------------------------
    if slide:
        size_mb = os.path.getsize(slide) / 1e6
        print(f"    using the REAL slide: {slide}  ({size_mb:.0f} MB)", flush=True)
    else:
        slide = make_slide(Path(workdir) / "harness_slide.tif")
    t0 = time.time()
    tw._load_bf_async(str(slide))
    for _ in range(600):                          # a whole-slide export takes a while to decode
        gui_probe.settle(250)
        if (tw._state or {}).get("bf_path"):
            break
    step("the slide loads", bool((tw._state or {}).get("bf_path")),
         f"{time.time() - t0:.0f}s; bf_path={(tw._state or {}).get('bf_path')!r}")

    # --- press it for real ----------------------------------------------------------------------
    seen = {}

    # --- add one box per coverslip, ON THE IMAGE, and name each ----------------------------------
    t0 = time.time()
    with DialogRecorder() as rec2:
        tw._slide_regions_count.setValue(3)            # "three coverslips on this slide"
        click(root, "Place Boxes")
        gui_probe.settle(300)
    add_s = time.time() - t0
    seen["rows"] = len(getattr(tw, "_slide_region_rows", []))
    step("ONE press places a box per coverslip", seen["rows"] == 3,
         f"{add_s:.1f}s; boxes={seen['rows']}; warnings={rec2.texts}")
    step("  ...with no pop-up dialog in the way", not rec2.errors, f"{rec2.errors}")
    if seen["rows"] != 3:
        return

    # The boxes must be in FULL-RESOLUTION slide pixels, not preview pixels: the canvas maps the
    # (possibly downsampled) overview onto the full-res box, so the extent has to equal the file's
    # real dimensions and every box has to sit inside it.
    boxes = tw._region_rects()
    extent = tw._bf_extent()
    try:
        import tifffile
        with tifffile.TiffFile(str(slide)) as _tf:
            _shape = _tf.series[0].shape
        true_wh = (float(_shape[1]), float(_shape[0]))
    except Exception as exc:
        true_wh = None
        step("the slide's true size is readable", False, f"{exc}")
    inside = all(0 <= b[0] and 0 <= b[1] and b[0] + b[2] <= extent[0] + 1
                 and b[1] + b[3] <= extent[1] + 1 for b in boxes) if extent else False
    step("the boxes are in FULL-RESOLUTION slide pixels",
         bool(boxes) and extent is not None and true_wh is not None
         and abs(extent[0] - true_wh[0]) < 1 and abs(extent[1] - true_wh[1]) < 1 and inside,
         f"canvas extent={extent} vs file {true_wh}; inside={inside}; "
         f"boxes={[tuple(round(v) for v in b) for b in boxes]}")

    from raman.session.capture_split import _rectangles_overlap
    clash = [(i, j) for i in range(len(boxes)) for j in range(i + 1, len(boxes))
             if _rectangles_overlap(boxes[i], boxes[j])]
    step("the boxes do not overlap each other", not clash, f"{clash}")
    sizes = [(round(b[2], 1), round(b[3], 1)) for b in boxes]
    step("every box is the same size", len(set(sizes)) == 1, f"{sizes}")

    for (_roi, combo, _row), wid in zip(tw._slide_region_rows, ("A2", "A4", "A6")):
        idx = combo.findData(wid)
        if idx >= 0:
            combo.setCurrentIndex(idx)
    gui_probe.settle(150)
    regions = (tw._state or {}).get("slide_regions") or {}
    step("choosing a well per box records the split", sorted(regions) == ["A2", "A4", "A6"],
         f"{sorted(regions)}")

    if shot:                                   # what the operator will actually be looking at
        gui_probe.settle(400)
        try:
            central.grab().save(str(shot))
            print(f"    screenshot -> {shot}", flush=True)
        except Exception as exc:
            print(f"    screenshot failed: {exc}", flush=True)

    # Moving a box must update the split — the boxes are the source of truth, not a snapshot.
    roi0 = tw._slide_region_rows[0][0]
    before = tuple((tw._state["slide_regions"] or {}).get("A2") or ())
    roi0.setPos([float(roi0.pos()[0]) + 25.0, float(roi0.pos()[1]) + 10.0])
    gui_probe.settle(150)
    after = tuple((tw._state["slide_regions"] or {}).get("A2") or ())
    step("moving a box updates the split", before and after and before != after,
         f"{tuple(round(v) for v in before)} -> {tuple(round(v) for v in after)}")

    chks = find_widgets(root, QCheckBox, "Segment each coverslip separately")
    step("'Segment each coverslip separately' unlocks once regions exist",
         bool(chks) and chks[0].isEnabled(),
         f"found={len(chks)} enabled={chks[0].isEnabled() if chks else None}")

    save = find_widgets(root, QPushButton, "Save Slide Wells")
    step("'Save Slide Wells' unlocks once regions exist",
         bool(save) and save[0].isEnabled(),
         f"found={len(save)} enabled={save[0].isEnabled() if save else None}")

    if not save_wells:
        return

    # --- Save Slide Wells ------------------------------------------------------------------------
    def _rss_mb():
        try:
            import psutil
            return psutil.Process(os.getpid()).memory_info().rss / 1e6
        except Exception:
            return float("nan")

    # Defining which coverslip is which well is SETUP. It must NOT require a ~40-minute Cellpose run
    # first — the operator said so directly, and it is the step they came to do.
    before_save = _rss_mb()
    t_setup = time.time()
    with DialogRecorder() as rec3:
        click(root, "Save Slide Wells")
        gui_probe.settle(1500)
    step("Save Slide Wells works BEFORE segmenting", not rec3.texts,
         f"{time.time() - t_setup:.0f}s; messages={rec3.texts}")
    exp0 = objs["experiment_controller"].get_experiment()
    step("  ...and the coverslips become wells with no cells yet",
         sorted(getattr(exp0, "wells", {}) or {}) == ["A2", "A4", "A6"],
         f"{sorted(getattr(exp0, 'wells', {}) or {})}; RSS {before_save:.0f}->{_rss_mb():.0f} MB")

    # Distribution and cropping are the heavy, untested half, and reaching them through Cellpose on a
    # 259-megapixel slide would take ~40 minutes. Stand in for segmentation by placing cells directly,
    # which exercises the REAL split + crop + per-well write against the REAL image. This validates
    # the path, NOT segmentation quality.
    regions = dict((tw._state or {}).get("slide_regions") or {})
    fake = []
    cid = 1
    for _wid, (rx, ry, rw, rh) in sorted(regions.items()):
        for k in range(5):
            cx = float(rx) + rw * (0.25 + 0.1 * k)
            cy = float(ry) + rh * 0.5
            fake.append({"id": cid, "centroid": (cx, cy), "area": 120.0,
                         "outline": [[cx - 5, cy - 5], [cx + 5, cy - 5],
                                     [cx + 5, cy + 5], [cx - 5, cy + 5]]})
            cid += 1
    tw._state["mosaic_cells"] = fake
    step("stand-in cells placed inside the drawn regions", len(fake) == 15, f"{len(fake)} cells")

    # save_slide_wells is deliberately synchronous, so the click returns only once it is finished.
    before, t0 = _rss_mb(), time.time()
    with DialogRecorder() as rec4:
        try:
            click(root, "Save Slide Wells")
            gui_probe.settle(1000)
            crashed = None
        except Exception as exc:
            crashed = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
    step("Save Slide Wells runs on the real image without raising", crashed is None,
         f"{crashed or ''} {time.time() - t0:.0f}s, RSS {before:.0f}->{_rss_mb():.0f} MB; "
         f"messages={rec4.texts}")

    exp = objs["experiment_controller"].get_experiment()
    wells = sorted(getattr(exp, "wells", {}) or {})
    step("Save Slide Wells registers each coverslip as a well", wells == ["A2", "A4", "A6"],
         f"{wells}")
    for wid in wells:
        src = getattr(exp.wells[wid], "source", None) or {}
        step(f"  well {wid} records its crop source",
             src.get("kind") == "crop" and bool(src.get("roi")), f"{src}")
        bundle = getattr(exp.wells[wid], "bundle_path", None)
        step(f"  well {wid} has a saved bundle", bool(bundle), f"{bundle}")


FLOWS = {"slide_regions": flow_slide_regions}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Drive the real app as an operator would.", allow_abbrev=False)
    ap.add_argument("--flow", default="slide_regions", choices=sorted(FLOWS))
    ap.add_argument("--keep", action="store_true", help="keep the temporary work directory")
    ap.add_argument("--slide", default=None,
                    help="run against a REAL slide export instead of the synthetic stand-in")
    ap.add_argument("--bf", default=DEFAULT_BF,
                    help="bright-field tiff for the fl_channels flow (default: the 2026-09-14 LaminB1 set)")
    ap.add_argument("--fl-blue", default=DEFAULT_FL["blue"], help="tiff to add in the Blue row")
    ap.add_argument("--fl-green", default=DEFAULT_FL["green"], help="tiff to add in the Green row")
    ap.add_argument("--fl-red", default=DEFAULT_FL["red"], help="tiff to add in the Red row")
    ap.add_argument("--save-wells", action="store_true",
                    help="also press 'Save Slide Wells' (re-reads the slide to cut each coverslip)")
    ap.add_argument("--shot", default=None,
                    help="save a screenshot of the window at the flow's main checkpoint")
    ap.add_argument("--rss-steady-mb", type=float, default=None,
                    help="fl_channels: fail if RSS after the three colors load exceeds this")
    ap.add_argument("--rss-peak-mb", type=float, default=None,
                    help="fl_channels: fail if the process PEAK working set before the reopen exceeds this")
    ap.add_argument("--rss-release-slack-mb", type=float, default=None,
                    help="fl_channels: fail if Remove (bright field) leaves more than this above the "
                         "RSS measured when Targeting Setup opened")
    ap.add_argument("--rss-reopen-peak-mb", type=float, default=None,
                    help="fl_channels: fail if the PEAK working set after reopening the session exceeds this")
    args = ap.parse_args(argv)

    workdir = tempfile.mkdtemp(prefix="raman_flow_")
    rc = {"code": 1}
    print(f"\nFLOW: {args.flow}   (workdir {workdir})\n" + "-" * 78, flush=True)

    def on_ready(objs):
        try:
            FLOWS[args.flow](objs, workdir, slide=args.slide, bf=args.bf,
                             fl={"blue": args.fl_blue, "green": args.fl_green, "red": args.fl_red},
                             save_wells=args.save_wells, shot=args.shot,
                             rss={"steady": args.rss_steady_mb, "peak": args.rss_peak_mb,
                                  "release_slack": args.rss_release_slack_mb,
                                  "reopen_peak": args.rss_reopen_peak_mb})
        except Exception as exc:
            step(f"flow {args.flow} ran to completion", False, f"{type(exc).__name__}: {exc}")
            traceback.print_exc()
        finally:
            rc["code"] = report()

    boot(on_ready)
    if not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)
    return rc["code"]


if __name__ == "__main__":
    sys.exit(main())
