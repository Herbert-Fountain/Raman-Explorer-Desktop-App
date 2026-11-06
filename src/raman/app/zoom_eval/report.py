"""report.py — what a step's evaluation found, on one page to read beside its pictures.

Herb has caught green tests over an unusable feature before, so this page has rules a harness cannot talk its way
past (design section 9.2, Evaluation runner). A harness's output is only trusted after its self-test passes, so a line
with a failed self-test can never say PASS. Each line says whether it was measured or not run. A step where something
could not run did not pass, and a report with nothing on it is not a clean one. What a later delivery brings is another
matter from a file that is missing: :data:`NOT_BUILT` says so in words, and is counted neither as a pass nor against the step.
No Qt.

:meth:`Report.real_recovery_left` is the check before a merge. A copy in Herb's own recovery folder is what his first look at the merged
tab would offer him, and a run's tripwire sees only what that run changed, so one written before it began goes unseen.
"""
from __future__ import annotations

import json
import os
import time

PASS = "PASS"
FAIL = "FAIL"
NOT_RUN = "NOT RUN"
NOT_BUILT = "NOT RUN, NOT BUILT YET"
_FAILED_SELFTEST = "FAIL (self-test)"


def real_recovery_files(home=None) -> list:
    """A sentence for each file under the real ``~/.raman_cell_explorer/zoom_recovery``: when it was written, and for a copy of a figure,
    what it holds. Read only, and from the real folder whatever a run's environment points the app at. Nothing there is nothing."""
    folder = os.path.join(home or os.path.expanduser("~"), ".raman_cell_explorer", "zoom_recovery")
    said = []
    for root, _folders, names in sorted(os.walk(folder)):
        for name in sorted(names):
            path = os.path.join(root, name)
            when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path)))
            said.append(f"{path}, written {when}{_what_a_copy_holds(path)}")
    return said


def _what_a_copy_holds(path) -> str:
    """Its wells and files, or nothing for what is no figure: a line to act on need not read every file perfectly."""
    try:
        with open(path, encoding="utf-8") as fh:
            wells = json.load(fh)["state"]["wells"]
        return ": " + "; ".join(f"{well['label']}: " + ", ".join(c["file"]["path"] for c in well["channels"]) for well in wells)
    except (OSError, ValueError, KeyError, TypeError):
        return ""


class Report:
    """One step's report: ``.add`` a line per harness, ``.herb`` what only Herb can judge, then ``.write``."""

    def __init__(self, step: str, out_dir: str):
        self.step = step
        self.out_dir = out_dir
        self._lines: list[dict] = []
        self._herb: list[str] = []
        self._top: list[str] = []
        self._sections: list[tuple] = []

    def add(self, name: str, status: str, numbers: dict | None = None, pictures=(), selftest=None) -> str:
        """Record one harness's result. ``selftest`` is True, False, or None if it has none. Returns what the line says.

        Anything else is refused. A harness gives its self-test back as a dict with ``ok`` in it, and a dict with
        anything in it is true whatever it says, so the caller has to pass ``result["ok"]``. Tested for truth, not
        ``is False``: a harness's own check is often a numpy bool, and ``np.False_ is False`` is not true."""
        if status not in (PASS, FAIL, NOT_RUN, NOT_BUILT):
            raise ValueError(f"a line's status is {PASS!r}, {FAIL!r}, {NOT_RUN!r} or {NOT_BUILT!r}, not {status!r}")
        if selftest not in (None, True, False):
            raise TypeError(f"a line's selftest is True, False or None, not {selftest!r}")
        failed_selftest = selftest is not None and not selftest
        shown = _FAILED_SELFTEST if failed_selftest else status
        self._lines.append({"name": name, "shown": shown, "measured": status not in (NOT_RUN, NOT_BUILT), "numbers": numbers or {},
                            "pictures": list(map(str, pictures)),
                            "selftest": "no self-test" if selftest is None
                                        else "self-test failed" if failed_selftest else "self-test passed"})
        return shown

    def above_the_lines(self, line: str) -> None:
        """Words that go above the lines, for what the whole page has to be read with."""
        self._top.append(line)

    def section(self, title: str, lines) -> None:
        """A section of its own after the lines, as it stands."""
        self._sections.append((title, list(lines)))

    def herb(self, item: str) -> None:
        """Something for Herb to look at: what only he can judge (design section 9.4)."""
        self._herb.append(item)

    def real_recovery_left(self, home=None) -> int:
        """Before a merge: anything in Herb's own recovery folder goes under For Herb, to go on his word. Returns how many."""
        found = real_recovery_files(home)
        for line in found:
            self.herb(f"In Your Real Recovery Folder, And Offered At Your First Look At The Tab If It Is A Copy: {line}")
        return len(found)

    def _counts(self) -> tuple:
        """``(failed, not run, passed, not built)``."""
        shown = [line["shown"] for line in self._lines]
        return (sum(s not in (PASS, NOT_RUN, NOT_BUILT) for s in shown), shown.count(NOT_RUN), shown.count(PASS), shown.count(NOT_BUILT))

    def _verdict(self) -> str:
        """The worst line, with the counts. Nothing on the page that ran is nothing run."""
        failed, not_run, passed, not_built = self._counts()
        word = FAIL if failed else NOT_RUN if not_run else PASS if passed else "NOTHING RUN"
        waiting = f", {not_built} not built yet and not counted as passed" if not_built else ""
        return f"Overall: {word} ({failed} failed, {not_run} not run, {passed} passed{waiting})"

    def exit_code(self) -> int:
        """The verdict as a process says it, as ``gui_flows.report`` does: 1 for a failure or nothing run, 2 for what could not run, and 0 for the rest."""
        failed, not_run, passed, _not_built = self._counts()
        return 1 if failed or not (passed or not_run) else 2 if not_run else 0

    def _picture(self, path: str) -> str:
        """A Markdown image. Angle brackets, because the repo's own path holds spaces and an ampersand."""
        try:
            shown = os.path.relpath(path, self.out_dir)
        except ValueError:                    # on another drive
            shown = path
        missing = "" if os.path.exists(path) else " (missing)"
        return f"![{os.path.basename(path)}](<{shown.replace(os.sep, '/')}>){missing}"

    def write(self) -> str:
        """Write ``report.md`` in UTF-8, since a stain's name can hold anything. Returns its path."""
        page = [f"# {self.step}", "", self._verdict(), ""]
        for line in self._top:
            page += [line, ""]
        page += ["## Lines", ""]
        for line in self._lines:
            how = "measured" if line["measured"] else "not run"
            page.append(f"- **{line['shown']}** {line['name']}: {how}, {line['selftest']}.")
            if line["numbers"]:
                page.append("  - " + ", ".join(f"{key}={value}" for key, value in line["numbers"].items()))
            page.extend(f"  - {self._picture(path)}" for path in line["pictures"])
        for title, lines in self._sections:
            page += ["", f"## {title}", "", *lines]
        if self._herb:
            page += ["", "## For Herb", ""] + [f"- {item}" for item in self._herb]
        os.makedirs(self.out_dir, exist_ok=True)
        path = os.path.join(self.out_dir, "report.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(page) + "\n")
        return path
