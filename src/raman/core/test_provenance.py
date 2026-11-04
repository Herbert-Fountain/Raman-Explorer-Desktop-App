"""Unit tests for provenance.py — the preprocessing stamps (roadmap §3.3 fix), and the commit and versions."""
import ast
import importlib.metadata
import json
import logging as _logging
import os
import platform
import subprocess
from pathlib import Path

import cv2
import numpy
import PIL
import pytest
import tifffile

from raman.core import provenance
from raman.imaging.preprocess import RamanPreprocessor


@pytest.fixture
def raman_logs():
    """`app_logging` sets propagate=False on the `raman` logger, so caplog can't see it — collect directly."""
    records = []

    class _Collect(_logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    lg = _logging.getLogger("raman")
    h = _Collect(level=_logging.DEBUG)
    lg.addHandler(h)
    prev = lg.level
    lg.setLevel(_logging.DEBUG)
    try:
        yield records
    finally:
        lg.removeHandler(h)
        lg.setLevel(prev)


def test_preprocessing_params_reflects_cfg():
    cfg = {"preprocess": {"baseline_method": "modpoly", "baseline_poly_order": 5,
                          "crop_range": [400, 1800], "normalize_enabled": False,
                          "sg_window": 11}}
    p = provenance.preprocessing_params(cfg)
    assert p["baseline_method"] == "modpoly"
    assert p["baseline_poly_order"] == 5
    assert p["crop_range"] == [400, 1800]
    assert p["normalize_enabled"] is False
    assert p["sg_window"] == 11
    # The FULL param set is recorded — every knob that affects which bands are significant.
    assert set(p) == set(RamanPreprocessor().get_params())


def test_preprocessing_params_defaults_for_empty_cfg():
    assert provenance.preprocessing_params({}) == RamanPreprocessor().get_params()


def test_preprocessing_params_is_json_serializable():
    import json
    json.dumps(provenance.preprocessing_params({"preprocess": {"crop_range": [400, 1800]}}))


def test_variant_preprocessing_records_each_variant():
    def factories():
        return [("arpls+L2", lambda: RamanPreprocessor(baseline_method="arpls", normalize_enabled=True)),
                ("modpoly+L2", lambda: RamanPreprocessor(baseline_method="modpoly", normalize_enabled=True))]
    out = provenance.variant_preprocessing(factories)
    assert [v["name"] for v in out] == ["arpls+L2", "modpoly+L2"]
    assert out[0]["preprocessing"]["baseline_method"] == "arpls"
    assert out[1]["preprocessing"]["baseline_method"] == "modpoly"


def test_variant_preprocessing_tolerates_a_bad_factory(raman_logs):
    def _boom():
        raise RuntimeError("cannot build")
    def factories():
        return [("ok", lambda: RamanPreprocessor()), ("bad", _boom)]
    out = provenance.variant_preprocessing(factories)
    assert out[0]["preprocessing"] is not None
    assert out[1]["preprocessing"] is None                # best-effort, never raises (VALUE unchanged)
    assert any("variant 'bad' failed to build" in m for m in raman_logs)   # ...now the failure is logged


def test_variant_preprocessing_tolerates_bad_factories_call(raman_logs):
    def factories():
        raise RuntimeError("no variants")
    assert provenance.variant_preprocessing(factories) == []               # VALUE unchanged (empty)
    assert any("could not build the preprocessing-variant list" in m for m in raman_logs)


def test_raw_arm_note_is_nonempty_string():
    assert isinstance(provenance.RAW_ARM_NOTE, str) and provenance.RAW_ARM_NOTE.strip()


def test_jsonsafe_list_maps_nonfinite_to_none():
    import json
    import numpy as np
    assert provenance.jsonsafe_list(None) is None
    assert provenance.jsonsafe_list(np.array([1.5, -2.0, 0.0])) == [1.5, -2.0, 0.0]
    # NaN (undefined Cohen's d) and inf become None, so the persisted result is valid strict JSON
    out = provenance.jsonsafe_list(np.array([1.0, np.nan, np.inf, 3.0]))
    assert out == [1.0, None, None, 3.0]
    json.dumps(out, allow_nan=False)          # must not raise — no NaN token leaks into the session


# --- the spectral representation rides in the stamp -------------------------------------------
def test_the_stamp_records_the_substrate_corrected_representation():
    """The stamp is what makes a saved result refusable at load time (``substrate
    .drop_foreign_representation``). It has to name the representation, and it has to be SILENT
    about it under the shipped one, so that every result saved before this feature existed reads
    as legacy rather than as unknown."""
    from raman.core.provenance import preprocessing_params
    from raman.core import substrate as sub
    assert "substrate_correction" not in preprocessing_params({"preprocess": {}})
    cfg = {"preprocess": {"substrate_correction": {"enabled": True,
                                                   "reference": "blanks-2026-06-02"}}}
    tok = preprocessing_params(cfg)["substrate_correction"]
    assert tok.startswith(sub.SUBSTRATE_POLICY_ID)
    assert sub.representation_id(preprocessing_params(cfg)) == tok


# --- the commit and the versions, for anything exported ---------------------------------------
def test_stamp_names_a_dirty_tree():
    assert provenance.git_commit_stamp().endswith(("-dirty", *"0123456789abcdef"))


def _git_says(head, status):
    """A stand-in for ``subprocess.check_output``, answering each of the two git calls, or raising what it is given."""
    def check_output(args, **_kw):
        said = head if "rev-parse" in args else status
        if isinstance(said, type):
            raise said(1, args) if said is subprocess.CalledProcessError else said()
        return said.encode()
    return check_output


@pytest.mark.parametrize("head, status, expected", [
    ("abc1234\n", "", "abc1234"),
    ("abc1234\n", " M src/a.py\n", "abc1234-dirty"),
    (FileNotFoundError, "", "unknown"),                       # no git on this machine
    (subprocess.CalledProcessError, "", "unknown"),           # a copy of the source, not a repository
    ("abc1234\n", subprocess.CalledProcessError, "abc1234"),  # the hash stands when status fails
    ("\n", " M src/a.py\n", "unknown"),
])
def test_stamp_returns_what_the_targeting_method_always_did(monkeypatch, head, status, expected):
    monkeypatch.setattr(subprocess, "check_output", _git_says(head, status))
    assert provenance.git_commit_stamp() == expected


def test_the_stamp_asks_about_this_folder_and_not_where_the_process_started(monkeypatch):
    """Noted here and asserted after, since the stamp would swallow an assertion inside the stand-in as a failed git."""
    asked = []

    def check_output(_args, cwd=None, **_kw):
        asked.append(cwd)
        return b"abc1234\n"
    monkeypatch.setattr(subprocess, "check_output", check_output)
    provenance.git_commit_stamp()
    assert asked == [os.path.dirname(provenance.__file__)] * 2


def test_the_targeting_method_is_the_core_function_and_not_a_second_copy(monkeypatch):
    from raman.targeting.targeting_acquisition import AcquisitionMixin
    monkeypatch.setattr(provenance, "git_commit_stamp", lambda: "from-core")
    assert AcquisitionMixin._git_commit_stamp(None) == "from-core"


def test_versions_name_what_an_export_went_through():
    found = provenance.versions()
    assert set(found) == {"python", "numpy", "cv2", "tifffile", "Pillow", "Qt"}
    assert all(isinstance(v, str) and v for v in found.values())
    assert json.loads(json.dumps(found)) == found


def test_each_version_is_that_librarys_own():
    found = provenance.versions()
    assert found["python"] == platform.python_version()
    assert found["numpy"] == numpy.__version__ and found["cv2"] == cv2.__version__
    assert found["tifffile"] == tifffile.__version__ and found["Pillow"] == PIL.__version__
    assert found["Qt"] == importlib.metadata.version("PySide6")     # What is installed, and Qt stays unloaded.


def test_a_library_that_is_not_there_is_named_unknown_and_stops_nothing(monkeypatch):
    def nothing(_name):
        raise ImportError
    monkeypatch.setattr(provenance.importlib, "import_module", nothing)
    assert provenance.versions()["cv2"] == "unknown"


def test_provenance_imports_neither_qt_nor_napari():
    tree = ast.parse(Path(provenance.__file__).read_text(encoding="utf-8"))
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    names += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert not [n for n in names if n.split(".")[0] in {"napari", "qtpy", "PySide6", "PyQt5", "PyQt6"}]
