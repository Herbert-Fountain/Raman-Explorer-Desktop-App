"""Tests for session_io — the extracted Qt-free session produce/decode (roadmap E6).

Covers the module contract + a real read of a minimal session zip (manifest + labels), exercising the
zip parsing, the injected BF-decode helper, and the bundle assembly. The FULL write→read round-trip over
a real bright-field bundle is roadmap P0 (needs an image fixture + session_incremental).
"""
import io
import json
import zipfile
import inspect

import numpy as np
import pytest

import session_io


def test_module_exposes_the_two_io_functions():
    assert callable(session_io.write_session_zip)
    assert callable(session_io.read_session)


def test_read_session_injects_the_four_helpers_as_kwonly():
    params = inspect.signature(session_io.read_session).parameters
    assert set(params) == {"path", "read_bf_arrays", "read_fl_arrays",
                           "exclusions_log_path", "results_embcache_path"}
    for k in ("read_bf_arrays", "read_fl_arrays", "exclusions_log_path", "results_embcache_path"):
        assert params[k].kind == inspect.Parameter.KEYWORD_ONLY


def _minimal_session_zip(path, labels=None):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3,
            "bright_field": {"stored_as": "bf.png", "shape": [2, 3]},
        }))
        z.writestr("bf.png", b"FAKE-BF-BYTES")          # decoded by the injected stub reader
        if labels is not None:
            buf = io.BytesIO()
            np.savez_compressed(buf, labels=labels)
            z.writestr("labels.npz", buf.getvalue())


def test_read_session_decodes_manifest_and_labels(tmp_path):
    labels = np.array([[0, 1, 1], [2, 2, 0]], dtype=np.int32)
    zp = tmp_path / "s.zip"
    _minimal_session_zip(zp, labels=labels)
    bf_calls = []

    bundle = session_io.read_session(
        str(zp),
        read_bf_arrays=lambda p: bf_calls.append(p) or {"bf_img": np.zeros((2, 3))},
        read_fl_arrays=lambda *a, **k: None,
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz",
    )

    assert bundle["path"] == str(zp)
    assert bundle["manifest"]["schema_version"] == 3
    assert np.array_equal(bundle["labels"], labels)     # labels.npz decoded through the real path
    assert len(bf_calls) == 1                            # the injected BF decoder was invoked once
    # optional datasets absent → gracefully None, not raised
    assert bundle["nucleus_mask"] is None
    assert bundle["point_list_path"] is None
    assert bundle["band_results_npz_path"] is None


def test_read_session_without_labels_is_fine(tmp_path):
    zp = tmp_path / "s2.zip"
    _minimal_session_zip(zp, labels=None)
    bundle = session_io.read_session(
        str(zp),
        read_bf_arrays=lambda p: {"bf_img": np.zeros((2, 3))},
        read_fl_arrays=lambda *a, **k: None,
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz",
    )
    assert bundle["labels"] is None
    assert bundle["manifest"]["bright_field"]["stored_as"] == "bf.png"
