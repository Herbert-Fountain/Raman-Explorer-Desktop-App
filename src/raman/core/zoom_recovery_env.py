"""zoom_recovery_env.py — the one name for the variable that says where Zoom Figure keeps its recovery copies.

Down here because two layers need it: :mod:`raman.app.gui_env` points a harness run at its own folder, and
:mod:`raman.session.zoom_project` writes there, and the session layer does not import the app. It holds nothing else, so
gui_env can still load before napari and before Qt.
"""
from __future__ import annotations

#: Names the folder the Zoom Figure tab keeps its recovery files in, for a run that must not write the real one.
RECOVERY_ENV = "RAMAN_ZOOM_RECOVERY_DIR"
