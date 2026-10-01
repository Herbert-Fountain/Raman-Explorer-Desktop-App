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
    """
    from raman.app import image_layout_dialog
    mp = pytest.MonkeyPatch()
    mp.setattr(image_layout_dialog, "ASK_DISABLED", True)
    try:
        yield
    finally:
        mp.undo()
