"""The one question: is this bright field ONE ALREADY-CROPPED WELL, or A SLIDE HOLDING SEVERAL
COVERSLIPS?

Put once per experiment, when a bright field is added in Targeting Setup with an experiment open. Herb's
own words, 2026-09-28: "Why don't we just have the app ask the user if the uploaded image is for a whole
slide with multiple wells or just a single well when the user is in a new experiment upon adding a tiff
in target setup?"

**Both options say what will happen**, not what the image is called. An operator who has never seen this
box should be able to choose correctly from the box alone, so the consequence is written under each
option rather than left to a glossary or a tooltip. The labels are the same words the permanent control
in Load Bright Field Image uses, so the dialog, the radio buttons and the status line never disagree.

**The well is asked HERE, and never by the floppy.** Choosing "one already-cropped well" while no well
of the experiment is open leaves one fact missing — WHICH well — and that is a fact, not a preference,
so it is asked in the same breath as the answer it belongs to. The 2026-09-22 law stands untouched: the
floppy is the control an operator presses without reading, so it must never ask and never guess. By the
time Save is pressed, the answer and the well are already recorded.

**Declining is an answer of its own.** Cancel, Escape, and a run with no ``QApplication`` at all (a
headless flow, ``gui_capture``, a script) all come back as
:data:`~raman.session.image_layout.UNANSWERED` — "the question was put and could not be answered" — which
is deliberately not the same value as "never asked". The app then files nothing rather than guessing, and
says so. That is why the dialog has no default selection: a pre-ticked option answered by pressing Enter
would be the guess this whole build exists to remove.

Driven headless by ``gui_flows`` through the established ``ModalDriver`` seam, which replaces the real
class's blocking ``exec``/``exec_`` while the app's own owner resolution and box construction still run —
so a flow can answer it both ways, and decline it, with no human and no bespoke injection hook.
"""
from __future__ import annotations

from raman.session import image_layout as _il

#: Set True by a script that must never be asked (``gui_capture``, a batch runner). The question then
#: comes back UNANSWERED rather than defaulted, so the refusal is visible instead of a silent choice.
ASK_DISABLED = False

TITLE = "What Is This Image?"
PROMPT = ("Is the image you just added one already-cropped well, or a slide holding several "
          "coverslips? This decides where your work is filed when you press Save.")

#: (answer, label, the consequence written under it). Spelled out and capitalised, house style.
OPTIONS = (
    (_il.ONE_WELL, "One Already-Cropped Well",
     "The image is filed under one well of the experiment. Its cells, blanks, landmarks and pixel "
     "size are saved as that well's own, and opening the well from the Experiment page brings them "
     "all back."),
    (_il.SLIDE, "A Slide Holding Several Coverslips",
     "The image is kept as a slide of the experiment. Use Find Wells (or Place Boxes) to mark each "
     "coverslip, and Save then cuts every one of them into its own well."),
)

WELL_LABEL = "File It Under Well:"
WELL_HINT = ("No well of the experiment is open, so say which well this image is. You can change it "
             "later in Load Bright Field Image ▸ This Image Is.")


#: The class, built once. It MUST be the same object on every ask: ``gui_flows.ModalDriver`` drives the
#: dialog by patching ``exec``/``exec_`` on the class it is handed, and a class rebuilt per call would
#: leave the flow patching one object while the app opens another — a dialog that blocks forever.
_CLASS = None


def dialog_class():
    """The dialog class, built on first use and cached. Qt is imported lazily so importing this module
    costs nothing in a unit test over the text and the answers. ``gui_flows`` drives THIS object."""
    global _CLASS
    if _CLASS is None:
        _CLASS = _build_dialog_class()
    return _CLASS


def _build_dialog_class():
    from qtpy.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QLabel, QRadioButton,
                                QVBoxLayout)

    class ImageLayoutDialog(QDialog):
        """The question, as a real modal dialog. Its answer is read back from :meth:`chosen`."""

        def __init__(self, parent=None, *, wells=(), selected=None, preset=None):
            super().__init__(parent)
            self.setObjectName("image_layout_dialog")
            self.setWindowTitle(TITLE)
            self.setModal(True)
            lay = QVBoxLayout(self)
            prompt = QLabel(PROMPT)
            prompt.setWordWrap(True)
            lay.addWidget(prompt)
            self._buttons = {}
            for answer, label, because in OPTIONS:
                rb = QRadioButton(label)
                rb.setObjectName(f"image_layout_{answer}")
                rb.setChecked(answer == preset)     # None -> nothing ticked: no answer by default
                lay.addWidget(rb)
                why = QLabel(because)
                why.setWordWrap(True)
                why.setIndent(22)
                why.setStyleSheet("color: gray; font-size: 11px;")
                lay.addWidget(why)
                self._buttons[answer] = rb
            self._well_combo = None
            if wells:
                hint = QLabel(WELL_HINT)
                hint.setWordWrap(True)
                hint.setStyleSheet("color: gray; font-size: 11px;")
                combo = QComboBox()
                combo.setObjectName("image_layout_well_combo")
                for well_id in wells:
                    combo.addItem(str(well_id))
                if selected and str(selected) in [str(w) for w in wells]:
                    combo.setCurrentText(str(selected))
                combo.wheelEvent = lambda e: e.ignore()
                lay.addWidget(QLabel(WELL_LABEL))
                lay.addWidget(combo)
                lay.addWidget(hint)
                self._well_combo = combo
                self._buttons[_il.ONE_WELL].toggled.connect(self._sync_well_row)
            box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
            box.accepted.connect(self.accept)
            box.rejected.connect(self.reject)
            lay.addWidget(box)
            self._ok = box.button(QDialogButtonBox.StandardButton.Ok)
            for rb in self._buttons.values():
                rb.toggled.connect(self._sync_ok)
            self._sync_well_row()
            self._sync_ok()

        def _sync_ok(self, *_a):
            """OK stays out of reach until something is chosen: there is no default answer, because a
            pre-ticked option answered with Enter is the guess this build removes."""
            if self._ok is not None:
                self._ok.setEnabled(any(rb.isChecked() for rb in self._buttons.values()))

        def _sync_well_row(self, *_a):
            """The well picker only belongs to the one-well answer."""
            if self._well_combo is not None:
                self._well_combo.setEnabled(self._buttons[_il.ONE_WELL].isChecked())

        def chosen(self):
            """``(answer, well_id)``. ``well_id`` is None unless the well was asked for here."""
            answer = next((a for a, rb in self._buttons.items() if rb.isChecked()), None)
            if answer != _il.ONE_WELL or self._well_combo is None:
                return answer, None
            return answer, (self._well_combo.currentText() or None)

    return ImageLayoutDialog


def _wells_to_offer(exp, active_well, selected_well):
    """The well list the dialog shows, and which of them is pre-picked — empty when a well is already
    open, because then the well is not a missing fact and asking again would invite an answer that
    contradicts the plate."""
    if active_well:
        return (), None
    from raman.session.experiment import plate_well_ids
    if exp is None or getattr(exp, "folder", None) is None:
        return (), None
    wells = plate_well_ids()
    return tuple(wells), (str(selected_well) if selected_well in wells else None)


def ask_layout(owner, *, exp, active_well=None, selected_well=None, preset=None):
    """Put the question and return ``(answer, well_id)``.

    ``answer`` is :data:`~raman.session.image_layout.ONE_WELL`,
    :data:`~raman.session.image_layout.SLIDE`, or
    :data:`~raman.session.image_layout.UNANSWERED` when it could not be answered — declined, or asked
    in a process with no Qt application, or with :data:`ASK_DISABLED` set. It is never None: "no answer
    was ever recorded" is a state this function does not produce, because it was just asked.

    ``well_id`` is the well the operator picked when no well was open, else None. A failure anywhere in
    building or showing the box is UNANSWERED as well, logged by the caller: a dialog that could not be
    shown must leave the app refusing to file rather than filing on a default."""
    from qtpy.QtWidgets import QApplication
    if ASK_DISABLED or QApplication.instance() is None:
        return _il.UNANSWERED, None
    from qtpy.QtWidgets import QDialog
    from raman.app import dialogs
    wells, pre_well = _wells_to_offer(exp, active_well, selected_well)
    dlg = dialog_class()(dialogs.main_parent(owner), wells=wells, selected=pre_well, preset=preset)
    dialogs.style_dialog(dlg, owner)
    if dlg.exec_() != QDialog.DialogCode.Accepted:
        return _il.UNANSWERED, None
    answer, well_id = dlg.chosen()
    return (answer or _il.UNANSWERED), well_id
