"""gui_env.py — keep a harness run off the operator's real setup, and check that it stayed off.

A harness boots the real app, and the real app writes to real places: napari rewrites its settings file when a
window closes, File ▸ Open Recent is a per-user list, crash logs land in the checkout, and an export opens an
Explorer window. :func:`isolate` points all of that at one run folder BEFORE napari is imported, and refuses to
start if it is too late for that or if ``raman`` is another tree's code. :func:`snapshot` and :func:`changes` are
the tripwire: a snapshot of :func:`profile_paths` before a run and one after, and any path named was touched.

Only the standard library at import, and one constant of ours that needs nothing else, since this has to load before
napari and before Qt.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path

from raman.core.zoom_recovery_env import RECOVERY_ENV

#: Under the system temp folder: a run's folder when the caller names none. Run output never goes in the repo.
_RUNS_FOLDER = "raman_zoom_eval"


def _napari_root() -> str:
    """napari's per-user folder, holding one ``<environment>/settings.yaml`` per Python prefix."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return os.path.join(base, "napari")


def _real_settings_path() -> str:
    """The file this interpreter's napari uses when ``NAPARI_CONFIG`` is not set.

    Spelled out from ``napari/utils/_appdirs.py`` rather than asked of napari, because asking imports napari and
    this runs first. test_gui_env checks it against napari's own answer in a child process."""
    prefix = os.path.realpath(sys.prefix)
    marker = f"{os.path.basename(prefix)}_{hashlib.sha1(prefix.encode()).hexdigest()}"
    return os.path.join(_napari_root(), marker, "settings.yaml")


def _is_under(path: str, root: str) -> bool:
    """``path`` is inside ``root``, compared by folder: ``C:\\tree2\\x`` is not under ``C:\\tree``."""
    path, root = (os.path.normcase(os.path.realpath(p)) for p in (path, root))
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:                        # two drives
        return False


def _git_head(folder: str) -> str:
    """The short commit of the tree holding ``folder``, or ``unknown`` where git cannot say."""
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=folder,
                                       stderr=subprocess.DEVNULL, timeout=10).decode().strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _git_toplevel(folder: str) -> str | None:
    """The root of the git tree holding ``folder``, ready to compare, or ``None`` where git cannot say."""
    try:
        top = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=folder,
                                      stderr=subprocess.DEVNULL, timeout=10).decode().strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return os.path.normcase(os.path.realpath(top))


def _in_working_tree(path: str, root: str) -> bool:
    """``path`` belongs to the tree worked in at ``root``. By folder alone a worktree passes from the main checkout,
    because every one sits inside it (``.claude\\worktrees``), so git has to agree too, wherever it can answer."""
    if not _is_under(path, root):
        return False
    theirs, ours = _git_toplevel(os.path.dirname(os.path.abspath(path))), _git_toplevel(root)
    return theirs is None or ours is None or theirs == ours


def isolate(*, run_dir: str | None = None, check_tree: bool = True) -> dict:
    """Point everything a harness run could write at ``run_dir``. Call it before anything imports napari.

    ``NAPARI_CONFIG`` gets a copy of this interpreter's real settings file, so the run starts from the same
    settings and only the copy can be rewritten. napari reads that variable once, at import
    (``napari/settings/_napari_settings.py``), so a later call would protect nothing and is refused. So is
    running ``raman`` from outside the working tree, by folder or by git tree, because then the run tests another
    tree's code.

    With no ``run_dir`` a new folder is made under ``%TEMP%\\raman_zoom_eval``. Returns the facts of the run, also
    printed as one line: ``prefix``, ``raman_file``, ``head``, ``napari_config``, ``recent_file``, ``recovery_dir``
    and ``log_dir``. Nothing has been changed when it raises.
    """
    if "napari" in sys.modules:
        raise RuntimeError("gui_env.isolate() must run before napari is imported: napari reads NAPARI_CONFIG "
                           "once, at import, so the real settings file is already in use")
    import raman
    if check_tree and not _in_working_tree(raman.__file__, os.getcwd()):
        raise RuntimeError(f"raman is {raman.__file__}, which is not under the working tree {os.getcwd()}: "
                           f"this run would exercise another tree's code")

    if run_dir is None:
        runs = os.path.join(tempfile.gettempdir(), _RUNS_FOLDER)
        os.makedirs(runs, exist_ok=True)
        run_dir = tempfile.mkdtemp(prefix=time.strftime("run_%Y%m%d_%H%M%S_"), dir=runs)
    run_dir = os.path.abspath(run_dir)
    os.makedirs(run_dir, exist_ok=True)

    napari_config = os.path.join(run_dir, "settings.yaml")
    real = _real_settings_path()
    if os.path.isfile(real):
        shutil.copyfile(real, napari_config)
    # NOT THE OPERATOR'S OPEN RECENT LIST. A flow opens and saves throwaway experiments; a file in the run folder
    # keeps them out of Herb's File ▸ Open Recent (src/conftest.py does the same for the test suite).
    recent_file = os.path.join(run_dir, "recent.json")
    recovery_dir = os.path.join(run_dir, "recovery")
    os.environ["NAPARI_CONFIG"] = napari_config
    os.environ["RAMAN_RECENT_FILE"] = recent_file
    os.environ[RECOVERY_ENV] = recovery_dir

    # Only after the variables above, so that an import here that ever reached napari would still be guarded.
    from raman.core import crash_logging
    from raman.targeting import targeting_common
    crash_logging._LOG_DIR_OVERRIDE = run_dir
    # NO FILE-MANAGER WINDOWS. After an export the app opens the point list's folder for the operator
    # (targeting_common._reveal_folder -> os.startfile). The Qt windows stay invisible here, but Explorer is
    # another program and its windows are real: on 2026-10-16 Herb came back to a desktop covered in Explorer
    # windows on emptied raman_flow_* temp folders. src/conftest.py has silenced this for the test suite all
    # along; a harness runs outside pytest, so it is silenced here too.
    targeting_common.REVEAL_DISABLED = True   # the selecting reveal (explorer /select), 2026-10-20
    if hasattr(os, "startfile"):
        os.startfile = lambda *a, **k: None

    facts = {"prefix": sys.prefix, "raman_file": raman.__file__,
             "head": _git_head(os.path.dirname(os.path.abspath(raman.__file__))),
             "napari_config": napari_config, "recent_file": recent_file,
             "recovery_dir": recovery_dir, "log_dir": run_dir}
    line = "gui_env: " + " | ".join(f"{k}={v}" for k, v in facts.items())
    # ASCII, because a console or pipe that cannot spell a path would otherwise end the run here, on a print.
    print(line.encode("ascii", "backslashreplace").decode("ascii"), flush=True)
    return facts


def _files_under(folder: str) -> list[str]:
    """Every file below ``folder``, at any depth, and none for a folder that is not there. ``os.walk`` passes over a
    folder it cannot list unless told otherwise, and a tripwire with a blind spot would read as all clear, so that
    raises, as a file that cannot be read does in :func:`snapshot`."""
    def unreadable(error: OSError) -> None:
        if not isinstance(error, FileNotFoundError):
            raise error
    return [os.path.join(parent, name) for parent, _folders, names in os.walk(folder, onerror=unreadable)
            for name in names]


def end_now(code: int) -> None:
    """End a harness's process here, with ``code``, and nothing run on the way out, for a process that has written what it has to say and has a window or a
    pool left up. ``os._exit`` is not that on Windows: it still goes through every DLL's detach, and with a ``QApplication`` alive that read an access violation on
    its way out, on 6 of 45 harness processes in one run, all 6 of them offscreen after an export, and once on the census's on the real platform. So
    a verdict was on disk and the exit code said the process had crashed. ``TerminateProcess`` runs no detach. Flush what is to be seen first. The app itself
    never comes here: it falls off the end of Python, 40 of 40 clean (``s22_real_close``)."""
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        kernel32.TerminateProcess(kernel32.GetCurrentProcess(), code)
    os._exit(code)


def profile_paths() -> list[str]:
    """The operator's files a run must leave alone: every napari ``settings.yaml``, and every file under
    ``~/.raman_cell_explorer``, which holds the Open Recent list, the model cache and the Zoom Figure recovery copies.

    Walked with ``scandir``, not ``glob``: the venv's own folder is ``.venv_<hash>``, and ``*`` skips a leading
    dot. ``recent.json`` is listed even when missing, so a snapshot sees it appear; a file that appears in a new
    folder is caught by taking a fresh list for the second snapshot. Hashing the 158 MB model takes a snapshot to
    0.06 s (measured), so no hash is skipped on a file whose size and time match."""
    root = _napari_root()
    folders = sorted(entry.path for entry in os.scandir(root) if entry.is_dir()) if os.path.isdir(root) else []
    settings = [os.path.join(folder, "settings.yaml") for folder in folders]
    ours = Path.home() / ".raman_cell_explorer"
    return [path for path in settings if os.path.isfile(path)] + sorted(
        {str(ours / "recent.json"), *_files_under(str(ours))})


def snapshot(paths: Iterable[str]) -> dict[str, tuple[int, int, str] | None]:
    """``{path: (size, mtime_ns, sha256)}``, or ``None`` for a path with no file. A folder, such as a ``.rexp``, comes
    in as the files under it. The time counts on its own: napari rewrites its settings whole on a window close, often
    with the same bytes."""
    found: dict[str, tuple[int, int, str] | None] = {}
    for given in map(str, paths):
        for path in _files_under(given) if os.path.isdir(given) else [given]:
            try:
                stat = os.stat(path)
                with open(path, "rb") as fh:
                    digest = hashlib.file_digest(fh, "sha256").hexdigest()
            except FileNotFoundError:
                found[path] = None
            else:
                found[path] = (stat.st_size, stat.st_mtime_ns, digest)
    return found


def changes(before: dict, after: dict) -> list[str]:
    """The paths that differ between two snapshots, sorted. A path in only one of them differs."""
    return sorted(path for path in {*before, *after} if before.get(path) != after.get(path))
