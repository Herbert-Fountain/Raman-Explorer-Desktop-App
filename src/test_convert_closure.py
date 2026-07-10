"""Tests for tools/refactor/convert_closure.py once it stopped being hardcoded to one module.

Three god-methods have to be decomposed — `targeting_window.TargetingWindow.open`,
`explore_window.ExploreWindow.open` and `napari_explorer.main` — and the converter was pinned to the
first by a module constant. These tests pin the retargeting itself:

  * `convert(..., path=X)` edits X and never touches the default target;
  * the builder anchor is asserted, so pointing the tool at a module without one fails loudly rather
    than silently inserting a method in the wrong place;
  * body-identity verification still runs on the retargeted file (it reads the same path it wrote).

The conversion mechanics themselves are covered by `test_body_identity.py`; this file is only about
"does it operate on the file I asked for".
"""
import ast
import os
import sys
import textwrap

import pytest

_TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "refactor")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

cc = pytest.importorskip("convert_closure", reason="tools/refactor not present")


MODULE = textwrap.dedent('''\
    class W:
        def open(self):
            def _greet(name):
                """Say hi."""
                return _state["prefix"] + name

            use(_greet)
    ''')


def _write(tmp_path, text, name="mod.py"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_convert_edits_the_requested_file(tmp_path):
    target = _write(tmp_path, MODULE)
    cc.convert("_greet", path=target)
    out = open(target, encoding="utf-8").read()
    ast.parse(out)
    assert "    def _greet(self, name):" in out                  # became a method
    assert "self._state[\"prefix\"]" in out                       # _state rewritten automatically
    assert "use(self._greet)" in out                              # by-value reference rewired
    assert "        def _greet(" not in out                       # the closure is gone


def test_convert_does_not_touch_the_default_target(tmp_path, monkeypatch):
    """Retargeting must not read or write `PATH`. Point it at a path that cannot exist."""
    monkeypatch.setattr(cc, "PATH", str(tmp_path / "does_not_exist" / "nope.py"))
    target = _write(tmp_path, MODULE)
    cc.convert("_greet", path=target)                             # must not raise
    assert not (tmp_path / "does_not_exist").exists()


def test_a_module_without_the_builder_anchor_fails_loudly(tmp_path):
    """Better to abort than to insert a method somewhere arbitrary."""
    target = _write(tmp_path, "class W:\n    def build(self):\n        def _f():\n            return 1\n")
    with pytest.raises(AssertionError, match="builder anchor"):
        cc.convert("_f", path=target)


def test_body_identity_verification_runs_on_the_retargeted_file(tmp_path, monkeypatch):
    """`convert` snapshots and re-reads `path`, not `PATH`; if it re-read the default the check would
    compare the wrong file (and, before the fix, crash on a missing default)."""
    monkeypatch.setattr(cc, "PATH", str(tmp_path / "absent.py"))
    target = _write(tmp_path, MODULE)
    called = {}
    import body_identity as bi
    real = bi.assert_body_identical

    def _spy(before, after, name, rewrites, imports):
        called["names"] = name
        return real(before, after, name, rewrites, imports)

    monkeypatch.setattr(bi, "assert_body_identical", _spy)
    cc.convert("_greet", path=target, verify=True)
    assert called["names"] == "_greet"


def test_a_corrupted_conversion_on_a_retargeted_file_is_still_aborted(tmp_path, monkeypatch):
    target = _write(tmp_path, MODULE)
    import body_identity as bi
    orig_write = cc._write

    def _corrupt(s, path=None):
        orig_write(s.replace('self._state["prefix"] + name',
                             'self._state["prefix"] + name + "!"', 1), path)

    monkeypatch.setattr(cc, "_write", _corrupt)
    with pytest.raises(bi.BodyDiffers):
        cc.convert("_greet", path=target)


def test_default_target_constant_is_still_targeting_window():
    """Callers that pass no `path` keep the historical behaviour; every Phase-B script relies on it."""
    assert cc.PATH.endswith("targeting_window.py")
    assert cc.BUILDER_ANCHOR == "    def open(self):"
