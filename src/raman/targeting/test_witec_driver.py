"""Tests for witec_driver.WitecDriver.acquire() — the data-integrity guard on the acquisition
path. The SampleName label is the ONLY key joining a spectrum back to its cell (analysis names
points c{mosaic_id}); the WITec COM setter is silent on failure, so acquire() must
set-then-read-back-and-verify and REFUSE to acquire a mislabeled point.

Runs without the WITec SDK: the COM handles are faked and connect() is bypassed (the real SDK
import is lazy, inside connect()).
"""
import pytest

from raman.targeting import witec_driver as wd


class _Name:
    """Fake SampleName COM object. mode: 'ok' (setter works), 'noop' (setter silently keeps the
    old value — the exact hazard), 'set_raises', 'get_raises'."""

    def __init__(self, mode="ok", initial="OLD"):
        self._mode = mode
        self._val = initial

    @property
    def SampleName(self):
        if self._mode == "get_raises":
            raise RuntimeError("getter unavailable")
        return self._val

    @SampleName.setter
    def SampleName(self, v):
        if self._mode == "set_raises":
            raise RuntimeError("setter failed")
        if self._mode == "noop":
            return                      # silently ignore the set — the corruption hazard
        self._val = v


class _SS:
    def __init__(self):
        self.started = False

    def Start(self):
        self.started = True


class _Seq:
    """IsASequencerActive yields True then False so _wait_sequencer completes with no sleep."""

    def __init__(self):
        self._it = iter([True, False])

    @property
    def IsASequencerActive(self):
        try:
            return next(self._it)
        except StopIteration:
            return False


def _driver(name_mode="ok"):
    d = wd.WitecDriver()                # __init__ sets COM handles to None; inject fakes
    d._sample_name = _Name(name_mode)
    d._ss = _SS()
    d._seq = _Seq()
    return d


def test_acquire_sets_verifies_and_starts_on_success():
    d = _driver("ok")
    d.acquire("c5")
    assert d._sample_name.SampleName == "c5"     # label applied
    assert d._ss.started                          # acquisition actually triggered


def test_acquire_refuses_when_setter_silently_noops():
    """The exact hazard: the COM setter is ignored, so the label stays 'OLD'. acquire() must
    detect the mismatch on read-back and raise WITHOUT triggering the (mislabeled) acquisition."""
    d = _driver("noop")
    with pytest.raises(wd.AcquisitionLabelError):
        d.acquire("c5")
    assert not d._ss.started                       # did NOT acquire a mislabeled point


def test_acquire_refuses_when_setter_raises():
    d = _driver("set_raises")
    with pytest.raises(wd.AcquisitionLabelError):
        d.acquire("c5")
    assert not d._ss.started


def test_acquire_proceeds_unverified_when_getter_unavailable():
    """If the label can't be read back at all, we can't refuse every acquisition (that would make
    the instrument unusable) — proceed but warn (logged). Behaviour: it still acquires."""
    d = _driver("get_raises")
    d.acquire("c5")                                # no raise
    assert d._ss.started
