"""Qt signals holder for the background embedding-precompute worker.

Extracted VERBATIM (Track B / B2.2) from napari_explorer.main(), where it was the main-local class
``_EmbedPrecomputeSignals``. Kept OUT of embed_precompute.py on purpose — that module is deliberately
Qt-free (pure, unit-tested compute); this is the thin Qt boundary. main() imports it as
``from embed_signals import _EmbedPrecomputeSignals``. The class name is kept byte-identical (Track B2.1
lesson); as a non-widget QObject it is absent from every a11y-tree golden, so this move defers the golden.
"""
from qtpy.QtCore import QObject as _EmbQObject, Signal as _EmbSignal


class _EmbedPrecomputeSignals(_EmbQObject):
    done = _EmbSignal(str)          # method name just written to the cache
