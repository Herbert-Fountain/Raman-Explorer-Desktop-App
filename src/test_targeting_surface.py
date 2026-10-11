"""Guard: the TargetingWindow mixins' shared self-surface stays DECLARED (D6).

The six subsystem mixins (Segmentation/Acquisition/Registration/Gating/Display/
Session) read ~123 `self._X` attributes + call ~53 sibling methods that are
actually defined on OTHER mixins / the window core. `targeting_surface._TargetingSurface`
is the declared Protocol each mixin inherits under TYPE_CHECKING, so mypy can
check those accesses (previously the ~120-attribute contract was fully implicit).

This meta-test runs mypy `--check-untyped-defs` on the targeting package and
fails if ANY mixin-self `has no attribute` error remains — i.e. someone added a
`self._new_attr` without declaring it on the Protocol (a silent contract drift).
It does NOT require the package to be mypy-CLEAN (there is unrelated type debt on
non-self objects); it only pins the declared self-surface. Skipped when mypy is
not installed (it ships in the `dev` extra + runs in CI).
"""
import os
import subprocess
import sys

import pytest

pytest.importorskip("mypy")

_HERE = os.path.dirname(os.path.abspath(__file__))          # .../src
_REPO = os.path.dirname(_HERE)


def _mypy_targeting():
    env = dict(os.environ, MYPYPATH=_HERE)
    return subprocess.run(
        [sys.executable, "-m", "mypy", "--ignore-missing-imports",
         "--check-untyped-defs", "--no-error-summary",
         os.path.join("src", "raman", "targeting")],
        cwd=_REPO, env=env, capture_output=True, text=True, timeout=400).stdout


#: These two tests run mypy over a whole package in a SUBPROCESS. On a warm ``.mypy_cache`` that is a
#: couple of seconds; on a CI runner, where the cache starts empty, it is minutes — longer than the
#: suite's ``--timeout=120``, which killed them and reported a failure that looked like a surface gap.
#: They declare their own budget instead (the subprocess has its own 400 s ceiling, so a real hang is
#: still caught); the marker is registered in pyproject.toml.
_COLD_MYPY_BUDGET_S = 600


@pytest.mark.timeout(_COLD_MYPY_BUDGET_S)
def test_targeting_mixin_self_surface_is_fully_declared():
    out = _mypy_targeting()
    # a self-surface gap looks like:  ..."AcquisitionMixin" has no attribute "_x"  [attr-defined]
    gaps = [ln for ln in out.splitlines()
            if "has no attribute" in ln
            and ('Mixin"' in ln or 'TargetingWindow"' in ln)]
    assert not gaps, (
        "Undeclared self attribute(s) on the TargetingWindow mixins — add them to "
        "_TargetingSurface in src/raman/targeting/targeting_surface.py so the "
        "declared contract stays complete:\n  " + "\n  ".join(sorted(set(gaps))[:25]))


def _mypy_explore():
    env = dict(os.environ, MYPYPATH=_HERE)
    return subprocess.run(
        [sys.executable, "-m", "mypy", "--ignore-missing-imports",
         "--check-untyped-defs", "--no-error-summary",
         os.path.join("src", "raman", "app", "explore_window.py")],
        cwd=_REPO, env=env, capture_output=True, text=True, timeout=400).stdout


@pytest.mark.timeout(_COLD_MYPY_BUDGET_S)
def test_explore_window_self_surface_is_fully_declared():
    """ExploreWindow is a single class, so mypy already resolves its self-surface;
    this pins that it STAYS resolvable (0 'ExploreWindow has no attribute') as the
    declared attribute block is maintained — the Explore half of the D6 contract."""
    out = _mypy_explore()
    gaps = [ln for ln in out.splitlines()
            if "has no attribute" in ln and 'ExploreWindow"' in ln]
    assert not gaps, (
        "Undeclared self attribute(s) on ExploreWindow — declare them in the D6 "
        "attribute block at the top of explore_window.py:\n  "
        + "\n  ".join(sorted(set(gaps))[:25]))
