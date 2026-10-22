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

**The well picker starts with NOTHING chosen** (Herb, 2026-10-02: "always ask, no preset"). It used to start
on its first item, A1, and later on the plate's selected well. Both were guesses dressed as answers: an OK
pressed without reading filed the image under A1, and the plate's selection is the well the operator
CLICKED, which in the offer to create an experiment is exactly the well the image on screen is NOT. So the
picker opens on "Choose a well", and OK stays out of reach under One Already-Cropped Well until a well is
picked. Nothing is read from the file name either: "Well A1 Bright Field 40x.tif" says what the file was
called when it was exported, not where its work is filed.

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
WELL_HINT = ("No well of the experiment is open, so say which well this image is. If you cancel, press "
             "Find Well Outline in the Well panel to be asked again.")
#: The question when only the WELL is asked (``image_layout.SLIDE_IS_OFFERED`` off): every image is one
#: already-cropped well, so the slide-or-well choice is not put and the box is a well picker.
WELL_ONLY_PROMPT = "Which well of the experiment is this image?"
#: What the picker shows until a well is chosen. Not a well: OK is out of reach while it shows.
WELL_PLACEHOLDER = "Choose a well"

#: Put when Find Well (or Segment Cells' automatic placement) has put the one circle of a one-well image on
#: screen and no well is open to name it after. The circle's well is the tag on every exported point, so it
#: is asked rather than taken from where the circle sits on the image.
WHICH_WELL_PROMPT = ("Which well is this image? Its circle, and every point exported from it, are named after "
                     "the well you choose — never after where the circle sits on the image.")
#: ...and the hint under the picker when no experiment is open, because then nothing is FILED by the answer.
NO_EXPERIMENT_HINT = ("No experiment is open, so this image is not filed under any well yet: the well you "
                      "choose names its circle and its points. Pressing Save offers to create an experiment "
                      "and file it there.")
#: Put when an experiment is being created around the image on screen (the offer, or File ▸ Save As).
FILE_IT_PROMPT = ("Which well of the new experiment is the image on screen? It is filed under the well you "
                  "choose, and its circle and every point exported from it are named after that well.")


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

        def __init__(self, parent=None, *, wells=(), preset=None, prompt=None, hint=None):
            super().__init__(parent)
            self.setObjectName("image_layout_dialog")
            self.setWindowTitle(TITLE)
            self.setModal(True)
            self._ok = None
            lay = QVBoxLayout(self)
            # With slides no longer offered (Herb, 2026-10-16) the answer is not a choice: it is one
            # already-cropped well, and the box asks only WHICH well. The one-well option is still built,
            # ticked, so chosen() and OK keep their one meaning — but it is not shown, because a single
            # pre-ticked radio button is a question with one answer.
            offered = OPTIONS if _il.SLIDE_IS_OFFERED else tuple(o for o in OPTIONS if o[0] == _il.ONE_WELL)
            prompt_lbl = QLabel(prompt or (PROMPT if _il.SLIDE_IS_OFFERED else WELL_ONLY_PROMPT))
            prompt_lbl.setWordWrap(True)
            lay.addWidget(prompt_lbl)
            self._buttons = {}
            for answer, label, because in offered:
                rb = QRadioButton(label)
                rb.setObjectName(f"image_layout_{answer}")
                # None -> nothing ticked: no answer by default. Only when the choice is not offered at all
                # is the one answer ticked, and then it is not on screen to be pressed.
                rb.setChecked(answer == preset or not _il.SLIDE_IS_OFFERED)
                lay.addWidget(rb)
                why = QLabel(because)
                why.setWordWrap(True)
                why.setIndent(22)
                why.setStyleSheet("color: gray; font-size: 11px;")
                lay.addWidget(why)
                if not _il.SLIDE_IS_OFFERED:
                    rb.setVisible(False)
                    why.setVisible(False)
                self._buttons[answer] = rb
            self._well_combo = None
            if wells:
                hint_lbl = QLabel(hint or WELL_HINT)
                hint_lbl.setWordWrap(True)
                hint_lbl.setStyleSheet("color: gray; font-size: 11px;")
                combo = QComboBox()
                combo.setObjectName("image_layout_well_combo")
                for well_id in wells:
                    combo.addItem(str(well_id))
                # NOTHING chosen: no first item, no plate selection, nothing from the file name (see the
                # module docstring). The placeholder is drawn in the box and is not an item.
                if hasattr(combo, "setPlaceholderText"):
                    combo.setPlaceholderText(WELL_PLACEHOLDER)
                combo.setCurrentIndex(-1)
                combo.wheelEvent = lambda e: e.ignore()
                lay.addWidget(QLabel(WELL_LABEL))
                lay.addWidget(combo)
                lay.addWidget(hint_lbl)
                self._well_combo = combo
                self._buttons[_il.ONE_WELL].toggled.connect(self._sync_well_row)
                combo.currentIndexChanged.connect(self._sync_ok)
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
            pre-ticked option answered with Enter is the guess this build removes. Under One Already-Cropped
            Well with the picker shown, "something" includes the WELL — an OK pressed with no well picked
            would file nothing while reading as an answer."""
            if self._ok is None:
                return
            answer = next((a for a, rb in self._buttons.items() if rb.isChecked()), None)
            needs_a_well = answer == _il.ONE_WELL and self._well_combo is not None
            self._ok.setEnabled(answer is not None
                                and (not needs_a_well or self._well_combo.currentIndex() >= 0))

        def _sync_well_row(self, *_a):
            """The well picker only belongs to the one-well answer."""
            if self._well_combo is not None:
                self._well_combo.setEnabled(self._buttons[_il.ONE_WELL].isChecked())

        def chosen(self):
            """``(answer, well_id)``. ``well_id`` is None unless the well was asked for here."""
            answer = next((a for a, rb in self._buttons.items() if rb.isChecked()), None)
            if answer != _il.ONE_WELL or self._well_combo is None:
                return answer, None
            idx = self._well_combo.currentIndex()
            return answer, (self._well_combo.itemText(idx) or None) if idx >= 0 else None

    return ImageLayoutDialog


def _wells_to_offer(exp, active_well):
    """The well list the dialog shows — empty when a well is already open, because then the well is not a
    missing fact and asking again would invite an answer that contradicts the plate. Nothing in it is ever
    pre-picked (see the module docstring)."""
    if active_well:
        return ()
    from raman.session.experiment import plate_well_ids
    if exp is None or getattr(exp, "folder", None) is None:
        return ()
    return tuple(plate_well_ids(exp))           # the experiment's own grid (2026-10-22)


def ask_layout(owner, *, exp, active_well=None, preset=None, wells=None, prompt=None, hint=None):
    """Put the question and return ``(answer, well_id)``.

    ``answer`` is :data:`~raman.session.image_layout.ONE_WELL`,
    :data:`~raman.session.image_layout.SLIDE`, or
    :data:`~raman.session.image_layout.UNANSWERED` when it could not be answered — declined, or asked
    in a process with no Qt application, or with :data:`ASK_DISABLED` set. It is never None: "no answer
    was ever recorded" is a state this function does not produce, because it was just asked.

    ``well_id`` is the well the operator picked when no well was open, else None. A failure anywhere in
    building or showing the box is UNANSWERED as well, logged by the caller: a dialog that could not be
    shown must leave the app refusing to file rather than filing on a default.

    ``wells`` lists the picker's wells explicitly, for the one caller that needs a well with NO experiment
    open — naming a one-well image's circle (:data:`WHICH_WELL_PROMPT`); ``prompt`` and ``hint`` replace
    the question's and the picker's words for the caller's situation."""
    offered = _wells_to_offer(exp, active_well) if wells is None else tuple(wells)
    if not _il.SLIDE_IS_OFFERED and not offered:
        # One already-cropped well, and its well is already known (a well is open). Nothing is missing,
        # so nothing is asked — and this comes BEFORE the "cannot ask" refusal below, because a known
        # well is not a guess: there is no question here for a headless run to be unable to put.
        return _il.ONE_WELL, None
    from qtpy.QtWidgets import QApplication
    if ASK_DISABLED or QApplication.instance() is None:
        return _il.UNANSWERED, None
    from qtpy.QtWidgets import QDialog
    from raman.app import dialogs
    dlg = dialog_class()(dialogs.main_parent(owner), wells=offered, preset=preset, prompt=prompt,
                         hint=hint)
    dialogs.style_dialog(dlg, owner)
    if dlg.exec_() != QDialog.DialogCode.Accepted:
        return _il.UNANSWERED, None
    answer, well_id = dlg.chosen()
    return (answer or _il.UNANSWERED), well_id
