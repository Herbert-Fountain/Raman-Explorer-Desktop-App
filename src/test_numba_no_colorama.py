"""Guard for the embed-precompute crash fix (logs/crash.log, 2026-07-05 17:53).

numba is imported lazily on the background UMAP ("embed-precompute") thread. numba's
error module chooses, AT IMPORT TIME, between a colorama-backed highlight scheme
(ColorShell.__init__ -> colorama.init() -> a ctypes Windows console call) and a no-op
scheme, based on the NUMBA_DISABLE_ERROR_MESSAGE_HIGHLIGHTING env var. The colorama path
firing on a worker thread during a cyclic-GC pass aborted the app with a Windows access
violation. napari_explorer must set that env var at import (before numba can load) so
numba uses NOPColorScheme and never touches colorama.

Run in a FRESH interpreter (subprocess) with the env var explicitly UNSET, so the test
truly verifies napari_explorer sets it — not an inherited/parent value or import order.
"""
import os
import subprocess
import sys


def test_app_import_forces_numba_nop_color_scheme():
    code = (
        "import raman.app.napari_explorer as napari_explorer\n"   # must set the env var at import
        "import os, numba.core.errors as e\n"
        "assert os.environ.get('NUMBA_DISABLE_ERROR_MESSAGE_HIGHLIGHTING'), 'env not set'\n"
        "assert type(e.termcolor()).__name__ == 'NOPColorScheme', type(e.termcolor()).__name__\n"
        "assert not hasattr(e, 'ColorShell'), 'colorama ColorShell path present'\n"
        "print('NUMBA_NOP_OK')\n"
    )
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env.pop("NUMBA_DISABLE_ERROR_MESSAGE_HIGHLIGHTING", None)   # prove the app sets it
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       cwd=os.path.dirname(os.path.abspath(__file__)), env=env,
                       timeout=600)
    assert "NUMBA_NOP_OK" in r.stdout, (r.stdout[-1500:] + "\n---STDERR---\n"
                                        + r.stderr[-2500:])
