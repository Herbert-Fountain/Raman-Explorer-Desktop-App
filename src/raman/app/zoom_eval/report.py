"""report.py — what a step's evaluation found, on one page to read beside its pictures.

Herb has caught green tests over an unusable feature before, so this page has rules a harness cannot talk its way
past (design section 9.2, Evaluation runner). A harness's output is only trusted after its self-test passes, so a line
with a failed self-test can never say PASS. Each line says whether it was measured or not run. A step where something
could not run did not pass, and a report with nothing on it is not a clean one. No Qt.
"""
from __future__ import annotations

import os

PASS = "PASS"
FAIL = "FAIL"
NOT_RUN = "NOT RUN"
_FAILED_SELFTEST = "FAIL (self-test)"


class Report:
    """One step's report: ``.add`` a line per harness, ``.herb`` what only Herb can judge, then ``.write``."""

    def __init__(self, step: str, out_dir: str):
        self.step = step
        self.out_dir = out_dir
        self._lines: list[dict] = []
        self._herb: list[str] = []

    def add(self, name: str, status: str, numbers: dict | None = None, pictures=(), selftest=None) -> str:
        """Record one harness's result. ``selftest`` is True, False, or None if it has none. Returns what the line says.

        Anything else is refused. A harness gives its self-test back as a dict with ``ok`` in it, and a dict with
        anything in it is true whatever it says, so the caller has to pass ``result["ok"]``. Tested for truth, not
        ``is False``: a harness's own check is often a numpy bool, and ``np.False_ is False`` is not true."""
        if status not in (PASS, FAIL, NOT_RUN):
            raise ValueError(f"a line's status is {PASS!r}, {FAIL!r} or {NOT_RUN!r}, not {status!r}")
        if selftest not in (None, True, False):
            raise TypeError(f"a line's selftest is True, False or None, not {selftest!r}")
        failed_selftest = selftest is not None and not selftest
        shown = _FAILED_SELFTEST if failed_selftest else status
        self._lines.append({"name": name, "shown": shown, "measured": status != NOT_RUN, "numbers": numbers or {},
                            "pictures": list(map(str, pictures)),
                            "selftest": "no self-test" if selftest is None
                                        else "self-test failed" if failed_selftest else "self-test passed"})
        return shown

    def herb(self, item: str) -> None:
        """Something for Herb to look at: what only he can judge (design section 9.4)."""
        self._herb.append(item)

    def _verdict(self) -> str:
        """The worst line, with the counts. Nothing on the page is nothing run."""
        shown = [line["shown"] for line in self._lines]
        failed = sum(s != PASS and s != NOT_RUN for s in shown)
        not_run = shown.count(NOT_RUN)
        word = (FAIL if failed else NOT_RUN if not_run else PASS) if shown else "NOTHING RUN"
        return f"Overall: {word} ({failed} failed, {not_run} not run, {shown.count(PASS)} passed)"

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
        page = [f"# {self.step}", "", self._verdict(), "", "## Lines", ""]
        for line in self._lines:
            how = "measured" if line["measured"] else "not run"
            page.append(f"- **{line['shown']}** {line['name']}: {how}, {line['selftest']}.")
            if line["numbers"]:
                page.append("  - " + ", ".join(f"{key}={value}" for key, value in line["numbers"].items()))
            page.extend(f"  - {self._picture(path)}" for path in line["pictures"])
        if self._herb:
            page += ["", "## For Herb", ""] + [f"- {item}" for item in self._herb]
        os.makedirs(self.out_dir, exist_ok=True)
        path = os.path.join(self.out_dir, "report.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(page) + "\n")
        return path
