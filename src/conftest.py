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
    if not hasattr(os, "startfile"):          # POSIX has no startfile; nothing to silence
        yield
        return
    mp = pytest.MonkeyPatch()
    mp.setattr(os, "startfile", lambda *a, **k: None)
    try:
        yield
    finally:
        mp.undo()
