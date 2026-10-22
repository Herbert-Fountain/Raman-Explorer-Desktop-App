"""What the Open picker (or Open Recent) was pointed at: an experiment FOLDER, or a session BUNDLE.

OPERATOR REPORT 2026-10-10 (Herb): "When I open the app and click File and then Open Experiment I can not
find Well A1 40x 10_2_26. Is this because this is not considered an experiment?" It was not: he had
``data/targeting/sessions/Well A1 Bright Field 40x 10_2_26.zip``, one standalone session bundle of 1.03 GB,
and the entry asked for an existing DIRECTORY — a picker that cannot show a file, whatever it is called.

OPERATOR REPORT 2026-10-19 (Herb): "I want to be able to select one folder and the data is loaded. I do not
want to have to go into one folder and select a sub folder to load the data." The Open picker is now the
app's own (:mod:`raman.app.open_picker`) and returns the experiment folder itself. This module is its pure
half, shared with Open Recent: decide, from what the path IS, which of the two was picked, or refuse it with
a sentence naming what it was.

**By content, never by name.** An experiment is a folder holding ``experiment.json`` — so a Windows copy
``X.rexp - Copy`` is one, and a ``.part`` folder (a Save As that never finished publishing) is not — and
anything at or below an experiment opens that experiment. A session is a zip with ``manifest.json`` at its
root: Herb's ``… attempt 2.rexp.zip`` is a session, a zipped experiment is refused ("extract it first"), and
so is any other zip. A zip's member list is read only when this is called, never while a folder is listed.

**Reachability.** A drive or share that is not connected is a different fact from a folder that is gone:
Open Recent keeps the first and offers to forget the second. :func:`reachability` tells them apart; the
caller runs it off the GUI thread for a network path, because one ``os.path.exists`` on an unreachable share
took 21 s here (measured 2026-10-19).
"""
from __future__ import annotations

import os
import re
import zipfile

from raman.session.experiment_store import INDEX_NAME, PARTIAL_SUFFIX
from raman.session.plate_layout import WELL_ID_PATTERN

#: The two kinds of thing the entry opens.
EXPERIMENT, SESSION = "experiment", "session"
#: The suffix a session bundle has. Herb also has ``… attempt 2.rexp.zip`` — a bundle with the experiment
#: suffix typed into its NAME — which is why the decision is made on what the path HOLDS, never on its name.
SESSION_SUFFIX = ".zip"
#: The member that makes a zip a session bundle (``session_io`` reads it first and refuses without it).
SESSION_MANIFEST = "manifest.json"


def is_experiment_dir(path) -> bool:
    """True for a folder holding the experiment index, unless it is a ``.part`` staging folder."""
    p = str(path or "")
    if not p or p.rstrip("\\/").lower().endswith(PARTIAL_SUFFIX):
        return False
    return os.path.isfile(os.path.join(p, INDEX_NAME))


def enclosing_experiment(path) -> str | None:
    """The nearest experiment folder at or above ``path`` (absolute), or None. Stops at the root — a UNC
    root's ``dirname`` is itself, so the walk ends where the parent no longer changes."""
    p = os.path.abspath(str(path or "")) if path else ""
    while p:
        if os.path.isdir(p) and is_experiment_dir(p):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent
    return None


#: A well's own bundle (``wells/A1.zip`` … ``wells/H12.zip``, any id a grid can name — see
#: raman.session.plate_layout) or a slide's (``slides/cap_<16 hex>.zip``), relative to its experiment folder.
#: Case-blind, as Windows paths are.
_OWN_BUNDLE = re.compile(rf"^(wells/{WELL_ID_PATTERN}|slides/cap_[0-9a-f]{{16}})\.zip$", re.IGNORECASE)


def is_experiments_own_bundle(experiment, path) -> bool:
    """True when ``path`` is one of ``experiment``'s own bundles — a well's slot or a slide's session — rather
    than some other file that happens to sit inside its folder. Path arithmetic only."""
    try:
        rel = os.path.relpath(os.path.abspath(str(path)), os.path.abspath(str(experiment)))
    except ValueError:                              # another drive
        return False
    return bool(_OWN_BUNDLE.match(rel.replace("\\", "/")))


def _zip_members(path) -> list[str] | None:
    try:
        with zipfile.ZipFile(path) as z:
            return z.namelist()
    except (OSError, zipfile.BadZipFile):
        return None


def classify(path) -> tuple[str, str]:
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
    name = os.path.basename(full.rstrip("\\/")) or full
    outer = enclosing_experiment(full)
    if outer:
        # A session file saved INSIDE an experiment that is not one of its own bundles — a Ctrl+Shift+S fork,
        # whose save dialog starts in the open well's folder — is the session it is (final review,
        # 2026-10-20); anything else inside the folder stands for the experiment.
        if (os.path.isfile(full) and name.lower().endswith(SESSION_SUFFIX)
                and not is_experiments_own_bundle(outer, full)):
            members = _zip_members(full)
            if members and SESSION_MANIFEST in members:
                return SESSION, full
        return EXPERIMENT, outer
    if os.path.isdir(full):
        raise ValueError(f"{name} is a folder, but not an experiment.")
    if name.lower().endswith(SESSION_SUFFIX):
        members = _zip_members(full)
        if members and SESSION_MANIFEST in members:
            return SESSION, full
        if members and any(m.rstrip("/").rsplit("/", 1)[-1] == INDEX_NAME for m in members):
            raise ValueError(f"{name} is a zipped experiment. Extract it first, then open the folder.")
        raise ValueError(f"{name} is not a session file (it has no {SESSION_MANIFEST}).")
    raise ValueError(f"{name} is neither an experiment nor a session.")


#: The name the File handler has always called. Same rules.
resolve = classify


def is_network(path) -> bool:
    """True for a UNC path, or (Windows) a path on a mapped network drive. False when it cannot tell."""
    p = str(path or "")
    if p.startswith(("\\\\", "//")):
        return True
    if os.name != "nt":
        return False
    drive = os.path.splitdrive(os.path.abspath(p))[0]
    if not drive:
        return False
    try:
        import ctypes
        return int(ctypes.windll.kernel32.GetDriveTypeW(drive + "\\")) == 4      # DRIVE_REMOTE
    except Exception:
        return False


def root_of(path) -> str:
    """The drive (``C:\\``) or share (``\\\\server\\share\\``) a path lives on; ``/`` off Windows."""
    drive = os.path.splitdrive(os.path.abspath(str(path or "")))[0]
    return (drive + os.sep) if drive else os.sep


def reachability(path) -> str:
    """``"ok"`` when the path is there, ``"not-connected"`` when its drive or share is not, ``"gone"``
    when the drive is there and the path is not. Touches the disk: run it off the GUI thread for a
    network path (:func:`is_network`)."""
    if os.path.exists(str(path or "")):
        return "ok"
    return "gone" if os.path.exists(root_of(path)) else "not-connected"
