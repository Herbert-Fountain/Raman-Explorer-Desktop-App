"""Tests for tools/refactor/body_identity.py — the Phase-B closure→method equivalence proof.

Every Phase-B increment claims "AST body-identical". That claim is only worth what the checker is worth,
so the checker is pinned here: it must ACCEPT a faithful conversion and REJECT a corrupted one.

The three false positives that actually happened during Phase B are each pinned as a test, because each
one cost a real debugging detour and each would have been an excuse to wave the check away:

  * `_state` is rewritten by `convert()` itself and must be in the un-promote map automatically;
  * a sibling that a PREVIOUS increment already `self.`-prefixed is present in the baseline and must NOT
    be un-promoted (this is why `convert()` snapshots immediately before its own edit);
  * a docstring's continuation lines necessarily re-indent when a closure at 8 spaces becomes a method
    at 4, and that is not a body change.

What the checker deliberately does NOT prove: that `self._x` is bound to the right widget. `self._x = x`
lives at the creation site, outside the converted body. Only a runtime fingerprint catches a wrong
binding — see the `save_session` / `compute_readouts` golden scenarios and their mutation tests.
"""
import os
import sys

import pytest

_TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "refactor")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

bi = pytest.importorskip("body_identity", reason="tools/refactor not present")


CLOSURE = '''
class W:
    def open(self):
        def _f(a):
            """Doc line one.
            continued, indented under a closure."""
            x = _state["k"] + pxsz_spin.value()
            if x > 0:
                return _np.mean(x)
            return None
'''

METHOD = '''
class W:
    def _f(self, a):
        """Doc line one.
        continued, indented under a closure."""
        import numpy as _np
        x = self._state["k"] + self._pxsz_spin.value()
        if x > 0:
            return _np.mean(x)
        return None
    def open(self):
        pass
'''

REWRITES = {"_state": "self._state", "pxsz_spin": "self._pxsz_spin"}
IMPORTS = ["import numpy as _np"]


def _check(before=CLOSURE, after=METHOD, rewrites=None, imports=None):
    return bi.assert_body_identical(before, after, "_f",
                                    REWRITES if rewrites is None else rewrites,
                                    IMPORTS if imports is None else imports)


def test_accepts_a_faithful_conversion():
    assert _check() is True


def test_docstring_reindentation_is_not_a_body_change():
    """A closure at 8 spaces becomes a method at 4; its docstring continuation lines MUST re-indent."""
    reflowed = METHOD.replace("        continued, indented under a closure.",
                              "            continued, indented under a closure.")
    assert _check(after=reflowed) is True


def test_state_is_un_promoted_without_being_passed():
    """`convert()` always adds `_state -> self._state`; the checker must not need reminding."""
    assert _check(rewrites={"pxsz_spin": "self._pxsz_spin", "_state": "self._state"}) is True


def test_a_sibling_already_selfified_by_a_previous_increment_is_not_a_diff():
    """The baseline (snapshotted right before THIS edit) already contains earlier increments' rewrites."""
    before = CLOSURE.replace("return _np.mean(x)", "return self._sibling(x)")
    after = METHOD.replace("return _np.mean(x)", "return self._sibling(x)")
    assert _check(before=before, after=after) is True


# --- and now the half that matters: it must actually REJECT ------------------------------------

def test_rejects_a_silently_changed_value():
    bad = METHOD.replace("self._pxsz_spin.value()", "self._pxsz_spin.value() + 1")
    with pytest.raises(bi.BodyDiffers):
        _check(after=bad)


def test_rejects_a_rewrite_to_the_wrong_attribute():
    bad = METHOD.replace("self._pxsz_spin", "self._blank_spin")
    with pytest.raises(bi.BodyDiffers):
        _check(after=bad)


def test_rejects_a_dropped_branch():
    bad = METHOD.replace("        if x > 0:\n            return _np.mean(x)\n", "        return _np.mean(x)\n")
    with pytest.raises(bi.BodyDiffers):
        _check(after=bad)


def test_rejects_an_extra_import_that_was_not_declared():
    """Only the imports the conversion DECLARED it injected are dropped; a smuggled one is a diff."""
    bad = METHOD.replace("        import numpy as _np\n",
                         "        import numpy as _np\n        import os as _os\n")
    with pytest.raises(bi.BodyDiffers):
        _check(after=bad)


def test_missing_method_form_is_reported_not_silently_passed():
    with pytest.raises(bi.BodyDiffers):
        bi.assert_body_identical(CLOSURE, "class W:\n    pass\n", "_f", REWRITES, IMPORTS)


def test_invert_ignores_non_self_targets():
    assert bi._invert({"a": "self._a", "b": "module.b"}) == {"_a": "a"}


def test_a_nested_functions_docstring_reindentation_is_not_a_body_change():
    """Caught on `_rebuild_landmark_table`, which nests a documented per-row handler: when the outer
    closure drops from 8 spaces to 4, the INNER function's docstring continuation lines re-indent too.
    Normalizing only the outermost docstring made the checker cry wolf."""
    before = '''
class W:
    def open(self):
        def _f(a):
            """Outer.
            continued."""
            def _inner(b):
                """Inner doc.
                continued deeper."""
                return b
            return _inner(a)
'''
    after = '''
class W:
    def _f(self, a):
        """Outer.
        continued."""
        def _inner(b):
            """Inner doc.
            continued deeper."""
            return b
        return _inner(a)
    def open(self):
        pass
'''
    assert bi.assert_body_identical(before, after, "_f", {}, []) is True


def test_a_nested_functions_real_change_is_still_rejected():
    """The nested-docstring tolerance must not become a hole: a real edit inside the nested body fails."""
    before = '''
class W:
    def open(self):
        def _f(a):
            def _inner(b):
                return b + 1
            return _inner(a)
'''
    after = '''
class W:
    def _f(self, a):
        def _inner(b):
            return b + 2
        return _inner(a)
    def open(self):
        pass
'''
    with pytest.raises(bi.BodyDiffers):
        bi.assert_body_identical(before, after, "_f", {}, [])
