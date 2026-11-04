"""census.py — does every control on the Zoom Figure tab do something, and do its words keep the house rules?

:func:`walk` acts as an operator with a figure open. Each visible enabled control is pressed, chosen from, typed into or dragged
on by the route a hand takes, with the document, the drawing list, the figure's pixels, every sentence, what the page shows and
what left the panel read before and after. What differs is the row's ``effects``, and none at all is a control that does nothing,
unless :data:`NO_CHANGE_ALLOWED` gives its reason. What a press brought into view is walked next, in the state that press left,
and then it is put back: by undo if it made a step, and by hand if it did not. A few states show what a plain figure hides, so the
walk passes through them too, and what it never reached is named in its report rather than read as clean.

The whole walk runs inside ``gui_flows``'s guards, with the pickers answered for the controls that open one. A control that gets
to a dialog nobody answers fails its row in place of opening it on the screen. So a panel walked here has no ``pick_save_path`` of
its own, or a harness's answer would be taken in place of this one's. Copy Caption writes to no clipboard, and Show In Folder
opens no file manager.

:func:`arrow_walk` is Task 18's: an arrow on each button with focus on it. A button takes one for itself, to hand focus to its
neighbour, unless the canvas's route is on it (contract section 23).

No timing here. A control proves it can be reached and did something, not that its name and place make sense, which is Herb's
(design section 9.4). Fold checks are final only on the ``windows`` platform: see ``placement``.
"""
from __future__ import annotations

import collections
import contextlib
import hashlib
import json
import os

from qtpy.QtCore import QEvent, QPoint, Qt
from qtpy.QtGui import QKeyEvent
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit, QWidget

from raman.app import gui_flows
from raman.app.zoom_contrast_section import Histogram
from raman.app.zoom_eval import placement, rig
from raman.core import qt_wait
from raman.imaging.zoom_align import AlignResult
from raman.session import zoom_contrast as zc
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo
from raman.session import zoom_project as zp
from raman.targeting import targeting_common

#: A control that may read as changing nothing, with the reason. Everything else on the tab has to show for it.
NO_CHANGE_ALLOWED = {
    # A press let go at once has hidden nothing by the time a walk looks: test_hold_to_hide_hides_while_pressed_and_comes_back_with_no_read.
    "btn_hold_to_hide": "Hides Its Stain Only While Held, So Nothing Is Left To See Once It Is Let Go",
    "cmb_export_row": "Says Which Row P1 To P6 And All As Zip Read, So Nothing Shows Until One Of Them Is Pressed",
}

#: Built or shown only while something a walk cannot leave standing is true, and the test that presses each. A job's Cancel is
#: gone by the time a walk has settled, and a file is never taken away from under a real figure for this.
REACHED_ELSEWHERE = {
    "btn_cancel_reading": "test_cancel_stops_what_is_being_read_and_nothing_lands",
    "btn_cancel_export": "test_an_export_uses_what_was_there_at_the_press_and_keys_wait_for_it (test_zoom_sections)",
    "btn_recover_figure": "test_recover_figure_opens_it_as_an_unsaved_figure_with_no_path",
    "btn_dismiss_recovery": "test_recover_figure_is_offered_until_answered_and_prunes_only_then",
    "btn_treat_action": "test_treat_as_same_field_measures_again_and_lands_its_refusal",
    "btn_look_action": "test_look_again_after_the_drive_returns_is_no_edit",
    "btn_relink_action": "test_the_relink_button_asks_for_the_file",
    "btn_combine": "test_combine_measures_and_is_one_undo_step",
    "btn_plane_r": "test_an_overlay_edits_a_plane_or_all_three (test_zoom_sections)",
    "btn_plane_g": "test_an_overlay_edits_a_plane_or_all_three (test_zoom_sections)",
    "btn_plane_b": "test_an_overlay_edits_a_plane_or_all_three (test_zoom_sections)",
    "tick_link_planes": "test_an_overlay_edits_a_plane_or_all_three (test_zoom_sections)",
    "tick_in_merged_merged": "Never Shows: Merged Is Not A Channel That Goes In Merged",
    "btn_use_mark_color": "test_a_label_lost_on_a_bright_picture_says_so_and_one_press_brings_it_back (test_zoom_sections)",
}

_EFFECTS = ("state", "ops", "pixels", "messages", "page", "selection", "file", "clipboard", "reveal")
_SETTLE_S = 600                # a real pass of a real file, on the USB drive
_STATUS_LINE = "zoom_status_line"   # says what the pointer is over and whether pixels are sharp: not any control's doing
_WELL_NAMES = ("field_channel_name", "field_well_label", "field_row_label")
_TO_TYPE_IN_A_BLANK = {"field_pixel_size": "0.5", "field_bar_length": "10"}
_A_COLOR = "#123456"
_COLOR_BUTTONS = ("btn_label_color", "btn_background")
_ASKS_FIRST = ("btn_open",)    # over a figure not saved, it asks
_LAST = ("btn_open",)          # it starts a history of its own, so no undo brings back what came before it
_SIDEBAR_ORDER = ("zoom_notes", "zoom_wells", "zoom_layout", "zoom_table", "zoom_fold_boxes", "zoom_fold_contrast",
                  "zoom_fold_scale_bar", "zoom_fold_style", "zoom_fold_export_options")
_SECTIONS = {"zoom_header": "Header", "zoom_notes": "Notes", "zoom_wells": "Wells", "zoom_table": "Table",
             "zoom_fold_boxes": "Boxes", "zoom_fold_contrast": "Contrast", "zoom_fold_scale_bar": "Scale Bar",
             "zoom_fold_style": "Style", "zoom_fold_export_options": "Export Options", "zoom_footer": "Footer",
             "zoom_figure_canvas": "Figure", "zoom_check_view": "Check By Eye"}
#: Lower case on purpose, in the approved mock's words: units, and the x of a size. A channel's or a well's name is the operator's,
#: and is not checked.
_LOWER_CASE_ALLOWED = {"um", "um/px", "µm", "x", "px", "mm", "pt"}
_NOT_THE_APPS_WORDS = ("zoom_channel_name", "zoom_well_channels", "zoom_well_label", "zoom_last_export_words", "zoom_ratio_table",
                       "zoom_row_label_word")


def is_title_case(words) -> bool:
    """Every word starts in capitals, with no minor word let off, as this tab has it: "Export The Figure As A TIFF"."""
    for word in str(words).split():
        if word[0].isdigit() or word.strip("(),.:;") in _LOWER_CASE_ALLOWED:   # "1's" is a number's, and has no capital to have
            continue
        first = next((ch for ch in word if ch.isalpha()), None)
        if first is not None and not first.isupper():
            return False
    return True


def _rule_breaks(words, tooltip) -> list:
    broken = []
    for text in (words, tooltip):
        if not is_title_case(text):
            broken.append(f"Not Title Case: {text!r}")
        if "..." in text or "…" in text:
            broken.append(f"Ellipsis: {text!r}")
    if not tooltip:
        broken.append("No Tooltip")
    return broken


def _settle(panel) -> bool:
    """Every job done and every timer gone. A frame is only composed inside a paint, so this also makes the figure real."""
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    settled = qt_wait.wait_for(panel.when_idle, timeout_s=_SETTLE_S, poll_s=0.002)
    panel.canvas.grab()
    return settled


def _page(panel) -> list:
    """All a person can read or see set on the page, by name. The status line goes by itself, and is left out."""
    shown = []
    for w in panel.findChildren(QWidget):
        if isinstance(w, QAbstractButton):
            shown.append((w, w.text(), w.isChecked(), w.property("on")))
        elif isinstance(w, QLabel):
            shown.append((w, w.text(), None, None))
        elif isinstance(w, QComboBox):
            shown.append((w, w.currentText(), None, None))
        elif isinstance(w, QLineEdit):
            shown.append((w, w.text(), None, None))
    return [(w.objectName(), text, checked, on, w.isEnabled()) for w, text, checked, on in shown
            if w.objectName() != _STATUS_LINE and w.isVisibleTo(panel)]


def _files(folder) -> dict:
    return {entry.name: (entry.stat().st_size, entry.stat().st_mtime_ns) for entry in os.scandir(folder) if entry.is_file()}


def _can_be_used(w, panel) -> bool:
    """A hand has something to do here: a tab already showing and a list of one have nothing to offer, and a histogram with no
    pass behind it nothing to drag."""
    if not (w.isVisibleTo(panel) and w.isEnabled()):
        return False
    if isinstance(w, QAbstractButton):
        return not w.property("on")
    if isinstance(w, QComboBox):
        return w.count() > 1
    if isinstance(w, Histogram):
        return bool(w._layers)
    if w is panel.canvas:
        return panel.canvas._layout is not None
    return isinstance(w, QLineEdit) or w is panel.check.canvas


def _controls(panel) -> dict:
    """``{(name, words, which of those it is): widget}``. Words only for a button, whose words do not change when it is used."""
    found, counted = {}, collections.Counter()
    for w in panel.findChildren(QWidget):
        if _can_be_used(w, panel):
            words = w.text() if isinstance(w, QAbstractButton) else ""
            found[w.objectName(), words, counted[w.objectName(), words]] = w
            counted[w.objectName(), words] += 1
    return found


def _all_words(w) -> str:
    if isinstance(w, QComboBox):
        return ", ".join(w.itemText(i) for i in range(w.count()))
    return w.text() if isinstance(w, QAbstractButton) else ""


def _section(w) -> str:
    for holder in gui_flows._with_holders(w):
        if holder.objectName() in _SECTIONS:
            return _SECTIONS[holder.objectName()]
    return ""


def _open_everything(panel):
    """Every fold, and the first well open and selected, so that what they hold is there to walk."""
    for fold in panel.folds.values():
        fold.set_open(True)
    wells = panel.state()["wells"]
    if wells:
        panel.wells.open_well(wells[0]["id"])
        panel.select_well(wells[0]["id"])
    panel.tell_sections()
    QApplication.processEvents()


def _order_problems(panel) -> list:
    """Spec 7.2: the sidebar follows the order the work is done."""
    held = [w for name in _SIDEBAR_ORDER for w in panel.findChildren(QWidget, name)]
    tops = [w.mapTo(panel.side_area.widget(), QPoint(0, 0)).y() for w in held]
    return [f"{later.objectName()} Comes Above {earlier.objectName()}"
            for earlier, later, a, b in zip(held, held[1:], tops, tops[1:]) if b < a]


class _Walk:
    """One walk of one panel. ``only`` limits it to those names, with none of the extra states."""

    def __init__(self, panel, out_dir, only, heard):
        self.panel, self.out_dir, self.only = panel, out_dir, only
        self.modal, self.real, self.pickers, self.colors, self.clipboard, self.slots, self.logs = heard
        self.reveals = []
        self.rows, self.seen, self.known, self.words = [], set(), set(), set()
        self.state_problems = []
        self.base_project = self.other_project = None
        self.pair = []

    # --- what is read before and after ------------------------------------------------------------------------------------

    def _look(self) -> dict:
        panel = self.panel
        settled = _settle(panel)
        frame = panel.canvas._frame
        page = _page(panel)
        self.words.update((name, text) for name, text, *_ in page if name not in _NOT_THE_APPS_WORDS)
        return {"state": panel.state_json(), "ops": json.dumps(panel.canvas._ops, sort_keys=True, default=str),
                "pixels": None if frame is None else hashlib.sha1(frame.constBits()).hexdigest(),
                "messages": panel.messages(), "page": page, "selection": panel.selection(), "file": _files(self.out_dir),
                "clipboard": len(self.clipboard.writes), "reveal": len(self.reveals), "settled": settled,
                "steps": panel._history.steps(), "history": panel._history, "open": set(panel.wells._open), "check": panel.check.opened(),
                "folds": {title: fold.body.isVisibleTo(fold) for title, fold in panel.folds.items()},
                "palettes": [w.isVisibleTo(w.parentWidget()) for w in panel.findChildren(QWidget, "zoom_channel_palette")]}

    def _heard(self) -> dict:
        return {"Dialog Nobody Answered": [*self.modal.seen, *self.real.seen, *self.pickers.unexpected, *self.colors.unexpected],
                "Slot Raised": list(self.slots.errors),
                "Logged An Error": [record.getMessage() for record in self.logs.records if record.levelno >= 40]}

    def _take_note(self, row, before, heard) -> list:
        """What changed since ``before``, and whatever went wrong since ``heard``. Goes on ``row``, and returns the changes. The
        control's own face is no effect: a tick wired to nothing still ticks, and a field still holds what was typed."""
        after = self._look()
        effects = [key for key in _EFFECTS if key != "page" and before[key] != after[key]]
        if [line for line in before["page"] if line[0] != row["name"]] != [line for line in after["page"] if line[0] != row["name"]]:
            effects.append("page")
        row["effects"] = [key for key in _EFFECTS if key in effects or key in row["effects"]]
        row["changed"] = bool(row["effects"])
        row["said"].extend(line for line in after["messages"] if line not in before["messages"] and line not in row["said"])
        for what, now in self._heard().items():
            row["problems"].extend(f"{what}: {said}" for said in now[len(heard[what]):])
        if not after["settled"]:
            row["problems"].append(f"Not Settled After {_SETTLE_S} s")
        return effects

    # --- using a control --------------------------------------------------------------------------------------------------

    def _answer(self, name):
        """What the picker a control opens is to answer, and nothing for a control that should not open one."""
        file = {"btn_save": "Census Saved.zoomfigure.json", "btn_save_as": "Census Saved As.zoomfigure.json",
                "btn_export_tiff": "Census.tif", "btn_export_png": "Census.png", "btn_export_svg": "Census.svg",
                "btn_export_zip": "Census.zip"}.get(name)
        if name.startswith("btn_export_panel_"):
            file = f"Census Panel {name[-1]}.png"
        self.pickers.save_paths[:] = [os.path.join(self.out_dir, file)] if file else []
        self.pickers.open_paths[:] = [self.other_project] if name == "btn_open" else []
        self.pickers.open_many_answers[:] = [self.pair] if name == "btn_add_files" else []
        self.colors.colors[:] = [_A_COLOR] if name.startswith("btn_frame_color") or name in _COLOR_BUTTONS else []

    def _type(self, field):
        gui_flows._refuse_out_of_reach(field, gui_flows._widget_name(field))
        gui_flows._scroll_into_view(field)
        name, number = field.objectName(), zo.parse_number(field.text())
        if name in _WELL_NAMES:
            typed = f"Census {field.text()}"
        elif number is None:
            typed = _TO_TYPE_IN_A_BLANK.get(name, "1")
        else:
            typed = f"{number - 1 if number > 1 else number + 1:g}"
        gui_flows.type_text(field, typed)
        QTest.keyClick(field, Qt.Key.Key_Return)

    def _drag_the_box(self):
        """The box on the first row's first panel, by its middle, as a hand does."""
        p = next(p for p in self.panel.layout_rects() if p["level"] == 0)
        dpr = self.panel.canvas.devicePixelRatioF()
        crop, box, img = p["box"], p["next_box"], p["img"]
        x = (img["x"] + (box["x"] + box["w"] / 2 - crop["x"]) * img["w"] / crop["w"]) / dpr
        y = (img["y"] + (box["y"] + box["h"] / 2 - crop["y"]) * img["h"] / crop["h"]) / dpr
        gui_flows.drag_on(self.panel.canvas, [(int(x), int(y)), (int(x) + 12, int(y) + 7)])

    def _use(self, w):
        name = w.objectName()
        if isinstance(w, QLineEdit):
            self._type(w)
        elif isinstance(w, Histogram):
            gui_flows._scroll_into_view(w)
            gui_flows.drag_on(w, [(int(w.width() * 0.9), 30), (int(w.width() * 0.7), 30)])
        elif w is self.panel.canvas:
            self._drag_the_box()
        elif w is self.panel.check.canvas:
            gui_flows.drag_on(w, [(40, 40), (52, 47)])
        elif name in _ASKS_FIRST:
            with gui_flows.MessageBoxDriver():
                gui_flows.press_widget(w)
        else:
            gui_flows.press_widget(w)

    def _prepare(self, name) -> bool:
        """Auto on a figure at Auto, or Show on a well open and selected, has nothing to do, which says nothing of whether it
        can. Says if it did anything."""
        if name == "btn_contrast_auto":
            self._type(self.panel.findChild(QLineEdit, "field_contrast_min"))
        elif name == "btn_show_not_ready":
            self.panel.wells._open.clear()
            self.panel.tell_sections()
        else:
            return False
        return True

    def _put_back(self, start, row, key=None, index=None):
        """As ``start`` had it: the steps, then what no step holds, and then one commit of nothing, which ends whatever a
        control had to say. One that asked for Open has a history of its own to come back from."""
        panel = self.panel
        if panel._history is not start["history"]:
            with gui_flows.MessageBoxDriver():
                panel.open_path(self.base_project)
        else:
            while panel._history.steps()[0] > start["steps"][0]:
                panel.undo()
            while panel._history.steps()[0] < start["steps"][0] and panel._history.steps()[1]:
                panel.redo()
        panel.check.return_to(start["check"])
        panel.wells._open = set(start["open"])
        panel.select_well(start["selection"]["well"])
        for title, is_open in start["folds"].items():
            panel.folds[title].set_open(is_open)
        for palette, is_open in zip(panel.findChildren(QWidget, "zoom_channel_palette"), start["palettes"]):
            palette.setVisible(is_open)
        if key is not None:
            again = _controls(panel).get(key)
            if again is not None and again.currentIndex() != index:
                again.setCurrentIndex(index)
        panel.status_line.flash("")
        panel.commit(panel.state())
        if panel.state_json() != start["state"]:
            row["problems"].append("Could Not Be Put Back As It Was")
            panel.replace_figure(json.loads(start["state"]))
            panel.sync()

    def _new_row(self, w) -> dict:
        panel, words = self.panel, _all_words(w)
        with placement._at_the_top(panel.window()):
            y, needed = w.mapTo(panel, QPoint(0, 0)).y(), placement._scroll_needed(w)
        row = {"name": w.objectName(), "text": words, "tooltip": w.toolTip(), "kind": type(w).__name__, "section": _section(w),
               "y": y, "above_fold": needed == 0, "effects": [], "changed": False, "said": [], "dead_items": [], "problems": []}
        row["problems"].extend(_rule_breaks(gui_flows._read_by_the_operator(words), w.toolTip()))
        if not w.objectName():
            row["problems"].append("No objectName")
        self.rows.append(row)
        return row

    def _visit(self, key):
        """A settled look comes first, and may delete what was on its way out, so the control is found after it."""
        self.seen.add(key)
        start = self._look()
        w = _controls(self.panel).get(key)
        if w is None:
            return
        row = self._new_row(w)
        if isinstance(w, QComboBox):
            self._choose_each(key, row, start)
            return
        before = self._look() if self._prepare(row["name"]) else start
        heard = self._heard()
        self._answer(row["name"])
        try:
            self._use(_controls(self.panel)[key])
        except gui_flows.NotPressable as refused:
            row["problems"].append(str(refused))
        self._take_note(row, before, heard)
        self._answer("")
        self._walk_what_came_into_view()
        self._put_back(start, row)

    def _choose_each(self, key, row, start):
        """Each item but the one showing, from the same place. A placeholder such as Move To never gets chosen, since it is
        what shows."""
        combo = _controls(self.panel)[key]
        current = combo.currentIndex()
        for i, words in enumerate([combo.itemText(k) for k in range(combo.count())]):
            combo = _controls(self.panel).get(key)
            if i == current or combo is None or combo.count() <= i:
                continue
            gui_flows._refuse_out_of_reach(combo, gui_flows._widget_name(combo))
            gui_flows._scroll_into_view(combo)
            heard = self._heard()
            combo.setCurrentIndex(i)
            if not self._take_note(row, start, heard):
                row["dead_items"].append(words)
            self._walk_what_came_into_view()
            self._put_back(start, row, key, current)

    def _wanted(self, key) -> bool:
        if key in self.seen or (self.only is not None and key[0] not in self.only):
            return False
        return self.only is not None or key[0] not in _LAST

    def _walk(self, keys=None):
        """Each control of ``keys`` still there and not yet walked, or of everything there is now. Looked for again every time,
        since what it did may have taken any of them away."""
        while True:
            controls = _controls(self.panel)
            self.known.update(controls)
            todo = [key for key in controls if (keys is None or key in keys) and self._wanted(key)]
            if not todo:
                return
            self._visit(todo[0])

    def _walk_what_came_into_view(self):
        """Only what has never been there before now. Redo brings the whole figure back, and that is no news."""
        fresh = set(_controls(self.panel)) - self.known
        if fresh:
            self._walk(fresh)

    # --- what a plain figure hides ----------------------------------------------------------------------------------------

    def _second_well_with_a_scale(self):
        """What takes two wells: the second's Move Up, Use For All Wells, the Values From of a shared contrast and a second row
        to export. The scale is typed here and stays in this figure, as any typed scale does."""
        panel = self.panel
        panel.add_files(self.pair)
        _settle(panel)
        panel.apply(zm.set_typed_scale, panel.selection()["well"], 0.5)

    def _a_refused_stain(self):
        """Spec 7.4: the aligner said no, with a best match, on the first stain. A refusal lands only where no number stands, so
        the figure's channel is set as a first measure would have left it, and its own rules say what the line then offers."""
        S = zm._copy(self.panel.state())
        for well in S["wells"]:
            for c in well["channels"]:
                if c["role"] == zc.ROLE_STAIN and c["id"] != well["reference"]:
                    stain, dic = c["file"]["sha256"], zm._reference(well)["file"]["sha256"]
                    result = AlignResult(False, [41, -3], 5, 12, 2.0, False, "5 Of 12 Regions Agreed", stain, dic)
                    c.update(how=zm.HOW_COULD_NOT_ALIGN, aligner=zm._aligner_record(result, stain, dic))
                    self.panel.commit(S)
                    return

    def _six_panels(self):
        """The most a figure has, with the tabs, frames and ticks of the panels past the fourth."""
        self.panel.apply(zo.set_panels, 6)

    def _in_a_state(self, enter):
        start = self._look()
        enter()
        self._walk()
        note = {"problems": []}
        self._put_back(start, note)
        self.state_problems.extend(f"{enter.__name__}: {problem}" for problem in note["problems"])

    # --- the whole walk ---------------------------------------------------------------------------------------------------

    def _write_projects(self):
        """What Open is answered with: this figure under another label, so that opening it shows, and this figure itself, to
        come back to, since Open starts a history of its own."""
        S = self.panel.state()
        if not S["wells"]:
            return
        self.pair = [c["file"]["path"] for c in S["wells"][0]["channels"]]
        self.base_project = os.path.join(self.out_dir, "Census Base.zoomfigure.json")
        self.other_project = os.path.join(self.out_dir, "Census Other.zoomfigure.json")
        zp.save_project(S, self.base_project)
        zp.save_project(zo.set_well_label(S, S["wells"][0]["id"], "Census Other"), self.other_project)

    def run(self):
        panel = self.panel
        self._write_projects()
        _open_everything(panel)
        rig.capture(panel.side_area.widget(), self.out_dir, "sidebar_full")
        self._walk()
        if self.only is None and panel.state()["wells"]:
            for enter in (self._second_well_with_a_scale, self._a_refused_stain, self._six_panels):
                self._in_a_state(enter)
            for key in [key for key in _controls(panel) if key[0] in _LAST]:
                self._visit(key)

    def not_walked(self) -> dict:
        """``{name: where it is pressed instead}``, for every control there is and every one built only when needed."""
        walked = {key[0] for key in self.seen}
        there = {w.objectName() for w in self.panel.findChildren(QWidget)
                 if isinstance(w, (QAbstractButton, QComboBox, QLineEdit)) and w.objectName()}
        return {name: REACHED_ELSEWHERE.get(name, "Nowhere") for name in sorted((there | set(REACHED_ELSEWHERE)) - walked)}

    def bad_words(self) -> list:
        return sorted({f"{name}: {text}" for name, text in self.words
                       if text and not Qt.mightBeRichText(text) and not (is_title_case(text) and "..." not in text)})


def _write_report(walker):
    rows = walker.rows
    report = {"rows": rows, "not_walked": walker.not_walked(), "bad_words": walker.bad_words(),
              "order_problems": _order_problems(walker.panel) + walker.state_problems}
    with open(os.path.join(walker.out_dir, "controls.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    lines = ["# Controls", "", "| Control | Words | Section | Y Px | Above The Fold | What Changed | What It Said | Problems |",
             "|---|---|---|---|---|---|---|---|"]
    lines += [f"| {row['name']} | {row['text']} | {row['section']} | {row['y']} | {row['above_fold']} | "
              f"{', '.join(row['effects']) or 'Nothing'} | {' '.join(row['said'])} | {'; '.join(row['problems'])} |" for row in rows]
    lines += ["", "## Not Walked", "", *[f"- {name}: {where}" for name, where in report["not_walked"].items()]]
    lines += ["", "## Words Against The House Rules", "", *[f"- {line}" for line in report["bad_words"]]]
    lines += ["", "## Out Of Order, Or Not Put Back", "", *[f"- {line}" for line in report["order_problems"]]]
    with open(os.path.join(walker.out_dir, "controls.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


@contextlib.contextmanager
def _reveals_kept(reveals):
    saved = targeting_common.reveal_in_file_manager
    targeting_common.reveal_in_file_manager = lambda path: reveals.append(path)
    try:
        yield
    finally:
        targeting_common.reveal_in_file_manager = saved


def walk(panel, out_dir, *, only=None) -> list[dict]:
    """Operate every visible enabled control of ``panel``, a window shown hidden, and return a row for each.

    A row has ``name``; ``text``, its words, with a list's items joined; ``tooltip``; ``kind``; ``section``; ``y`` px and
    ``above_fold``, with the bars at the top; ``effects``, a list from :data:`_EFFECTS`; ``changed``, whether there were any;
    ``dead_items``, a list's items that did nothing; and ``problems``, in words. ``only`` limits it to those names.

    Writes ``controls.md`` and ``controls.json`` to ``out_dir``, the second with what the first says after its table:
    ``not_walked``, ``bad_words`` and ``order_problems``, and ``sidebar_full.png``, every fold open. Everything a control saves
    goes to ``out_dir`` too."""
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    with (gui_flows.UndrivenModalGuard() as modal, gui_flows.RealDialogGuard() as real, gui_flows.FileDialogAnswer() as pickers,
          gui_flows.ColorDialogAnswer() as colors, gui_flows.ClipboardGuard() as clipboard, gui_flows.SlotErrorGuard() as slots,
          gui_flows.LogGuard() as logs):
        walker = _Walk(panel, out_dir, only, (modal, real, pickers, colors, clipboard, slots, logs))
        with _reveals_kept(walker.reveals):
            walker.run()
    _write_report(walker)
    return walker.rows


def _active(window):
    """A hidden window is never the active one, so nothing in it has focus (``gui_flows.press`` says). This only tells Qt: it
    asks the desktop for nothing."""
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        QApplication.setActiveWindow(window)


def arrow_walk(panel) -> list[dict]:
    """An arrow on each visible enabled button with focus on it, every fold open and the first well open and selected. A row
    has ``name``, ``moved`` (the selected box did) and ``kept_focus``. Left and Right by turns, so a clamp never reads as a
    button that dropped the key. Each is an undo step, and they are left there."""
    _open_everything(panel)
    well_id = panel.selection()["well"]
    panel.canvas.set_selection(panel.selection()["row"], 1)
    buttons = [b for b in panel.findChildren(QAbstractButton) if b.isVisibleTo(panel) and b.isEnabled()]
    rows = []
    _active(panel.window())
    try:
        for i, button in enumerate(buttons):
            button.setFocus()
            before = zm._find_well(panel.state(), well_id)["chain"]
            key = Qt.Key.Key_Left if i % 2 else Qt.Key.Key_Right
            QApplication.sendEvent(button, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
            rows.append({"name": button.objectName(), "moved": zm._find_well(panel.state(), well_id)["chain"] != before,
                         "kept_focus": QApplication.focusWidget() is button})
    finally:
        _active(None)
    return rows
