"""Pytest configuration shared across the whole test suite.

Centralizes the two things every test file otherwise repeats, so new tests don't have to:

1. **`src/` on `sys.path`.** This file lives in `src/`, next to the app modules, so inserting
   its own directory lets `from <module> import ...` resolve the sibling modules regardless of
   the invoking working directory. This replaces the per-file
   `sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))` boilerplate (~14 files);
   those lines remain harmless where present.

2. **A headless Qt platform.** `QT_QPA_PLATFORM=offscreen` is set BEFORE any Qt import so
   GUI-touching tests run without a display in CI/sandbox. `setdefault` respects an explicit
   override — e.g. run `QT_QPA_PLATFORM=windows QT_OPENGL=software pytest ...` locally to
   actually execute the napari-GL dock tests that otherwise skip.

3. **Synchronous background compute.** `RAMAN_SYNC_COMPUTE=1` makes `qt_worker.run_task` run its
   `fn` inline and fire callbacks directly (no daemon thread, no queued signal), so any test that
   triggers a background job is deterministic — no sleeping or racing. `qt_worker` reads this env
   at import. Tests that specifically exercise the async threaded path (`test_qt_worker`'s async
   cases, the GUI golden) turn it back OFF locally. Production never sets it.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("RAMAN_SYNC_COMPUTE", "1")
# File ▸ Open Recent's per-user list (raman.app.recent_experiments). ASSIGNED, not setdefault: a value in
# the shell must not let a test run write pytest temp folders into the operator's real list. Set here, at
# import, so subprocess tests inherit it too.
import tempfile  # noqa: E402
_RECENT_ROOT = tempfile.mkdtemp(prefix="raman-recent-")
os.environ["RAMAN_RECENT_FILE"] = os.path.join(_RECENT_ROOT, "recent.json")
# The same for napari's own settings file, which it reads at import and rewrites when a window closes, and for
# Zoom Figure's recovery files. Subprocess tests inherit these too.
os.environ["NAPARI_CONFIG"] = os.path.join(_RECENT_ROOT, "settings.yaml")
os.environ["RAMAN_ZOOM_RECOVERY_DIR"] = os.path.join(_RECENT_ROOT, "zoom_recovery")

import pytest  # noqa: E402  (after the env above, which must precede any Qt import)


@pytest.fixture(autouse=True, scope="session")
def _never_open_a_file_manager():
    """No test opens a real file-manager window.

    After writing a point list the app opens its folder (``targeting_common._reveal_folder`` →
    ``os.startfile``) so the operator sees the files at the bench. A test that drives the real export
    therefore popped a real Explorer window onto the desktop of whoever was at the machine — one per
    exporting test, onto pytest's own temp folders, during every run of the suite. No test needs a
    file manager, so ``os.startfile`` is a no-op for the whole session. A test that wants to assert the
    reveal happened monkeypatches ``os.startfile`` itself, which overrides this for that test only.
    """
    from raman.targeting import targeting_common as _tc
    mp = pytest.MonkeyPatch()
    # The selecting reveal (``explorer /select``, 2026-10-20) runs through subprocess, which is never stubbed
    # globally; its own switch keeps it closed for the whole session.
    mp.setattr(_tc, "REVEAL_DISABLED", True)
    if hasattr(os, "startfile"):              # POSIX has no startfile; nothing more to silence
        mp.setattr(os, "startfile", lambda *a, **k: None)
    try:
        yield
    finally:
        mp.undo()


@pytest.fixture(autouse=True, scope="session")
def _never_put_the_image_layout_question():
    """No test is ever ASKED what the image is — the question is answered, or it is refused, never shown.

    "Is this one already-cropped well or a slide holding several coverslips?" is a REAL modal dialog put
    from the bright-field load (``raman.session.image_layout``, the 2026-09-28 build). A test that loads a
    bright field with an experiment open therefore opened a modal with nobody to answer it and the nested
    event loop never returned: ``test_opening_a_slide_cut_well.py::
    test_add_tiff_file_leaves_no_band_plan_from_the_image_before`` hung the whole suite there — measured
    on two trees, so it is the question and not any one change. A HANG READS AS PROGRESS, which is why it
    survived a review.

    ``ASK_DISABLED`` is the module's own documented escape hatch for "a script that must never be asked",
    and a pytest run is exactly that. The question then comes back
    :data:`~raman.session.image_layout.UNANSWERED` — "it was put and could not be answered" — so the app
    refuses to file rather than guessing, which is the behaviour the build specifies for a headless run.
    A test that wants the dialog drives it through ``gui_flows.ModalDriver`` (which replaces the class's
    blocking ``exec`` and never consults this flag) or sets the flag False for itself.

    The same holds for the OFFER to create an experiment (2026-10-02, ``raman.app.work_in_an_experiment``),
    put on a well click or the first save of an image with no experiment open: disabled, it answers the way
    the app behaved before it existed (a well click is declined, a save goes standalone), so no test that
    presses the floppy with no experiment open sits on a modal.
    """
    from raman.app import image_layout_dialog
    from raman.app import work_in_an_experiment
    mp = pytest.MonkeyPatch()
    mp.setattr(image_layout_dialog, "ASK_DISABLED", True)
    mp.setattr(work_in_an_experiment, "ASK_DISABLED", True)
    try:
        yield
    finally:
        mp.undo()


@pytest.fixture(autouse=True)
def _own_recent_list(monkeypatch, request):
    """Each test gets its OWN File ▸ Open Recent store, so what one test opened is never where the next
    test's Open picker starts. One file per test id, under the session's temp folder (no tmp_path, so this
    costs no folder per test)."""
    import hashlib
    name = hashlib.sha1(request.node.nodeid.encode("utf-8")).hexdigest()[:16] + ".json"
    monkeypatch.setenv("RAMAN_RECENT_FILE", os.path.join(_RECENT_ROOT, name))


class UnexpectedFileDialog(AssertionError):
    """A test reached a REAL file dialog — see :func:`_never_block_on_a_file_dialog`."""


@pytest.fixture(autouse=True, scope="session")
def _never_block_on_a_file_dialog():
    """No test ever sits on a real file dialog: reaching one FAILS the test at once, naming it.

    ``QFileDialog.getSaveFileName`` and friends are modal and run a nested event loop, so a test that reached
    one with nobody to answer never returned — and a hang reads as progress. On 2026-10-02 the full suite ran
    past its 60-minute limit twice: ``_save_session`` (correctly) asks for a new name when the session's file
    holds ANOTHER image, and tests that set ``session_path`` by hand without ``_session_bf_path`` (which a real
    open or save always sets with it) looked exactly like that case. A test that means to answer a file
    dialog monkeypatches ``dialogs.get_save_file`` / ``get_open_file`` (or the QFileDialog method itself), which
    overrides this for that test only.
    """
    from qtpy.QtWidgets import QFileDialog

    def _refuse(name):
        def _raise(*_a, **_k):
            raise UnexpectedFileDialog(
                f"QFileDialog.{name} was opened in a test with nobody to answer it (it would hang the suite). "
                f"Monkeypatch raman.app.dialogs.get_save_file / get_open_file for this test, or set up the "
                f"state a real run has (e.g. _session_bf_path with session_path).")
        return _raise
    mp = pytest.MonkeyPatch()
    for name in ("getSaveFileName", "getOpenFileName", "getOpenFileNames", "getExistingDirectory"):
        mp.setattr(QFileDialog, name, staticmethod(_refuse(name)))
    # The app's own Open window (2026-10-19) is a dialog INSTANCE, which the statics above cannot catch:
    # refused on its class, so ModalDriver (which saves and restores the class's own entries) still drives it.
    from raman.app import open_picker

    def _refuse_picker(*_a, **_k):
        raise UnexpectedFileDialog(
            "the Open picker was opened in a test with nobody to answer it (it would hang the suite). "
            "Monkeypatch raman.app.dialogs.get_experiment_or_session, or drive it with ModalDriver.")
    for name in ("exec", "exec_"):
        mp.setattr(open_picker.dialog_class(), name, _refuse_picker)
    try:
        yield
    finally:
        mp.undo()


class UnexpectedDialog(AssertionError):
    """A test reached a REAL color or input dialog — see :func:`_never_block_on_a_color_or_input_dialog`."""


@pytest.fixture(autouse=True, scope="session")
def _never_block_on_a_color_or_input_dialog():
    """The file dialogs' rule for ``QColorDialog.getColor`` and the ``QInputDialog`` statics: reaching one FAILS
    the test at once, naming it, because each runs a nested event loop and with nobody to answer it never returns.
    A test that means to answer one monkeypatches that static, which overrides this for that test only.
    """
    from qtpy.QtWidgets import QColorDialog, QInputDialog

    def _refuse(cls, name):
        def _raise(*_a, **_k):
            raise UnexpectedDialog(
                f"{cls.__name__}.{name} was opened in a test with nobody to answer it (it would hang the suite). "
                f"Monkeypatch {cls.__name__}.{name} for this test.")
        return _raise
    mp = pytest.MonkeyPatch()
    mp.setattr(QColorDialog, "getColor", staticmethod(_refuse(QColorDialog, "getColor")))
    for name in ("getText", "getMultiLineText", "getItem", "getInt", "getDouble"):
        mp.setattr(QInputDialog, name, staticmethod(_refuse(QInputDialog, name)))
    try:
        yield
    finally:
        mp.undo()


_IN_CI = os.environ.get("CI", "").lower() == "true"
_FINISHED_SESSION = []      # the session, once pytest has reported it (read by the fast exit below)


def pytest_sessionfinish(session, exitstatus):
    _FINISHED_SESSION[:] = [session]


def _end_process_now(status):
    """End this process at once with ``status``, running no more code of any kind.

    On Linux ``os._exit`` is the ``_exit`` system call and is enough. On Windows it is not: the C runtime's ``_exit``
    calls ``ExitProcess``, which still runs every loaded DLL's shutdown code (Qt's, PySide6's, torch's static
    destructors) over the live widgets. On the full suite that crashed the process after all 7,437 tests had passed
    (Git Bash: "Segmentation fault", exit 139), which would turn a green Windows job red. ``TerminateProcess`` runs no
    DLL code.
    """
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.TerminateProcess(k32.GetCurrentProcess(), status)
    os._exit(status)


@pytest.hookimpl(trylast=True)
def pytest_unconfigure(config):
    """On CI, the process ends as soon as pytest has reported: interpreter shutdown is skipped.

    Every GitHub job printed its summary and then sat 8-15 minutes before the step ended (2026-10-29: ubuntu 3.12
    15 min, ubuntu 3.14 8, Windows 9), which left the Windows job 8 minutes inside the 75-minute limit. Measured on
    the full suite with CI's own command and a probe timing each exit stage: at the summary 51,008 top-level Qt
    widgets and 5.3 M Python objects were still alive (windows that tests build and never close, kept alive by the
    lambdas their signals hold in C++); the atexit stage then took 3 min, every thread dump in C with no Python
    frame (PySide6's own shutdown hook deleting every live Qt object, then the QApplication), and finalization
    1.5 min more. 4 min 39 s locally in all.

    Nothing on CI reads anything after the summary (no coverage, no report files, a throw-away runner), so the
    process is ended there (:func:`_end_process_now`) with the session's own exit status, and a failing suite still
    fails. Local runs keep the normal exit: the session scratch and pytest's temp-folder lock are cleaned up by their
    atexit hooks. The leaked windows themselves are the root cause and a separate fix.
    """
    if not (_IN_CI and _FINISHED_SESSION):
        return
    status = int(_FINISHED_SESSION[0].exitstatus)
    for stream in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__):
        try:
            stream.flush()
        except Exception:  # noqa: BLE001 — a closed or detached stream must not stop the exit
            pass
    _end_process_now(status)
