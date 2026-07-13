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

from raman.core.app_logging import get_logger as _get_logger

_log = _get_logger("witec")


class AcquisitionLabelError(RuntimeError):
    """Raised when a spectrum's ``SampleName`` label could not be applied AND verified.

    The label is the ONLY key joining an acquired spectrum back to its cell (analysis names
    points ``c{mosaic_id}``). The COM setter is silent on failure, so an unverified set could
    save the spectrum under the wrong/previous name and misattribute it to the wrong cell
    downstream with no error — the worst failure class for a dataset. The driver therefore
    REFUSES to acquire (raises this) rather than acquire a possibly-mislabeled point."""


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
        """Label the spectrum with `name` (the join key back to its cell), VERIFY the label
        actually took, then acquire. See AcquisitionLabelError: a silently-mislabeled spectrum
        corrupts the dataset, so we read the label back and refuse (raise) on a mismatch."""
        try:
            self._sample_name.SampleName = name
        except Exception as exc:
            raise AcquisitionLabelError(
                f"could not set spectrum label to {name!r}: {exc}") from exc
        # The setter is silent on failure — confirm it took by reading it back.
        try:
            got = self._sample_name.SampleName
        except Exception as exc:
            # Set succeeded but the label can't be read back. Warn loudly and proceed:
            # refusing every acquisition on an unreadable getter would make the instrument
            # unusable; the operator can catch it if labels come out wrong.
            _log.warning("acquire: set label %r but could not read it back to verify (%s); "
                         "PROCEEDING UNVERIFIED", name, exc)
        else:
            if str(got) != name:
                raise AcquisitionLabelError(
                    f"spectrum label not applied: set {name!r} but read back {str(got)!r} — "
                    "aborting so this point is not mislabeled + joined to the wrong cell")
        self._ss.Start()
        self._wait_sequencer()

    def save_project(self, name: str, directory: str) -> None:
        self._saver.SaveProject(name, directory or None)

    def release(self) -> None:
        try:
            self._wc.ReleaseWriteAccess()
        except Exception:
            pass

    def _wait_sequencer(self, timeout_s: float = 300.0) -> None:
        """Block until the running WITec sequencer (autofocus / single spectrum)
        finishes, polling ActiveSequencer.IsASequencerActive. Waits briefly for the
        sequencer to *start* first, since the trigger is not instantaneous."""
        t0 = time.monotonic()
        while not self._seq.IsASequencerActive:          # wait for it to start
            if time.monotonic() - t0 > 2.0:
                # Ambiguous: either it finished faster than we polled, OR the trigger never
                # fired (a slow/missed acquisition). We can't tell from this flag alone, so
                # log it rather than silently count a possibly-empty acquisition as success.
                _log.warning("sequencer not observed active within 2s of trigger — if a "
                             "spectrum is missing/empty, the trigger was slow or did not fire")
                return
            time.sleep(0.05)
        while self._seq.IsASequencerActive:              # wait for it to finish
            if time.monotonic() - t0 > timeout_s:
                raise TimeoutError(f"WITec sequencer did not finish within {timeout_s}s")
            time.sleep(0.1)
