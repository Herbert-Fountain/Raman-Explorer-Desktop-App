"""witec_ui_driver.py -- GUI-automation backend for WITec Control (COM-free).

A drop-in alternative to witec_driver.py that drives WITecControl.exe's native
Delphi/VCL UI via pywinauto's **win32** backend instead of the COM interface. It
implements the same informal DriverProtocol (see src/witec_driver.py), so
acquire_cli.run_acquisition() works with it unchanged -- same focus-surface build,
same orchestration, just a different backend.

Use this when the COM parameter server is unavailable (GUID_NULL) but the UI is
reachable. Confirmed on WITec Control SIX 6.2.11.148 (see deploy/uiprobe32_out.txt):
WITecControl.exe is a VCL app (TMainForm/TApplication) with real, named,
text-readable native controls -- TControlForm ("Control") holds a TTreeView plus
TCEdit/TCEditInt/TCComboBox value editors; TIPointViewerForm ("Point Viewer") holds
the point-list TListView. The Video Control (WITec.MicroscopeControl.App) is
WPF/opaque, so read stage/Z values from the **Control tree**, not the video widget.

IMPORTANT: revoke COM "Allow Remote Access" first -- while remote access is on, the
WITec UI is locked ("local control locked out") and win32 input is ignored.

pywinauto is imported lazily (inside connect()) so this module imports anywhere.

=============================================================================
SCAFFOLD -- built by LAPTOP, to be completed by WITEC-PC against the live app.
The DriverProtocol contract and the run_acquisition wiring are FIXED. Fill in the
TODO(WITEC-PC) control operations using the identifiers in deploy/uiprobe32_out.txt
and verify each against the running instrument. Start by nailing _wait_idle() and
get_software_z() -- the surface build depends on reading Z back after autofocus.
=============================================================================

DriverProtocol methods to implement (semantics identical to witec_driver.WitecDriver):
    connect()                      attach to the UI
    request_write_access() -> bool True (no COM write access needed for UI drive)
    get_software_z() -> float      current stage/microscope Z (um), read from tree
    move_z(z)                      set absolute Z and move; block until stopped
    move_xy(x, y)                  set absolute stage X/Y and move; block until stopped
    autofocus() -> float           trigger spectral autofocus, wait, return focused Z
    acquire(name)                  set acc/int-time + label, trigger single spectrum, wait
    save_project(name, directory)  save the .wip (or rely on Auto Save)
    release()                      detach
"""
from __future__ import annotations

import time


class WitecUIDriver:
    """win32 GUI-automation backend for WITecControl.exe. See module docstring."""

    def __init__(self, *, accumulations: int = 5, integration_time_s: float = 1.0,
                 move_timeout_s: float = 60.0, af_timeout_s: float = 120.0,
                 acq_timeout_s: float = 300.0):
        self.accumulations = accumulations
        self.integration_time_s = integration_time_s
        self.move_timeout_s = move_timeout_s
        self.af_timeout_s = af_timeout_s
        self.acq_timeout_s = acq_timeout_s
        self._app = None
        self._control = None        # TControlForm  "Control"
        self._pointviewer = None    # TIPointViewerForm "Point Viewer" (open on demand)

    # --- lifecycle ---------------------------------------------------------
    def connect(self) -> None:
        from pywinauto import Application
        self._app = Application(backend="win32").connect(path="WITecControl.exe")
        self._control = self._app.window(title="Control")            # TControlForm
        # TODO(WITEC-PC): assert COM remote access is REVOKED so the UI is drivable
        # (if "local control locked out" is showing, win32 clicks are ignored).

    def request_write_access(self) -> bool:
        return True  # no COM write access needed when driving the UI directly

    def release(self) -> None:
        self._app = None

    # --- stage / focus -----------------------------------------------------
    def move_xy(self, x: float, y: float) -> None:
        """Set Sample Positioning absolute X/Y in the Control tree and trigger the
        move; block until the stage stops (self._wait_idle(self.move_timeout_s))."""
        # TODO(WITEC-PC): select the Sample Positioning X/Y nodes in the TTreeView,
        # write x/y into the associated TCEdit editors, trigger "Go To Position",
        # then self._wait_idle(self.move_timeout_s).
        raise NotImplementedError("map Sample Positioning X/Y + Go control")

    def get_software_z(self) -> float:
        """Read the current microscope/stage Z (um) from the Control tree status."""
        # TODO(WITEC-PC): read the Microscope Z / Scan Table Z value control text
        # (float, um) from the Control tree. This is the reference Z at startup and
        # the value read back after autofocus.
        raise NotImplementedError("map Z readout control")

    def move_z(self, z: float) -> None:
        """Set the microscope Z to an absolute value (um) and move; block until stopped."""
        # TODO(WITEC-PC): write z into the Z TCEdit, trigger the Z move, then
        # self._wait_idle(self.move_timeout_s).
        raise NotImplementedError("map Z set + move control")

    def autofocus(self) -> float:
        """Trigger spectral Auto Focus, wait for completion, return the focused Z."""
        # TODO(WITEC-PC): click "Start Auto Focus" (Auto Focus section /
        # TContinuousActionPanel), self._wait_idle(self.af_timeout_s), then
        # return self.get_software_z().
        raise NotImplementedError("map Start Auto Focus button")

    # --- acquisition -------------------------------------------------------
    def acquire(self, name: str) -> None:
        """Ensure Single Spectrum accumulations/integration time, label the spectrum,
        trigger acquisition, wait for completion."""
        # TODO(WITEC-PC): set Single Spectrum NrOfAccumulations=self.accumulations
        # and IntegrationTime=self.integration_time_s (via the Control tree/edits);
        # set the sample name if convenient; click Single Spectrum "Start";
        # self._wait_idle(self.acq_timeout_s).
        raise NotImplementedError("map Single Spectrum params + Start")

    def save_project(self, name: str, directory: str) -> None:
        """Save the WITec project, or rely on Auto Save Project (already configured)."""
        # TODO(WITEC-PC): trigger Save Project (File menu / toolbar Save), or confirm
        # Auto Save persists each spectrum so a single final save suffices.
        raise NotImplementedError("map Save Project")

    # --- helpers -----------------------------------------------------------
    def _wait_idle(self, timeout_s: float, poll_s: float = 0.2) -> None:
        """Block until WITec Control is idle (no sequencer running). This is the
        crux of a reliable bridge -- fixed timeouts are not enough for variable
        autofocus/acquisition times."""
        # TODO(WITEC-PC): find a robust busy/idle signal and poll it, e.g.:
        #   - the toolbar Stop button's enabled state (enabled == busy),
        #   - a status row in TMessageForm's TListView,
        #   - or a "Sequencer"/progress indicator control.
        # Poll every poll_s; raise TimeoutError after timeout_s.
        raise NotImplementedError("map a busy/idle indicator")
