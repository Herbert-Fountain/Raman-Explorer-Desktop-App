"""File ▸ Open Recent's list: the last experiments Herb opened or made, newest first (2026-10-19).

Per user and outside every experiment: ``~/.raman_cell_explorer/recent.json`` (the app's existing per-user
folder — the nucleus model cache lives beside it), overridden by ``RAMAN_RECENT_FILE`` for tests and the
real-app harness. Never inside a ``.rexp``: an experiment is copied to other PCs and shared with labmates,
and must not carry one person's history.

Qt-free, and the menu never touches the disk to draw it: labels come from the stored paths alone, and only a
click checks whether the folder is still there (:mod:`raman.app.open_target`).

Every write reads what is on disk, merges, caps and replaces the file through a uniquely named temp file in
the same folder, so two app windows taking turns keep each other's entries and a half-written file is never
read. A missing or malformed file reads as empty.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile
from pathlib import Path

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("raman.app")

#: How many experiments Open Recent lists.
MAX_RECENT = 8
#: Environment variable that points the store somewhere else (tests, the GUI harness).
ENV_VAR = "RAMAN_RECENT_FILE"


def store_path() -> str:
    """Where the list lives: ``$RAMAN_RECENT_FILE`` if set, else ``~/.raman_cell_explorer/recent.json``."""
    override = os.environ.get(ENV_VAR)
    if override:
        return override
    return str(Path.home() / ".raman_cell_explorer" / "recent.json")


def key(path) -> str:
    """The one spelling a folder is compared by: absolute, normalised, case-folded where the OS folds."""
    return os.path.normcase(os.path.abspath(str(path or "")))


def _read() -> dict:
    try:
        with open(store_path(), encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {"experiments": [], "last_folder": ""}
    except Exception:
        _logger.debug("the recent-experiments list could not be read; starting it empty", exc_info=True)
        return {"experiments": [], "last_folder": ""}
    if not isinstance(data, dict):
        return {"experiments": [], "last_folder": ""}
    rows = [r for r in (data.get("experiments") or []) if isinstance(r, dict) and r.get("path")]
    return {"experiments": rows, "last_folder": str(data.get("last_folder") or "")}


def _write(data: dict) -> None:
    dest = store_path()
    folder = os.path.dirname(dest) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".recent-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _update(change) -> None:
    """Read what is on disk, apply ``change(rows)`` to the experiment rows, cap, and write it back."""
    data = _read()
    rows = change(list(data["experiments"]))
    seen, kept = set(), []
    for r in rows:
        k = key(r["path"])
        if k not in seen:
            seen.add(k)
            kept.append(r)
    data["experiments"] = kept[:MAX_RECENT]
    try:
        _write(data)
    except OSError:
        _logger.warning("could not save the recent-experiments list to %s", store_path(), exc_info=True)


def entries() -> list[str]:
    """The listed experiment folders, newest first."""
    return [str(r["path"]) for r in _read()["experiments"]]


def record(path) -> None:
    """Put ``path`` at the top (moving it if already listed)."""
    if not path:
        return
    full = os.path.abspath(str(path).rstrip("\\/") or str(path))
    row = {"path": full, "opened_at": _dt.datetime.now().isoformat(timespec="seconds")}
    _update(lambda rows: [row] + [r for r in rows if key(r["path"]) != key(full)])


def remove(path) -> None:
    """Forget ``path``."""
    k = key(str(path or "").rstrip("\\/"))
    _update(lambda rows: [r for r in rows if key(r["path"]) != k])


def clear() -> None:
    """Forget every experiment (the last folder is kept)."""
    _update(lambda _rows: [])


def last_folder() -> str:
    """The folder the Open picker last opened something from, or ``""``."""
    return _read()["last_folder"]


def set_last_folder(folder) -> None:
    data = _read()
    data["last_folder"] = os.path.abspath(str(folder)) if folder else ""
    try:
        _write(data)
    except OSError:
        _logger.warning("could not save the last Open folder to %s", store_path(), exc_info=True)


def menu_labels(paths) -> list[str]:
    """Menu text for each path: ``&<n> <folder name>``, with ``&`` in the name doubled so Qt shows it
    rather than reading it as a shortcut marker (every real path here contains one), and the parent
    folder's name appended when two entries share a name."""
    names = [os.path.basename(str(p).rstrip("\\/")) for p in paths]
    clash = {n for n in names if names.count(n) > 1}
    out = []
    for i, (p, n) in enumerate(zip(paths, names), start=1):
        text = n
        if n in clash:
            text = f"{n} — {os.path.basename(os.path.dirname(str(p).rstrip(chr(92) + '/')))}"
        out.append(f"&{i} {text.replace('&', '&&')}")
    return out
