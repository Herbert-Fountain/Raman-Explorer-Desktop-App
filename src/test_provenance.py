"""Unit tests for provenance.py — the preprocessing provenance stamps (roadmap §3.3 fix)."""
import provenance
from preprocess import RamanPreprocessor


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


def test_variant_preprocessing_tolerates_a_bad_factory():
    def _boom():
        raise RuntimeError("cannot build")
    def factories():
        return [("ok", lambda: RamanPreprocessor()), ("bad", _boom)]
    out = provenance.variant_preprocessing(factories)
    assert out[0]["preprocessing"] is not None
    assert out[1]["preprocessing"] is None                # best-effort, never raises


def test_variant_preprocessing_tolerates_bad_factories_call():
    def factories():
        raise RuntimeError("no variants")
    assert provenance.variant_preprocessing(factories) == []


def test_raw_arm_note_is_nonempty_string():
    assert isinstance(provenance.RAW_ARM_NOTE, str) and provenance.RAW_ARM_NOTE.strip()
