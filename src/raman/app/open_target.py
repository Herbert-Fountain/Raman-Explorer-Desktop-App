"""What File ▸ Open Experiment or Session was pointed at: an experiment FOLDER, or a session BUNDLE.

OPERATOR REPORT 2026-10-10 (Herb): "When I open the app and click File and then Open Experiment I can not
find Well A1 40x 10_2_26. Is this because this is not considered an experiment?" It was not: he had
``data/targeting/sessions/Well A1 Bright Field 40x 10_2_26.zip``, one standalone session bundle of 1.03 GB,
and the entry asked for an existing DIRECTORY — a picker that cannot show a file, whatever it is called. The
only route into a loose bundle was Ctrl+Shift+O, whose icon was removed on 2026-07-28, so the app could
write a session it had no visible route to read back.

One entry now takes either, and this module is its pure half: decide, from the path alone, which of the two
the operator picked, or refuse it with a sentence naming what it was.

**Why the index and not the folder.** One Qt dialog cannot offer a folder and a file at the same time:
measured on PySide6 / Qt 6.11, ``FileMode.Directory`` with ``ShowDirsOnly(False)`` does list files and
``selectedFiles()`` does return them, but Qt DISABLES the Choose button while a file is selected, and
rewiring the button box around that left the dialog stuck. So the picker is an ordinary open-FILE dialog
filtered to ``experiment.json *.zip``: an experiment is chosen through the one file that identifies it, and
the answer here is its folder. A folder that still arrives (a caller with a path of its own, a future
picker) is resolved the same way.
"""
from __future__ import annotations

import os

from raman.session.experiment_store import INDEX_NAME

#: The two kinds of thing the entry opens.
EXPERIMENT, SESSION = "experiment", "session"
#: The suffix a session bundle has. Herb also has ``… attempt 2.rexp.zip`` — a bundle with the experiment
#: suffix typed into its NAME — which is why the decision is made on what the path IS, never on its name.
SESSION_SUFFIX = ".zip"


def resolve(path) -> tuple[str, str]:
    """``(EXPERIMENT, folder)`` or ``(SESSION, bundle)`` for what the operator picked.

    Raises ``FileNotFoundError`` when nothing is there (including nothing chosen) and ``ValueError``
    otherwise, each with one sentence for the operator that names what was picked. Never guesses: a folder
    without an index is not opened as an experiment, because the index is the display authority a plate is
    painted from (:mod:`raman.session.experiment_store`).
    """
    chosen = str(path or "")
    if not chosen or not os.path.exists(chosen):
        raise FileNotFoundError(f"{chosen or 'Nothing'} does not exist — it may have been moved or renamed.")
    full = os.path.abspath(chosen)
    name = os.path.basename(full)
    if os.path.isdir(full):
        if os.path.isfile(os.path.join(full, INDEX_NAME)):
            return EXPERIMENT, full
        raise ValueError(f"{name} is a folder, but it is not an experiment — it has no {INDEX_NAME}. "
                         f"Choose an experiment's {INDEX_NAME}, or a session file ({SESSION_SUFFIX}).")
    if name.lower() == INDEX_NAME.lower():
        return EXPERIMENT, os.path.dirname(full)
    if name.lower().endswith(SESSION_SUFFIX):
        return SESSION, full
    raise ValueError(f"{name} is neither an experiment nor a session. Choose an experiment's {INDEX_NAME}, "
                     f"or a session file ({SESSION_SUFFIX}).")
