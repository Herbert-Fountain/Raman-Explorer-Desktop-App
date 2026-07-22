"""Unit tests for provenance.py — the preprocessing provenance stamps (roadmap §3.3 fix)."""
import logging as _logging

import pytest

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
