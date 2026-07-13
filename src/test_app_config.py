"""Tests for app_config.load_config / validate_config (Track D1): the real config passes, and each malformed
shape raises a ConfigError whose message NAMES the offending key. Mutation-proof: a raw dict subscript would
NOT catch these (it fails later with a cryptic KeyError) — the validator is what fails fast + readably."""
import os

import pytest

from raman.core import app_config as ac

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REAL_CONFIG = os.path.join(_REPO, "configs", "config.yaml")


def _good():
    """A minimal VALID config (only the sections the validator checks)."""
    return {
        "paths": {"raw_dir": "raw", "interim_dir": "data/interim",
                  "processed_dir": "data/processed", "reports_dir": "reports"},
        "maps": [{"id": "m1", "relpath": "a.csv"}],
        "project": {"random_seed": 42},   # an extra section passes through untouched
    }


def test_load_the_real_config_utf8():
    """The shipped configs/config.yaml (which contains a µ) loads + validates — proving the UTF-8 read and
    that the validator does not falsely reject the real config."""
    cfg = ac.load_config(_REAL_CONFIG)
    assert "paths" in cfg and "maps" in cfg
    assert set(ac.REQUIRED_PATH_KEYS) <= set(cfg["paths"])


def test_good_config_passes():
    assert ac.validate_config(_good()) is not None


def test_missing_required_path_key_names_it():
    bad = _good()
    del bad["paths"]["reports_dir"]
    with pytest.raises(ac.ConfigError, match="reports_dir"):
        ac.validate_config(bad)


def test_unknown_path_key_is_rejected():
    bad = _good()
    bad["paths"]["procesed_dir"] = "typo"   # a typo of processed_dir
    with pytest.raises(ac.ConfigError, match="procesed_dir"):
        ac.validate_config(bad)


def test_missing_paths_section():
    bad = _good()
    del bad["paths"]
    with pytest.raises(ac.ConfigError, match="paths"):
        ac.validate_config(bad)


def test_maps_must_be_nonempty_list():
    bad = _good()
    bad["maps"] = {}
    with pytest.raises(ac.ConfigError, match="maps"):
        ac.validate_config(bad)


def test_map_entry_missing_required_key():
    bad = _good()
    bad["maps"] = [{"relpath": "a.csv"}]   # no 'id'
    with pytest.raises(ac.ConfigError, match="id"):
        ac.validate_config(bad)


def test_non_mapping_root_rejected():
    with pytest.raises(ac.ConfigError, match="mapping"):
        ac.validate_config(["not", "a", "dict"])
