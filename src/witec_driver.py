"""witec_driver.py -- thin SYNCHRONOUS wrapper over the WITec COM SDK (WITecSDK).

The ONLY module that imports WITecSDK, and it does so lazily (inside connect())
so this file imports fine on machines without the SDK. Presents a small sync
interface (DriverProtocol) so the orchestrator can run against a fake in tests.

Runs on the instrument PC with WITec Control open and COM Automation ->
Allow Remote Access enabled. Coordinates use the WITec Software/Sample frame
(the calibrated frame the point-list CSV is exported in).
"""
from __future__ import annotations

import time
from typing import Protocol, runtime_checkable
from asyncio import new_event_loop


@runtime_checkable
class DriverProtocol(Protocol):
    def connect(self) -> None: ...
    def request_write_access(self) -> bool: ...
    def get_software_z(self) -> float: ...
    def move_z(self, z: float) -> None: ...
    def move_xy(self, x: float, y: float) -> None: ...
    def autofocus(self) -> float: ...
    def acquire(self, name: str) -> None: ...
    def save_project(self, name: str, directory: str) -> None: ...
    def release(self) -> None: ...


class WitecDriver:
    """Concrete DriverProtocol backed by WITecSDK (WITec Control 6.1+)."""

    def __init__(self, *, accumulations: int = 5, integration_time_s: float = 1.0,
                 af_range_um: float = 100.0, af_center_um: float = 40.0,
                 af_min_int_s: float = 0.05, af_mask: str = "100;3600"):
        self.accumulations = accumulations
        self.integration_time_s = integration_time_s
        self.af_range_um = af_range_um
        self.af_center_um = af_center_um
        self.af_min_int_s = af_min_int_s
        self.af_mask = af_mask
        self._loop = new_event_loop()
        self._wc = self._xy = self._z = self._af = self._ss = self._saver = self._seq = None
        self._sample_name = None
        self._AutofocusSettings = None
        self._XYPosition = None

    def _run(self, coro):
        return self._loop.run_until_complete(coro)

    def connect(self) -> None:
        from WITecSDK import WITecControl
        from WITecSDK.Modules.HelperStructs import AutofocusSettings, XYPosition
        self._AutofocusSettings = AutofocusSettings
        self._XYPosition = XYPosition
        self._wc = WITecControl()
        self._xy = self._wc.XYAxes
        self._z = self._wc.ZAxis
        self._af = self._wc.SpectralAutofocus
        self._ss = self._wc.SingleSpectrum
        self._saver = self._wc.ProjectCreatorSaver
        self._seq = self._wc.ActiveSequencer
        self._sample_name = self._wc.SampleName
        self._ss.Initialize(self.accumulations, self.integration_time_s)

    def request_write_access(self) -> bool:
        return bool(self._wc.RequestWriteAccess())

    def get_software_z(self) -> float:
        return float(self._z.CurrentSoftwarePos)

    def move_z(self, z: float) -> None:
        self._run(self._z.AwaitMoveToSoftwarePos(float(z)))

    def move_xy(self, x: float, y: float) -> None:
        self._run(self._xy.AwaitMoveToSoftwarePos(self._XYPosition(float(x), float(y))))

    def autofocus(self) -> float:
        settings = self._AutofocusSettings(
            aMinimalIntegrationTime=self.af_min_int_s, aStepSizeMultiplier=1,
            aMaximumRange=self.af_range_um, aCenter=self.af_center_um, aMask=self.af_mask)
        self._af.PerformAutofocus(settings)
        self._wait_sequencer()
        return float(self._z.CurrentSoftwarePos)

    def acquire(self, name: str) -> None:
        # Label the spectrum. If SampleName's setter differs, adjust here (Task 3 Step 1).
        try:
            self._sample_name.SampleName = name
        except Exception:
            pass
        self._ss.Start()
        self._wait_sequencer()

    def save_project(self, name: str, directory: str) -> None:
        self._saver.SaveProject(name, directory or None)

    def release(self) -> None:
        try:
            self._wc.ReleaseWriteAccess()
        except Exception:
            pass

    def _active_sequencer_name(self) -> str:
        """Name of the running sequencer ('' when idle). Adjusted to the real
        ActiveSequencer accessor confirmed on the instrument (Task 3 Step 1)."""
        seq = self._seq
        for attr in ("ActiveSequencerName", "Name", "CurrentSequencerName"):
            if hasattr(seq, attr):
                return str(getattr(seq, attr) or "")
        for meth in ("GetActiveSequencerName", "GetName"):
            if hasattr(seq, meth):
                return str(getattr(seq, meth)() or "")
        return ""

    def _wait_sequencer(self, timeout_s: float = 300.0, poll_s: float = 0.2) -> None:
        t0 = time.monotonic()
        while True:
            if not self._active_sequencer_name():
                return
            if time.monotonic() - t0 > timeout_s:
                raise TimeoutError(f"sequencer did not finish within {timeout_s}s")
            time.sleep(poll_s)
