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
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
